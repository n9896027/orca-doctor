#!/usr/bin/env python3
"""Two-stage release preparation pipeline for Doctor for Orca (orca-doctor).

Step 1 (Release Metadata Sync + Verification + Release Bundle Prep):
  - Single source of truth: `orca-plugin.json` ("version") + `CHANGELOG.md`
  - Idempotently syncs or checks version references across:
      * src/worker.ts (manifest fallback constant)
      * panel/index.html (initial version pill)
      * panel/doctor.js (snapshot fallback version)
      * README.md (version badge + bilingual latest-release link + controlled release-highlights block)
  - Runs validation gates (Python unit tests, manifest/hygiene checks, and
    Orca plugin types/validate/check/test when `orca` CLI is available)
  - Builds clean `.tar.gz` and `.zip` release bundles from an explicit runtime
    file allowlist, verifies archive purity (fail-closed), generates and
    self-verifies `SHA256SUMS.txt`, and renders `RELEASE_NOTES.md`.

Step 2 (Read-Only Reconciliation Against Local Installed Plugin):
  - Read-only inspection of the locally installed `local.doctor` plugin under
    Orca's plugins directory (`current` pointer -> `<contentHash>/`).
  - Reconciles installed version vs repository target version and SHA-256
    fingerprints of all runtime files.
  - Strictly read-only: NEVER writes, mutates, or restarts the installed plugin.
"""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Any

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
CHANGELOG_HEADING_RE = re.compile(
    r"^## \[(?P<version>[^\]]+)\]\s*-\s*(?P<date>\d{4}-\d{2}-\d{2})\s*$",
    re.MULTILINE,
)

README_HIGHLIGHTS_START = "<!-- release-highlights:start -->"
README_HIGHLIGHTS_END = "<!-- release-highlights:end -->"

REPO_SLUG = "n9896027/orca-doctor"
PLUGIN_KEY = "local.doctor"

# Explicit allowlist of runtime & marketplace files included in release archives.
STATIC_RUNTIME_FILES = (
    "orca-plugin.json",
    "LICENSE",
    "README.md",
    "CHANGELOG.md",
    "SECURITY.md",
    "tsconfig.json",
    "src/worker.ts",
    "src/protocol.ts",
    "panel/index.html",
    "panel/doctor.js",
    "panel/doctor.css",
    "skills/orca-doctor/SKILL.md",
    "skills/orca-doctor/references/orca-internals.md",
    "skills/orca-doctor/scripts/orca_doctor_cli.py",
    "skills/orca-doctor/scripts/worker_health.py",
    "skills/orca-doctor/scripts/auto_slim.py",
    "skills/orca-doctor/scripts/token_usage_meter.py",
    "skills/orca-doctor/scripts/handoff-policy.json",
)

FORBIDDEN_ARCHIVE_SEGMENTS = {
    ".git",
    ".github",
    ".orca",
    "node_modules",
    "__pycache__",
    "dist",
    "tests",
    ".pytest_cache",
    ".mypy_cache",
    ".vscode",
    ".idea",
}

FORBIDDEN_ARCHIVE_FILENAMES = {
    ".DS_Store",
    "Thumbs.db",
}

FORBIDDEN_ARCHIVE_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".test.ts",
    ".test.js",
    ".spec.ts",
    ".spec.js",
    ".pem",
    ".key",
    ".p12",
)


class ReleaseError(RuntimeError):
    """Fail-closed release pipeline error."""


@dataclasses.dataclass(frozen=True)
class ChangelogSection:
    version: str
    date: str
    body: str


@dataclasses.dataclass(frozen=True)
class SyncChange:
    path: str
    changed: bool
    summary: str
    diff: str = ""


@dataclasses.dataclass(frozen=True)
class BundleResult:
    version: str
    output_dir: str
    tarball_path: str
    zip_path: str
    shasums_path: str
    notes_path: str
    file_count: int
    checksums: dict[str, str]
    dry_run: bool


@dataclasses.dataclass(frozen=True)
class ReconcileResult:
    status: str  # "in_sync" | "drift_detected" | "not_installed"
    plugin_root: str
    active_dir: str | None
    active_hash: str | None
    installed_version: str | None
    repo_version: str
    version_match: bool
    matched_count: int
    total_runtime_files: int
    modified_files: list[dict[str, str]]
    added_in_repo: list[str]
    removed_in_repo: list[str]
    next_steps: list[str]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest(repo_root: Path) -> dict[str, Any]:
    manifest_path = repo_root / "orca-plugin.json"
    if not manifest_path.is_file():
        raise ReleaseError(f"Missing plugin manifest: {manifest_path}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReleaseError(f"Invalid JSON in {manifest_path}: {exc}") from exc
    version = data.get("version")
    if not isinstance(version, str) or not SEMVER_RE.match(version.strip()):
        raise ReleaseError(f"Invalid SemVer version in {manifest_path}: {version!r}")
    return data


def read_single_version(repo_root: Path) -> str:
    return str(read_manifest(repo_root)["version"]).strip()


def parse_changelog_section(repo_root: Path, version: str) -> ChangelogSection:
    changelog_path = repo_root / "CHANGELOG.md"
    if not changelog_path.is_file():
        raise ReleaseError(f"Missing CHANGELOG.md at {changelog_path}")
    text = changelog_path.read_text(encoding="utf-8")
    matches = list(CHANGELOG_HEADING_RE.finditer(text))
    if sum(m.group("version").strip() == version for m in matches) > 1:
        raise ReleaseError(f"CHANGELOG.md has duplicate sections for [{version}]")
    for idx, match in enumerate(matches):
        if match.group("version").strip() == version:
            start = match.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            body = text[start:end].strip()
            if not body:
                raise ReleaseError(f"CHANGELOG.md section for [{version}] is empty")
            return ChangelogSection(
                version=version,
                date=match.group("date").strip(),
                body=body,
            )
    raise ReleaseError(
        f"CHANGELOG.md does not contain a dated heading `## [{version}] - YYYY-MM-DD`"
    )


def render_readme_highlights(section: ChangelogSection) -> str:
    lines: list[str] = [
        README_HIGHLIGHTS_START,
        f"### What's New in v{section.version} ({section.date})",
        "",
    ]
    current_group = ""
    for raw in section.body.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            if current_group:
                lines.append("")
            current_group = stripped[4:].strip()
            lines.append(f"#### {current_group}")
            continue
        lines.append(raw.rstrip())
    lines.append("")
    lines.append(f"> Full release history: [CHANGELOG.md](CHANGELOG.md)")
    lines.append(README_HIGHLIGHTS_END)
    return "\n".join(lines)


def _replace_once(src: str, pattern: str, replacement: str, label: str) -> str:
    out, count = re.subn(pattern, replacement, src, count=1, flags=re.MULTILINE)
    if count != 1:
        raise ReleaseError(f"Expected exactly 1 match for {label}, found {count}")
    return out


# Label and tag URL are both rewritten. Minimal fixtures omit the line; a present
# marker that does not match this shape fails closed via `_replace_once`.
_LATEST_RELEASE_LINK_RE = (
    r"(最新正式版 / Latest release: \[v)"
    r"\d+\.\d+\.\d+"
    r"(\]\(https://github\.com/n9896027/orca-doctor/releases/tag/v)"
    r"\d+\.\d+\.\d+"
    r"(\))"
)


def _sync_latest_release_link(readme: str, version: str) -> str:
    """Point the bilingual latest-release link at `version` when the line exists."""
    if readme.count("Latest release:") != 1:
        raise ReleaseError("README.md must contain exactly one latest release link")
    return _replace_once(
        readme,
        _LATEST_RELEASE_LINK_RE,
        rf"\g<1>{version}\g<2>{version}\g<3>",
        "README.md latest release link",
    )


def compute_sync_plan(repo_root: Path) -> tuple[str, ChangelogSection, list[tuple[Path, str, str, str]]]:
    """Compute desired contents for every version-controlled file without writing."""
    version = read_single_version(repo_root)
    section = parse_changelog_section(repo_root, version)
    plan: list[tuple[Path, str, str, str]] = []

    # 1. src/worker.ts fallback constant
    worker_path = repo_root / "src" / "worker.ts"
    if not worker_path.is_file():
        raise ReleaseError(f"Missing {worker_path}")
    worker_old = worker_path.read_text(encoding="utf-8")
    worker_new = _replace_once(
        worker_old,
        r"(function readManifestVersion\([\s\S]*?return ')\d+\.\d+\.\d+(')",
        rf"\g<1>{version}\g<2>",
        "src/worker.ts fallback version",
    )
    plan.append((worker_path, worker_old, worker_new, f"fallback version -> {version}"))

    # 2. panel/index.html initial version pill
    index_path = repo_root / "panel" / "index.html"
    if not index_path.is_file():
        raise ReleaseError(f"Missing {index_path}")
    index_old = index_path.read_text(encoding="utf-8")
    index_new = _replace_once(
        index_old,
        r'(<span class="ver-pill" id="versionPill">)v\d+\.\d+\.\d+(</span>)',
        rf"\g<1>v{version}\g<2>",
        "panel/index.html versionPill",
    )
    plan.append((index_path, index_old, index_new, f"versionPill -> v{version}"))

    # 3. panel/doctor.js fallback version
    panel_js_path = repo_root / "panel" / "doctor.js"
    if not panel_js_path.is_file():
        raise ReleaseError(f"Missing {panel_js_path}")
    panel_js_old = panel_js_path.read_text(encoding="utf-8")
    panel_js_new = _replace_once(
        panel_js_old,
        r"(const ver = snap\.pluginVersion \|\| ')\d+\.\d+\.\d+(')",
        rf"\g<1>{version}\g<2>",
        "panel/doctor.js pluginVersion fallback",
    )
    plan.append((panel_js_path, panel_js_old, panel_js_new, f"pluginVersion fallback -> {version}"))

    # 4. README.md version badge + bilingual latest-release link + highlights block
    readme_path = repo_root / "README.md"
    if not readme_path.is_file():
        raise ReleaseError(f"Missing {readme_path}")
    readme_old = readme_path.read_text(encoding="utf-8")
    readme_new = _replace_once(
        readme_old,
        r"(https://img\.shields\.io/badge/Orca-Plugin%20v)\d+\.\d+\.\d+(-60a5fa\.svg)",
        rf"\g<1>{version}\g<2>",
        "README.md Orca Plugin version badge",
    )
    readme_new = _sync_latest_release_link(readme_new, version)
    highlights_block = render_readme_highlights(section)
    marker_re = re.compile(
        re.escape(README_HIGHLIGHTS_START) + r"[\s\S]*?" + re.escape(README_HIGHLIGHTS_END)
    )
    if (readme_new.count(README_HIGHLIGHTS_START) != 1
            or readme_new.count(README_HIGHLIGHTS_END) != 1):
        raise ReleaseError("README.md must contain exactly one release highlights block")
    if marker_re.search(readme_new):
        readme_new, n_blk = marker_re.subn(lambda _: highlights_block, readme_new, count=1)
        if n_blk != 1:
            raise ReleaseError("Failed to update README.md release-highlights block")
    else:
        raise ReleaseError(
            f"README.md is missing controlled markers `{README_HIGHLIGHTS_START}` .. `{README_HIGHLIGHTS_END}`"
        )
    plan.append((readme_path, readme_old, readme_new, f"badge + latest release link + release highlights -> v{version}"))

    return version, section, plan


def sync_release_metadata(
    repo_root: Path,
    *,
    check_only: bool = False,
    dry_run: bool = False,
) -> tuple[str, ChangelogSection, list[SyncChange]]:
    version, section, plan = compute_sync_plan(repo_root)
    changes: list[SyncChange] = []
    drifted: list[str] = []

    for path, old_text, new_text, summary in plan:
        rel = path.relative_to(repo_root).as_posix()
        changed = old_text != new_text
        diff_txt = ""
        if changed:
            drifted.append(rel)
            diff_txt = "".join(
                difflib.unified_diff(
                    old_text.splitlines(keepends=True),
                    new_text.splitlines(keepends=True),
                    fromfile=f"a/{rel}",
                    tofile=f"b/{rel}",
                    n=2,
                )
            )
            if not check_only and not dry_run:
                path.write_text(new_text, encoding="utf-8")
        changes.append(SyncChange(path=rel, changed=changed, summary=summary, diff=diff_txt))

    if check_only and drifted:
        raise ReleaseError(
            "Release metadata drift detected in: " + ", ".join(drifted)
            + ". Run `scripts/sync-release-metadata.sh` to synchronize."
        )
    return version, section, changes


def collect_runtime_files(repo_root: Path) -> list[str]:
    """Build deterministic allowlist of runtime & marketplace files for packaging and reconciliation."""
    manifest = read_manifest(repo_root)
    rel_set: set[str] = set()

    for rel in STATIC_RUNTIME_FILES:
        p = repo_root / rel
        if not p.is_file() or p.is_symlink():
            raise ReleaseError(f"Required runtime file missing or symlink: {rel}")
        rel_set.add(rel)

    # Reject unsafe members before opening any of their bytes.
    def add_asset(rel: str) -> None:
        invalid = is_forbidden_archive_member(f"runtime/{rel}", "runtime")
        parts = Path(rel).parts
        if invalid or not parts or parts[0] != "assets":
            raise ReleaseError("Manifest image must be an allowlisted path under assets/")
        p = repo_root / rel
        if any(repo_root.joinpath(*parts[:i]).is_symlink() for i in range(1, len(parts) + 1)):
            raise ReleaseError(f"Manifest image path contains a symlink: {rel}")
        if not p.is_file():
            raise ReleaseError(f"Declared manifest asset missing: {rel}")
        rel_set.add(Path(rel).as_posix())

    # Also include every declared image asset from orca-plugin.json
    for key in ("icon", "cover"):
        val = manifest.get(key)
        rel = val if isinstance(val, str) else (val.get("path") if isinstance(val, dict) else None)
        if not rel:
            raise ReleaseError(f"Manifest missing asset path for {key}")
        add_asset(rel)

    for shot in manifest.get("screenshots", []):
        rel = shot.get("path") if isinstance(shot, dict) else None
        if not rel:
            raise ReleaseError("Manifest screenshot entry missing path")
        p = repo_root / rel
        if not p.is_file() or p.is_symlink():
            raise ReleaseError(f"Declared screenshot asset missing or symlink: {rel}")
        rel_set.add(Path(rel).as_posix())

    return sorted(rel_set)


def validate_manifest_and_hygiene(repo_root: Path) -> dict[str, Any]:
    """Mirror CI manifest rules, image budgets, symlink ban, and credential pattern hygiene."""
    manifest = read_manifest(repo_root)
    collect_runtime_files(repo_root)
    if manifest.get("manifestVersion") != 2:
        raise ReleaseError("manifestVersion must be 2")
    if "publisher" in manifest:
        raise ReleaseError("Deprecated publisher key must stay omitted")
    if manifest.get("license") != "MIT":
        raise ReleaseError("license must be MIT")
    name = str(manifest.get("name", "")).strip()
    plugin_id = str(manifest.get("id", "")).strip()
    if re.match(r"^(?:orca|official|anthropic|openai|github|stablyai)\b", name, re.I):
        raise ReleaseError(f"Display name cannot start with a reserved prefix: {name!r}")
    if "official orca" in name.lower():
        raise ReleaseError(f"Display name cannot claim Official Orca: {name!r}")
    if re.match(r"^(?:orca|official|anthropic|openai|github|stablyai)", plugin_id, re.I):
        raise ReleaseError(f"Plugin id cannot start with a reserved prefix: {plugin_id!r}")
    if not (repo_root / "LICENSE").is_file():
        raise ReleaseError("LICENSE missing")

    total_img_bytes = 0
    for key, limit_kb in (("icon", 256), ("cover", 1024)):
        val = manifest[key]
        rel = val if isinstance(val, str) else val["path"]
        p = repo_root / rel
        if not p.is_file():
            raise ReleaseError(f"Missing {rel}")
        sz = p.stat().st_size
        total_img_bytes += sz
        if sz > limit_kb * 1024:
            raise ReleaseError(f"{rel} exceeds {limit_kb} KB ({sz} bytes)")

    for shot in manifest.get("screenshots", []):
        p = repo_root / shot["path"]
        if not p.is_file():
            raise ReleaseError(f"Missing {shot['path']}")
        sz = p.stat().st_size
        total_img_bytes += sz
        if sz > 1536 * 1024:
            raise ReleaseError(f"{shot['path']} exceeds 1536 KB ({sz} bytes)")

    if total_img_bytes > 8 * 1024 * 1024:
        raise ReleaseError(f"Total image assets exceed 8 MB ({total_img_bytes} bytes)")

    # Build secret regex without literal token prefixes triggering static self-matches.
    secret_re = re.compile(
        "(?:"
        + "sk" + r"-[A-Za-z0-9]{16,}|"
        + "ghp" + r"_[A-Za-z0-9]{16,}|"
        + "-----BEGIN " + r"[A-Z ]+PRIVATE KEY-----)"
    )
    skip_dirs = {".git", ".orca", "dist", "node_modules", "__pycache__"}
    for root, dirs, files in os.walk(repo_root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        root_p = Path(root)
        for d in dirs:
            dp = root_p / d
            if dp.is_symlink():
                raise ReleaseError(f"Symlinks are disallowed: {dp}")
        for fname in files:
            fp = root_p / fname
            if fp.is_symlink():
                raise ReleaseError(f"Symlinks are disallowed: {fp}")
            if fp.suffix in {".py", ".ts", ".js", ".html", ".css", ".json", ".md", ".sh"}:
                txt = fp.read_text(encoding="utf-8", errors="ignore")
                if secret_re.search(txt):
                    raise ReleaseError(f"Credential-like pattern detected in {fp.relative_to(repo_root)}")

    return {"ok": True, "asset_bytes": total_img_bytes, "version": manifest["version"]}


def is_forbidden_archive_member(member_path: str, prefix: str) -> str | None:
    """Return rejection reason if an archive entry violates purity rules, else None."""
    if not member_path or member_path.startswith("/") or "\\" in member_path:
        return f"invalid path: {member_path}"
    norm = member_path.rstrip("/")
    parts = norm.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return f"path traversal segment: {member_path}"
    if parts[0] != prefix:
        return f"unexpected top-level prefix (expected {prefix}): {member_path}"
    rel_parts = parts[1:]
    for seg in rel_parts:
        if seg in FORBIDDEN_ARCHIVE_SEGMENTS:
            return f"forbidden directory/segment `{seg}`: {member_path}"
        if seg.startswith(".env"):
            return f"forbidden env file `{seg}`: {member_path}"
    if rel_parts:
        fname = rel_parts[-1]
        if fname in FORBIDDEN_ARCHIVE_FILENAMES:
            return f"forbidden filename `{fname}`: {member_path}"
        if any(fname.endswith(suf) for suf in FORBIDDEN_ARCHIVE_SUFFIXES):
            return f"forbidden file suffix `{fname}`: {member_path}"
    return None


def verify_archive_purity(archive_path: Path, prefix: str, expected_files: list[str]) -> None:
    """Fail-closed inspection of built .tar.gz or .zip archives."""
    expected_members = {f"{prefix}/{rel}" for rel in expected_files}
    found_files: set[str] = set()

    if archive_path.name.endswith(".tar.gz"):
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk():
                    raise ReleaseError(f"Archive contains disallowed link: {member.name}")
                reason = is_forbidden_archive_member(member.name, prefix)
                if reason:
                    raise ReleaseError(f"Tarball purity violation ({archive_path.name}): {reason}")
                if member.isfile():
                    found_files.add(member.name)
    elif archive_path.name.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                # Check Unix symlink mode bits in external_attr
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ReleaseError(f"Zip archive contains disallowed symlink: {info.filename}")
                reason = is_forbidden_archive_member(info.filename, prefix)
                if reason:
                    raise ReleaseError(f"Zip purity violation ({archive_path.name}): {reason}")
                if not info.is_dir():
                    found_files.add(info.filename)
    else:
        raise ReleaseError(f"Unsupported archive format: {archive_path}")

    if found_files != expected_members:
        missing = sorted(expected_members - found_files)
        extra = sorted(found_files - expected_members)
        raise ReleaseError(
            f"Archive member mismatch in {archive_path.name}: missing={missing}, extra={extra}"
        )


def verify_shasums_file(shasums_path: Path) -> None:
    """Run native shasum/sha256sum -c verification on SHA256SUMS.txt."""
    if shutil.which("shasum"):
        cmd = ["shasum", "-a", "256", "-c", shasums_path.name]
    elif shutil.which("sha256sum"):
        cmd = ["sha256sum", "-c", shasums_path.name]
    else:
        # Pure-Python fallback if neither CLI binary is installed
        for line in shasums_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            expected_sha, filename = line.split(None, 1)
            filename = filename.lstrip("*")
            actual_sha = sha256_file(shasums_path.parent / filename)
            if actual_sha != expected_sha:
                raise ReleaseError(f"SHA-256 mismatch for {filename}: {actual_sha} != {expected_sha}")
        return

    proc = subprocess.run(
        cmd,
        cwd=str(shasums_path.parent),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise ReleaseError(
            f"Checksum verification failed (`{' '.join(cmd)}`): {proc.stderr or proc.stdout}"
        )


def render_release_notes(
    section: ChangelogSection,
    checksums: dict[str, str],
    file_count: int,
) -> str:
    lines = [
        f"# Doctor for Orca v{section.version}",
        "",
        f"Release Date: {section.date}",
        "",
        section.body,
        "",
        "## Release Assets & SHA-256 Verification",
        "",
        f"Packaged runtime files: `{file_count}` clean plugin files (verified free of `.git`, `.orca`, `node_modules`, `.env*`, `__pycache__`, and test artifacts).",
        "",
        "| Asset | SHA-256 |",
        "| :--- | :--- |",
    ]
    for name, digest in checksums.items():
        lines.append(f"| `{name}` | `{digest}` |")
    lines.extend(
        [
            "",
            "```bash",
            "shasum -a 256 -c SHA256SUMS.txt",
            "```",
            "",
            "## Install / Upgrade",
            "",
            "```bash",
            f"orca plugin install {REPO_SLUG}",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def build_release_bundle(
    repo_root: Path,
    output_dir: Path,
    *,
    dry_run: bool = False,
) -> BundleResult:
    version = read_single_version(repo_root)
    section = parse_changelog_section(repo_root, version)
    runtime_files = collect_runtime_files(repo_root)
    prefix = f"orca-doctor-v{version}"

    output_dir.mkdir(parents=True, exist_ok=True)
    tarball_name = f"{prefix}.tar.gz"
    zip_name = f"{prefix}.zip"
    tarball_path = output_dir / tarball_name
    zip_path = output_dir / zip_name
    shasums_path = output_dir / "SHA256SUMS.txt"
    notes_path = output_dir / "RELEASE_NOTES.md"

    # Build deterministic .tar.gz (zeroed gzip mtime for reproducible SHA-256)
    with tarball_path.open("wb") as raw_fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, mtime=0) as gz_fh:
            with tarfile.open(fileobj=gz_fh, mode="w") as tf:
                for rel in runtime_files:
                    src = repo_root / rel
                    arcname = f"{prefix}/{rel}"
                    tinfo = tf.gettarinfo(str(src), arcname=arcname)
                    tinfo.uid = 0
                    tinfo.gid = 0
                    tinfo.uname = ""
                    tinfo.gname = ""
                    with src.open("rb") as fh:
                        tf.addfile(tinfo, fh)

    # Build deterministic .zip
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in runtime_files:
            src = repo_root / rel
            arcname = f"{prefix}/{rel}"
            zf.write(src, arcname=arcname)

    # Fail-closed archive purity checks
    verify_archive_purity(tarball_path, prefix, runtime_files)
    verify_archive_purity(zip_path, prefix, runtime_files)

    # Compute & self-verify SHA256SUMS.txt
    checksums = {
        tarball_name: sha256_file(tarball_path),
        zip_name: sha256_file(zip_path),
    }
    shasum_lines = [f"{digest}  {name}" for name, digest in checksums.items()]
    shasums_path.write_text("\n".join(shasum_lines) + "\n", encoding="utf-8")
    verify_shasums_file(shasums_path)

    # Render RELEASE_NOTES.md
    notes_text = render_release_notes(section, checksums, len(runtime_files))
    notes_path.write_text(notes_text, encoding="utf-8")

    return BundleResult(
        version=version,
        output_dir=str(output_dir),
        tarball_path=str(tarball_path),
        zip_path=str(zip_path),
        shasums_path=str(shasums_path),
        notes_path=str(notes_path),
        file_count=len(runtime_files),
        checksums=checksums,
        dry_run=dry_run,
    )


def resolve_orca_bin() -> str | None:
    found = shutil.which("orca")
    if found:
        return found
    mac_bin = Path("/Applications/Orca.app/Contents/Resources/bin/orca")
    if mac_bin.is_file() and os.access(mac_bin, os.X_OK):
        return str(mac_bin)
    return None


def run_verification_gates(repo_root: Path) -> list[dict[str, Any]]:
    """Run Python unit tests, manifest/hygiene checks, and Orca CLI plugin checks."""
    results: list[dict[str, Any]] = []

    def _run(label: str, cmd: list[str]) -> None:
        proc = subprocess.run(
            cmd,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise ReleaseError(f"Gate `{label}` failed (exit {proc.returncode}):\n{detail}")
        results.append({"gate": label, "ok": True, "command": " ".join(cmd)})

    _run("python_unittest", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])

    hygiene = validate_manifest_and_hygiene(repo_root)
    results.append({"gate": "manifest_and_hygiene", "ok": True, "asset_bytes": hygiene["asset_bytes"]})

    orca_bin = resolve_orca_bin()
    if orca_bin:
        _run("orca_plugin_types", [orca_bin, "plugin", "types", "."])
        _run("orca_plugin_validate", [orca_bin, "plugin", "validate", ".", "--json"])
        _run("orca_plugin_check", [orca_bin, "plugin", "check", ".", "--json"])
        _run("orca_plugin_test", [orca_bin, "plugin", "test", "."])
    else:
        results.append({"gate": "orca_cli", "ok": True, "skipped": True, "reason": "orca binary not in PATH"})

    return results


def default_local_plugin_root() -> Path:
    override = os.environ.get("ORCA_DOCTOR_PLUGIN_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "orca" / "plugins" / PLUGIN_KEY
    return Path.home() / ".config" / "orca" / "plugins" / PLUGIN_KEY


def resolve_installed_plugin_dir(plugin_root: Path) -> tuple[Path | None, str | None]:
    """Read-only resolution of the active installed plugin directory and contentHash."""
    if not plugin_root.exists():
        return None, None

    # Case 1: plugin_root directly contains orca-plugin.json
    if (plugin_root / "orca-plugin.json").is_file():
        return plugin_root, None

    # Case 2: Orca plugin layout with `current` pointer file or directory
    current_entry = plugin_root / "current"
    if current_entry.is_dir():
        if (current_entry / "orca-plugin.json").is_file():
            return current_entry, None
        return None, None

    if current_entry.is_file():
        active_hash = current_entry.read_text(encoding="utf-8").strip()
        if not HEX64_RE.match(active_hash):
            raise ReleaseError(
                f"Invalid contentHash in {current_entry}: expected 64-char lowercase hex, got {active_hash!r}"
            )
        candidate = plugin_root / active_hash
        if not candidate.is_dir():
            raise ReleaseError(f"Active plugin directory referenced by `current` does not exist: {candidate}")
        return candidate, active_hash

    return None, None


def reconcile_local_plugin(
    repo_root: Path,
    plugin_root: Path | None = None,
) -> ReconcileResult:
    """Step 2 (strictly read-only): reconcile repo runtime files against installed local.doctor."""
    repo_version = read_single_version(repo_root)
    runtime_files = collect_runtime_files(repo_root)
    root = plugin_root if plugin_root is not None else default_local_plugin_root()
    active_dir, active_hash = resolve_installed_plugin_dir(root)

    if active_dir is None:
        return ReconcileResult(
            status="not_installed",
            plugin_root=str(root),
            active_dir=None,
            active_hash=None,
            installed_version=None,
            repo_version=repo_version,
            version_match=False,
            matched_count=0,
            total_runtime_files=len(runtime_files),
            modified_files=[],
            added_in_repo=list(runtime_files),
            removed_in_repo=[],
            next_steps=[
                f"Local plugin `{PLUGIN_KEY}` is not installed at {root} (read-only check; CI-safe).",
                f"To install after approval: orca plugin install {REPO_SLUG}",
            ],
        )

    installed_manifest_path = active_dir / "orca-plugin.json"
    installed_version: str | None = None
    if installed_manifest_path.is_file():
        try:
            installed_manifest = json.loads(installed_manifest_path.read_text(encoding="utf-8"))
            raw_ver = installed_manifest.get("version")
            installed_version = str(raw_ver).strip() if isinstance(raw_ver, str) else None
        except json.JSONDecodeError:
            installed_version = None

    matched_count = 0
    modified_files: list[dict[str, str]] = []
    added_in_repo: list[str] = []

    for rel in runtime_files:
        repo_file = repo_root / rel
        installed_file = active_dir / rel
        repo_sha = sha256_file(repo_file)
        if not installed_file.is_file():
            added_in_repo.append(rel)
            continue
        installed_sha = sha256_file(installed_file)
        if repo_sha == installed_sha:
            matched_count += 1
        else:
            modified_files.append(
                {
                    "path": rel,
                    "installed_sha256": installed_sha,
                    "repo_sha256": repo_sha,
                }
            )

    # Check if installed plugin has extra runtime files under core directories that repo no longer ships
    runtime_set = set(runtime_files)
    removed_in_repo: list[str] = []
    for sub in ("assets", "panel", "skills", "src"):
        installed_sub = active_dir / sub
        if not installed_sub.is_dir():
            continue
        for fp in sorted(installed_sub.rglob("*")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(active_dir).as_posix()
            if any(part in FORBIDDEN_ARCHIVE_SEGMENTS for part in Path(rel).parts):
                continue
            if fp.name in FORBIDDEN_ARCHIVE_FILENAMES or any(
                fp.name.endswith(suf) for suf in FORBIDDEN_ARCHIVE_SUFFIXES
            ):
                continue
            if rel not in runtime_set:
                removed_in_repo.append(rel)

    version_match = installed_version == repo_version
    in_sync = version_match and not modified_files and not added_in_repo and not removed_in_repo
    status = "in_sync" if in_sync else "drift_detected"

    next_steps: list[str] = []
    if in_sync:
        next_steps.append(f"Local `{PLUGIN_KEY}` ({installed_version}) matches repository runtime files 100%.")
    else:
        next_steps.append(
            "Step 2 ran strictly read-only (local `local.doctor` was NOT modified)."
        )
        next_steps.append(
            f"After release approval, refresh local plugin via: orca plugin install {repo_root}"
        )
        next_steps.append(
            f"Or after publishing GitHub Release v{repo_version}: orca plugin install {REPO_SLUG}"
        )

    return ReconcileResult(
        status=status,
        plugin_root=str(root),
        active_dir=str(active_dir),
        active_hash=active_hash,
        installed_version=installed_version,
        repo_version=repo_version,
        version_match=version_match,
        matched_count=matched_count,
        total_runtime_files=len(runtime_files),
        modified_files=modified_files,
        added_in_repo=added_in_repo,
        removed_in_repo=removed_in_repo,
        next_steps=next_steps,
    )


def format_reconcile_report(res: ReconcileResult) -> str:
    lines = [
        "=== Step 2: Local Installed Plugin Reconciliation (Read-Only) ===",
        f"Status           : {res.status}",
        f"Plugin Root      : {res.plugin_root}",
        f"Active Directory : {res.active_dir or '(none)'}",
        f"Active Hash      : {res.active_hash or '(none)'}",
        f"Version          : installed={res.installed_version or 'N/A'} vs repo={res.repo_version} "
        f"({'MATCH' if res.version_match else 'DIFF'})",
        f"Runtime Files    : {res.matched_count}/{res.total_runtime_files} matched, "
        f"{len(res.modified_files)} modified, {len(res.added_in_repo)} repo-only, "
        f"{len(res.removed_in_repo)} installed-only",
    ]
    if res.modified_files:
        lines.append("Modified Files:")
        for item in res.modified_files:
            lines.append(
                f"  - {item['path']}  "
                f"(installed={item['installed_sha256'][:12]} -> repo={item['repo_sha256'][:12]})"
            )
    if res.added_in_repo:
        lines.append("Added in Repo (not in local installed plugin):")
        for rel in res.added_in_repo:
            lines.append(f"  + {rel}")
    if res.removed_in_repo:
        lines.append("Present in Installed Plugin (removed from repo runtime list):")
        for rel in res.removed_in_repo:
            lines.append(f"  - {rel}")
    lines.append("Next Steps (Manual / After Approval):")
    for step in res.next_steps:
        lines.append(f"  * {step}")
    return "\n".join(lines)


def build_publish_command_hints(version: str, output_dir: str) -> list[str]:
    tag = f"v{version}"
    return [
        f"env -u GH_TOKEN -u GITHUB_TOKEN git push -u origin HEAD",
        f"env -u GH_TOKEN -u GITHUB_TOKEN gh pr create --base main --title \"chore(release): prepare {tag} & release pipeline\" --body-file {output_dir}/RELEASE_NOTES.md",
        f"# After PR merges to main:",
        f"env -u GH_TOKEN -u GITHUB_TOKEN git checkout main && env -u GH_TOKEN -u GITHUB_TOKEN git pull --ff-only origin main",
        f"# Rebuild from reviewed main after merge. Publish only the archives from this run.",
        f'test -z "$(git status --porcelain)" && git tag -a {tag} -m "Release {tag}"',
        f'test -z "$(git status --porcelain)" && '
        f'test "$(git rev-parse HEAD)" = "$(git rev-parse {tag}^{{commit}})" && '
        f"scripts/release-pipeline.sh --check --output-dir {output_dir} && "
        f"git push origin {tag}",
        f"env -u GH_TOKEN -u GITHUB_TOKEN gh release create {tag} "
        f"{output_dir}/orca-doctor-{tag}.tar.gz "
        f"{output_dir}/orca-doctor-{tag}.zip "
        f"{output_dir}/SHA256SUMS.txt "
        f"--title \"Doctor for Orca {tag}\" --notes-file {output_dir}/RELEASE_NOTES.md",
    ]


def cmd_sync(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    version, section, changes = sync_release_metadata(
        repo_root,
        check_only=args.check,
        dry_run=args.dry_run,
    )
    changed_items = [c for c in changes if c.changed]
    if args.json:
        print(
            json.dumps(
                {
                    "ok": True,
                    "version": version,
                    "release_date": section.date,
                    "check": args.check,
                    "dry_run": args.dry_run,
                    "changes": [dataclasses.asdict(c) for c in changes],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    mode = "check" if args.check else ("dry-run" if args.dry_run else "sync")
    print(f"[release-sync:{mode}] version=v{version} ({section.date}), drifted={len(changed_items)}/{len(changes)}")
    for c in changes:
        mark = "CHANGED" if c.changed else "OK"
        print(f"  [{mark}] {c.path}: {c.summary}")
        if args.dry_run and c.diff:
            for line in c.diff.splitlines():
                print(f"      {line}")
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()
    plugin_root = Path(args.plugin_dir).expanduser() if args.plugin_dir else None
    res = reconcile_local_plugin(repo_root, plugin_root=plugin_root)
    if args.json:
        print(json.dumps(dataclasses.asdict(res), ensure_ascii=False, indent=2))
    else:
        print(format_reconcile_report(res))
    if args.strict_reconcile and res.status == "drift_detected":
        return 1
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve()

    # Step 1A: Metadata + README sync (or strict --check / zero-side-effect --dry-run)
    version, section, sync_changes = sync_release_metadata(
        repo_root,
        check_only=args.check,
        dry_run=args.dry_run,
    )

    # Step 1B: Verification gates
    if args.skip_tests:
        gate_results = [{"gate": "all_tests", "ok": True, "skipped": True}]
    else:
        gate_results = run_verification_gates(repo_root)

    # Step 1C: Build release bundle & verify purity + SHA256SUMS + RELEASE_NOTES
    use_temp_dir = args.dry_run or (args.check and not args.output_dir)
    if use_temp_dir:
        with tempfile.TemporaryDirectory(prefix=f"orca-doctor-v{version}-dryrun-") as tmpdir:
            bundle = build_release_bundle(repo_root, Path(tmpdir), dry_run=True)
            bundle_summary = dataclasses.asdict(bundle)
    else:
        out_dir = (
            Path(args.output_dir).expanduser().resolve()
            if args.output_dir
            else repo_root / "dist" / "release" / f"v{version}"
        )
        bundle = build_release_bundle(repo_root, out_dir, dry_run=False)
        bundle_summary = dataclasses.asdict(bundle)

    # Step 2: Strictly read-only local plugin reconciliation
    plugin_root = Path(args.plugin_dir).expanduser() if args.plugin_dir else None
    reconcile = reconcile_local_plugin(repo_root, plugin_root=plugin_root)

    effective_out_hint = f"dist/release/v{version}"
    publish_hints = build_publish_command_hints(version, effective_out_hint)

    payload = {
        "ok": True,
        "version": version,
        "release_date": section.date,
        "check": args.check,
        "dry_run": args.dry_run,
        "step1_sync": [dataclasses.asdict(c) for c in sync_changes],
        "step1_gates": gate_results,
        "step1_bundle": bundle_summary,
        "step2_reconcile": dataclasses.asdict(reconcile),
        "pending_publish_commands": publish_hints,
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        mode = "CHECK" if args.check else ("DRY-RUN" if args.dry_run else "PREPARE")
        print(f"=== Step 1: Metadata Sync, Gates & Release Bundle ({mode}) ===")
        print(f"Target Version   : v{version} ({section.date})")
        changed_count = sum(1 for c in sync_changes if c.changed)
        print(f"Metadata Sync    : {len(sync_changes) - changed_count}/{len(sync_changes)} aligned, {changed_count} updated/pending")
        for c in sync_changes:
            tag = "DIFF" if c.changed else "OK"
            print(f"  [{tag}] {c.path}: {c.summary}")
        print("Verification Gates:")
        for g in gate_results:
            state = "SKIPPED" if g.get("skipped") else "PASS"
            print(f"  [{state}] {g['gate']}")
        print(
            f"Release Bundle   : {bundle.file_count} runtime files packaged & purity-verified "
            f"({'temp dir cleaned' if use_temp_dir else bundle.output_dir})"
        )
        for name, digest in bundle.checksums.items():
            print(f"  SHA256 {digest}  {name}")
        print(f"  SHA256SUMS.txt : verified OK")
        print(f"  RELEASE_NOTES  : generated from CHANGELOG.md [{version}]")
        print("")
        print(format_reconcile_report(reconcile))
        print("")
        print("=== Ready for Manual Approval (No git tag / push / PR / Release executed) ===")
        for cmd_line in publish_hints:
            print(f"  {cmd_line}")

    if args.strict_reconcile and reconcile.status == "drift_detected":
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release_pipeline.py",
        description="Doctor for Orca two-stage release preparation pipeline.",
    )
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parent.parent),
        help="Path to the orca-doctor repository root.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Step 1A: sync or verify version metadata & README.")
    p_sync.add_argument("--check", action="store_true", help="Fail if any managed file has drifted.")
    p_sync.add_argument("--dry-run", action="store_true", help="Preview diffs without writing files.")
    p_sync.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_sync.set_defaults(func=cmd_sync)

    p_rec = sub.add_parser("reconcile", help="Step 2: read-only reconciliation with local installed plugin.")
    p_rec.add_argument("--plugin-dir", default="", help="Override local plugin directory path.")
    p_rec.add_argument("--strict-reconcile", action="store_true", help="Exit non-zero if local plugin differs.")
    p_rec.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_rec.set_defaults(func=cmd_reconcile)

    p_run = sub.add_parser("run", help="Run full two-stage release preparation pipeline.")
    p_run.add_argument("--check", action="store_true", help="Fail-closed drift check (no repo writes).")
    p_run.add_argument("--dry-run", action="store_true", help="Zero-side-effect dry-run (temp bundle dir).")
    p_run.add_argument("--skip-tests", action="store_true", help="Skip unit/Orca plugin verification gates.")
    p_run.add_argument("--output-dir", default="", help="Custom release artifact output directory.")
    p_run.add_argument("--plugin-dir", default="", help="Override local installed plugin directory.")
    p_run.add_argument("--strict-reconcile", action="store_true", help="Exit non-zero if local plugin differs.")
    p_run.add_argument("--json", action="store_true", help="Emit JSON output.")
    p_run.set_defaults(func=cmd_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ReleaseError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
