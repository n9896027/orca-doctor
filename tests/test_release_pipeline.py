from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import release_pipeline as rp  # noqa: E402


def _make_fixture_repo(base: Path, version: str = "1.2.1", changelog_ver: str | None = None) -> Path:
    """Create a self-contained minimal orca-doctor repository fixture."""
    cver = changelog_ver or version
    repo = base / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "panel").mkdir(parents=True)
    (repo / "assets").mkdir(parents=True)
    (repo / "skills" / "orca-doctor" / "references").mkdir(parents=True)
    (repo / "skills" / "orca-doctor" / "scripts").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)

    manifest = {
        "manifestVersion": 2,
        "id": "doctor",
        "name": "Doctor for Orca",
        "version": version,
        "license": "MIT",
        "icon": "assets/icon.png",
        "cover": {"path": "assets/cover.png", "alt": "cover"},
        "screenshots": [{"path": "assets/screenshot-en.png", "alt": "en"}],
    }
    (repo / "orca-plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (repo / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (repo / "SECURITY.md").write_text("# Security\n", encoding="utf-8")
    (repo / "tsconfig.json").write_text('{"include":["src"]}\n', encoding="utf-8")

    (repo / "assets" / "icon.png").write_bytes(b"\x89PNG\r\n\x1a\nicon")
    (repo / "assets" / "cover.png").write_bytes(b"\x89PNG\r\n\x1a\ncover")
    (repo / "assets" / "screenshot-en.png").write_bytes(b"\x89PNG\r\n\x1a\nshot")

    (repo / "src" / "worker.ts").write_text(
        "function readManifestVersion(custom?: string): string {\n"
        "  if (custom) return custom\n"
        "  return '1.2.1'\n"
        "}\n",
        encoding="utf-8",
    )
    (repo / "src" / "protocol.ts").write_text("export type Snap = { ok: boolean }\n", encoding="utf-8")
    (repo / "src" / "doctor.test.ts").write_text("// unit tests should stay out of release archive\n", encoding="utf-8")

    (repo / "panel" / "index.html").write_text(
        '<span class="ver-pill" id="versionPill">v1.2.1</span>\n',
        encoding="utf-8",
    )
    (repo / "panel" / "doctor.js").write_text(
        "function render(snap) {\n  const ver = snap.pluginVersion || '1.2.1'\n  return ver\n}\n",
        encoding="utf-8",
    )
    (repo / "panel" / "doctor.css").write_text("body { margin: 0; }\n", encoding="utf-8")

    (repo / "skills" / "orca-doctor" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    (repo / "skills" / "orca-doctor" / "references" / "orca-internals.md").write_text("# Ref\n", encoding="utf-8")
    (repo / "skills" / "orca-doctor" / "scripts" / "orca_doctor_cli.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "skills" / "orca-doctor" / "scripts" / "worker_health.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "skills" / "orca-doctor" / "scripts" / "token_usage_meter.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "skills" / "orca-doctor" / "scripts" / "auto_slim.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "skills" / "orca-doctor" / "scripts" / "handoff-policy.json").write_text(
        '{"suspended":["metered-builder"],"metered":["DSH","Forge"]}\n',
        encoding="utf-8",
    )

    (repo / "CHANGELOG.md").write_text(
        f"# Changelog\n\n"
        f"## [{cver}] - 2026-12-10\n\n"
        f"### Added\n"
        f"- **Group Reply Swallowed Check**: Detects torn UUID replies.\n\n"
        f"### Fixed\n"
        f"- **Consult Deduplication**: 30m cooldown and in-flight lock.\n\n"
        f"## [1.2.0] - 2026-12-08\n\n"
        f"### Fixed\n"
        f"- Relaunch fallback.\n",
        encoding="utf-8",
    )
    (repo / "README.md").write_text(
        "# Doctor for Orca\n\n"
        "最新正式版 / Latest release: [v1.2.1](https://github.com/n9896027/orca-doctor/releases/tag/v1.2.1)\n\n"
        "[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.2.1-60a5fa.svg)](https://orca.dev/plugins/n9896027/orca-doctor)\n\n"
        f"{rp.README_HIGHLIGHTS_START}\n"
        "### What's New in v1.2.1 (2026-12-08)\n\n"
        "- Old notes\n"
        f"{rp.README_HIGHLIGHTS_END}\n",
        encoding="utf-8",
    )
    return repo


class TestReleasePipeline(unittest.TestCase):
    def test_runtime_files_include_handoff_policy(self) -> None:
        runtime = rp.collect_runtime_files(Path(__file__).resolve().parents[1])
        self.assertIn("skills/orca-doctor/scripts/handoff-policy.json", runtime)
        self.assertIn("skills/orca-doctor/scripts/worker_health.py", runtime)
        self.assertIn("skills/orca-doctor/scripts/auto_slim.py", runtime)
        self.assertIn("skills/orca-doctor/scripts/token_usage_meter.py", runtime)

    def test_sync_drift_detection_and_idempotent_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_fixture_repo(Path(tmp), version="1.2.2", changelog_ver="1.2.2")

            # Fail-closed when drifted
            with self.assertRaises(rp.ReleaseError) as ctx:
                rp.sync_release_metadata(repo, check_only=True)
            self.assertIn("src/worker.ts", str(ctx.exception))
            self.assertIn("README.md", str(ctx.exception))

            # Sync writes all managed files cleanly
            ver, section, changes = rp.sync_release_metadata(repo, check_only=False, dry_run=False)
            self.assertEqual(ver, "1.2.2")
            self.assertEqual(section.date, "2026-12-10")
            self.assertTrue(all(c.changed for c in changes))

            self.assertIn("return '1.2.2'", (repo / "src" / "worker.ts").read_text(encoding="utf-8"))
            self.assertIn(">v1.2.2</span>", (repo / "panel" / "index.html").read_text(encoding="utf-8"))
            self.assertIn("|| '1.2.2'", (repo / "panel" / "doctor.js").read_text(encoding="utf-8"))
            readme = (repo / "README.md").read_text(encoding="utf-8")
            self.assertIn("Orca-Plugin%20v1.2.2-60a5fa.svg", readme)
            self.assertIn("### What's New in v1.2.2 (2026-12-10)", readme)
            self.assertIn("Group Reply Swallowed Check", readme)

            # Second pass is strictly idempotent and passes --check
            _, _, second = rp.sync_release_metadata(repo, check_only=True)
            self.assertTrue(all(not c.changed for c in second))

    def test_missing_changelog_section_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_fixture_repo(Path(tmp), version="1.2.9", changelog_ver="1.2.2")
            with self.assertRaises(rp.ReleaseError) as ctx:
                rp.sync_release_metadata(repo, check_only=False)
            self.assertIn("[1.2.9]", str(ctx.exception))

    def test_dry_run_has_zero_side_effects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = _make_fixture_repo(base, version="1.2.2", changelog_ver="1.2.2")
            before_snapshot = {
                p.relative_to(repo).as_posix(): rp.sha256_file(p)
                for p in sorted(repo.rglob("*"))
                if p.is_file()
            }

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = rp.main(
                    [
                        "--repo-root",
                        str(repo),
                        "run",
                        "--dry-run",
                        "--skip-tests",
                        "--plugin-dir",
                        str(base / "missing-plugin"),
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["dry_run"])
            self.assertEqual(payload["version"], "1.2.2")
            self.assertEqual(payload["step2_reconcile"]["status"], "not_installed")
            self.assertFalse((repo / "dist").exists())

            after_snapshot = {
                p.relative_to(repo).as_posix(): rp.sha256_file(p)
                for p in sorted(repo.rglob("*"))
                if p.is_file()
            }
            self.assertEqual(before_snapshot, after_snapshot)

    def test_bundle_excludes_dirty_files_and_verifies_checksums_and_purity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = _make_fixture_repo(base, version="1.2.2", changelog_ver="1.2.2")
            rp.sync_release_metadata(repo)

            # Plant dirty/sensitive files in workspace that must never enter archives
            (repo / ".git").mkdir()
            (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            (repo / "node_modules" / "pkg").mkdir(parents=True)
            (repo / "node_modules" / "pkg" / "index.js").write_text("module.exports={}\n", encoding="utf-8")
            (repo / ".env.local").write_text("DUMMY=1\n", encoding="utf-8")
            (repo / "skills" / "orca-doctor" / "scripts" / "__pycache__").mkdir(parents=True)
            (repo / "skills" / "orca-doctor" / "scripts" / "__pycache__" / "cli.pyc").write_bytes(b"\x00\x01")
            (repo / ".DS_Store").write_bytes(b"junk")

            out_dir = repo / "dist" / "release" / "v1.2.2"
            bundle = rp.build_release_bundle(repo, out_dir)
            self.assertTrue(Path(bundle.tarball_path).is_file())
            self.assertTrue(Path(bundle.zip_path).is_file())
            self.assertTrue(Path(bundle.shasums_path).is_file())
            self.assertTrue(Path(bundle.notes_path).is_file())

            notes = Path(bundle.notes_path).read_text(encoding="utf-8")
            self.assertIn("# Doctor for Orca v1.2.2", notes)
            self.assertIn("Group Reply Swallowed Check", notes)
            self.assertIn(bundle.checksums["orca-doctor-v1.2.2.tar.gz"], notes)

            with tarfile.open(bundle.tarball_path, "r:gz") as tf:
                names = tf.getnames()
            self.assertFalse(any(".git" in n or "node_modules" in n or ".env" in n or ".pyc" in n for n in names))
            self.assertFalse(any(n.endswith(".test.ts") for n in names))

            # Purity checker must reject polluted archive (fail-closed)
            bad_zip = base / "polluted.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("orca-doctor-v1.2.2/.env.local", "SECRET=1\n")
            with self.assertRaises(rp.ReleaseError):
                rp.verify_archive_purity(bad_zip, "orca-doctor-v1.2.2", rp.collect_runtime_files(repo))

            bad_tar = base / "traversal.tar.gz"
            with tarfile.open(bad_tar, "w:gz") as tf:
                info = tarfile.TarInfo(name="orca-doctor-v1.2.2/../escape.txt")
                payload = b"bad"
                info.size = len(payload)
                tf.addfile(info, fileobj=io.BytesIO(payload))
            with self.assertRaises(rp.ReleaseError):
                rp.verify_archive_purity(bad_tar, "orca-doctor-v1.2.2", rp.collect_runtime_files(repo))

    def test_reconcile_local_plugin_in_sync_drift_and_not_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = _make_fixture_repo(base, version="1.2.2", changelog_ver="1.2.2")
            rp.sync_release_metadata(repo)

            # 1. Not installed -> safe status without error
            missing_res = rp.reconcile_local_plugin(repo, plugin_root=base / "no-such-plugin")
            self.assertEqual(missing_res.status, "not_installed")
            self.assertIsNone(missing_res.installed_version)

            # 2. Installed via Orca `current` hash pointer -> exact match
            plugin_root = base / "local.doctor"
            fake_hash = hashlib.sha256(b"doctor-1.2.2").hexdigest()
            active_dir = plugin_root / fake_hash
            plugin_root.mkdir(parents=True)
            (plugin_root / "current").write_text(fake_hash, encoding="utf-8")
            for rel in rp.collect_runtime_files(repo):
                dst = active_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(repo / rel, dst)

            sync_res = rp.reconcile_local_plugin(repo, plugin_root=plugin_root)
            self.assertEqual(sync_res.status, "in_sync")
            self.assertEqual(sync_res.active_hash, fake_hash)
            self.assertTrue(sync_res.version_match)
            self.assertEqual(sync_res.matched_count, sync_res.total_runtime_files)
            self.assertEqual(sync_res.modified_files, [])

            # 3. Mutate installed version & worker.ts -> drift detected (and strictly read-only)
            installed_manifest = active_dir / "orca-plugin.json"
            mdata = json.loads(installed_manifest.read_text(encoding="utf-8"))
            mdata["version"] = "1.2.1"
            installed_manifest.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")
            (active_dir / "src" / "worker.ts").write_text("// old worker\n", encoding="utf-8")
            before_installed_sha = rp.sha256_file(active_dir / "src" / "worker.ts")

            drift_res = rp.reconcile_local_plugin(repo, plugin_root=plugin_root)
            self.assertEqual(drift_res.status, "drift_detected")
            self.assertFalse(drift_res.version_match)
            self.assertEqual(drift_res.installed_version, "1.2.1")
            self.assertEqual(drift_res.repo_version, "1.2.2")
            mod_paths = {item["path"] for item in drift_res.modified_files}
            self.assertIn("orca-plugin.json", mod_paths)
            self.assertIn("src/worker.ts", mod_paths)
            # Confirm strictly read-only: installed file untouched
            self.assertEqual(rp.sha256_file(active_dir / "src" / "worker.ts"), before_installed_sha)

            # 4. Malicious `current` pointer fails closed
            (plugin_root / "current").write_text("../outside", encoding="utf-8")
            with self.assertRaises(rp.ReleaseError):
                rp.reconcile_local_plugin(repo, plugin_root=plugin_root)

    def test_release_metadata_rejects_missing_link_and_duplicate_section(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_fixture_repo(Path(td))
            with self.assertRaises(rp.ReleaseError):
                rp._sync_latest_release_link("# No release link", "1.2.1")
            changelog = repo / "CHANGELOG.md"
            changelog.write_text(changelog.read_text() + "\n## [1.2.1] - 2026-12-10\n- Duplicate\n")
            with self.assertRaises(rp.ReleaseError):
                rp.parse_changelog_section(repo, "1.2.1")

    def test_publish_hints_rebuild_after_tag_before_push(self) -> None:
        hints = rp.build_publish_command_hints("1.8.0", "dist/release/v1.8.0")
        tagged = next(i for i, hint in enumerate(hints) if "tag -a v1.8.0" in hint)
        rebuilt = next(i for i, hint in enumerate(hints) if "--check --output-dir" in hint)
        published = next(i for i, hint in enumerate(hints) if "gh release create" in hint)
        self.assertLess(tagged, rebuilt)
        self.assertLess(rebuilt, published)
        self.assertIn("&& git push origin v1.8.0", hints[rebuilt])

    def test_manifest_asset_path_checked_before_packaging(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _make_fixture_repo(Path(td))
            manifest = repo / "orca-plugin.json"
            data = json.loads(manifest.read_text())
            data["icon"] = "assets/../LICENSE"
            manifest.write_text(json.dumps(data))
            with self.assertRaises(rp.ReleaseError):
                rp.collect_runtime_files(repo)

    def test_latest_release_link_check_detects_drift_and_sync_keeps_chinese(self) -> None:
        """A stale bilingual latest-release link fails --check and syncs exactly.

        Minimal fixtures include the line (see `_make_fixture_repo`). When the line
        is present, both the label and the tag URL must follow the manifest
        version, and Chinese sections outside that link stay byte-for-byte.
        """
        link_170 = (
            "最新正式版 / Latest release: "
            "[v1.7.0](https://github.com/n9896027/orca-doctor/releases/tag/v1.7.0)"
        )
        link_160 = (
            "最新正式版 / Latest release: "
            "[v1.6.0](https://github.com/n9896027/orca-doctor/releases/tag/v1.6.0)"
        )
        chinese = (
            "## 简体中文说明\n\n"
            "### 最近更新\n\n"
            "- **`v1.6.0` 三层 Bot 配置与 24 小时上下文账本**：只读汇总最近 24 小时，不按 Bot 名字写死。\n"
            "- 中文尾注保持原句：Doctor 不删文件，也不写 SQLite。\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_fixture_repo(Path(tmp), version="1.7.0", changelog_ver="1.7.0")
            (repo / "README.md").write_text(
                "# Doctor for Orca\n\n"
                f"{link_160}。所有 SQLite 检查严格只读，绝不写入。\n\n"
                "[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.2.1-60a5fa.svg)]"
                "(https://orca.dev/plugins/n9896027/orca-doctor)\n\n"
                f"{rp.README_HIGHLIGHTS_START}\n"
                "### What's New in v1.2.1 (2026-12-08)\n\n"
                "- Old notes\n"
                f"{rp.README_HIGHLIGHTS_END}\n\n"
                f"{chinese}",
                encoding="utf-8",
            )

            rp.sync_release_metadata(repo, check_only=False, dry_run=False)
            synced = (repo / "README.md").read_text(encoding="utf-8")
            self.assertIn(link_170, synced)
            self.assertNotIn("releases/tag/v1.6.0", synced)
            self.assertIn(chinese, synced)
            self.assertIn("。所有 SQLite 检查严格只读，绝不写入。", synced)

            stale = synced.replace(link_170, link_160, 1)
            self.assertNotEqual(stale, synced)
            (repo / "README.md").write_text(stale, encoding="utf-8")

            with self.assertRaises(rp.ReleaseError) as ctx:
                rp.sync_release_metadata(repo, check_only=True)
            self.assertIn("README.md", str(ctx.exception))
            self.assertNotIn("src/worker.ts", str(ctx.exception))

            rp.sync_release_metadata(repo, check_only=False, dry_run=False)
            restored = (repo / "README.md").read_text(encoding="utf-8")
            self.assertEqual(restored, synced)
            self.assertEqual(restored.count(link_170), 1)
            self.assertNotIn(link_160, restored)
            self.assertIn(chinese, restored)


if __name__ == "__main__":
    unittest.main()
