#!/usr/bin/env python3
"""Fail-closed, allowlisted disk hygiene for Orca Doctor."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True
import datetime as dt
import json
import os
import plistlib
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

CACHE_NAMES = {"target", ".build", "node_modules", ".next", ".turbo", ".parcel-cache", "__pycache__"}
PROTECTED_NAMES = {".git", "dist", "out", "build"}
PLAYWRIGHT_ROOT = Path("Library/Caches/ms-playwright")
DAY = 86400.0
LSOF_TIMEOUT_SEC = 4.0
LSOF_PATH = (
    next((p for p in ("/usr/sbin/lsof", "/usr/bin/lsof") if os.path.isfile(p) and os.access(p, os.X_OK)), None)
    or shutil.which("lsof")
    or "/usr/sbin/lsof"
)
_SCAN_PARTIAL = False


def _now() -> float:
    raw = os.environ.get("ORCA_DOCTOR_NOW_MS", "")
    try:
        return int(raw) / 1000 if raw else time.time()
    except ValueError:
        return time.time()


def _home() -> Path:
    return Path(os.environ.get("ORCA_DOCTOR_HOME", str(Path.home())))


def _config_path() -> Path:
    return Path(os.environ.get("ORCA_DOCTOR_AUTO_SLIM_CONFIG", str(_home() / ".local/state/orca-doctor/auto-slim-config.json")))


def _ledger_path() -> Path:
    return Path(os.environ.get("ORCA_DOCTOR_AUTO_SLIM_LEDGER", str(_home() / ".local/state/orca-doctor/auto-slim-ledger.jsonl")))


def _load_config() -> dict[str, Any]:
    try:
        data = json.loads(_config_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"enabled": True}
    except (OSError, ValueError):
        return {"enabled": True}


def save_config(enabled: bool) -> None:
    """Atomically update the Auto-Slim config in its own state directory."""
    target = _config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"enabled": bool(enabled)}, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    finally:
        try:
            if os.path.exists(tmp_name): os.unlink(tmp_name)
        except OSError: pass


def _free_bytes(path: Path) -> int:
    try: return int(shutil.disk_usage(path).free)
    except OSError: return 0


def _safe_lstat(path: Path) -> os.stat_result | None:
    try: return path.lstat()
    except OSError: return None


def _budget_expired(deadline: float | None) -> bool:
    global _SCAN_PARTIAL
    if deadline is not None and time.monotonic() >= deadline:
        _SCAN_PARTIAL = True
        return True
    return False


def _old_enough(path: Path, seconds: float, now: float) -> bool:
    st = _safe_lstat(path)
    return bool(st and now - max(st.st_mtime, st.st_atime) >= seconds)


def _collect_lsof() -> tuple[list[Path], bool]:
    """Collect all open paths once. An empty or failed result is unsafe."""
    override = os.environ.get("ORCA_DOCTOR_LSOF_OUTPUT")
    if override:
        raw, rc = override, 0
    else:
        try:
            p = subprocess.run([LSOF_PATH, "-nP", "-Fn"], capture_output=True, text=True, timeout=LSOF_TIMEOUT_SEC, check=False)
            raw, rc = p.stdout or "", p.returncode
        except (OSError, subprocess.SubprocessError, TimeoutError):
            return [], False
    if rc != 0 or not raw.strip():
        return [], False
    roots = [(_home() / "orca/workspaces").resolve(strict=False), (_home() / ".orca/workspace").resolve(strict=False),
             (_home() / PLAYWRIGHT_ROOT).resolve(strict=False), (_home() / ".cache/huggingface/hub").resolve(strict=False),
             (_home() / ".mlx-serve/kv-cache").resolve(strict=False)]
    root_prefixes = [str(root) + os.sep for root in roots]
    paths = []
    seen_n_line = False
    for line in raw.splitlines():
        if line.startswith("n/"):
            seen_n_line = True
            raw_path = line[1:]
            try:
                candidate = str(Path(raw_path).expanduser().resolve(strict=False))
                if any(candidate == str(root) or candidate.startswith(prefix) for root, prefix in zip(roots, root_prefixes)):
                    paths.append(Path(candidate))
            except OSError: return [], False
    extra = os.environ.get("ORCA_DOCTOR_OPEN_PATHS", "")
    for item in extra.split(os.pathsep):
        if item:
            try:
                candidate = str(Path(item).expanduser().resolve(strict=False))
                if any(candidate == str(root) or candidate.startswith(prefix) for root, prefix in zip(roots, root_prefixes)):
                    paths.append(Path(candidate))
            except OSError: return [], False
    return paths, seen_n_line


def _path_prefix(parent: Path, child: Path) -> bool:
    try:
        parent, child = parent.resolve(strict=False), child.resolve(strict=False)
        return child == parent or parent in child.parents
    except OSError:
        return False


def _is_open(path: Path, open_paths: list[Path]) -> bool:
    try:
        target = str(path.resolve(strict=False))
    except OSError:
        return True
    return any((opened := str(item.resolve(strict=False))) == target or opened.startswith(target + os.sep) for item in open_paths)


def _orca_candidates() -> list[str]:
    out = ["/Applications/Orca.app/Contents/Resources/bin/orca"]
    env = os.environ.get("ORCA_CLI_COMMAND", "").strip()
    if env: out.append(shlex.split(env)[0])
    found = shutil.which("orca")
    if found: out.append(found)
    return list(dict.fromkeys(out))


def _active_worktrees() -> tuple[set[Path], bool]:
    for command in _orca_candidates():
        if not command or not (os.path.isfile(command) or shutil.which(command)):
            continue
        try:
            p = subprocess.run([command, "worktree", "ps", "--since", "2h", "--json"], capture_output=True, text=True, timeout=4, check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if p.returncode != 0 or not p.stdout.strip():
            continue
        try: data = json.loads(p.stdout)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("ok") is False:
            continue
        inner = data.get("result") if isinstance(data, dict) and isinstance(data.get("result"), dict) else data
        if isinstance(inner, dict) and inner.get("truncated"):
            continue
        rows = inner.get("worktrees") if isinstance(inner, dict) else inner
        if not isinstance(rows, list):
            continue
        result: set[Path] = set()
        try:
            for row in rows:
                if isinstance(row, dict):
                    value = row.get("path") or row.get("worktreePath") or row.get("worktree") or row.get("address")
                    if value and "::" in str(value): value = str(value).rsplit("::", 1)[-1]
                    if value: result.add(Path(str(value)).expanduser().resolve())
            return result, True
        except OSError:
            continue
    return set(), False


def _tree_size_nofollow(path: Path, deadline: float | None = None) -> int:
    global _SCAN_PARTIAL
    total = 0
    try:
        for root, dirs, files in os.walk(path, topdown=True, followlinks=False):
            if _budget_expired(deadline): break
            dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()]
            for name in files:
                if _budget_expired(deadline): break
                p = Path(root) / name
                try:
                    if not p.is_symlink(): total += p.stat().st_size
                except OSError: pass
    except OSError:
        _SCAN_PARTIAL = True
    return total


def _worktree_idle(wt: Path, child: Path, now: float, idle_seconds: float, deadline: float | None) -> bool:
    stats = [_safe_lstat(wt), _safe_lstat(child)]
    git = wt / ".git"
    git_targets = [git / "index", git / "HEAD"]
    git_lstat = _safe_lstat(git)
    if git_lstat: stats.append(git_lstat)
    if git.is_file():
        try:
            marker = git.read_text(encoding="utf-8", errors="ignore").strip()
            if marker.startswith("gitdir:"):
                real_git = Path(marker.split(":", 1)[1].strip())
                if not real_git.is_absolute(): real_git = (wt / real_git).resolve()
                git_targets = [real_git / "index", real_git / "HEAD"]
        except OSError:
            return False
    for item in git_targets:
        if item.exists(): stats.append(_safe_lstat(item))
    try:
        for root, dirs, files in os.walk(wt, topdown=True, followlinks=False):
            if _budget_expired(deadline): return False
            depth = len(Path(root).relative_to(wt).parts)
            dirs[:] = [d for d in dirs if d not in CACHE_NAMES and d not in PROTECTED_NAMES and not (Path(root) / d).is_symlink() and depth < 3]
            for name in files:
                p = Path(root) / name
                if p.is_symlink(): continue
                stats.append(_safe_lstat(p))
    except (OSError, ValueError): return False
    return bool(stats) and all(
        st and now - (st.st_mtime if stat.S_ISDIR(st.st_mode) else max(st.st_mtime, st.st_atime)) >= idle_seconds
        for st in stats
    )


def _candidate_worktree_cache(now: float, idle_hours: float, open_paths: list[Path] | None = None, active: set[Path] | None = None, active_ok: bool = True, apply: bool = False, deadline: float | None = None) -> list[dict[str, Any]]:
    open_paths = open_paths or []
    active = active or set()
    if not active_ok: return []
    out: list[dict[str, Any]] = []
    for root in (_home() / "orca/workspaces", _home() / ".orca/workspace"):
        if _budget_expired(deadline) or not root.is_dir() or root.is_symlink(): continue
        try: repos = list(root.iterdir())
        except OSError: continue
        for repo in repos:
            if _budget_expired(deadline): break
            if not repo.is_dir() or repo.is_symlink(): continue
            try: worktrees = list(repo.iterdir())
            except OSError: continue
            for wt in worktrees:
                if _budget_expired(deadline): break
                if not wt.is_dir() or wt.is_symlink(): continue
                try: wt_real = wt.resolve()
                except OSError: continue
                if wt_real in active: continue
                try: children = [x for x in wt.iterdir() if x.name in CACHE_NAMES and x.is_dir() and not x.is_symlink()]
                except OSError: continue
                for child in children:
                    if not _worktree_idle(wt, child, now, idle_hours * 3600, deadline) or _is_open(wt, open_paths) or _is_open(child, open_paths): continue
                    size = _tree_size_nofollow(child, deadline)
                    if size: out.append({"kind": "worktree-cache", "path": str(child), "bytes": size})
    return out


def _recently_used(path: Path, now: float, deadline: float | None) -> bool:
    try:
        st = path.lstat()
        if now - max(st.st_atime, st.st_mtime) < DAY: return True
        for child in path.iterdir():
            if _budget_expired(deadline): return True
            cst = child.lstat()
            if now - max(cst.st_atime, cst.st_mtime) < DAY: return True
            if child.is_dir() and not child.is_symlink():
                for leaf in child.iterdir():
                    lst = leaf.lstat()
                    if now - max(lst.st_atime, lst.st_mtime) < DAY: return True
    except OSError:
        return True
    return False


def _playwright_candidates(now: float, open_paths: list[Path] | None = None, deadline: float | None = None) -> list[dict[str, Any]]:
    open_paths = open_paths or []
    root = _home() / PLAYWRIGHT_ROOT
    if not root.is_dir() or root.is_symlink(): return []
    groups: dict[str, list[tuple[int, Path]]] = {}
    try: entries = list(root.iterdir())
    except OSError: return []
    for p in entries:
        if _budget_expired(deadline): break
        if not p.is_dir() or p.is_symlink(): continue
        stem, i = p.name, len(p.name)
        while i and stem[i - 1].isdigit(): i -= 1
        if i == len(stem): continue
        try: version = int(stem[i:])
        except ValueError: continue
        groups.setdefault(stem[:i], []).append((version, p))
    out = []
    for family, rows in groups.items():
        highest = max(v for v, _ in rows)
        for version, p in rows:
            if version == highest or _recently_used(p, now, deadline) or _is_open(p, open_paths): continue
            size = _tree_size_nofollow(p, deadline)
            if size: out.append({"kind": "playwright-cache", "path": str(p), "bytes": size, "family": family, "version": version})
    return out


def _safe_walk(root: Path, deadline: float | None):
    global _SCAN_PARTIAL
    try:
        for base, dirs, files in os.walk(root, topdown=True, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)):
            if _budget_expired(deadline): return
            dirs[:] = [d for d in dirs if not (Path(base) / d).is_symlink()]
            yield Path(base), dirs, files
    except OSError:
        _SCAN_PARTIAL = True
        raise


def _hf_candidates(open_paths: list[Path] | None = None, deadline: float | None = None) -> list[dict[str, Any]]:
    open_paths = open_paths or []
    hub = _home() / ".cache/huggingface/hub"
    if not hub.is_dir() or hub.is_symlink(): return []
    refs: set[Path] = set(); roots: list[Path] = []
    try:
        top = list(hub.iterdir())
        for parent in top:
            if parent.is_dir() and not parent.is_symlink() and (parent.name.startswith(("models--", "datasets--", "spaces--"))):
                roots.append(parent)
    except OSError: return []
    try:
        for parent in roots:
            for base, dirs, files in _safe_walk(parent, deadline) or ():
                for name in dirs + files:
                    if _budget_expired(deadline): return []
                    p = base / name
                    if p.is_symlink():
                        if not os.path.exists(p): continue
                        refs.add(Path(os.path.realpath(p)).resolve(strict=False))
    except OSError:
        return []
    if _SCAN_PARTIAL:
        return []
    blob_roots = [hub / "blobs"] + [parent / "blobs" for parent in roots]
    out: list[dict[str, Any]] = []
    hub_real = hub.resolve()
    try:
        for blob_root in blob_roots:
            if not blob_root.is_dir() or blob_root.is_symlink(): continue
            for base, dirs, files in _safe_walk(blob_root, deadline) or ():
                for name in files:
                    if _budget_expired(deadline): return out
                    p = base / name
                    if p.is_symlink() or any(token in p.name for token in (".incomplete", ".lock", ".tmp")): continue
                    try:
                        st = p.stat(); real = Path(os.path.realpath(p)).resolve(strict=False)
                        if _now() - max(st.st_mtime, st.st_atime) < 48 * 3600: continue
                        if not _path_prefix(hub_real, real) or real in refs or _is_open(p, open_paths): continue
                        if st.st_size: out.append({"kind": "hf-orphan-blob", "path": str(p), "bytes": st.st_size})
                    except OSError:
                        return []
    except OSError:
        return []
    return out


def _kv_candidates(now: float, open_paths: list[Path] | None = None, deadline: float | None = None) -> list[dict[str, Any]]:
    open_paths = open_paths or []
    root = _home() / ".mlx-serve/kv-cache"
    if not root.is_dir() or root.is_symlink(): return []
    out = []
    try: entries = list(root.iterdir())
    except OSError: return []
    for p in entries:
        if _budget_expired(deadline): break
        if p.is_dir() and not p.is_symlink() and _old_enough(p, 7 * DAY, now) and not _is_open(p, open_paths):
            size = _tree_size_nofollow(p, deadline)
            if size: out.append({"kind": "kv-cache", "path": str(p), "bytes": size})
    return out


def _physical_size(path: Path, deadline: float | None = None) -> int:
    seen: set[tuple[int, int]] = set(); total = 0
    try:
        root_real = path.resolve();
        for root, dirs, files in os.walk(path, followlinks=False):
            if _budget_expired(deadline): break
            dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()]
            for f in files:
                p = Path(root) / f
                try:
                    if p.is_symlink():
                        real = Path(os.path.realpath(p)).resolve(strict=False)
                        if not _path_prefix(root_real, real): continue
                    st = p.stat(); key = (st.st_dev, st.st_ino)
                    if key not in seen: seen.add(key); total += st.st_size
                except OSError: continue
    except OSError: pass
    return total


def _in_use_model(path: Path) -> bool:
    app_models = _home() / "Library/Application Support/orca/speech-models"
    try:
        if path.resolve() == app_models.resolve() or app_models.resolve() in path.resolve().parents: return True
    except OSError: return True
    for plist in (_home() / "Library/LaunchAgents").glob("*.plist"):
        try:
            with plist.open("rb") as fh: data = plistlib.load(fh)
            text = json.dumps(data, ensure_ascii=False)
            if str(path) in text or path.name in text: return True
        except (OSError, ValueError, plistlib.InvalidFileException):
            continue
    try:
        p = subprocess.run(["ps", "axo", "command="], capture_output=True, text=True, timeout=3, check=False)
        if p.returncode == 0 and any(str(path) in line or path.name in line for line in p.stdout.splitlines()): return True
    except (OSError, subprocess.SubprocessError): pass
    return False


def _yellow_models(now: float, deadline: float | None = None) -> list[dict[str, Any]]:
    out = []
    for root in (_home() / ".cache/huggingface/hub", _home() / ".mlx-serve/models", _home() / ".cache/whisper"):
        if _budget_expired(deadline) or not root.is_dir() or root.is_symlink(): continue
        try: children = list(root.glob("models--*")) if root.name == "hub" else list(root.iterdir())
        except OSError: continue
        for p in children:
            if _budget_expired(deadline): break
            if p.is_dir() and not p.is_symlink() and _old_enough(p, 14 * DAY, now):
                size = _physical_size(p, deadline)
                if size >= 1024 ** 3: out.append({"kind": "model-warning", "path": str(p), "bytes": size, "inUse": _in_use_model(p), "severity": "warning"})
    return out


def _allowed_root(path: Path) -> bool:
    roots = [_home() / "orca/workspaces", _home() / ".orca/workspace", _home() / PLAYWRIGHT_ROOT, _home() / ".cache/huggingface/hub", _home() / ".mlx-serve/kv-cache"]
    try:
        parent = path.parent.resolve(strict=False)
        return any(_path_prefix(root.resolve(), parent) for root in roots)
    except OSError: return False


def _remove(path: Path) -> bool:
    st = _safe_lstat(path)
    if st is None or path.is_symlink() or path.name in PROTECTED_NAMES or not _allowed_root(path):
        raise ValueError(f"refusing removal outside cache allowlist: {path}")
    try:
        target = path.resolve(strict=False)
        worktree_roots = [(_home() / "orca/workspaces").resolve(strict=False), (_home() / ".orca/workspace").resolve(strict=False)]
        for root in worktree_roots:
            if target == root: raise ValueError(f"refusing removal of cache root: {path}")
            if _path_prefix(root, target):
                rel = target.relative_to(root)
                min_depth = 3 if root.name == "workspaces" else 2
                if path.name not in CACHE_NAMES or len(rel.parts) < min_depth:
                    raise ValueError(f"refusing removal outside worktree cache depth: {path}")
    except (OSError, ValueError):
        raise
    try:
        if path.is_dir(): shutil.rmtree(path)
        else: path.unlink()
        return True
    except OSError: return False


def _write_ledger(entry: dict[str, Any]) -> None:
    p = _ledger_path(); p.parent.mkdir(parents=True, exist_ok=True)
    try: lines = p.read_text(encoding="utf-8").splitlines()
    except OSError: lines = []
    lines.append(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))
    fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines[-100:]) + "\n"); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp_name, p)
    finally:
        try:
            if os.path.exists(tmp_name): os.unlink(tmp_name)
        except OSError: pass


def run_auto_slim(*, apply: bool = False, min_free_gib: float = 100, min_reclaim_gib: float = 15, idle_hours: float = 48, scan: bool = True, time_budget_sec: float | None = None, skip_yellow: bool = False) -> dict[str, Any]:
    global _SCAN_PARTIAL
    _SCAN_PARTIAL = False
    started = time.monotonic(); deadline = started + max(0.0, float(time_budget_sec)) if time_budget_sec and time_budget_sec > 0 else None
    now = _now(); before = _free_bytes(_home()); enabled = _load_config().get("enabled", True) is not False
    if not scan:
        return {"ok": True, "mode": "inventory", "enabled": enabled, "triggered": False, "diskFreeBeforeGiB": round(before / 2**30, 3), "diskFreeAfterGiB": round(before / 2**30, 3), "reclaimableBytes": 0, "reclaimedBytes": 0, "items": [], "warnings": [], "partial": False}
    if apply and not enabled:
        free = before / 2**30
        return {"ok": True, "mode": "apply", "enabled": False, "triggered": False, "skipped": True, "diskFreeBeforeGiB": round(free, 3), "diskFreeAfterGiB": round(free, 3), "reclaimableBytes": 0, "reclaimedBytes": 0, "items": [], "warnings": [], "partial": False, "message": "auto-slim disabled by configuration"}
    open_paths, lsof_ok = _collect_lsof()
    active_result = _active_worktrees()
    if isinstance(active_result, tuple):
        active, active_ok = active_result
    else:
        active, active_ok = active_result, True
    items: list[dict[str, Any]] = []
    if lsof_ok:
        items += _candidate_worktree_cache(now, idle_hours, open_paths, active, active_ok, apply, deadline)
        items += _playwright_candidates(now, open_paths, deadline)
        items += _hf_candidates(open_paths, deadline)
        items += _kv_candidates(now, open_paths, deadline)
    reclaim = sum(int(x.get("bytes", 0)) for x in items); free_gib = before / 2**30
    triggered = free_gib < min_free_gib or reclaim >= min_reclaim_gib * 2**30
    yellow = [] if skip_yellow else _yellow_models(now, deadline)
    result: dict[str, Any] = {"ok": True, "mode": "apply" if apply else "dry-run", "enabled": enabled, "triggered": triggered, "lsofOk": lsof_ok, "activeWorktreesOk": active_ok, "diskFreeBeforeGiB": round(free_gib, 3), "diskFreeAfterGiB": round(free_gib, 3), "reclaimableBytes": reclaim, "items": items, "warnings": yellow, "reclaimedBytes": 0, "partial": _SCAN_PARTIAL, "timeBudgetSec": time_budget_sec, "message": ""}
    if not apply:
        result["message"] = "dry-run completed"; return result
    if not lsof_ok:
        result.update({"skipped": True, "partial": True, "message": "lsof unavailable; fail-closed without deletion"}); return result
    if not triggered:
        result.update({"skipped": True, "message": "threshold not reached"}); return result
    applied = []
    for item in items:
        if _budget_expired(deadline): break
        try:
            if _remove(Path(item["path"])): applied.append(item)
        except ValueError:
            continue
    reclaimed = sum(int(x["bytes"]) for x in applied); after = _free_bytes(_home())
    result.update({"applied": applied, "reclaimedBytes": reclaimed, "diskFreeAfterGiB": round(after / 2**30, 3), "lowWaterWarning": after < 50 * 2**30, "partial": bool(result["partial"] or _SCAN_PARTIAL)})
    if applied:
        _write_ledger({"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(), "trigger": {"freeGiB": free_gib, "reclaimableGiB": reclaim / 2**30, "minFreeGiB": min_free_gib, "minReclaimGiB": min_reclaim_gib}, "diskFreeBeforeGiB": round(free_gib, 3), "diskFreeAfterGiB": round(after / 2**30, 3), "reclaimedBytes": reclaimed, "partial": bool(result["partial"]), "items": [{"kind": x["kind"], "bytes": x["bytes"]} for x in applied]})
    result["message"] = "auto-slim applied" if applied else "nothing eligible to remove"
    return result
