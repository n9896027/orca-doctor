#!/usr/bin/env python3
"""Read-only Orca ecosystem auditor, session inspector, and allowlisted fixer."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import time
import importlib.util
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from auto_slim import run_auto_slim
_TOKEN_METER_PATH = Path(__file__).with_name("token_usage_meter.py")
_TOKEN_METER_SPEC = importlib.util.spec_from_file_location("orca_doctor_token_usage_meter", _TOKEN_METER_PATH)
_TOKEN_METER = importlib.util.module_from_spec(_TOKEN_METER_SPEC) if _TOKEN_METER_SPEC else None
if _TOKEN_METER_SPEC and _TOKEN_METER is not None:
    _TOKEN_METER_SPEC.loader.exec_module(_TOKEN_METER)

_WORKER_HEALTH_PATH = Path(__file__).with_name("worker_health.py")
_WORKER_HEALTH_SPEC = importlib.util.spec_from_file_location("orca_doctor_worker_health", _WORKER_HEALTH_PATH)
_WORKER_HEALTH = importlib.util.module_from_spec(_WORKER_HEALTH_SPEC) if _WORKER_HEALTH_SPEC else None
if _WORKER_HEALTH_SPEC and _WORKER_HEALTH is not None:
    _WORKER_HEALTH_SPEC.loader.exec_module(_WORKER_HEALTH)

PROTECTED_DIR_NAMES = {
    ".secrets",
    ".ssh",
    ".aws",
    ".gnupg",
    "Keychains",
}
PROTECTED_FILE_EXTENSIONS = {".pem", ".key", ".p12", ".mobileprovision"}
PROTECTED_EXACT_FILENAMES = {"id_rsa", "id_ed25519", "credentials", "credentials.json", "MEMORY.md"}

HIGH_PRIV_CODEX_MCP = {"x-chrome", "node_repl", "computer-use", "gflow", "agentkey", "jev"}
PROTECTED_PLUGINS = ("local.doctor", "n9896027.doctor")
AUTO_DAEMON_KEYWORDS = ("orca-watchdog", "mlx-serve", "omlx", "ollama", "litellm", "vllm")
VALID_BOT_FOLDER_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
RE_ROTATED_LOG = re.compile(r"^.+\.(?:\d+|old|gz)$", re.IGNORECASE)
PROTECTED_ORPHAN_COMM_KEYWORDS = (
    "orca",
    "orcad",
    "antigravity",
    "t3",
    "cleannest",
    "launchd",
    "windowserver",
    "loginwindow",
    "finder",
)

RE_ERROR_LOG = re.compile(
    r"(?:\berror\b|\benoent\b|\beconnrefused\b|\btraceback\b|\buncaught\b|"
    r"is a chat session,\s*not a terminal|\bfailed\b)",
    re.IGNORECASE,
)
RE_BENIGN_ZERO_ERR = re.compile(r"\b0\s+errors?\b|\berrors?\s*[:=]\s*0\b", re.IGNORECASE)
RE_STUCK_CODEX_SCREEN = re.compile(
    r"(?:\bReconnecting\b|\((?:[3-9]\dm|\d+h)[^)]*esc to interrupt)",
    re.IGNORECASE,
)

GROUP_REPLY_SWALLOWED_WINDOW_MS = 6 * 3600 * 1000
GROUP_REPLY_SWALLOWED_MSG_LIMIT = 300
GROUP_REPLY_SWALLOWED_MAX_DELTA_MS = 5000
GROUP_REPLY_SWALLOWED_MIN_PROSE_CHARS = 20
GROUP_CHAT_WARN_KB = 1500.0
RE_AUTOMATION_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
MAX_BATCH_MOVE_GROUP_AUTOMATIONS = 20
AUTOMATION_ACTIVE_RUN_STATES = ("queued", "dispatching", "dispatched", "running", "pending")
GROUP_CHAT_ERR_KB = 3500.0
GROUP_CHAT_PI_WARN_KB = 800.0
GROUP_CHAT_PI_ERR_KB = 1800.0
GROUP_FROZEN_MOBILE_LAST40_ERR_KB = 4096.0
GROUP_FROZEN_MOBILE_LAST40_WARN_KB = 3072.0
GROUP_FROZEN_MOBILE_LAST40_MIN_FROZEN_KB = 1024.0
GROUP_FROZEN_TOTAL_WARN_KB = 1024.0
# Orca opens a group room (and each "load earlier" page) with this many messages.
GROUP_ROOM_PAGE_SIZE = 40
# Removing a member freezes its turn items into bot_group_messages (Orca `Dni`). Measured on
# real data: frozenItems JSON is ~1.4-1.9x the member's journal payload+blob for the same turns.
GROUP_FREEZE_EXPANSION = 2.0
# Only advise "remove and re-add" when the projected first screen stays well under the 4 MiB limit.
GROUP_FREEZE_SAFE_LAST40_KB = 3072.0
# If this many ordinary new messages push frozen snapshots off the first screen, waiting is the fix.
GROUP_FROZEN_SELF_HEAL_MAX_MSGS = 30
# Last Orca version where Doctor verified the initial room read still returns unstripped frozenItems.
ORCA_FROZEN_UNSTRIPPED_VERIFIED_THROUGH = "1.4.305"
# Orca v1.4.308 added native Easier disk cleanup. Releases newer than 1.4.307 own
# workspace worktree cleanup and stale-repo hiding, so Doctor folds those two actions.
ORCA_NATIVE_DISK_CLEANUP_THROUGH = "1.4.307"
HOME_CHAT_IDLE_MIN_DEFAULT = 15.0
WORK_TAB_WARN_MB = 40.0
WORK_TAB_ERR_MB = 80.0
WORK_TAB_WARN_KB = WORK_TAB_WARN_MB * 1024.0  # 40960.0 KB
WORK_TAB_ERR_KB = WORK_TAB_ERR_MB * 1024.0    # 81920.0 KB
_SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._-]{3,127}$")
_SAFE_AGENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
_SAFE_EFFORT_VALUES = {"off", "minimal", "low", "medium", "high", "xhigh", "max"}
RE_SAFE_COPY_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,180}$")
RE_OP_TOKEN = re.compile(r"(\d{13}-[0-9a-f]{16,})")
RE_OP_TS_PREFIX = re.compile(r"^(\d{13})(?:-|$)")

# Redaction patterns for common credentials/tokens
RE_REDACT_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bwt_[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE),
    re.compile(r"\bAuthorization\s*:\s*Basic\s+[A-Za-z0-9+/=._-]{6,}", re.IGNORECASE),
    re.compile(r"\bBasic\s+(?=[A-Za-z]*[0-9+/=])[A-Za-z0-9+/=]{12,}(?![A-Za-z0-9+/=])"),
]
RE_REDACT_KV_PATTERNS = [
    re.compile(r"""(?i)(["']\bcookie\b["']\s*[:=]\s*["'])([^"'\r\n]{4,})"""),
    re.compile(r"""(?i)(\bcookie\s*:\s*)([^\r\n"'\}]{4,})"""),
    re.compile(
        r"""(?i)(["']?\b(?:token|api[_-]?key|secret|password|passwd|auth|bearer|cookie)\b["']?\s*[:=]\s*["']?)([^\s"',;\]})]{4,})"""
    ),
]

BUCKET_LABELS: dict[str, tuple[str, str]] = {
    "kernelWiredAndCompressed": ("内核与压缩内存", "Kernel & Compressed"),
    "localModelRuntime": ("本地模型运行时", "Local Model Runtime"),
    "agentAndMCPStack": ("Agent 与 MCP 栈", "Agent & MCP Stack"),
    "containersAndVMs": ("容器与虚拟机", "Containers & VMs"),
    "generalApps": ("常规应用", "General Apps"),
    "freeAndReclaimable": ("空闲与可回收缓存", "Free & Reclaimable"),
}


def tr(lang: str, zh: str, en: str) -> str:
    """Return English text when lang == 'en', otherwise Simplified Chinese."""
    return en if lang == "en" else zh


def local_tz() -> datetime.tzinfo:
    """Return host local timezone with UTC fallback."""
    tz = datetime.datetime.now().astimezone().tzinfo
    return tz if tz is not None else datetime.timezone.utc


def _now_ms() -> int:
    raw = os.environ.get("ORCA_DOCTOR_NOW_MS", "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return int(time.time() * 1000)


def is_protected_path(path: str | Path) -> bool:
    """Return True if path points to secrets, vaults, keys, or MEMORY.md."""
    p = Path(str(path))
    for part in p.parts:
        low_part = part.lower()
        if part in PROTECTED_DIR_NAMES or "vault" in low_part or "secret" in low_part:
            return True
    name = p.name
    low = name.lower()
    if low == ".env" or low.startswith(".env."):
        return True
    if name in PROTECTED_EXACT_FILENAMES or low in PROTECTED_EXACT_FILENAMES:
        return True
    if p.suffix.lower() in PROTECTED_FILE_EXTENSIONS:
        return True
    if "secret" in low and (low.startswith(".") or p.suffix.lower() in {".json", ".yaml", ".yml", ".txt"}):
        return True
    return False


def redact_text(text: str) -> str:
    """Scrub likely API keys, tokens, cookies, and auth credentials from text output."""
    if not text:
        return ""
    out = text
    for pat in RE_REDACT_PATTERNS:
        out = pat.sub("<REDACTED>", out)
    for pat in RE_REDACT_KV_PATTERNS:
        out = pat.sub(r"\1<REDACTED>", out)
    return out


@dataclass
class DoctorPaths:
    orca_bin: str
    cleannest_bin: str
    orca_support_dir: Path
    orca_bots_dir: Path
    codex_config_path: Path
    cleannest_metrics_db: Path
    home: Path | None = None
    opencode_db_path: Path | None = None
    opencode_log_dir: Path | None = None
    opencode_config_dir: Path | None = None
    quota_ledger_path: Path | None = None


def get_paths() -> DoctorPaths:
    """Build runtime paths, honoring ORCA_DOCTOR_* overrides for isolated testing."""
    home = Path.home()
    orca_bin = os.environ.get("ORCA_DOCTOR_ORCA_BIN", "").strip()
    if not orca_bin:
        app_orca = "/Applications/Orca.app/Contents/Resources/bin/orca"
        orca_bin = app_orca if os.path.isfile(app_orca) else "orca"
    cn_bin = os.environ.get("ORCA_DOCTOR_CLEANNEST_BIN", "").strip()
    if not cn_bin:
        cn_bin = "/Applications/CleanNest.app/Contents/Helpers/cleannest"
    codex_home = os.environ.get("CODEX_HOME", "").strip()
    if not os.path.isabs(codex_home) or not os.path.isfile(os.path.join(codex_home, "config.toml")):
        codex_home = str(home / ".codex")
    ledger_env = os.environ.get("ORCA_DOCTOR_QUOTA_LEDGER", "").strip()
    return DoctorPaths(
        orca_bin=orca_bin,
        cleannest_bin=cn_bin,
        orca_support_dir=Path(
            os.environ.get("ORCA_DOCTOR_SUPPORT_DIR") or (home / "Library" / "Application Support" / "Orca")
        ),
        orca_bots_dir=Path(os.environ.get("ORCA_DOCTOR_BOTS_DIR") or (home / ".orca" / "bots")),
        codex_config_path=Path(os.environ.get("ORCA_DOCTOR_CODEX_CONFIG") or os.path.join(codex_home, "config.toml")),
        cleannest_metrics_db=Path(
            os.environ.get("ORCA_DOCTOR_CLEANNEST_DB")
            or (home / "Library" / "Application Support" / "CleanNest" / "metrics.sqlite3")
        ),
        home=home,
        opencode_db_path=Path(
            os.environ.get("ORCA_DOCTOR_OPENCODE_DB") or (home / ".local" / "share" / "opencode" / "opencode.db")
        ),
        opencode_log_dir=Path(
            os.environ.get("ORCA_DOCTOR_OPENCODE_LOG_DIR") or (home / ".local" / "share" / "opencode" / "log")
        ),
        opencode_config_dir=Path(
            os.environ.get("ORCA_DOCTOR_OPENCODE_CONFIG_DIR") or (home / ".config" / "opencode")
        ),
        quota_ledger_path=Path(ledger_env).expanduser() if ledger_env else None,
    )


def _run_cmd(cmd: list[str], timeout: float = 10, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False, env=env)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


_PERMISSION_BOUNDARY_RE = re.compile(
    r"(?:permission|forbidden|unauthorized|not\s+allowed|access\s+denied|"
    r"only\s+(?:the\s+)?human|human\s+owner|room\s+seat|group\s+room|"
    r"own\s+bot|cannot\s+edit|not\s+permitted|eacces|eperm|policy[_\s-]?denied)",
    re.I,
)


def _extract_json_value(raw: str) -> Any:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except ValueError:
            pass
    return None


def _parse_orca_cli_output(
    rc: int,
    out: str,
    err: str,
    *,
    allow_empty_ok: bool = False,
) -> tuple[bool, Any, str | None, str, str]:
    """Parse an `orca ... --json` response regardless of exit code.

    Orca CLI often writes structured `{"ok": false, "error": {"code", "message"}}`
    to stdout while exiting with code 1 and empty stderr. Always unpack stdout JSON
    before falling back to stderr or exit code.
    """
    parsed = _extract_json_value(out)
    if isinstance(parsed, dict):
        meta = parsed.get("_meta")
        rt_id = str(meta.get("runtimeId")).strip() if isinstance(meta, dict) and meta.get("runtimeId") else None
        ok_flag = parsed.get("ok")
        if ok_flag is False or rc != 0:
            err_obj = parsed.get("error")
            err_code = ""
            err_msg = ""
            if isinstance(err_obj, dict):
                err_code = redact_text(str(err_obj.get("code") or "")).strip()[:80]
                err_msg = redact_text(str(err_obj.get("message") or "")).strip()[:260]
            elif err_obj:
                err_msg = redact_text(str(err_obj)).strip()[:260]
            if not err_msg:
                for fallback_key in ("message", "errorMessage", "detail"):
                    val = parsed.get(fallback_key)
                    if isinstance(val, str) and val.strip():
                        err_msg = redact_text(val).strip()[:260]
                        break
            if not err_msg and err_code:
                err_msg = err_code
            if not err_msg:
                err_msg = redact_text((err or "").strip())[:260] or (f"exit {rc}" if rc != 0 else "request rejected")
            return False, parsed.get("result"), rt_id, err_msg, err_code
        return True, parsed.get("result", parsed), rt_id, "", ""

    if parsed is not None and rc == 0:
        return True, parsed, None, "", ""

    if rc != 0:
        fallback = redact_text((err or out or f"exit {rc}").strip())[:260]
        return False, None, None, fallback or f"exit {rc}", ""

    if not str(out or "").strip():
        if allow_empty_ok:
            return True, {}, None, "", ""
        fallback = redact_text((err or "empty response").strip())[:260]
        return False, None, None, fallback or "empty response", ""

    if allow_empty_ok:
        return True, {"raw": redact_text(out.strip())[:200]}, None, "", ""
    return False, None, None, "invalid json", "INVALID_JSON"


def _is_permission_boundary_error(err_code: str, err_msg: str) -> bool:
    combined = f"{err_code or ''} {err_msg or ''}".strip()
    if not combined:
        return False
    return bool(_PERMISSION_BOUNDARY_RE.search(combined))


def _lookup_bot_name_ro(paths: DoctorPaths, bot_id: str) -> str:
    clean_id = str(bot_id or "").strip()
    if not clean_id:
        return ""
    profile_db = _resolve_support_file(paths, "profiles", "local-default", "profile-state.db")
    conn = _open_sqlite_ro(profile_db)
    if conn is None:
        return ""
    try:
        for bot in _load_profile_bots(conn, strict=False):
            if str(bot.get("id") or "").strip() == clean_id:
                name = str(bot.get("name") or bot.get("folder") or "").strip()
                return redact_text(name)[:80] if name else ""
    except sqlite3.Error:
        return ""
    finally:
        conn.close()
    return ""


def _run_orca_envelope(paths: DoctorPaths, args: list[str], timeout: float = 12) -> tuple[bool, Any, str | None, str]:
    rc, out, err = _run_cmd([paths.orca_bin, *args], timeout=timeout)
    ok, res, rt_id, err_msg, _ = _parse_orca_cli_output(rc, out, err)
    return ok, res, rt_id, err_msg


def _run_orca_json(paths: DoctorPaths, args: list[str], timeout: float = 12) -> tuple[bool, Any, str]:
    ok, res, _, err = _run_orca_envelope(paths, args, timeout=timeout)
    return ok, res, err


def _resolve_support_file(paths: DoctorPaths, *parts: str) -> Path:
    """Resolve a file inside Orca's support directory with Orca/orca case fallback."""
    primary = paths.orca_support_dir.joinpath(*parts)
    try:
        primary.lstat()
        return primary
    except FileNotFoundError:
        pass
    except OSError:
        return primary
    dir_name = paths.orca_support_dir.name
    if dir_name in ("Orca", "orca"):
        alt_name = "orca" if dir_name == "Orca" else "Orca"
        alt = paths.orca_support_dir.parent / alt_name
        candidate = alt.joinpath(*parts)
        try:
            candidate.lstat()
            return candidate
        except OSError:
            pass
    return primary


def _plain_dir(directory: Path) -> bool:
    try:
        return stat.S_ISDIR(directory.lstat().st_mode)
    except OSError:
        return False


def _plain_db_dir(directory: Path) -> bool:
    if directory.name == "local-default" and directory.parent.name == "profiles":
        return all(_plain_dir(d) for d in (directory, directory.parent, directory.parent.parent))
    return _plain_dir(directory)


def _open_sqlite_ro(db_path: Path) -> sqlite3.Connection | None:
    if is_protected_path(db_path) or not _plain_db_dir(db_path.parent):
        return None
    try:
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                info = Path(str(db_path) + suffix).lstat()
            except FileNotFoundError:
                if suffix:
                    continue
                return None
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return None
    except OSError:
        return None
    conn: sqlite3.Connection | None = None
    try:
        uri = db_path.absolute().as_uri()
        conn = sqlite3.connect(f"{uri}?mode=ro", uri=True, timeout=2.0)
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return conn
    except sqlite3.Error:
        if conn is not None:
            conn.close()
        return None


def _parse_cron_minutes(expr: str) -> set[int] | None:
    """Parse standard 5-field cron minute expression into explicit minute integers."""
    if not isinstance(expr, str):
        return None
    parts = expr.strip().split()
    if len(parts) != 5:
        return None
    field = parts[0]
    mins: set[int] = set()
    for token in field.split(","):
        token = token.strip()
        if not token:
            continue
        step = 1
        if "/" in token:
            base, step_s = token.split("/", 1)
            if not step_s.isdigit() or int(step_s) <= 0:
                return None
            step = int(step_s)
        else:
            base = token
        if base == "*":
            start, end = 0, 59
        elif "-" in base:
            a, b = base.split("-", 1)
            if not (a.isdigit() and b.isdigit()):
                return None
            start, end = int(a), int(b)
        elif base.isdigit():
            val = int(base)
            if 0 <= val <= 59:
                mins.add(val)
                continue
            return None
        else:
            return None
        for m in range(max(0, start), min(59, end) + 1, step):
            mins.add(m)
    return mins if mins else None


def _parse_cron_schedule(expr: str) -> dict[str, Any] | None:
    """Parse 5-field cron or RFC 5545 iCal RRULE into sorted trigger minutes and hourly cadence."""
    if not isinstance(expr, str):
        return None
    raw = expr.strip()
    if not raw:
        return None

    if "FREQ=" in raw.upper():
        kv: dict[str, str] = {}
        for part in raw.split(";"):
            part = part.strip()
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            kv[k.strip().upper()] = v.strip().upper()
        freq = kv.get("FREQ", "")
        if not freq:
            return None

        interval = 1
        if "INTERVAL" in kv:
            if not kv["INTERVAL"].isdigit() or int(kv["INTERVAL"]) <= 0:
                return None
            interval = int(kv["INTERVAL"])

        mins: list[int] = [0]
        if "BYMINUTE" in kv:
            parsed_mins: list[int] = []
            for tok in kv["BYMINUTE"].split(","):
                tok = tok.strip()
                if not tok.isdigit():
                    return None
                val = int(tok)
                if not (0 <= val <= 59):
                    return None
                parsed_mins.append(val)
            if not parsed_mins:
                return None
            mins = sorted(set(parsed_mins))

        if freq == "MINUTELY":
            return {
                "minutes": list(range(0, 60, interval)),
                "hourly": True,
                "hourSpec": "*",
            }
        if freq == "HOURLY":
            return {
                "minutes": mins,
                "hourly": True,
                "hourSpec": "*" if interval == 1 else f"*/{interval}",
            }
        if freq in ("DAILY", "WEEKLY"):
            hour_raw = kv.get("BYHOUR", "0")
            parsed_hours: list[str] = []
            for tok in hour_raw.split(","):
                tok = tok.strip()
                if not tok.isdigit():
                    return None
                val = int(tok)
                if not (0 <= val <= 23):
                    return None
                parsed_hours.append(str(val))
            if not parsed_hours:
                return None
            return {
                "minutes": mins,
                "hourly": False,
                "hourSpec": ",".join(parsed_hours),
            }
        return None

    parts = raw.split()
    if len(parts) != 5:
        return None
    mins_set = _parse_cron_minutes(raw)
    if mins_set is None:
        return None
    hour_spec = parts[1].strip()
    hourly = hour_spec == "*" or hour_spec.startswith("*/")
    return {
        "minutes": sorted(mins_set),
        "hourly": hourly,
        "hourSpec": hour_spec,
    }


def find_duplicate_triggers(on_list: Any) -> list[dict[str, Any]]:
    """Return duplicate trigger specs sharing (source, event, sorted(in))."""
    if not isinstance(on_list, list) or len(on_list) < 2:
        return []
    seen: dict[tuple[str, str, tuple[str, ...]], int] = {}
    dups: list[dict[str, Any]] = []
    for item in on_list:
        if not isinstance(item, dict):
            continue
        key = (
            str(item.get("source") or ""),
            str(item.get("event") or ""),
            tuple(sorted(str(x) for x in (item.get("in") or []))),
        )
        seen[key] = seen.get(key, 0) + 1
        if seen[key] == 2:
            dups.append({"source": key[0], "event": key[1], "in": list(key[2])})
    return dups


_RE_TOML_HEADER = re.compile(r"^\[\[?[^\]]+\]\]?\s*(?:#.*)?$")
_RE_CODEX_MCP_HEADER = re.compile(
    r"""^\[\s*mcp_servers\.(?:"([^"]+)"|'([^']+)'|([A-Za-z0-9_-]+))(\.[^\]]*)?\]\s*(?:#.*)?$"""
)
_RE_CODEX_ENABLED = re.compile(r"""^["']?enabled["']?\s*=\s*(true|false)\b""", re.IGNORECASE)
_RE_CODEX_ENABLED_KEY = re.compile(r"""^["']?enabled["']?\s*=""")


def _codex_mcp_header(line: str) -> tuple[str, bool] | None:
    """Return (server name, is_subtable) for a [mcp_servers.*] header, else None."""
    m = _RE_CODEX_MCP_HEADER.match(line)
    if not m:
        return None
    return (m.group(1) or m.group(2) or m.group(3)), bool(m.group(4))


def parse_codex_mcp_sections(text: str) -> dict[str, dict[str, Any]]:
    """Safely parse top-level [mcp_servers.<name>] headers and only their enabled flag."""
    result: dict[str, dict[str, Any]] = {}
    cur_name: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("["):
            cur_name = None
            if _RE_TOML_HEADER.match(line):
                # Any table header ends the previous section; sub-tables such as
                # [mcp_servers.foo.env] never lend their values to the parent.
                hdr = _codex_mcp_header(line)
                if hdr and not hdr[1]:
                    cur_name = hdr[0]
                    result.setdefault(cur_name, {"enabled": None})
            continue
        if cur_name and line and not line.startswith("#"):
            m = _RE_CODEX_ENABLED.match(line)
            if m:
                result[cur_name]["enabled"] = m.group(1).lower() == "true"
    return result


def decompress_output_blob(blob: bytes, max_chars: int = 500) -> str:
    """Decompress Orca tool output_blob (optional 0x01 prefix + zstd) and redact."""
    if not blob:
        return ""
    payload = blob
    if len(blob) >= 5 and blob[0] == 0x01 and blob[1:5] == b"\x28\xb5\x2f\xfd":
        payload = blob[1:]
    if payload[:4] == b"\x28\xb5\x2f\xfd":
        zstd_bin = shutil.which("zstd") or "zstd"
        try:
            p = subprocess.run([zstd_bin, "-d", "-c"], input=payload, capture_output=True, timeout=5, check=False)
            if p.returncode == 0:
                text = p.stdout.decode("utf-8", errors="replace")
            else:
                text = f"<zstd decompress error: {p.returncode}>"
        except (OSError, subprocess.SubprocessError) as exc:
            text = f"<zstd unavailable: {exc}>"
    else:
        text = payload.decode("utf-8", errors="replace")
    return redact_text(text)[:max_chars]


def _parse_iso_utc_ms(iso_str: str | None) -> int | None:
    """Parse ISO-8601 UTC/offset timestamp (Python 3.9 compatible) to epoch milliseconds."""
    if not iso_str or not isinstance(iso_str, str):
        return None
    s = iso_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def find_stuck_automation_runs(runs: list[dict[str, Any]], now_ms: int) -> list[dict[str, Any]]:
    """Detect automation runs stuck in dispatched >90m or superseded by newer settled runs."""
    newest_settled_num = 0
    for r in runs:
        if not isinstance(r, dict):
            continue
        if r.get("status") in ("completed", "failed", "dispatch_failed"):
            rn = r.get("runNumber")
            if isinstance(rn, int) and rn > newest_settled_num:
                newest_settled_num = rn
    stuck: list[dict[str, Any]] = []
    for r in runs:
        if not isinstance(r, dict) or r.get("status") != "dispatched":
            continue
        started_ms = r.get("startedAt") or r.get("createdAt")
        rn = r.get("runNumber")
        over_90m = isinstance(started_ms, (int, float)) and (now_ms - int(started_ms)) > 90 * 60 * 1000
        superseded = isinstance(rn, int) and newest_settled_num > rn
        if over_90m or superseded:
            stuck.append(r)
    return stuck


def _ambiguous_prefixes(keys: Iterable[tuple[str, str]]) -> set[str]:
    """Count distinct identities before filtering down to visible warnings."""
    owners: dict[str, str] = {}
    collisions: set[str] = set()
    for prefix, full in keys:
        if owners.setdefault(prefix, full) != full:
            collisions.add(prefix)
    return collisions


def _check_external_stuck_workers(
    paths: DoctorPaths, now_ms: int, lang: str = "zh"
) -> tuple[list[dict[str, Any]], list[str]]:
    """Inspect external-terminal Codex/TUI workers stalled >30m in Reconnecting or long active spinner."""
    orch_db = paths.orca_support_dir / "orchestration.db"
    conn = _open_sqlite_ro(orch_db)
    if conn is None:
        return [], []
    findings: list[dict[str, Any]] = []
    details: list[str] = []
    try:
        rows = conn.execute(
            "SELECT d.dispatch_id, d.agent_terminal_handle, d.updated_at "
            "FROM worker_dispatches d "
            "JOIN worker_terminal_resources r ON d.dispatch_id = r.owner_dispatch_id "
            "AND d.agent_terminal_handle = r.terminal_handle "
            "WHERE d.state = 'ready' AND r.ownership_state = 'external' "
            "AND d.agent_terminal_handle LIKE 'term_%'"
        ).fetchall()
        ambiguous = _ambiguous_prefixes((str(did)[:12], f"{did}:{handle}") for did, handle, _ in rows)
        for did, handle, upd in rows:
            if not (re.fullmatch(r"ctx_[A-Za-z0-9_-]{4,64}", str(did)) and
                    re.fullmatch(r"term_[A-Za-z0-9_-]{4,80}", str(handle))):
                continue
            upd_ms = _parse_iso_utc_ms(upd)
            if upd_ms is None or (now_ms - upd_ms) <= 30 * 60 * 1000:
                continue
            rc_t, txt_t, _ = _run_cmd(
                [paths.orca_bin, "terminal", "read", "--environment", "local", "--terminal", str(handle)],
                timeout=6,
            )
            if rc_t == 0 and RE_STUCK_CODEX_SCREEN.search(txt_t):
                age_min = int((now_ms - upd_ms) / 60000)
                findings.append(
                    {
                        "id": f"external-worker-stuck-{did}:{handle}",
                        "legacyId": f"external-worker-stuck-{did[:12]}",
                        "legacyIdAmbiguous": did[:12] in ambiguous,
                        "dimension": "runtime_watchdog",
                        "severity": "warning",
                        "title": tr(
                            lang,
                            f"外部终端 Worker {did} 可能已停滞 ({age_min}m)",
                            f"External-terminal Worker {did} appears stalled ({age_min}m)",
                        ),
                        "evidence": tr(
                            lang,
                            f"terminal={handle} (external)，终端持续重连或长时间无响应。停止派发后，终端可能仍在运行。",
                            f"terminal={handle} (external) shows Reconnecting/stalled state; stopping Dispatch alone leaves the PTY alive.",
                        ),
                        "fixable": True,
                        "fixAction": f"stop_external_worker:{did}:{handle}",
                        "fixLabel": tr(lang, "停止并核验外部终端", "Stop and verify external terminal"),
                    }
                )
                details.append(
                    tr(
                        lang,
                        f"外部 Worker 无响应: {did} ({handle}, {age_min}m)",
                        f"External worker stalled: {did} ({handle}, {age_min}m)",
                    )
                )
    except sqlite3.Error:
        findings.append({
            "id": "external-worker-scan-incomplete", "dimension": "runtime_watchdog",
            "severity": "warning", "fixable": False, "fixAction": None, "fixLabel": None,
            "title": tr(lang, "无法核验外部终端归属", "External terminal ownership unavailable"),
            "evidence": tr(lang, "无法读取派发与终端的对应关系，已跳过自动操作。",
                           "Dispatch and terminal mapping unavailable. No automated action taken."),
        })
    finally:
        conn.close()
    return findings, details


def _check_runtime_watchdog(
    paths: DoctorPaths, lang: str = "zh", extra_launch_agents: list[str] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    ok_status, st_res, st_err = _run_orca_json(paths, ["status", "--json"], timeout=8)
    app_running = False
    runtime_reachable = False
    graph_ready = False
    pid: int | None = None
    if ok_status and isinstance(st_res, dict):
        app = st_res.get("app") or {}
        rt = st_res.get("runtime") or {}
        gr = st_res.get("graph") or {}
        app_running = bool(app.get("running"))
        pid = app.get("pid") if isinstance(app.get("pid"), int) else None
        runtime_reachable = bool(rt.get("reachable")) and rt.get("state") == "ready"
        graph_ready = gr.get("state") == "ready"

    findings: list[dict[str, Any]] = []
    details: list[str] = []
    dim_status = "ok"

    if not (app_running and runtime_reachable and graph_ready):
        dim_status = "error"
        findings.append(
            {
                "id": "runtime-unhealthy",
                "dimension": "runtime_watchdog",
                "severity": "error",
                "title": tr(lang, "Orca Runtime 未就绪", "Orca Runtime Not Ready"),
                "evidence": redact_text(
                    st_err or f"appRunning={app_running}, runtimeReady={runtime_reachable}, graphReady={graph_ready}"
                ),
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            }
        )
        details.append(
            tr(
                lang,
                f"Orca status 异常: app={app_running} runtime={runtime_reachable} graph={graph_ready}",
                f"Orca status unhealthy: app={app_running} runtime={runtime_reachable} graph={graph_ready}",
            )
        )
    else:
        details.append(f"Orca ready (PID {pid})")

    daemons: list[dict[str, Any]] = []
    explicit_labels = [x.strip() for x in (extra_launch_agents or []) if x.strip()]
    explicit_set = set(explicit_labels)

    if sys.platform == "darwin":
        rc_lc, lc_out, lc_err = _run_cmd(["launchctl", "list"], timeout=6)
        lc_map: dict[str, tuple[int | None, int | None]] = {}
        if rc_lc == 0:
            for ln in lc_out.splitlines():
                cols = ln.split("\t")
                if len(cols) >= 3:
                    p_str, s_str, lbl = cols[0].strip(), cols[1].strip(), cols[2].strip()
                    d_pid = int(p_str) if p_str.isdigit() else None
                    try:
                        d_code: int | None = int(s_str)
                    except ValueError:
                        d_code = None
                    lc_map[lbl] = (d_pid, d_code)

        discovered: list[str] = list(explicit_labels)
        seen_lbl = set(discovered)
        for lbl in sorted(lc_map.keys()):
            if lbl in seen_lbl or lbl.startswith("com.apple."):
                continue
            low_lbl = lbl.lower()
            if any(kw in low_lbl for kw in AUTO_DAEMON_KEYWORDS):
                discovered.append(lbl)
                seen_lbl.add(lbl)

        for lbl in discovered[:8]:
            entry = lc_map.get(lbl)
            loaded = entry is not None
            d_pid = entry[0] if entry else None
            d_code = entry[1] if entry else None
            # An active LaunchAgent has status 0 or None with live PID
            is_ok = loaded and (d_code == 0 or (d_code is None and d_pid is not None))
            daemons.append({"label": lbl, "pid": d_pid, "status": d_code, "ok": is_ok})
            if not is_ok and (lbl in explicit_set or loaded):
                if dim_status == "ok":
                    dim_status = "warning"
                findings.append(
                    {
                        "id": f"launchagent-{re.sub(r'[^A-Za-z0-9_-]+', '-', lbl)}",
                        "dimension": "runtime_watchdog",
                        "severity": "warning",
                        "title": tr(lang, f"常驻守护 {lbl} 异常", f"Daemon {lbl} unhealthy"),
                        "evidence": f"loaded={loaded}, pid={d_pid}, exitCode={d_code}"
                        + (f", err={lc_err}" if lc_err else ""),
                        "fixable": False,
                        "fixAction": None,
                        "fixLabel": None,
                    }
                )
                details.append(f"{lbl}: loaded={loaded}, status={d_code}")
            elif loaded:
                details.append(
                    tr(
                        lang,
                        f"{lbl}: 正常 (PID {d_pid or '-'}, status={d_code})",
                        f"{lbl}: healthy (PID {d_pid or '-'}, status={d_code})",
                    )
                )

    ext_findings, ext_details = _check_external_stuck_workers(paths, int(time.time() * 1000), lang=lang)
    if ext_findings:
        if dim_status == "ok":
            dim_status = "warning"
        findings.extend(ext_findings)
    details.extend(ext_details)

    if dim_status == "ok":
        if daemons:
            summary = tr(
                lang,
                f"Orca ready (PID {pid}) · {len(daemons)} 项用户守护正常",
                f"Orca ready (PID {pid}) · {len(daemons)} daemons healthy",
            )
        else:
            summary = tr(
                lang,
                f"Orca ready (PID {pid}) · 未发现无响应的外部终端",
                f"Orca ready (PID {pid}) · No stalled external workers",
            )
    else:
        summary = tr(
            lang,
            f"发现 {len(findings)} 项 Runtime / 守护异常",
            f"{len(findings)} runtime/daemon issue(s) detected",
        )

    runtime_vitals: dict[str, Any] = {
        "appRunning": app_running,
        "runtimeReachable": runtime_reachable,
        "graphReady": graph_ready,
        "pid": pid,
        "daemons": daemons,
    }

    dim = {
        "id": "runtime_watchdog",
        "title": tr(lang, "Runtime 与守护", "Runtime & Daemons"),
        "status": dim_status,
        "summary": summary,
        "details": details,
    }
    return dim, findings, runtime_vitals


def _load_profile_bots(profile_conn: sqlite3.Connection, *, strict: bool = False) -> list[dict[str, Any]]:
    """Load bots from profile documents, then document parts, deduped by id.

    Document order is unchanged. A part is added only when its id was not already
    loaded, so ``bots`` / ``botsNewerAgents`` stay backward compatible.
    """
    bots: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _extend(data: Any, *, dedup: bool) -> None:
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            items = [data]
        else:
            if strict:
                raise sqlite3.OperationalError("Invalid Bot profile")
            return
        for bot in items:
            if not isinstance(bot, dict):
                if strict:
                    raise sqlite3.OperationalError("Invalid Bot record")
                continue
            bid = str(bot.get("id") or "").strip()
            if dedup and bid and bid in seen_ids:
                continue
            if bid:
                seen_ids.add(bid)
            bots.append(bot)

    for dom in ("bots", "botsNewerAgents"):
        row = profile_conn.execute(
            "SELECT payload FROM profile_state_documents WHERE domain=?", (dom,)
        ).fetchone()
        if not row:
            continue
        if not isinstance(row[0], str):
            if strict:
                raise sqlite3.OperationalError("Invalid Bot document")
            continue
        try:
            _extend(json.loads(row[0]), dedup=False)
        except ValueError as exc:
            if strict:
                raise sqlite3.OperationalError("Invalid Bot profile document") from exc

    part_cols = _sqlite_table_columns(profile_conn, "profile_state_document_parts", strict=strict)
    if "domain" in part_cols and "payload" in part_cols:
        try:
            part_rows = profile_conn.execute(
                "SELECT payload FROM profile_state_document_parts WHERE domain IN ('bots', 'botsNewerAgents')"
            ).fetchall()
        except sqlite3.Error:
            if strict:
                raise
            part_rows = []
        for (payload,) in part_rows:
            if not isinstance(payload, str):
                if strict:
                    raise sqlite3.OperationalError("Invalid Bot profile part")
                continue
            try:
                _extend(json.loads(payload), dedup=True)
            except ValueError as exc:
                if strict:
                    raise sqlite3.OperationalError("Invalid Bot profile part") from exc
    return bots


def _extract_string_set(raw: Any) -> set[str]:
    """Extract non-empty trimmed strings from a list or dict value."""
    out: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                out.add(item.strip())
    elif isinstance(raw, dict):
        for val in raw.values():
            if isinstance(val, str) and val.strip():
                out.add(val.strip())
    return out


def _short_group_session_id(sid: str) -> str:
    """Shorten a group member session ID while keeping its unique suffix visible."""
    clean = sid.strip()
    if clean.startswith("bot-group-member-"):
        return clean[:25]
    return clean[:16]


def _fmt_size_kb(kb: float) -> str:
    """Format a KB amount compactly (KB below 1 MiB, otherwise MiB with one decimal)."""
    val = _safe_float(kb)
    if val >= 1024.0:
        return f"{val / 1024.0:.1f} MiB"
    return f"{val:.0f} KB"


def _blob_pct(total_bytes: int, blob_bytes: int) -> int:
    """Share (0-100) of tool output_blob inside a member session's total stored bytes.

    `total_bytes` is the session's full stored size: payload_json already carries the tool
    text that output_blob snapshots, so callers pass (m["bytes"], m["blob_bytes"]) directly
    and the denominator never double-counts the blob.
    """
    total = int(total_bytes)
    if total <= 0:
        return 0
    return max(0, min(100, round(int(blob_bytes) * 100 / total)))


def _fmt_group_size_kb(kb: float) -> str:
    """Group-card formatter: integer KB below 1000 KB, otherwise decimal MB with two decimals.

    Keeps the 1500/3500/800/1800 KB trigger thresholds at zero drift while never rendering
    the mixed `3500 KB` vs `3.4 MiB` presentation.
    """
    val = _safe_float(kb)
    if val >= 1000.0:
        return f"{val / 1000.0:.2f} MB"
    return f"{val:.0f} KB"


def _read_orca_app_version() -> str:
    """Best-effort read-only lookup of the installed Orca.app version."""
    try:
        import plistlib

        plist_path = Path("/Applications/Orca.app/Contents/Info.plist")
        if plist_path.is_file():
            with plist_path.open("rb") as fh:
                info = plistlib.load(fh)
            ver = str(info.get("CFBundleShortVersionString") or "").strip()
            if ver:
                return ver
    except Exception:
        pass
    return "unknown"


def _parse_version_tuple(ver: str) -> tuple[int, ...] | None:
    parts = re.findall(r"\d+", str(ver or ""))
    if not parts:
        return None
    return tuple(int(p) for p in parts[:4])


def _orca_newer_than_verified(ver: str, verified: str = ORCA_FROZEN_UNSTRIPPED_VERIFIED_THROUGH) -> bool:
    """True when the installed Orca is newer than the release Doctor last verified this bug against."""
    cur = _parse_version_tuple(ver)
    ref = _parse_version_tuple(verified)
    if cur is None or ref is None:
        return False
    width = max(len(cur), len(ref))
    return cur + (0,) * (width - len(cur)) > ref + (0,) * (width - len(ref))


def _orca_native_disk_cleanup_active(ver: str | None = None) -> bool:
    """True when installed Orca is v1.4.308+ and owns Easier disk cleanup."""
    current = _read_orca_app_version() if ver is None else ver
    return _orca_newer_than_verified(current, ORCA_NATIVE_DISK_CLEANUP_THROUGH)


def _session_journal_sizes(
    conn: sqlite3.Connection,
    session_id: str,
    journal_cols: set[str],
) -> dict[str, int]:
    """Read-only payload vs output_blob split. Zstd blobs are classified by magic bytes, not decompressed."""
    empty = {
        "items": 0,
        "payloadBytes": 0,
        "blobBytes": 0,
        "zstdBytes": 0,
        "textBlobBytes": 0,
        "totalBytes": 0,
    }
    if "output_blob" not in journal_cols:
        row = conn.execute(
            "SELECT count(*), coalesce(sum(length(CAST(payload_json AS BLOB))), 0) FROM journal_items WHERE session_id=?",
            (session_id,),
        ).fetchone()
        items = int(row[0] or 0) if row else 0
        payload = int(row[1] or 0) if row else 0
        return {**empty, "items": items, "payloadBytes": payload, "totalBytes": payload}

    row = conn.execute(
        """
        SELECT count(*),
               coalesce(sum(length(CAST(payload_json AS BLOB))), 0),
               coalesce(sum(length(output_blob)), 0),
               coalesce(sum(CASE
                 WHEN output_blob IS NOT NULL AND (
                   substr(output_blob, 1, 4) = x'28b52ffd'
                   OR (
                     length(output_blob) >= 5
                     AND substr(output_blob, 1, 1) = x'01'
                     AND substr(output_blob, 2, 4) = x'28b52ffd'
                   )
                 ) THEN length(output_blob) ELSE 0 END), 0)
        FROM journal_items WHERE session_id=?
        """,
        (session_id,),
    ).fetchone()
    items = int(row[0] or 0) if row else 0
    payload = int(row[1] or 0) if row else 0
    blob = int(row[2] or 0) if row else 0
    zstd = int(row[3] or 0) if row else 0
    if zstd > blob:
        zstd = blob
    return {
        "items": items,
        "payloadBytes": payload,
        "blobBytes": blob,
        "zstdBytes": zstd,
        "textBlobBytes": blob - zstd,
        "totalBytes": payload + blob,
    }


def _home_chat_new_chat_command(folder: str) -> str:
    """Copyable rotation command. The previous Home Chat stays in history."""
    if folder and VALID_BOT_FOLDER_RE.match(folder):
        return f"orca bot new-chat --bot {folder}"
    return "orca bot new-chat"


def _reply_text_missing(reply: Any) -> bool:
    """True when a group turn has no landed reply text (null or blank)."""
    if reply is None:
        return True
    if isinstance(reply, str):
        return not reply.strip()
    return False


def _format_recover_reply_command(session_id: str, operation_ids: list[str]) -> str | None:
    """Build a read-only CLI command that prints landed prose. The command itself contains no prose."""
    if not RE_SAFE_COPY_ID.match(session_id):
        return None
    ops = [op for op in operation_ids if RE_SAFE_COPY_ID.match(op)]
    if not ops:
        return None
    op_args = " ".join(f"--operation {op}" for op in ops[:6])
    return (
        "python3 skills/orca-doctor/scripts/orca_doctor_cli.py recover-reply "
        f"--session {session_id} {op_args}"
    )


def _format_jump_chat_command(session_id: str, bot_folder: str) -> str | None:
    """Copyable command that opens the member chat tab. Contains ids only."""
    if not RE_SAFE_COPY_ID.match(session_id):
        return None
    if bot_folder and VALID_BOT_FOLDER_RE.match(bot_folder):
        return f"orca bot chats open {session_id} --bot {bot_folder} --focus"
    return f"orca bot chats open {session_id} --focus"


def run_recover_reply(
    paths: DoctorPaths,
    session_id: str,
    operation_ids: list[str],
) -> dict[str, Any]:
    """Read-only print of assistant prose for explicit operation ids. Never writes SQLite."""
    if not RE_SAFE_COPY_ID.match(session_id):
        return {"ok": False, "items": [], "message": "Invalid session id"}
    ops = [op for op in operation_ids if RE_SAFE_COPY_ID.match(op)]
    if not ops:
        return {"ok": False, "items": [], "message": "At least one operation id is required"}
    wanted = set(ops)
    sess_conn = _open_sqlite_ro(paths.orca_support_dir / "agent-session-domain.db")
    if sess_conn is None:
        return {"ok": False, "items": [], "message": "Session database is not readable"}
    try:
        journal_cols = _sqlite_table_columns(sess_conn, "journal_items")
        if not {"session_id", "assistant_prose", "turn_item_id", "payload_json"}.issubset(journal_cols):
            return {"ok": False, "items": [], "message": "Journal schema is missing columns Doctor needs"}
        has_turn_id = "turn_id" in journal_cols
        turn_sql = ", turn_id" if has_turn_id else ""
        rows = sess_conn.execute(
            f"SELECT turn_item_id, payload_json{turn_sql} FROM journal_items "
            "WHERE session_id = ? AND assistant_prose = 1",
            (session_id,),
        ).fetchall()
    except sqlite3.Error as exc:
        return {"ok": False, "items": [], "message": redact_text(str(exc))}
    finally:
        sess_conn.close()

    found: dict[str, str] = {}
    for row in rows:
        turn_item_id = row[0]
        payload_json = row[1]
        journal_turn_id = row[2] if has_turn_id and len(row) > 2 else None
        matched: set[str] = set()
        if isinstance(turn_item_id, str) and turn_item_id:
            if turn_item_id in wanted:
                matched.add(turn_item_id)
            m_tid = RE_OP_TOKEN.search(turn_item_id)
            if m_tid and m_tid.group(1) in wanted:
                matched.add(m_tid.group(1))
        if isinstance(journal_turn_id, str) and journal_turn_id:
            if journal_turn_id in wanted:
                matched.add(journal_turn_id)
            if journal_turn_id.startswith("wake:") and journal_turn_id[5:] in wanted:
                matched.add(journal_turn_id[5:])
            m_turn = RE_OP_TOKEN.search(journal_turn_id)
            if m_turn and m_turn.group(1) in wanted:
                matched.add(m_turn.group(1))
        if not matched:
            continue
        prose = _extract_journal_prose_text(payload_json).strip()
        if not prose or prose == "NO_REPLY":
            continue
        for tid_op in matched:
            prev = found.get(tid_op)
            if prev is None or len(prose) > len(prev):
                found[tid_op] = prose
    items = [{"operationId": op, "chars": len(found[op]), "text": found[op]} for op in ops if op in found]
    if not items:
        return {"ok": False, "items": [], "message": "No landed assistant text for those operation ids"}
    return {"ok": True, "items": items, "message": f"Recovered {len(items)} reply text(s)"}


def _build_reply_swallowed_issue_draft(items: list[dict[str, Any]]) -> dict[str, str]:
    """Build an anonymized upstream issue draft (no group names, bot names, or prose)."""
    import platform

    mac_ver = platform.mac_ver()[0] or platform.platform()
    total = sum(int(it.get("count") or 0) for it in items)
    rows = []
    for idx, it in enumerate(items, start=1):
        latest = datetime.datetime.fromtimestamp(
            int(it.get("latest_ts_ms") or 0) / 1000.0, tz=datetime.timezone.utc
        ).strftime("%Y-%m-%d %H:%M:%SZ")
        min_d = int(it.get("min_delta_ms") or 0)
        max_d = int(it.get("max_delta_ms") or 0)
        delta = f"+{min_d}ms" if min_d == max_d else f"+{min_d}ms ~ +{max_d}ms"
        rows.append(
            f"| Group #{idx} | {it.get('count')} | {latest} | "
            f"{it.get('max_prose_chars')} | {delta} |"
        )
    body = "\n".join(
        [
            "## Summary",
            "In bot group chats, some bot turns finish and their assistant prose is persisted in "
            "`agent-session-domain.db` (`journal_items`), but the matching group message in "
            "`orchestration.db` (`bot_group_messages`) keeps `reply = null`, so the reply never shows in the group.",
            "",
            "## Environment",
            f"- Orca: {_read_orca_app_version()}",
            f"- macOS: {mac_ver}",
            "",
            f"## Observed (last 6 hours, {total} hit(s), names anonymized)",
            "| Group / bot | Hits | Latest (UTC) | Max prose chars | Journal vs message delta |",
            "| :-- | --: | :-- | --: | :-- |",
            *rows,
            "",
            "## Detection",
            "Read-only comparison: group turn with `reply = null` whose member session has an assistant "
            "journal item written a few milliseconds later, with an operation UUID that does not match the "
            "group message (looks like the reply write-back loses the operation id).",
            "",
            "## Expected",
            "The persisted assistant reply is written back to the group message and shown in the group.",
            "",
            "_Generated by Doctor for Orca (read-only audit; no message content included)._",
        ]
    )
    return {
        "title": "Group chat replies dropped: bot_group_messages.reply stays null while journal has the assistant reply",
        "body": body,
    }


def _build_frozen_items_mobile_issue_draft(items: list[dict[str, Any]]) -> dict[str, str]:
    """Build an anonymized upstream issue draft for frozenItems overflowing Mobile bridge."""
    import platform

    mac_ver = platform.mac_ver()[0] or platform.platform()
    rows = []
    for idx, it in enumerate(items, start=1):
        rows.append(
            f"| Group #{idx} | {it.get('msgCount')} | {round(float(it.get('last40Kb') or 0.0), 1)} KB | "
            f"{round(float(it.get('last40FrozenKb') or 0.0), 1)} KB | "
            f"{round(float(it.get('last40WithoutFrozenKb') or 0.0), 1)} KB | "
            f"{round(float(it.get('totalFrozenKb') or 0.0), 1)} KB |"
        )
    body = "\n".join(
        [
            "## Summary",
            "After removing a member bot with a large conversation history from a group chat, Orca archives "
            "its full `frozenItems` (including large tool call outputs) directly inside `bot_group_messages.record` "
            "(`turns[].frozenItems`). While incremental wake replies (`sii`) strip `frozenItems` when over 512 KB, "
            "initial room open (`bots.groups.read` / `rii` fetching the latest 40 messages) returns unstripped "
            "`frozenItems` payloads.",
            "",
            "When opening that group on Orca Mobile, once the payload crosses the ~4 MiB remote reply cap it fails with:",
            "`BridgeReplyUndeliverableError: the reply could not be delivered to the page (reply-too-large)`",
            "",
            "## Environment",
            f"- Orca: {_read_orca_app_version()}",
            f"- macOS: {mac_ver}",
            "",
            "## Observed (read-only audit, names & message text anonymized)",
            "| Group | Messages | Initial 40 payload | `frozenItems` in initial 40 | Without `frozenItems` | Total `frozenItems` |",
            "| :-- | --: | --: | --: | --: | --: |",
            *rows,
            "",
            "## Expected",
            "`bots.groups.read` should strip or omit oversized `turns[].frozenItems` (or load turn detail on demand via "
            "`bots.groups.turnRows`) so opening a group on Orca Mobile after removing a bot member never exceeds the reply limit.",
            "",
            "_Generated by Doctor for Orca (read-only audit; no message content included)._",
        ]
    )
    return {
        "title": "Orca Mobile opens blank with BridgeReplyUndeliverableError (reply-too-large) after removing a bot from a group chat",
        "body": body,
    }


def _load_group_rooms(
    orch_conn: sqlite3.Connection,
) -> tuple[dict[str, str], dict[tuple[str, str], list[dict[str, Any]]]] | None:
    """Read-only load of every group room as ordered message summaries (sizes + turn ids, no text).

    Returns ``None`` when the Orca schema does not have the tables/columns Doctor relies on.
    Room key is ``(group_id, threadId or "")`` which matches how Orca pages a room.
    """
    bg_cols = _sqlite_table_columns(orch_conn, "bot_groups")
    msg_cols = _sqlite_table_columns(orch_conn, "bot_group_messages")
    if not {"id", "record"}.issubset(bg_cols) or not {"sequence", "group_id", "record"}.issubset(msg_cols):
        return None

    group_names: dict[str, str] = {}
    for gid_col, rec_s in orch_conn.execute("SELECT id, record FROM bot_groups ORDER BY id").fetchall():
        gid = str(gid_col or "").strip()
        name = gid[:8] or "unknown"
        try:
            g_rec = json.loads(rec_s)
            if isinstance(g_rec, dict):
                gid = str(g_rec.get("id") or gid).strip() or gid
                name = str(g_rec.get("name") or name).strip() or name
        except (ValueError, TypeError):
            pass
        if gid:
            group_names[gid] = name

    rooms: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for seq, gid, rec_s in orch_conn.execute(
        "SELECT sequence, group_id, record FROM bot_group_messages ORDER BY sequence ASC"
    ).fetchall():
        if not isinstance(rec_s, str):
            continue
        group_key = str(gid or "").strip()
        if not group_key:
            continue
        group_names.setdefault(group_key, group_key[:8] or "unknown")
        raw_bytes = len(rec_s.encode("utf-8"))
        thread_key = ""
        frozen_bytes = 0
        after_bytes = raw_bytes
        turn_ids: list[tuple[str, str]] = []
        try:
            rec = json.loads(rec_s)
        except (ValueError, TypeError):
            rec = None
        if isinstance(rec, dict):
            thread_key = str(rec.get("threadId") or "").strip()
            turns = rec.get("turns")
            if isinstance(turns, list):
                has_frozen = False
                cleaned_turns = []
                for turn in turns:
                    if not isinstance(turn, dict):
                        cleaned_turns.append(turn)
                        continue
                    sid = str(turn.get("sessionId") or "").strip()
                    op = str(turn.get("operationId") or "").strip()
                    if sid and op:
                        turn_ids.append((sid, op))
                    if "frozenItems" in turn:
                        has_frozen = True
                        if turn.get("frozenItems"):
                            frozen_bytes += len(
                                json.dumps(turn["frozenItems"], ensure_ascii=False, separators=(",", ":")).encode(
                                    "utf-8"
                                )
                            )
                        turn_copy = dict(turn)
                        turn_copy.pop("frozenItems", None)
                        cleaned_turns.append(turn_copy)
                    else:
                        cleaned_turns.append(turn)
                if has_frozen:
                    rec_copy = dict(rec)
                    rec_copy["turns"] = cleaned_turns
                    after_bytes = len(json.dumps(rec_copy, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        rooms.setdefault((group_key, thread_key), []).append(
            {
                "seq": int(seq or 0),
                "bytes": raw_bytes,
                "afterBytes": after_bytes,
                "frozenBytes": frozen_bytes,
                "turns": turn_ids,
            }
        )
    return group_names, rooms


def _room_page_stats(msgs: list[dict[str, Any]], limit_kb: float = GROUP_FROZEN_MOBILE_LAST40_ERR_KB) -> dict[str, Any]:
    """Size of the first screen and of every "load earlier" page, plus how many new messages self-heal it."""
    page = GROUP_ROOM_PAGE_SIZE
    first = msgs[-page:]
    first_b = sum(m["bytes"] for m in first)
    first_f = sum(m["frozenBytes"] for m in first)
    first_after = sum(m["afterBytes"] for m in first)
    worst_b = 0
    worst_f = 0
    end = len(msgs) - page
    while end > 0:
        pg = msgs[max(0, end - page) : end]
        b = sum(m["bytes"] for m in pg)
        if b > worst_b:
            worst_b = b
            worst_f = sum(m["frozenBytes"] for m in pg)
        end -= page

    limit_b = limit_kb * 1024.0
    clean_sizes = sorted(m["bytes"] for m in first if m["frozenBytes"] == 0)
    typical = clean_sizes[len(clean_sizes) // 2] if clean_sizes else 2048
    typical = max(512, int(typical))
    need: int | None = 0 if first_b < limit_b else None
    if need is None:
        for k in range(1, len(first) + 1):
            if sum(m["bytes"] for m in first[k:]) + k * typical < limit_b:
                need = k
                break
    return {
        "firstBytes": first_b,
        "firstFrozenBytes": first_f,
        "firstAfterBytes": first_after,
        "worstPageBytes": worst_b,
        "worstPageFrozenBytes": worst_f,
        "selfHealMsgs": need,
    }


def _scan_group_frozen_stats(orch_conn: sqlite3.Connection) -> dict[str, Any]:
    """Read-only scan of bot_group_messages.turns[].frozenItems size across all groups & rooms."""
    loaded = _load_group_rooms(orch_conn)
    empty = {"groups": [], "affectedGroups": 0, "affectedMessages": 0, "reclaimBytes": 0, "reclaimMb": 0.0}
    if loaded is None:
        return empty
    group_names, rooms = loaded

    by_group: dict[str, dict[str, Any]] = {}
    affected_messages = 0
    total_reclaim_bytes = 0
    for (gid, _thread), msgs in rooms.items():
        g = by_group.setdefault(
            gid,
            {
                "msg_count": 0,
                "total_bytes": 0,
                "total_after_bytes": 0,
                "total_frozen_bytes": 0,
                "frozen_msgs": 0,
                "first": None,
                "worst_page": (0, 0),
            },
        )
        for m in msgs:
            g["msg_count"] += 1
            g["total_bytes"] += m["bytes"]
            g["total_after_bytes"] += m["afterBytes"]
            g["total_frozen_bytes"] += m["frozenBytes"]
            if m["bytes"] != m["afterBytes"] or m["frozenBytes"] > 0:
                g["frozen_msgs"] += 1
                affected_messages += 1
                total_reclaim_bytes += max(0, m["bytes"] - m["afterBytes"])
        st = _room_page_stats(msgs)
        if g["first"] is None or st["firstBytes"] > g["first"]["firstBytes"]:
            g["first"] = st
        if st["worstPageBytes"] > g["worst_page"][0]:
            g["worst_page"] = (st["worstPageBytes"], st["worstPageFrozenBytes"])

    groups_out: list[dict[str, Any]] = []
    affected_groups = 0
    for gid, g in by_group.items():
        first = g["first"] or _room_page_stats([])
        if g["frozen_msgs"] > 0:
            affected_groups += 1
        groups_out.append(
            {
                "groupId": gid,
                "groupName": group_names.get(gid, gid[:8]),
                "msgCount": g["msg_count"],
                "frozenMessages": g["frozen_msgs"],
                "totalKb": round(g["total_bytes"] / 1024.0, 1),
                "totalAfterKb": round(g["total_after_bytes"] / 1024.0, 1),
                "totalFrozenKb": round(g["total_frozen_bytes"] / 1024.0, 1),
                "last40Kb": round(first["firstBytes"] / 1024.0, 1),
                "last40WithoutFrozenKb": round(first["firstAfterBytes"] / 1024.0, 1),
                "last40FrozenKb": round(first["firstFrozenBytes"] / 1024.0, 1),
                "worstPageKb": round(g["worst_page"][0] / 1024.0, 1),
                "worstPageFrozenKb": round(g["worst_page"][1] / 1024.0, 1),
                "selfHealMsgs": first["selfHealMsgs"],
                "reclaimBytes": max(0, g["total_bytes"] - g["total_after_bytes"]),
            }
        )

    groups_out.sort(key=lambda g: (-float(g["last40FrozenKb"]), -float(g["totalFrozenKb"]), str(g["groupName"])))
    return {
        "groups": groups_out,
        "affectedGroups": affected_groups,
        "affectedMessages": affected_messages,
        "reclaimBytes": total_reclaim_bytes,
        "reclaimMb": round(total_reclaim_bytes / (1024.0 * 1024.0), 2),
    }


def _check_group_frozen_payload_bloat(paths: DoctorPaths, lang: str = "zh") -> tuple[list[dict[str, Any]], list[str]]:
    """Audit bot_group_messages.turns[].frozenItems bloat that breaks Orca Mobile room loads.

    Only what Orca Mobile actually loads counts: the first screen (newest 40 messages of a room) is an
    error, an older "load earlier" page is a warning, and total snapshot weight alone is just a detail line.
    """
    orch_db = _resolve_support_file(paths, "orchestration.db")
    orch_conn = _open_sqlite_ro(orch_db)
    if orch_conn is None:
        return [], []

    try:
        stats = _scan_group_frozen_stats(orch_conn)
    except sqlite3.Error:
        return [], []
    finally:
        orch_conn.close()

    groups = stats.get("groups") or []
    if not groups:
        return [], []

    limit_kb = GROUP_FROZEN_MOBILE_LAST40_ERR_KB
    warn_kb = GROUP_FROZEN_MOBILE_LAST40_WARN_KB
    min_frozen_kb = GROUP_FROZEN_MOBILE_LAST40_MIN_FROZEN_KB
    over_items: list[dict[str, Any]] = []
    for g in groups:
        first_kb = float(g.get("last40Kb") or 0.0)
        first_frozen_kb = float(g.get("last40FrozenKb") or 0.0)
        page_kb = float(g.get("worstPageKb") or 0.0)
        page_frozen_kb = float(g.get("worstPageFrozenKb") or 0.0)
        if first_kb >= limit_kb and first_frozen_kb >= min_frozen_kb:
            over_items.append({**g, "kind": "first"})
        elif first_kb >= warn_kb and first_frozen_kb >= min_frozen_kb:
            over_items.append({**g, "kind": "first_warn"})
        elif page_kb >= limit_kb and page_frozen_kb >= min_frozen_kb:
            over_items.append({**g, "kind": "page"})

    heavy_groups = [g for g in groups if float(g.get("totalFrozenKb") or 0.0) >= GROUP_FROZEN_TOTAL_WARN_KB]
    if not over_items:
        max_frozen_kb = max((float(g.get("totalFrozenKb") or 0.0) for g in groups), default=0.0)
        return [], [
            tr(
                lang,
                f"群消息移群快照: 已巡检 {len(groups)} 个群组（最大快照残留 {round(max_frozen_kb, 1)} KB，"
                f"首屏与翻页均低于 4 MiB 手机上限）",
                f"Group frozen snapshots: audited {len(groups)} group(s) (max {round(max_frozen_kb, 1)} KB; "
                f"first screen and earlier pages within 4 MiB Mobile limit)",
            )
        ]

    orca_ver = _read_orca_app_version()
    newer_orca = _orca_newer_than_verified(orca_ver)
    draft = _build_frozen_items_mobile_issue_draft(over_items)
    findings: list[dict[str, Any]] = []
    details: list[str] = [
        tr(
            lang,
            f"群消息移群快照: {len(over_items)}/{len(groups)} 个群组接近或超出 4 MiB 上限，"
            f"{len(heavy_groups)} 个群组残留 ≥1 MiB 快照（合计 {stats['reclaimMb']} MiB）",
            f"Group frozen snapshots: {len(over_items)}/{len(groups)} group(s) near or above 4 MiB cap; "
            f"{len(heavy_groups)} carry ≥1 MiB of snapshots ({stats['reclaimMb']} MiB total)",
        )
    ]
    used_ids: set[str] = set()
    for it in over_items:
        safe_gname = redact_text(str(it["groupName"]))
        kind = it["kind"]
        is_first = kind == "first"
        severity = "error" if is_first and not newer_orca else "warning"
        gid = str(it["groupId"])
        short_gid = _sanitize_slug(gid[:8]) or hashlib.sha256(gid.encode("utf-8")).hexdigest()[:8]
        fid = f"group-frozen-bloat-{short_gid}"
        if fid in used_ids:
            fid = f"{fid}-{hashlib.sha256(gid.encode('utf-8')).hexdigest()[:6]}"
        used_ids.add(fid)

        first_kb = float(it["last40Kb"])
        first_after_kb = float(it["last40WithoutFrozenKb"])
        first_frozen_kb = float(it["last40FrozenKb"])
        page_kb = float(it["worstPageKb"])
        total_frozen_kb = float(it["totalFrozenKb"])
        frozen_msgs = int(it["frozenMessages"])
        msg_count = int(it["msgCount"])
        heal = it.get("selfHealMsgs")
        can_self_heal = is_first and isinstance(heal, int) and 0 < heal <= GROUP_FROZEN_SELF_HEAL_MAX_MSGS

        version_step = (
            tr(
                lang,
                f"Orca 已升级至 {orca_ver}（核验基线 {ORCA_FROZEN_UNSTRIPPED_VERIFIED_THROUGH}）；手机端能打开可直接点「忽略」",
                f"Orca is {orca_ver} (verified through {ORCA_FROZEN_UNSTRIPPED_VERIFIED_THROUGH}); dismiss if Mobile opens",
            )
            if newer_orca
            else None
        )

        if is_first:
            group_key = "group-frozen-bloat"
            group_title = tr(
                lang,
                "移出成员留下的冻结快照，影响手机首屏",
                "Frozen snapshots from removed members block Mobile open",
            )
            title = tr(
                lang,
                f"群「{safe_gname}」首屏 {_fmt_size_kb(first_kb)}，超手机端 4 MiB 上限",
                f'Group "{safe_gname}" first screen {_fmt_size_kb(first_kb)} exceeds 4 MiB Mobile limit',
            )
            summary = tr(
                lang,
                f"{safe_gname} · 首屏超 4 MiB",
                f"{safe_gname} · first screen > 4 MiB",
            )
            if can_self_heal:
                steps = [
                    tr(
                        lang,
                        f"在「{safe_gname}」继续聊约 {heal} 条，快照挤出首屏后自动恢复",
                        f'Chat ~{heal} more messages in "{safe_gname}" so snapshots scroll off screen',
                    ),
                    tr(
                        lang,
                        "急用手机端则新建群组拉同批 Bot；别再移出旧群成员",
                        "If urgent, create a new group with the same bots; stop removing members here",
                    ),
                ]
                hint = tr(
                    lang,
                    f"再正常聊约 {heal} 条自动恢复；急用就新建群组",
                    f"~{heal} more messages auto-recovers Mobile, or create a new group",
                )
            else:
                steps = [
                    tr(
                        lang,
                        f"桌面端新建群组替代「{safe_gname}」，拉同批 Bot（旧群可整组删除）",
                        f'Create a new group on desktop to replace "{safe_gname}" with the same bots',
                    ),
                    tr(
                        lang,
                        "别再移出旧群里的其他重会话成员",
                        "Do not remove more heavy members from the old group",
                    ),
                ]
                hint = tr(
                    lang,
                    "桌面端新建群组拉同批 Bot 恢复手机端；别再移出旧群成员",
                    "Create a new group with the same bots; stop removing members here",
                )
            metric = {"currentKb": first_kb, "limitKb": limit_kb}
        elif kind == "first_warn":
            group_key = "group-frozen-page-bloat"
            group_title = tr(
                lang,
                "群聊快照接近手机上限（仍可打开）",
                "Group snapshots nearing Mobile limit (opens fine)",
            )
            title = tr(
                lang,
                f"群「{safe_gname}」首屏快照偏高（{_fmt_size_kb(first_kb)} / 4 MiB）",
                f'Group "{safe_gname}" first screen snapshots high ({_fmt_size_kb(first_kb)} / 4 MiB)',
            )
            summary = tr(
                lang,
                f"{safe_gname} · 首屏偏高",
                f"{safe_gname} · high first screen",
            )
            steps = []
            hint = tr(
                lang,
                "手机端仍可打开；别再移出此群重会话成员",
                "Mobile still opens; avoid removing more heavy members here",
            )
            metric = {"currentKb": first_kb, "limitKb": limit_kb}
        else:
            group_key = "group-frozen-page-bloat"
            group_title = tr(
                lang,
                "群聊翻旧消息可能超 4 MiB（手机端能打开）",
                "Older group pages exceed 4 MiB (Mobile opens fine)",
            )
            title = tr(
                lang,
                f"群「{safe_gname}」翻旧消息页超 4 MiB（{_fmt_size_kb(page_kb)}）",
                f'Group "{safe_gname}" older page exceeds 4 MiB ({_fmt_size_kb(page_kb)})',
            )
            summary = tr(
                lang,
                f"{safe_gname} · 仅翻旧页",
                f"{safe_gname} · scroll-back only",
            )
            steps = []
            hint = tr(
                lang,
                "手机端能打开，仅翻到最老快照页可能报错；老记录用桌面端看",
                "Opens on Mobile; read very old history on desktop",
            )
            metric = {"currentKb": page_kb, "limitKb": limit_kb}
        if version_step:
            steps = [version_step, *steps]

        findings.append(
            {
                "id": fid,
                "dimension": "home_chat_bloat",
                "severity": severity,
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
                "groupKey": group_key,
                "groupTitle": group_title,
                "title": title,
                "summary": summary,
                "hint": hint,
                "steps": steps,
                "evidence": tr(
                    lang,
                    f"group={short_gid}, msgs={msg_count}, frozen_msgs={frozen_msgs}, "
                    f"first40={first_kb} KB (frozenItems={first_frozen_kb} KB, stripped={first_after_kb} KB), "
                    f"worstPage={page_kb} KB, totalFrozen={total_frozen_kb} KB, selfHealMsgs={heal}, orca={orca_ver}; "
                    f"Orca 移出群成员时把它的工具记录写入 bot_group_messages.record.turns[].frozenItems，"
                    f"而打开群聊的首屏/翻页读取不裁剪该字段（已核验至 {ORCA_FROZEN_UNSTRIPPED_VERIFIED_THROUGH}），"
                    f"手机端超限会报 BridgeReplyUndeliverableError (reply-too-large)。",
                    f"group={short_gid}, msgs={msg_count}, frozen_msgs={frozen_msgs}, "
                    f"first40={first_kb} KB (frozenItems={first_frozen_kb} KB, stripped={first_after_kb} KB), "
                    f"worstPage={page_kb} KB, totalFrozen={total_frozen_kb} KB, selfHealMsgs={heal}, orca={orca_ver}; "
                    f"removing a group member writes its tool records into bot_group_messages.record.turns[].frozenItems "
                    f"and room reads do not strip them (verified through {ORCA_FROZEN_UNSTRIPPED_VERIFIED_THROUGH}), "
                    f"so Mobile fails with BridgeReplyUndeliverableError (reply-too-large).",
                ),
                "metric": metric,
                "issueDraft": draft,
            }
        )
        details.append(
            tr(
                lang,
                f"  ↳ 群聊「{safe_gname}」: 首屏 {first_kb} KB（剥离后 {first_after_kb} KB），最重一页 {page_kb} KB，"
                f"总 frozenItems {total_frozen_kb} KB / {frozen_msgs} 条",
                f'  ↳ Group "{safe_gname}": first screen {first_kb} KB ({first_after_kb} KB stripped), heaviest page '
                f"{page_kb} KB, total frozenItems {total_frozen_kb} KB / {frozen_msgs} msgs",
            )
        )
    return findings, details


def _estimate_member_freeze_bytes(
    s_conn: sqlite3.Connection,
    journal_cols: set[str],
    session_id: str,
    ops_all: list[str],
    ops_first: list[str],
    session_bytes: int,
) -> int:
    """Estimate frozenItems bytes Orca would write into the room's first screen if this member were removed.

    Orca freezes each of the member's group turns (by operationId) when it leaves. Journal rows carry the
    operationId inside turn_id / turn_item_id, so the turns visible on the first screen can be sized
    directly; unmatched turns fall back to the session's average turn size.
    """
    first_ops = set(ops_first)
    if not first_ops:
        return 0
    per_op: dict[str, int] = {}
    id_cols = [c for c in ("turn_id", "turn_item_id") if c in journal_cols]
    if id_cols and "payload_json" in journal_cols:
        blob_expr = "coalesce(length(output_blob), 0)" if "output_blob" in journal_cols else "0"
        query = (
            f"SELECT {', '.join(id_cols)}, coalesce(length(payload_json), 0), {blob_expr} "
            "FROM journal_items WHERE session_id=?"
        )
        for row in s_conn.execute(query, (session_id,)):
            size = int(row[-2] or 0) + int(row[-1] or 0)
            for val in row[: len(id_cols)]:
                if isinstance(val, str) and val:
                    m_tok = RE_OP_TOKEN.search(val)
                    if m_tok:
                        per_op[m_tok.group(1)] = per_op.get(m_tok.group(1), 0) + size
                        break
    avg = session_bytes / max(1, len(set(ops_all)))
    total = sum(per_op.get(op, avg) for op in first_ops)
    return int(total * GROUP_FREEZE_EXPANSION)


def _check_active_group_member_bloat(
    paths: DoctorPaths,
    s_conn: sqlite3.Connection,
    bot_by_id: dict[str, dict[str, str]],
    lang: str = "zh",
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]], int, float]:
    """Read-only bloat audit for active bot-group-member-* sessions (excluding formerSessionIds)."""
    orch_db = _resolve_support_file(paths, "orchestration.db")
    orch_conn = _open_sqlite_ro(orch_db)
    if orch_conn is None:
        return [], [], [], 0, 0.0

    findings: list[dict[str, Any]] = []
    details: list[str] = []
    group_chats: list[dict[str, Any]] = []
    active_entries: list[dict[str, Any]] = []
    seen_sids: set[str] = set()
    max_kb = 0.0

    try:
        bg_cols = _sqlite_table_columns(orch_conn, "bot_groups")
        journal_cols = _sqlite_table_columns(s_conn, "journal_items")
        if (
            not {"id", "record"}.issubset(bg_cols)
            or not {"session_id", "payload_json"}.issubset(journal_cols)
        ):
            return [], [], [], 0, 0.0

        has_output_blob = "output_blob" in journal_cols
        rows = orch_conn.execute("SELECT id, record FROM bot_groups ORDER BY id").fetchall()
        for gid_col, rec_s in rows:
            try:
                rec = json.loads(rec_s)
            except (ValueError, TypeError):
                continue
            if not isinstance(rec, dict):
                continue
            group_id = str(rec.get("id") or gid_col or "").strip()
            group_name = str(rec.get("name") or (group_id[:8] if group_id else "unknown")).strip()
            former_sids = _extract_string_set(rec.get("formerSessionIds"))

            def _collect_members(
                members_raw: Any,
                excluded_sids: set[str],
                thread_id: str | None = None,
                thread_name: str | None = None,
            ) -> None:
                if not isinstance(members_raw, list):
                    return
                for mem in members_raw:
                    if not isinstance(mem, dict):
                        continue
                    sid = str(mem.get("sessionId") or "").strip()
                    if not sid or sid in excluded_sids or sid in seen_sids:
                        continue
                    seen_sids.add(sid)
                    active_entries.append(
                        {
                            "group_id": group_id,
                            "group_name": group_name,
                            "bot_id": str(mem.get("botId") or "").strip(),
                            "bot_name_hint": str(mem.get("botName") or "").strip(),
                            "session_id": sid,
                            "thread_id": thread_id,
                            "thread_name": thread_name,
                        }
                    )

            _collect_members(rec.get("members"), former_sids)

            threads_raw = rec.get("threads")
            if isinstance(threads_raw, list):
                for th in threads_raw:
                    if not isinstance(th, dict):
                        continue
                    if th.get("archived") or th.get("deleted") or th.get("closed"):
                        continue
                    th_id = str(th.get("id") or "").strip()
                    th_name = str(th.get("name") or th.get("title") or (th_id[:8] if th_id else "thread")).strip()
                    th_former = former_sids | _extract_string_set(th.get("formerSessionIds"))
                    _collect_members(th.get("members"), th_former, thread_id=th_id or "thread", thread_name=th_name)

        if not active_entries:
            return [], [], [], 0, 0.0

        measured: list[dict[str, Any]] = []
        for entry in active_entries:
            sid = entry["session_id"]
            if has_output_blob:
                cnt_row = s_conn.execute(
                    "SELECT count(*), coalesce(sum(length(payload_json)), 0), "
                    "coalesce(sum(length(output_blob)), 0) "
                    "FROM journal_items WHERE session_id=?",
                    (sid,),
                ).fetchone()
            else:
                cnt_row = s_conn.execute(
                    "SELECT count(*), coalesce(sum(length(payload_json)), 0), 0 "
                    "FROM journal_items WHERE session_id=?",
                    (sid,),
                ).fetchone()

            item_cnt = int(cnt_row[0] or 0) if cnt_row else 0
            total_bytes = int(cnt_row[1] or 0) if cnt_row else 0
            blob_bytes = int(cnt_row[2] or 0) if cnt_row else 0
            kb = round(total_bytes / 1024.0, 1)
            blob_kb = round(blob_bytes / 1024.0, 1)
            if kb > max_kb:
                max_kb = kb

            bot_id = entry["bot_id"]
            binfo = bot_by_id.get(bot_id, {})
            bot_name = str(
                binfo.get("name")
                or entry["bot_name_hint"]
                or binfo.get("folder")
                or (bot_id[:8] if bot_id else "unknown")
            ).strip()
            bot_folder = str(binfo.get("folder") or "").strip()
            agent = str(binfo.get("agent") or "unknown").strip() or "unknown"

            warn_kb = GROUP_CHAT_PI_WARN_KB if agent == "pi" else GROUP_CHAT_WARN_KB
            err_kb = GROUP_CHAT_PI_ERR_KB if agent == "pi" else GROUP_CHAT_ERR_KB
            member_status = "error" if kb >= err_kb else ("warning" if kb >= warn_kb else "ok")

            measured.append(
                {
                    **entry,
                    "bot_name": bot_name,
                    "bot_folder": bot_folder,
                    "agent": agent,
                    "items": item_cnt,
                    "bytes": total_bytes,
                    "kb": kb,
                    "blob_kb": blob_kb,
                    "blob_bytes": blob_bytes,
                    "warn_kb": warn_kb,
                    "err_kb": err_kb,
                    "status": member_status,
                }
            )

        measured.sort(key=lambda x: (-float(x["kb"]), -int(x["items"]), str(x["group_name"]), str(x["bot_name"])))
        used_fids: set[str] = set()

        # Freeze preflight: Orca writes a removed member's turn items into its group messages
        # (frozenItems). Project what that does to the room's Mobile first screen before ever
        # advising "remove and re-add", summed per room because users follow every step.
        room_plans: dict[tuple[str, str], dict[str, Any]] = {}
        flagged = [m for m in measured if m["status"] != "ok"]
        if flagged:
            loaded_rooms = None
            try:
                loaded_rooms = _load_group_rooms(orch_conn)
            except sqlite3.Error:
                loaded_rooms = None
            if loaded_rooms is not None:
                _names, rooms = loaded_rooms
                for m in flagged:
                    rk = (m["group_id"], m["thread_id"] or "")
                    msgs = rooms.get(rk, [])
                    plan = room_plans.get(rk)
                    if plan is None:
                        st = _room_page_stats(msgs)
                        plan = {
                            "firstBytes": st["firstBytes"],
                            "existingOverflow": (
                                st["firstBytes"] >= GROUP_FROZEN_MOBILE_LAST40_ERR_KB * 1024
                                and st["firstFrozenBytes"] >= GROUP_FROZEN_MOBILE_LAST40_MIN_FROZEN_KB * 1024
                            ),
                            "extraBytes": 0,
                        }
                        room_plans[rk] = plan
                    sid = m["session_id"]
                    ops_all = [op for msg in msgs for (t_sid, op) in msg["turns"] if t_sid == sid]
                    ops_first = [
                        op for msg in msgs[-GROUP_ROOM_PAGE_SIZE:] for (t_sid, op) in msg["turns"] if t_sid == sid
                    ]
                    try:
                        plan["extraBytes"] += _estimate_member_freeze_bytes(
                            s_conn,
                            journal_cols,
                            sid,
                            ops_all,
                            ops_first,
                            int(m["bytes"]) + int(m.get("blob_bytes") or 0),
                        )
                    except sqlite3.Error:
                        plan["extraBytes"] += int((int(m["bytes"]) + int(m.get("blob_bytes") or 0)) * GROUP_FREEZE_EXPANSION)
                for plan in room_plans.values():
                    first_kb = round(plan["firstBytes"] / 1024.0, 1)
                    proj_kb = round((plan["firstBytes"] + plan["extraBytes"]) / 1024.0, 1)
                    plan["firstKb"] = first_kb
                    plan["projectedKb"] = proj_kb
                    plan["state"] = (
                        "unsafe"
                        if plan["existingOverflow"] or proj_kb >= GROUP_FREEZE_SAFE_LAST40_KB
                        else "safe"
                    )

        # In-group schedule cross-scan (read-only): enabled automations whose run location is a
        # bot-group-member-* session of an audited group are "in-group schedules" — dark mines.
        # Deleting the old group breaks them, and rebinding alone regrows the bloat after 7 days.
        room_members: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for m in measured:
            room_members.setdefault((m["group_id"], m["thread_id"] or ""), []).append(m)

        auto_by_session: dict[str, list[dict[str, Any]]] = {}
        try:
            ok_al, al_res, _al_err = _run_orca_json(paths, ["automations", "list", "--json"], timeout=10)
        except Exception:
            ok_al, al_res = False, None
        if ok_al and isinstance(al_res, dict):
            for auto in al_res.get("automations") or []:
                if not isinstance(auto, dict) or not auto.get("enabled"):
                    continue
                bot_cfg = auto.get("bot") if isinstance(auto.get("bot"), dict) else {}
                runs_in = str(bot_cfg.get("runsIn") or "").strip().lower()
                if runs_in and runs_in != "chat" and not runs_in.startswith("chat:"):
                    continue
                chat_cfg = bot_cfg.get("chat") if isinstance(bot_cfg.get("chat"), dict) else {}
                auto_sid = str(chat_cfg.get("sessionId") or "").strip()
                if not auto_sid.startswith("bot-group-member-"):
                    continue
                aid = str(auto.get("id") or "").strip()
                if not aid:
                    continue
                auto_by_session.setdefault(auto_sid, []).append(
                    {"id": aid, "shortId": aid[:8], "name": redact_text(str(auto.get("name") or aid[:8]))}
                )

        # Per-member telemetry rows keep the fine-grained data; only the card view aggregates.
        for m in measured:
            safe_gname = redact_text(m["group_name"])
            safe_bname = redact_text(m["bot_name"])
            safe_tname = redact_text(m["thread_name"]) if m["thread_name"] else None
            sid_short = _short_group_session_id(m["session_id"])
            if m["items"] > 0 or m["kb"] > 0:
                group_chats.append(
                    {
                        "groupId": m["group_id"],
                        "groupName": safe_gname,
                        "botId": m["bot_id"],
                        "botName": safe_bname,
                        "agent": m["agent"],
                        "sessionId": sid_short,
                        "scope": "thread" if m["thread_id"] else "group",
                        "threadName": safe_tname,
                        "items": m["items"],
                        "kb": m["kb"],
                        "blobKb": m["blob_kb"],
                        "blobPct": _blob_pct(m["bytes"], m["blob_bytes"]),
                        "warnKb": m["warn_kb"],
                        "errKb": m["err_kb"],
                        "status": m["status"],
                    }
                )

        # One high-density card per room (group or thread): aggregate the flagged members, keep a
        # single red "do not remove" instruction on top, and carry the in-group schedule dark-mine
        # note plus the group-swap copy list.
        room_order = sorted(
            room_members.items(),
            key=lambda kv: (
                0 if any(x["status"] == "error" for x in kv[1]) else 1,
                -max(float(x["kb"]) for x in kv[1]),
                str(kv[1][0]["group_name"]),
            ),
        )
        for (gid, tid), room_ms in room_order:
            flagged = [m for m in room_ms if m["status"] != "ok"]
            if not flagged:
                continue
            err_ms = [m for m in flagged if m["status"] == "error"]
            warn_ms = [m for m in flagged if m["status"] != "error"]
            worst = max(flagged, key=lambda m: (float(m["kb"]), int(m["items"])))
            plan = room_plans.get((gid, tid), {"state": "unknown"})
            plan_state = plan["state"]

            autos: list[dict[str, Any]] = []
            seen_auto_ids: set[str] = set()
            for m in room_ms:
                for a in auto_by_session.get(m["session_id"], []):
                    if a["id"] in seen_auto_ids:
                        continue
                    seen_auto_ids.add(a["id"])
                    autos.append(a)
            autos.sort(key=lambda a: (str(a["name"]), str(a["id"])))

            first = room_ms[0]
            safe_gname = redact_text(first["group_name"])
            safe_tname = redact_text(first["thread_name"]) if first["thread_name"] else None
            scope_zh = f"群聊「{safe_gname}」子话题「{safe_tname}」" if safe_tname else f"群聊「{safe_gname}」"
            scope_en = f'Group "{safe_gname}" thread "{safe_tname}"' if safe_tname else f'Group "{safe_gname}"'

            short_gid = (
                _sanitize_slug(gid[:8])
                or hashlib.sha256(first["group_name"].encode("utf-8")).hexdigest()[:8]
            )
            if tid:
                short_tid = (
                    _sanitize_slug(tid[:8])
                    or hashlib.sha256((first["thread_name"] or "").encode("utf-8")).hexdigest()[:6]
                )
                fid = f"group-chat-bloat-{short_gid}-t{short_tid}"
            else:
                fid = f"group-chat-bloat-{short_gid}"
            if fid in used_fids:
                suffix = (
                    _sanitize_slug(gid[-6:])
                    or hashlib.sha256(gid.encode("utf-8")).hexdigest()[:6]
                )
                fid = f"{fid}-{suffix}"
            used_fids.add(fid)

            seat_parts_zh = ([f"严重 {len(err_ms)} 席"] if err_ms else []) + ([f"偏高 {len(warn_ms)} 席"] if warn_ms else [])
            seat_parts_en = ([f"{len(err_ms)} critical"] if err_ms else []) + ([f"{len(warn_ms)} high"] if warn_ms else [])
            seats_zh = " · ".join(seat_parts_zh)
            seats_en = " · ".join(seat_parts_en)

            member_lines_zh: list[str] = []
            member_lines_en: list[str] = []
            member_rows: list[dict[str, Any]] = []
            for m in sorted(flagged, key=lambda x: (-float(x["kb"]), str(x["bot_name"]))):
                safe_bname = redact_text(m["bot_name"])
                sid_short = _short_group_session_id(m["session_id"])
                blob_pct = _blob_pct(m["bytes"], m["blob_bytes"])
                if blob_pct > 0:
                    blob_note_zh = f"，工具占 {blob_pct}%"
                    blob_note_en = f", tools {blob_pct}%"
                elif m["blob_kb"] > 0:
                    blob_note_zh = f"，工具 {_fmt_group_size_kb(m['blob_kb'])}"
                    blob_note_en = f", tools {_fmt_group_size_kb(m['blob_kb'])}"
                else:
                    blob_note_zh = ""
                    blob_note_en = ""
                tag_zh = "严重" if m["status"] == "error" else "偏高"
                tag_en = "critical" if m["status"] == "error" else "high"
                member_lines_zh.append(
                    f"{safe_bname}（{m['agent']}）{tag_zh} {_fmt_group_size_kb(m['kb'])} / {m['items']} 条"
                    f"{blob_note_zh}（阈值 {_fmt_group_size_kb(m['warn_kb'])}/{_fmt_group_size_kb(m['err_kb'])}）"
                    f" · session={sid_short}"
                )
                member_lines_en.append(
                    f"{safe_bname} ({m['agent']}) {tag_en} {_fmt_group_size_kb(m['kb'])} / {m['items']} items"
                    f"{blob_note_en} (limit {_fmt_group_size_kb(m['warn_kb'])}/{_fmt_group_size_kb(m['err_kb'])})"
                    f" · session={sid_short}"
                )
                member_rows.append(
                    {
                        "botName": safe_bname,
                        "agent": m["agent"],
                        "sessionId": sid_short,
                        "status": m["status"],
                        "kb": m["kb"],
                        "items": m["items"],
                        "blobKb": m["blob_kb"],
                        "blobPct": blob_pct,
                        "warnKb": m["warn_kb"],
                        "errKb": m["err_kb"],
                    }
                )

            if autos:
                auto_names_zh = "、".join(f"{a['name']}（{a['shortId']}）" for a in autos)
                auto_note_zh = (
                    f"群内定时 {len(autos)} 条：{auto_names_zh} —— 直接删旧群会断流；"
                    f"只改绑新群 7 天后仍会复发，需先迁移运行位置。"
                )
                auto_names_en = ", ".join(f'{a["name"]} ({a["shortId"]})' for a in autos)
                if len(autos) == 1:
                    auto_note_en = (
                        f"1 in-group schedule: {auto_names_en} — deleting the old group breaks it, "
                        f"and rebinding alone regrows the bloat after 7 days; move its run location first."
                    )
                else:
                    auto_note_en = (
                        f"{len(autos)} in-group schedules: {auto_names_en} — deleting the old group breaks them, "
                        f"and rebinding alone regrows the bloat after 7 days; move their run locations first."
                    )
            else:
                auto_note_zh = "0 群内定时 · 成员直接在群座位执行重工具堆积。"
                auto_note_en = "0 in-group schedules · members pile heavy tool work directly in the group seats."

            base_zh = "；".join(member_lines_zh)
            base_en = "; ".join(member_lines_en)
            flagged_names_zh = "、".join(sorted({redact_text(m["bot_name"]) for m in flagged}))
            flagged_names_en = ", ".join(sorted({redact_text(m["bot_name"]) for m in flagged}))
            move_cmd_lines = [f"orca automations edit {a['id']} --runs-in new" for a in autos]
            if len(autos) == 1:
                move_step_zh = f"迁走群内定时：{move_cmd_lines[0]}"
                move_step_en = f"Move in-group schedule: {move_cmd_lines[0]}"
            elif autos:
                move_step_zh = "迁走群内定时：" + "；".join(
                    f"{a['shortId']}：orca automations edit {a['id']} --runs-in new" for a in autos
                )
                move_step_en = "Move in-group schedules: " + "; ".join(
                    f'{a["shortId"]}: orca automations edit {a["id"]} --runs-in new' for a in autos
                )
            reset_zh = (
                "移出群聊再重新加回（若为群默认回复人则重新选回），"
                "即可在完整保留群历史消息的前提下刷新为 0 KB 新会话；高负载任务请改走独立 worker 或 --chat new。"
            )
            reset_en = (
                "Remove the bot(s) from the group in Group Settings and add them back "
                "(re-select if one is the default replier) to reset its session to 0 KB "
                "while preserving full group history; route heavy tasks to an isolated worker or --chat new."
            )

            if plan_state == "unsafe":
                cur_kb = plan["firstKb"]
                proj_kb = plan["projectedKb"]
                if plan.get("existingOverflow"):
                    why_zh = f"群里已有冻结快照撑满手机首屏（{_fmt_group_size_kb(cur_kb)}），再移出会继续叠加"
                    why_en = (
                        f"frozen snapshots already fill the Mobile first screen ({_fmt_group_size_kb(cur_kb)}); "
                        f"removing more adds to them"
                    )
                    why_en_cap = (
                        f"Frozen snapshots already fill the Mobile first screen ({_fmt_group_size_kb(cur_kb)}); "
                        f"removing more adds to them"
                    )
                else:
                    why_zh = (
                        f"移出会冻结成员的工具记录进群消息，预估手机首屏从 {_fmt_group_size_kb(cur_kb)} 涨到约 {_fmt_group_size_kb(proj_kb)}"
                    )
                    why_en = (
                        f"removal freezes members' tool records into group messages: Mobile first screen "
                        f"{_fmt_group_size_kb(cur_kb)} → about {_fmt_group_size_kb(proj_kb)}"
                    )
                    why_en_cap = (
                        f"Removal freezes members' tool records into group messages: Mobile first screen "
                        f"{_fmt_group_size_kb(cur_kb)} → about {_fmt_group_size_kb(proj_kb)}"
                    )
                path_zh = (
                    "先迁走群内定时 → 建新群拉同批 Bot → 整组删旧群。"
                    if autos
                    else "建新群拉同批 Bot → 新群验证正常 → 整组删旧群。"
                )
                path_en = (
                    "move in-group schedules first → create a new group with the same bots → delete the old group as a whole."
                    if autos
                    else "create a new group with the same bots → verify replies → delete the old group as a whole."
                )
                ban_zh = (
                    f"别移出单个 Bot：{why_zh}（手机端上限约 {_fmt_group_size_kb(GROUP_FROZEN_MOBILE_LAST40_ERR_KB)}）。"
                    f"正确做法：{path_zh}"
                )
                ban_en = (
                    f"Do not remove a single bot: {why_en} (Mobile limit ~"
                    f"{_fmt_group_size_kb(GROUP_FROZEN_MOBILE_LAST40_ERR_KB)}). Safe path: {path_en}"
                )
                hint = tr(lang, ban_zh, ban_en)
                steps = [
                    tr(
                        lang,
                        f"{scope_zh}：别移出超标成员（{seats_zh}；预估首屏会涨到 {_fmt_group_size_kb(proj_kb)}）",
                        f'{scope_en}: do not remove the bloated members ({seats_en}; screen would grow to {_fmt_group_size_kb(proj_kb)})',
                    ),
                ]
                if autos:
                    steps.append(tr(lang, move_step_zh, move_step_en))
                steps.extend(
                    [
                        tr(
                            lang,
                            f"新建群组替代「{safe_gname}」拉同批 Bot",
                            f'Create a new group to replace "{safe_gname}" with the same bots',
                        ),
                        tr(
                            lang,
                            "新群验证收发正常、群内定时已迁到新位置后，整组删除旧群（冻结快照随旧群消失）"
                            if autos
                            else "新群验证收发正常后，整组删除旧群（冻结快照随旧群消失）",
                            "Verify the new group (replies & migrated schedules), then delete the old group as a whole"
                            if autos
                            else "Verify replies in the new group, then delete the old group as a whole",
                        ),
                    ]
                )
                evidence = tr(lang, f"{scope_zh}：{base_zh}。{why_zh}。{auto_note_zh}",
                              f'{scope_en}: {base_en}. {why_en_cap}. {auto_note_en}')
                group_key_base = "group-chat-bloat-freeze-risk"
                group_title = tr(
                    lang,
                    "Bot 群聊会话过大（别移出，会撑爆手机端）",
                    "Bot group sessions too large (removing them would break Mobile)",
                )
            elif plan_state == "safe":
                proj_kb = plan["projectedKb"]
                hint = tr(
                    lang,
                    f"可安全移出超标成员再加回（预估首屏 {_fmt_group_size_kb(proj_kb)}，低于安全线）；高负载任务改走独立 worker 或 --chat new。",
                    f"Removing and re-adding the bloated members is safe here (projected first screen about "
                    f"{_fmt_group_size_kb(proj_kb)}); route heavy tasks to an isolated worker or --chat new.",
                )
                steps = [
                    tr(
                        lang,
                        f"{scope_zh}：移出「{flagged_names_zh}」再加回（预估首屏 {_fmt_group_size_kb(proj_kb)}，安全）",
                        f'{scope_en}: remove "{flagged_names_en}" and add them back (~{_fmt_group_size_kb(proj_kb)} screen, safe)',
                    ),
                ]
                if autos:
                    steps.append(tr(lang, move_step_zh, move_step_en))
                steps.append(
                    tr(lang, "常用手机端建议改建新群并整组替换", "For Mobile, prefer replacing the whole group with a new one")
                )
                evidence = tr(
                    lang,
                    f"{scope_zh}：{base_zh}。{reset_zh}已预估移出后手机首屏约 {_fmt_group_size_kb(proj_kb)}，低于安全线。{auto_note_zh}",
                    f'{scope_en}: {base_en}. {reset_en} Projected Mobile first screen after removal: about '
                    f'{_fmt_group_size_kb(proj_kb)} (safe). {auto_note_en}',
                )
                group_key_base = "group-chat-bloat"
                group_title = tr(lang, "Bot 群聊会话过大", "Bot group sessions too large")
            else:
                hint = tr(
                    lang,
                    "群设置 → 移出再加回（常用手机端建议新建群组）",
                    "Group Settings → remove & re-add (or new group for Mobile)",
                )
                steps = [
                    tr(
                        lang,
                        f"{scope_zh}：移出「{flagged_names_zh}」再加回（常用手机端建议新建群组）",
                        f'{scope_en}: remove "{flagged_names_en}" and add them back (or create a new group for Mobile)',
                    ),
                ]
                if autos:
                    steps.append(tr(lang, move_step_zh, move_step_en))
                evidence = tr(lang, f"{scope_zh}：{base_zh}。{reset_zh}{auto_note_zh}",
                              f'{scope_en}: {base_en}. {reset_en} {auto_note_en}')
                group_key_base = "group-chat-bloat"
                group_title = tr(lang, "Bot 群聊会话过大", "Bot group sessions too large")

            member_names_list = sorted({redact_text(m["bot_name"]) for m in room_ms})
            member_names_zh = "、".join(member_names_list)
            member_names_en = ", ".join(member_names_list)
            room_tag_zh = f"{safe_gname} / {safe_tname}" if safe_tname else safe_gname
            room_tag_en = f"{safe_gname} / {safe_tname}" if safe_tname else safe_gname
            bot_word_en = "bot" if len(member_names_list) == 1 else "bots"
            swap_lines_zh = [f"【{room_tag_zh}】新建群拉 {len(member_names_list)} 人：{member_names_zh}"]
            swap_lines_en = [f"[{room_tag_en}] New group ({len(member_names_list)} {bot_word_en}): {member_names_en}"]
            if autos:
                swap_lines_zh.append(f"需先迁定时（{len(autos)}）：")
                swap_lines_en.append(
                    f"Move schedule first ({len(autos)}):"
                    if len(autos) == 1
                    else f"Move schedules first ({len(autos)}):"
                )
                for a in autos:
                    swap_lines_zh.append(f"  · {a['name']}（{a['shortId']}）→ orca automations edit {a['id']} --runs-in new")
                    swap_lines_en.append(f'  · {a["name"]} ({a["shortId"]}) → orca automations edit {a["id"]} --runs-in new')
            swap_text = "\n".join(swap_lines_zh if lang != "en" else swap_lines_en)
            copy_commands: list[dict[str, Any]] = [
                {
                    "id": f"{fid}:swap-list",
                    "label": tr(lang, "复制拉人名单", "Copy member list"),
                    "text": swap_text,
                }
            ]
            if len(autos) >= 2:
                copy_commands.append(
                    {
                        "id": f"{fid}:move-schedules",
                        "label": tr(lang, "复制全部迁移定时命令", "Copy all schedule move commands"),
                        "text": "\n".join(move_cmd_lines),
                    }
                )

            fix_action: str | None = None
            fix_label: str | None = None
            if len(autos) == 1:
                fix_action = f"move_automation_runs_in:{autos[0]['id']}"
                fix_label = tr(lang, "迁走群内定时", "Move schedule off this group")

            findings.append(
                {
                    "id": fid,
                    "dimension": "home_chat_bloat",
                    "severity": "error" if err_ms else "warning",
                    "title": tr(
                        lang,
                        f"{scope_zh}成员会话膨胀 · {seats_zh}",
                        f"{scope_en} member sessions too large · {seats_en}",
                    ),
                    "evidence": evidence,
                    "fixable": fix_action is not None,
                    "fixAction": fix_action,
                    "fixLabel": fix_label,
                    "groupKey": f"{group_key_base}:{fid}",
                    "groupTitle": group_title,
                    "summary": tr(
                        lang,
                        f"{safe_gname}" + (f" / {safe_tname}" if safe_tname else "") + f" · {seats_zh}",
                        f"{safe_gname}" + (f" / {safe_tname}" if safe_tname else "") + f" · {seats_en}",
                    ),
                    "hint": hint,
                    "steps": steps,
                    "metric": {
                        "currentKb": worst["kb"],
                        "limitKb": worst["err_kb"] if worst["status"] == "error" else worst["warn_kb"],
                    },
                    "freezeCheck": {
                        "state": plan_state,
                        "firstKb": plan.get("firstKb"),
                        "projectedKb": plan.get("projectedKb"),
                    },
                    "groupBloat": {
                        "groupName": safe_gname,
                        "scope": "thread" if tid else "group",
                        "threadName": safe_tname,
                        "flaggedCount": len(flagged),
                        "totalMembers": len(room_ms),
                        "memberNames": member_names_list,
                        "errorCount": len(err_ms),
                        "warningCount": len(warn_ms),
                        "firstKb": plan.get("firstKb"),
                        "projectedKb": plan.get("projectedKb"),
                        "existingOverflow": bool(plan.get("existingOverflow")),
                        "members": member_rows,
                        "automations": autos,
                    },
                    "copyCommands": copy_commands,
                }
            )

        active_count = len(measured)
        details.append(
            tr(
                lang,
                f"现役群成员会话: 已巡检 {active_count} 个（最大 {_fmt_group_size_kb(max_kb)}，群告警 {len(findings)} 项）",
                f"Active group member sessions: audited {active_count} (max {_fmt_group_size_kb(max_kb)}, {len(findings)} group alert(s))",
            )
        )
        detail_rows = [m for m in measured if m["status"] != "ok"]
        if not detail_rows:
            detail_rows = [m for m in measured if m["items"] > 0 or m["kb"] > 0][:3]
        for m in detail_rows:
            safe_gname = redact_text(m["group_name"])
            safe_bname = redact_text(m["bot_name"])
            safe_tname = redact_text(m["thread_name"]) if m["thread_name"] else None
            scope_zh = f"群聊「{safe_gname}」子话题「{safe_tname}」" if safe_tname else f"群聊「{safe_gname}」"
            scope_en = f'Group "{safe_gname}" thread "{safe_tname}"' if safe_tname else f'Group "{safe_gname}"'
            blob_pct = _blob_pct(m["bytes"], m["blob_bytes"])
            blob_suffix = f", tools {blob_pct}%" if blob_pct > 0 else (
                f", blob {_fmt_group_size_kb(m['blob_kb'])}" if m["blob_kb"] > 0 else ""
            )
            details.append(
                tr(
                    lang,
                    f"  ↳ {scope_zh}{safe_bname} ({m['agent']}): {m['items']} 条 / {_fmt_group_size_kb(m['kb'])}{blob_suffix}"
                    f" (上限 {_fmt_group_size_kb(m['warn_kb'])}/{_fmt_group_size_kb(m['err_kb'])})",
                    f"  ↳ {scope_en} {safe_bname} ({m['agent']}): {m['items']} items / {_fmt_group_size_kb(m['kb'])}{blob_suffix}"
                    f" (limit {_fmt_group_size_kb(m['warn_kb'])}/{_fmt_group_size_kb(m['err_kb'])})",
                )
            )
    except sqlite3.Error:
        return [], [], [], 0, 0.0
    finally:
        orch_conn.close()

    return findings, details, group_chats, len(active_entries), max_kb


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PRIVATE_LABEL_RE = re.compile(
    r"(token|bearer|sk-|api[_-]?key|authProvenance|storage_state|[/\\]Users[/\\])",
    re.IGNORECASE,
)
_MODEL_LABELS = {
    "gemini-pro-orchestrator": "Orchestrator (Carbon)",
    "gemini-pro-orchestrator-neon": "Orchestrator (Neon)",
    "gemini-pro-orchestrator-argon": "Orchestrator (Argon)",
}
_HEAVY_CARBON_MODELS = {
    "gemini-pro-orchestrator",
    "gemini-4-carbon",
    "gemini-4-carbon-high",
    "gemini-4-carbon-medium",
}
_EXTREME_EFFORTS = {"max", "ultra", "xhigh"}
_UNPINNED_AGENTS = {"grok", "codex", "claude"}
_EFFORT_OVERKILL_AGENTS = {"opencode", "pi"}
_LAYER_REASONS = {
    "deprecated_argon": ("Argon 已退出，建议改钉 Neon", "Argon is retired; pin Neon instead"),
    "high_freq_heavy_carbon": (
        "高频 Antigravity 仍使用 Carbon 重模型",
        "High-frequency Antigravity is still on a heavy Carbon model",
    ),
    "extreme_effort_overkill": (
        "轮次偏高或本地引擎不宜使用极高 effort",
        "Extreme effort is costly at this turn rate",
    ),
    "unlocked_model": ("该引擎未钉住启动模型", "This agent has no pinned launch model"),
    "home_model_drift": ("主会话模型已偏离启动配置", "Home session model drifted from launch config"),
}
_SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")


def _nonneg_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _public_label(value: Any, limit: int = 40) -> str:
    """Keep a short provider/plan label. Drop emails, paths, and secrets."""
    text = str(value or "").strip()
    if not text or len(text) > 80:
        return ""
    if _EMAIL_RE.search(text) or _PRIVATE_LABEL_RE.search(text):
        return ""
    # Home directories can also live outside the standard user folders.
    home = Path.home()
    if home != home.parent and str(home).casefold() in text.casefold():
        return ""
    if any(ch in text for ch in ("\n", "\r", "\x00")):
        return ""
    return text[:limit]


def _usage_pct(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num < 0 or num > 1000:
        return None
    return round(num, 2)


def _concrete_model(raw: str) -> str:
    """Last concrete model id from a raw launch string or a JSON provider/model array."""
    text = str(raw or "").strip()
    if len(text) >= 2 and text[0] == "[" and text[-1] == "]":
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            for item in reversed(parsed):
                if isinstance(item, str) and item.strip():
                    return item.strip()
    return text


def _model_label(raw: str) -> str:
    concrete = _concrete_model(raw)
    if not concrete:
        return ""
    mapped = _MODEL_LABELS.get(concrete)
    if mapped:
        return mapped
    lowered = concrete.lower()
    stem = concrete.rstrip("/").split("/")[-1] or concrete
    if "qwen4" in lowered and "35b" in lowered:
        return "Qwen4-35B-mtp" if "mtp" in lowered else stem[:24]
    return stem[:24]


def _read_launch_model(bot: dict[str, Any]) -> str:
    launch = bot.get("launch") if isinstance(bot.get("launch"), dict) else {}
    options = launch.get("options") if isinstance(launch.get("options"), dict) else {}
    for raw in (options.get("model"), launch.get("model"), bot.get("model")):
        if raw is None or raw == "":
            continue
        if isinstance(raw, list):
            return json.dumps(raw, ensure_ascii=False, separators=(",", ":"))
        text = str(raw).strip()
        if text:
            return text
    return ""


def _read_launch_effort(bot: dict[str, Any]) -> str:
    launch = bot.get("launch") if isinstance(bot.get("launch"), dict) else {}
    options = launch.get("options") if isinstance(launch.get("options"), dict) else {}
    return str(options.get("effort") or "")


def _record_option(rec: dict[str, Any] | None, key: str) -> str:
    if not isinstance(rec, dict):
        return ""
    options = rec.get("options")
    if not isinstance(options, dict):
        return ""
    raw = options.get(key)
    if raw is None or raw == "":
        return ""
    if isinstance(raw, list):
        return json.dumps(raw, ensure_ascii=False, separators=(",", ":"))
    return str(raw).strip()


def _parse_turn_context_usage(payload: Any) -> tuple[int, str]:
    """Read body.contextUsage.used only. Message text is never returned."""
    if isinstance(payload, bytes):
        try:
            payload = payload.decode("utf-8")
        except UnicodeDecodeError:
            return 0, "none"
    if not isinstance(payload, str) or not payload.strip():
        return 0, "none"
    try:
        data = json.loads(payload)
    except ValueError:
        return 0, "none"
    if not isinstance(data, dict):
        return 0, "none"
    body = data.get("body")
    if not isinstance(body, dict):
        return 0, "none"
    ctx = body.get("contextUsage")
    if not isinstance(ctx, dict):
        return 0, "none"
    used = ctx.get("used")
    if not isinstance(used, dict):
        return 0, "none"
    kind = str(used.get("kind") or "").strip().lower()
    if kind == "report":
        return _nonneg_int(used.get("usedTokens")), "report"
    if kind == "estimate":
        usage = used.get("usage") if isinstance(used.get("usage"), dict) else {}
        return _nonneg_int(usage.get("inputTokens")) + _nonneg_int(usage.get("outputTokens")), "estimate"
    return 0, "none"


def _token_report_kind(turns: int, tokens: int, saw_report: bool, saw_estimate: bool) -> str:
    if turns <= 0:
        return "idle"
    if tokens <= 0:
        return "turns_only"
    if saw_report:
        return "reported"
    if saw_estimate:
        return "estimated"
    return "reported"


def _load_agent_session_records(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    try:
        cols = _sqlite_table_columns(conn, "agent_session_records")
        if "session_id" not in cols or "record_json" not in cols:
            return {}
        rows = conn.execute("SELECT session_id, record_json FROM agent_session_records").fetchall()
    except sqlite3.Error:
        return {}
    found: dict[str, dict[str, Any]] = {}
    for sid, raw in rows:
        if isinstance(raw, bytes):
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
        if not isinstance(raw, str):
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("sessionId", sid) == sid:
            found[str(sid)] = rec
    return found


def _load_turn_usage_24h(conn: sqlite3.Connection, now_ms: int) -> dict[str, dict[str, Any]]:
    """Per-session 24h turn counts. Missing turn_completed_at yields an empty map."""
    cols = _sqlite_table_columns(conn, "journal_items")
    if "turn_completed_at" not in cols or "kind" not in cols or "session_id" not in cols:
        return {}
    payload_expr = "payload_json" if "payload_json" in cols else "''"
    cutoff = int(now_ms) - 86_400_000
    try:
        rows = conn.execute(
            f"SELECT session_id, {payload_expr} FROM journal_items WHERE kind = 'turn' AND turn_completed_at >= ?",
            (cutoff,),
        ).fetchall()
    except sqlite3.Error:
        return {}
    usage: dict[str, dict[str, Any]] = {}
    for sid, payload in rows:
        key = str(sid or "").strip()
        if not key:
            continue
        tokens, kind = _parse_turn_context_usage(payload)
        bucket = usage.get(key)
        if bucket is None:
            bucket = {"turns": 0, "tokens": 0, "peak": 0, "saw_report": False, "saw_estimate": False}
            usage[key] = bucket
        bucket["turns"] += 1
        bucket["tokens"] += tokens
        if tokens > int(bucket["peak"]):
            bucket["peak"] = tokens
        if kind == "report":
            bucket["saw_report"] = True
        elif kind == "estimate":
            bucket["saw_estimate"] = True
    return usage


def _walk_match_text(value: Any, parts: list[str]) -> None:
    if isinstance(value, str):
        parts.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _walk_match_text(item, parts)
    elif isinstance(value, list):
        for item in value:
            _walk_match_text(item, parts)


def _session_match_text(rec: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("location", "lastRunPlacement", "instructionsKey"):
        if key in rec:
            _walk_match_text(rec.get(key), parts)
    return "\n".join(parts)


def _normalize_workspace_id(value: Any) -> str:
    """Compare bare workspace ids with session ids stored as ``folder:<uuid>``."""
    text = str(value or "").strip()
    if text.startswith("folder:"):
        text = text[7:].strip()
    return text


def _session_workspace_ids(rec: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for key in ("location", "lastRunPlacement"):
        blob = rec.get(key)
        if isinstance(blob, dict):
            ws = _normalize_workspace_id(blob.get("workspaceId"))
            if ws:
                found.add(ws)
    return found


def _haystack_has_bot_id(bid: str, haystack: str) -> bool:
    """Match a bot id on identifier boundaries so `orca` does not claim `orca-doctor`."""
    if len(bid) < 4:
        return False
    return re.search(rf"(?<![A-Za-z0-9_-]){re.escape(bid)}(?![A-Za-z0-9_-])", haystack) is not None


def _haystack_has_bot_folder(folder: str, haystack: str) -> bool:
    """Match `/.orca/bots/<folder>` on a path segment, for both slash styles."""
    if not folder:
        return False
    tail = "(?:[/\\\\\\n\\r\"'\\s]|$)"
    pattern = rf"[/\\]\.orca[/\\]bots[/\\]{re.escape(folder)}{tail}"
    return re.search(pattern, haystack) is not None


def _attribute_bot_sessions(
    bots: list[dict[str, Any]],
    records: dict[str, dict[str, Any]],
) -> dict[str, int]:
    """Map session id -> bot index. Home id, then path/id, then workspace id."""
    owner: dict[str, int] = {}
    for index, bot in enumerate(bots):
        sid = str(bot.get("chatSessionId") or "").strip()
        if sid and sid not in owner:
            owner[sid] = index
    for sid, rec in records.items():
        if sid in owner or not isinstance(rec, dict):
            continue
        haystack = _session_match_text(rec)
        if not haystack:
            continue
        for index, bot in enumerate(bots):
            bid = str(bot.get("id") or "").strip()
            folder = str(bot.get("folder") or "").strip()
            if _haystack_has_bot_id(bid, haystack) or _haystack_has_bot_folder(folder, haystack):
                owner[sid] = index
                break
    for sid, rec in records.items():
        if sid in owner or not isinstance(rec, dict):
            continue
        workspaces = _session_workspace_ids(rec)
        if not workspaces:
            continue
        for index, bot in enumerate(bots):
            folder_ws = _normalize_workspace_id(bot.get("folderWorkspaceId"))
            if folder_ws and folder_ws in workspaces:
                owner[sid] = index
                break
    return owner


def _sum_session_usage(session_ids: list[str], usage: dict[str, dict[str, Any]]) -> dict[str, Any]:
    turns = 0
    tokens = 0
    peak = 0
    saw_report = False
    saw_estimate = False
    for sid in session_ids:
        row = usage.get(sid)
        if not row:
            continue
        turns += int(row["turns"])
        tokens += int(row["tokens"])
        peak = max(peak, int(row["peak"]))
        saw_report = saw_report or bool(row["saw_report"])
        saw_estimate = saw_estimate or bool(row["saw_estimate"])
    return {
        "turns": turns,
        "tokens": tokens,
        "peak": peak,
        "kind": _token_report_kind(turns, tokens, saw_report, saw_estimate),
    }


def _session_provider(rec: dict[str, Any] | None) -> str:
    if not isinstance(rec, dict):
        return "unknown"
    options = rec.get("options") if isinstance(rec.get("options"), dict) else {}
    for source in (options, rec):
        if not isinstance(source, dict):
            continue
        for key in ("provider", "agent"):
            raw = source.get(key)
            if isinstance(raw, str) and raw.strip():
                label = _public_label(raw, 40)
                if label:
                    return label
    return "unknown"


def _shell_single_quote(value: str) -> str:
    """Always emit a single-quoted shell token, including names that need no escapes."""
    quoted = shlex.quote(value)
    if quoted.startswith("'") and quoted.endswith("'"):
        return quoted
    return f"'{quoted}'"


def _model_set_command(name: str, model: str) -> str:
    quoted_model = model if _SAFE_MODEL_RE.fullmatch(model) else shlex.quote(model)
    return f"orca bot set --bot {_shell_single_quote(name)} --model {quoted_model}"


def _effort_set_command(name: str, effort: str = "medium") -> str:
    safe_effort = effort if _SAFE_MODEL_RE.fullmatch(effort) else shlex.quote(effort)
    return f"orca bot set --bot {_shell_single_quote(name)} --effort {safe_effort}"


def _unlocked_model_command(name: str) -> str:
    return f"orca bot set --bot {_shell_single_quote(name)} --model <pinned-model>"


def _layer_mismatch(
    rule_id: str,
    layer: str,
    command: str | None,
    lang: str,
) -> dict[str, Any]:
    zh, en = _LAYER_REASONS[rule_id]
    return {
        "id": rule_id,
        "severity": "warning",
        "layer": layer,
        "reason": en if lang == "en" else zh,
        "suggestedCommand": command,
    }


def _bot_layer_mismatches(
    bot: dict[str, Any],
    *,
    launch_model: str,
    launch_effort: str,
    active_model: str,
    active_effort: str,
    turns: int,
    lang: str,
) -> list[dict[str, Any]]:
    """Five generic fleet heuristics. Never keyed by bot name."""
    name = str(bot.get("name") or bot.get("folder") or bot.get("id") or "bot")
    agent = str(bot.get("agent") or "").strip().lower()
    launch_concrete = _concrete_model(launch_model)
    active_concrete = _concrete_model(active_model)
    effective_model = active_concrete or launch_concrete
    effective_effort = active_effort.strip().lower() or launch_effort.strip().lower()
    found: list[dict[str, Any]] = []
    if "argon" in f"{launch_model}\n{active_model}".lower():
        found.append(
            _layer_mismatch(
                "deprecated_argon",
                "model",
                _model_set_command(name, "gemini-pro-orchestrator-neon"),
                lang,
            )
        )
    if agent == "antigravity" and effective_model in _HEAVY_CARBON_MODELS and turns >= 20:
        found.append(
            _layer_mismatch(
                "high_freq_heavy_carbon",
                "model",
                _model_set_command(name, "gemini-pro-orchestrator-neon"),
                lang,
            )
        )
    if effective_effort in _EXTREME_EFFORTS and (turns >= 15 or agent in _EFFORT_OVERKILL_AGENTS):
        found.append(
            _layer_mismatch("extreme_effort_overkill", "effort", _effort_set_command(name, "medium"), lang)
        )
    if agent in _UNPINNED_AGENTS and not launch_model.strip():
        found.append(_layer_mismatch("unlocked_model", "model", _unlocked_model_command(name), lang))
    if launch_concrete and active_concrete and launch_concrete != active_concrete:
        found.append(
            _layer_mismatch("home_model_drift", "drift", _model_set_command(name, launch_concrete), lang)
        )
    return found


def _bot_layer_payload(
    bot: dict[str, Any],
    home_rec: dict[str, Any] | None,
    stats: dict[str, Any],
    lang: str,
) -> dict[str, Any]:
    launch_model = _read_launch_model(bot)
    launch_effort = _read_launch_effort(bot)
    active_model = _record_option(home_rec, "model")
    active_effort = _record_option(home_rec, "effort")
    display_model = launch_model or active_model
    return {
        "botId": str(bot.get("id") or ""),
        "launchModel": launch_model,
        "modelLabel": _model_label(display_model),
        "launchEffort": launch_effort,
        "activeModel": active_model,
        "activeEffort": active_effort,
        "turns24h": int(stats["turns"]),
        "contextTokens24h": int(stats["tokens"]),
        "peakContextTokens24h": int(stats["peak"]),
        "tokenReportKind": str(stats["kind"]),
        "mismatches": _bot_layer_mismatches(
            bot,
            launch_model=launch_model,
            launch_effort=launch_effort,
            active_model=active_model,
            active_effort=active_effort,
            turns=int(stats["turns"]),
            lang=lang,
        ),
    }


def _unassigned_worker_rollup(
    usage: dict[str, dict[str, Any]],
    owner: dict[str, int],
    records: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for sid, stats in usage.items():
        if sid in owner or int(stats.get("turns") or 0) <= 0:
            continue
        provider = _session_provider(records.get(sid))
        bucket = buckets.get(provider)
        if bucket is None:
            bucket = {"sessions": 0, "turns": 0, "tokens": 0, "saw_report": False, "saw_estimate": False}
            buckets[provider] = bucket
        bucket["sessions"] += 1
        bucket["turns"] += int(stats["turns"])
        bucket["tokens"] += int(stats["tokens"])
        bucket["saw_report"] = bool(bucket["saw_report"]) or bool(stats["saw_report"])
        bucket["saw_estimate"] = bool(bucket["saw_estimate"]) or bool(stats["saw_estimate"])
    rows: list[dict[str, Any]] = []
    for provider, bucket in buckets.items():
        rows.append(
            {
                "provider": provider,
                "sessions24h": int(bucket["sessions"]),
                "turns24h": int(bucket["turns"]),
                "contextTokens24h": int(bucket["tokens"]),
                "tokenReportKind": _token_report_kind(
                    int(bucket["turns"]),
                    int(bucket["tokens"]),
                    bool(bucket["saw_report"]),
                    bool(bucket["saw_estimate"]),
                ),
            }
        )
    rows.sort(key=lambda row: (-int(row["turns24h"]), -int(row["contextTokens24h"]), str(row["provider"])))
    return rows


def _empty_token_ledger() -> dict[str, Any]:
    return {
        "windowHours": 24,
        "totalBotTurns24h": 0,
        "totalBotContextTokens24h": 0,
        "totalWorkerTurns24h": 0,
        "totalWorkerContextTokens24h": 0,
        "mismatchBotCount": 0,
        "mismatchTotalCount": 0,
    }


def _token_ledger_summary(bot_chats: list[dict[str, Any]], unassigned: list[dict[str, Any]]) -> dict[str, Any]:
    bot_turns = 0
    bot_tokens = 0
    mismatch_bots = 0
    mismatch_total = 0
    for chat in bot_chats:
        bot_turns += _nonneg_int(chat.get("turns24h"))
        bot_tokens += _nonneg_int(chat.get("contextTokens24h"))
        found = chat.get("mismatches") or []
        if isinstance(found, list) and found:
            mismatch_bots += 1
            mismatch_total += len(found)
    return {
        "windowHours": 24,
        "totalBotTurns24h": bot_turns,
        "totalBotContextTokens24h": bot_tokens,
        "totalWorkerTurns24h": sum(_nonneg_int(row.get("turns24h")) for row in unassigned),
        "totalWorkerContextTokens24h": sum(_nonneg_int(row.get("contextTokens24h")) for row in unassigned),
        "mismatchBotCount": mismatch_bots,
        "mismatchTotalCount": mismatch_total,
    }


def _layer_mismatch_finding(bot_chats: list[dict[str, Any]], lang: str) -> dict[str, Any] | None:
    rows: list[str] = []
    commands: list[str] = []
    seen: set[str] = set()
    bot_n = 0
    total = 0
    for chat in bot_chats:
        mismatches = chat.get("mismatches") or []
        if not isinstance(mismatches, list) or not mismatches:
            continue
        bot_n += 1
        total += len(mismatches)
        name = str(chat.get("name") or "")
        ids = ",".join(str(item.get("id") or "") for item in mismatches if isinstance(item, dict))
        rows.append(f"{name}: {ids}")
        for item in mismatches:
            if not isinstance(item, dict):
                continue
            cmd = item.get("suggestedCommand")
            if isinstance(cmd, str) and cmd and cmd not in seen:
                seen.add(cmd)
                commands.append(cmd)
    if total <= 0:
        return None
    evidence = "; ".join(rows)
    if len(evidence) > 480:
        evidence = evidence[:477] + "..."
    return {
        "id": "bot-3layer-mismatch",
        "dimension": "home_chat_bloat",
        "severity": "warning",
        "title": tr(
            lang,
            f"3 层配置错配（{total} 项 / {bot_n} 个 Bot）",
            f"3-layer config mismatch ({total} across {bot_n} bots)",
        ),
        "groupKey": "bot-3layer-mismatch",
        "groupTitle": tr(lang, "3 层配置错配", "3-layer config mismatch"),
        "summary": tr(
            lang,
            f"{bot_n} 个 Bot 有 {total} 项 Agent / 模型 / effort 错配",
            f"{total} agent, model, or effort mismatch(es) across {bot_n} bots",
        ),
        "hint": tr(
            lang,
            "复制 orca bot set 命令可钉住模型或 effort",
            "Copy an orca bot set command to pin the model or effort",
        ),
        "evidence": evidence,
        "copyCommands": [
            {
                "id": f"bot-set-{idx}",
                "label": tr(lang, "复制调优命令", "Copy Fix"),
                "text": cmd,
            }
            for idx, cmd in enumerate(commands[:12], start=1)
        ],
        "fixable": False,
        "fixAction": None,
        "fixLabel": None,
    }


def _orca_bin_available(orca_bin: str) -> bool:
    binary = str(orca_bin or "").strip()
    if not binary or binary.startswith("/nonexistent"):
        return False
    if os.path.isabs(binary):
        return os.path.isfile(binary) and os.access(binary, os.X_OK)
    return shutil.which(binary) is not None


def _pool_used_percent(entry: dict[str, Any], bucket: str, flat_key: str) -> float | None:
    """Read usedPercent from a nested window, then a flat percent field."""
    nested = entry.get(bucket)
    if isinstance(nested, dict):
        pct = _usage_pct(nested.get("usedPercent"))
        if pct is not None:
            return pct
    return _usage_pct(entry.get(flat_key))


def _pool_balance_text(entry: dict[str, Any]) -> str:
    """Currency and total only. Never copy account identity from prepaid entries."""
    balance = entry.get("prepaidBalance")
    if not isinstance(balance, dict) or balance.get("available") is not True:
        return ""
    entries = balance.get("entries")
    if not isinstance(entries, list) or not entries:
        return ""
    parts: list[str] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        code = item.get("currencyCode", balance.get("currencyCode"))
        code_text = str(code or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code_text):
            code_text = ""
        total = item.get("total", balance.get("total"))
        if isinstance(total, bool) or not isinstance(total, (int, float)):
            continue
        if isinstance(total, float) and total.is_integer():
            total_text = str(int(total))
        elif isinstance(total, float):
            total_text = f"{total:.2f}".rstrip("0").rstrip(".")
        else:
            total_text = str(total)
        label = f"{code_text} {total_text}".strip()
        if label and label not in parts:
            parts.append(label)
        if len(parts) >= 3:
            break
    return _public_label(" · ".join(parts), 40)


def _pool_active_percent(entry: dict[str, Any], provider: str, session_pct: float | None, weekly_pct: float | None) -> float | None:
    active = _usage_pct(entry.get("activePoolPct"))
    if active is not None or provider.lower() != "antigravity":
        return active
    if session_pct is not None:
        return session_pct
    if weekly_pct is not None:
        return weekly_pct
    buckets = entry.get("buckets")
    if isinstance(buckets, list):
        for bucket in buckets:
            if not isinstance(bucket, dict):
                continue
            pct = _usage_pct(bucket.get("usedPercent"))
            if pct is not None:
                return pct
    return None


def _iter_provider_limit_rows(limits: Any) -> tuple[list[dict[str, Any]], int | None]:
    """Provider dicts only. Control keys and account lists are not providers."""
    rows: list[dict[str, Any]] = []
    account_count: int | None = None
    if isinstance(limits, list):
        for item in limits:
            if isinstance(item, dict) and isinstance(item.get("provider"), str) and item.get("provider").strip():
                rows.append(item)
    elif isinstance(limits, dict):
        accounts = limits.get("antigravityAccounts")
        if isinstance(accounts, list):
            account_count = len(accounts)
        for item in limits.values():
            if not isinstance(item, dict):
                continue
            provider = item.get("provider")
            if isinstance(provider, str) and provider.strip():
                rows.append(item)
    return rows, account_count


def _sanitize_provider_pools(result: Any) -> list[dict[str, Any]]:
    """Copy only pool watermarks. Emails, ids, tokens, and account names are dropped."""
    if not isinstance(result, dict):
        return []
    raw_rows, antigravity_accounts = _iter_provider_limit_rows(result.get("rateLimits"))
    cleaned: list[dict[str, Any]] = []
    for row in raw_rows:
        provider = _public_label(row.get("provider"), 32)
        if not provider:
            continue
        session_pct = _pool_used_percent(row, "session", "sessionUsedPct")
        weekly_pct = _pool_used_percent(row, "weekly", "weeklyUsedPct")
        monthly_pct = _pool_used_percent(row, "monthly", "monthlyUsedPct")
        balance_text = _pool_balance_text(row)
        if provider.lower() == "antigravity" and antigravity_accounts is not None:
            account_count = antigravity_accounts
        else:
            account_count = _nonneg_int(row.get("accountCount"))
        status = _public_label(row.get("status"), 24)
        item = {
            "provider": provider,
            "planType": _public_label(row.get("planType"), 32),
            "sessionUsedPct": session_pct,
            "weeklyUsedPct": weekly_pct,
            "monthlyUsedPct": monthly_pct,
            "accountCount": account_count,
            "activePoolPct": _pool_active_percent(row, provider, session_pct, weekly_pct),
            "status": status,
        }
        if balance_text:
            item["balanceText"] = balance_text
        empty = (
            session_pct is None
            and weekly_pct is None
            and monthly_pct is None
            and not balance_text
            and account_count <= 0
        )
        if status == "unavailable" and empty:
            continue
        cleaned.append(item)
    return cleaned


def _collect_provider_pools(paths: DoctorPaths) -> list[dict[str, Any]]:
    """Best-effort read of orca account rate limits. Never blocks the audit."""
    try:
        if not _orca_bin_available(paths.orca_bin):
            return []
        ok, res, _err = _run_orca_json(paths, ["account", "list", "--json"], timeout=4.5)
        if not ok:
            return []
        return _sanitize_provider_pools(res)
    except Exception:
        return []


def _agy_home_without_turns(
    conn: sqlite3.Connection, cols: set[str], sid: str, rec: dict[str, Any], cid: str,
) -> bool:
    """An ACP Home can have a journal and a handle before any native turn is recorded."""
    if ("lastTurn" in rec or "providerConversationTitle" in rec
            or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", cid)):
        return False
    chain = rec.get("providerHandleChain")
    if not isinstance(chain, list) or not chain:
        return False
    for link in chain:
        handle = link.get("handle") if isinstance(link, dict) else None
        if (not isinstance(handle, dict) or handle.get("transport") != "acp"
                or handle.get("agent") != "antigravity" or handle.get("nativeId") != cid):
            return False
    if not {"turn_id", "provider_turn_id", "turn_completed_at", "turn_marker", "live_work"} <= cols:
        return False
    row = conn.execute(
        """SELECT count(*), count(turn_id), count(provider_turn_id), count(turn_completed_at),
                  sum(CASE WHEN turn_marker=0 AND live_work=0 THEN 0 ELSE 1 END)
           FROM journal_items WHERE session_id=?""", (sid,),
    ).fetchone()
    return row[0] > 0 and row[1:] == (0, 0, 0, 0)


def _index_agy_conversation_db_bytes(
    paths: DoctorPaths, native_ids: set[str], *, journal_only: frozenset[str] = frozenset(),
) -> tuple[dict[str, int], bool]:
    """Sample logical DB+WAL bytes for known AGY IDs, without reading file contents."""
    sizes: dict[str, int] = {}
    names = sorted(cid for cid in native_ids
                   if _SAFE_SESSION_ID_RE.fullmatch(cid) and ":" not in cid and ".." not in cid)
    if not names:
        return sizes, not native_ids
    agy_root = _resolve_support_file(paths, "agy-sessions")
    if is_protected_path(agy_root) or not _plain_dir(agy_root.parent):
        return sizes, False
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    deadline = time.monotonic() + 1.5
    budget = 20_000
    complete = len(names) == len(native_ids)
    scanned = False

    def sample(fd: int, name: str) -> tuple[int, int, int] | None:
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError("Expected a single-link regular conversation file")
        return info.st_ino, info.st_size, info.st_mtime_ns

    try:
        root_fd = os.open(agy_root, flags)
    except FileNotFoundError:
        return sizes, False
    except OSError:
        return sizes, False
    try:
        with os.scandir(root_fd) as accounts:
            for account in accounts:
                budget -= 1
                if budget <= 0 or time.monotonic() >= deadline:
                    return sizes, False
                if account.is_symlink() or is_protected_path(account.name):
                    complete = False
                    continue
                if not account.is_dir(follow_symlinks=False):
                    continue
                try:
                    with ExitStack() as stack:
                        account_fd = os.open(account.name, flags, dir_fd=root_fd)
                        stack.callback(os.close, account_fd)
                        conv_fd = os.open("conversations", flags, dir_fd=account_fd)
                        stack.callback(os.close, conv_fd)
                        scanned = True
                        for cid in names:
                            budget -= 1
                            if budget <= 0 or time.monotonic() >= deadline:
                                return sizes, False
                            db_name = f"{cid}.db"
                            db = sample(conv_fd, db_name)
                            if db is None:
                                # Only clean absence qualifies. An orphan sidecar or a DB
                                # appearing during the sample is not a journal-only Home.
                                if cid in journal_only and any(
                                    sample(conv_fd, db_name + suffix) is not None
                                    for suffix in ("-wal", "-shm", "-journal", "")
                                ):
                                    complete = False
                                continue
                            if db[1] == 0:
                                complete = False
                                continue
                            wal = sample(conv_fd, f"{db_name}-wal")
                            if db != sample(conv_fd, db_name) or wal != sample(conv_fd, f"{db_name}-wal"):
                                complete = False
                                continue
                            size = db[1] + (wal[1] if wal else 0)
                            sizes[cid] = max(sizes.get(cid, 0), size)
                except OSError:
                    complete = False
    except OSError:
        complete = False
    finally:
        os.close(root_fd)
    return sizes, (complete and scanned and time.monotonic() < deadline
                   and all(cid in sizes or cid in journal_only for cid in names))


def _extract_provider_native_ids(rec: dict[str, Any] | None) -> list[str]:
    """Extract backend conversation IDs from providerHandleChain / providerConversationTitle."""
    if not isinstance(rec, dict):
        return []
    out: list[str] = []
    seen: set[str] = set()

    def _add(val: Any) -> None:
        if isinstance(val, str):
            s = val.strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)

    chain = rec.get("providerHandleChain")
    if isinstance(chain, list):
        for item in reversed(chain):
            if not isinstance(item, dict):
                continue
            handle = item.get("handle")
            if isinstance(handle, dict):
                _add(handle.get("nativeId"))
    title_meta = rec.get("providerConversationTitle")
    if isinstance(title_meta, dict):
        _add(title_meta.get("providerSessionId"))
    elif isinstance(title_meta, str) and title_meta.strip().startswith("{"):
        try:
            parsed = json.loads(title_meta)
            if isinstance(parsed, dict):
                _add(parsed.get("providerSessionId"))
        except ValueError:
            pass
    return out


def _max_backend_db_bytes(rec: dict[str, Any] | None, agy_db_map: dict[str, int]) -> int:
    if not agy_db_map:
        return 0
    best = 0
    for cid in _extract_provider_native_ids(rec):
        sz = agy_db_map.get(cid, 0)
        if sz > best:
            best = sz
    return best


def _load_chat_activity_maps(
    s_conn: sqlite3.Connection,
    journal_cols: set[str],
) -> tuple[dict[str, int], dict[str, int] | None]:
    """Batch-load journal_chat_state.last_activity_at and live_work counts read-only."""
    cs_last_act: dict[str, int] = {}
    live_work: dict[str, int] = {}
    cs_cols = _sqlite_table_columns(s_conn, "journal_chat_state", strict=True)
    if {"session_id", "last_activity_at"}.issubset(cs_cols):
        for sid, ts in s_conn.execute(
            "SELECT session_id, last_activity_at FROM journal_chat_state WHERE last_activity_at IS NOT NULL"
        ):
            if sid:
                cs_last_act[str(sid)] = _nonneg_int(ts)
    if "live_work" in journal_cols and "session_id" in journal_cols:
        for sid, cnt in s_conn.execute(
            "SELECT session_id, count(*) FROM journal_items WHERE live_work=1 GROUP BY session_id"
        ):
            if sid:
                live_work[str(sid)] = _nonneg_int(cnt)
    return cs_last_act, live_work if "live_work" in journal_cols else None


def _compute_session_idle_state(
    sid: str,
    rec: dict[str, Any] | None,
    now_ms: int,
    cs_last_act_map: dict[str, int],
    live_work_map: dict[str, int] | None,
    idle_min_threshold: float = HOME_CHAT_IDLE_MIN_DEFAULT,
) -> dict[str, Any]:
    """Compute idleMinutes, liveWork, lastState, lastOutcome, and isIdle for a session."""
    if not sid:
        return {
            "idleMinutes": 9999.0,
            "lastActivityAt": 0,
            "liveWork": 0 if live_work_map is not None else None,
            "lastState": None,
            "lastOutcome": None,
            "isIdle": False,
        }
    rec_d = rec if isinstance(rec, dict) else {}
    lt = rec_d.get("lastTurn") if isinstance(rec_d.get("lastTurn"), dict) else {}
    last_state = lt.get("state")
    last_outcome = lt.get("outcome")
    last_act_ms = max(
        _nonneg_int(rec_d.get("updatedAt")),
        _nonneg_int(lt.get("at")),
        _nonneg_int(cs_last_act_map.get(sid)),
    )
    idle_min = max(0.0, round((now_ms - last_act_ms) / 60000.0, 1)) if last_act_ms > 0 else 9999.0
    live_work = live_work_map.get(sid, 0) if live_work_map is not None else None
    is_idle = bool(last_act_ms and last_state and last_state != "open" and live_work == 0
                   and (now_ms - last_act_ms) >= idle_min_threshold * 60000)
    return {
        "idleMinutes": idle_min,
        "lastActivityAt": last_act_ms,
        "liveWork": live_work,
        "lastState": last_state,
        "lastOutcome": last_outcome,
        "isIdle": is_idle,
    }


def _workspace_tab_groups(
    profile_conn: sqlite3.Connection, only: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Prefer authoritative parts, including empty ones, over older documents."""
    tabs_by_ws: dict[str, list[dict[str, Any]]] = {}
    part_cols = _sqlite_table_columns(profile_conn, "profile_state_document_parts", strict=True)
    if {"domain", "part_key", "payload"}.issubset(part_cols):
        rows = profile_conn.execute(
            "SELECT part_key, payload FROM profile_state_document_parts WHERE domain='workspaceSession'"
        ).fetchall()
        for pk, pl in rows:
            try:
                parsed_pk = json.loads(pk)
            except (TypeError, ValueError) as exc:
                raise sqlite3.OperationalError("Invalid workspace part key") from exc
            if not (isinstance(parsed_pk, list) and len(parsed_pk) == 2 and parsed_pk[0] == "unifiedTabs"):
                continue
            ws_key = parsed_pk[1]
            if not isinstance(ws_key, str) or not ws_key.strip() or ws_key in tabs_by_ws:
                raise sqlite3.OperationalError("Ambiguous workspace part")
            if only is not None and ws_key not in only:
                continue
            try:
                parsed_tabs = json.loads(pl)
            except (TypeError, ValueError) as exc:
                raise sqlite3.OperationalError("Invalid workspace tabs") from exc
            if not isinstance(parsed_tabs, list) or not all(isinstance(t, dict) for t in parsed_tabs):
                raise sqlite3.OperationalError("Invalid workspace tabs")
            tabs_by_ws[ws_key] = parsed_tabs

    raw_ws = _load_profile_doc(profile_conn, "workspaceSession", strict=True)
    if raw_ws is not None and (not isinstance(raw_ws, dict) or not isinstance(raw_ws.get("unifiedTabs", {}), dict)):
        raise sqlite3.OperationalError("Invalid workspace document")
    if isinstance(raw_ws, dict) and isinstance(raw_ws.get("unifiedTabs"), dict):
        for ws_key_raw, tab_list in raw_ws["unifiedTabs"].items():
            if ws_key_raw in tabs_by_ws or (only is not None and ws_key_raw not in only):
                continue
            if not ws_key_raw.strip() or not isinstance(tab_list, list) or not all(isinstance(t, dict) for t in tab_list):
                raise sqlite3.OperationalError("Invalid workspace tabs")
            tabs_by_ws[ws_key_raw] = tab_list

    return tabs_by_ws


def _workspace_names(profile_conn: sqlite3.Connection) -> dict[str, str]:
    folder_names: dict[str, str] = {}
    raw_folders = _load_profile_doc(profile_conn, "folderWorkspaces")
    if isinstance(raw_folders, list):
        for fw in raw_folders:
            if isinstance(fw, dict) and fw.get("id") and fw.get("name"):
                folder_names[f"folder:{fw['id']}"] = str(fw["name"])

    return folder_names


def _extract_all_open_work_tabs(
    tabs_by_ws: dict[str, list[dict[str, Any]]],
) -> list[tuple[str, str]]:
    open_tabs: list[tuple[str, str]] = []
    seen_sids: set[str] = set()
    prefix = "structured-agent-session-"
    for ws_key in sorted(tabs_by_ws.keys()):
        for t in tabs_by_ws[ws_key]:
            if t.get("closed") or t.get("hidden"):
                continue
            tid = str(t.get("id") or "").strip()
            ctype = str(t.get("contentType") or t.get("type") or "").strip()
            if ctype != "agent-session" and not tid.startswith(prefix):
                continue
            sid = str(t.get("entityId") or "").strip()
            if not sid and tid.startswith(prefix):
                sid = tid[len(prefix) :].strip()
            if (not _SAFE_SESSION_ID_RE.fullmatch(sid) or sid in seen_sids
                    or (tid.startswith(prefix) and tid[len(prefix):] != sid)):
                raise sqlite3.OperationalError("Ambiguous or invalid work tab identity")
            seen_sids.add(sid)
            open_tabs.append((sid, ws_key))
    return open_tabs


def _resolve_session_worktree_selector(rec: dict[str, Any] | None, ws_key: str = "") -> str:
    """Resolve an official orca worktree selector for a session without touching files."""
    if not isinstance(rec, dict) or not ws_key or ws_key != ws_key.strip():
        return ""
    if any(ord(c) < 32 for c in ws_key) or ".." in Path(ws_key).parts:
        return ""
    if _session_workspace_ids(rec) != {_normalize_workspace_id(ws_key)}:
        return ""
    if re.fullmatch(r"(?:folder:)?[A-Za-z0-9][A-Za-z0-9_.-]*", ws_key):
        return ws_key
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*::/.+", ws_key):
        return f"id:{ws_key}"
    return ""


def _resolve_session_launch_spec(
    rec: dict[str, Any] | None,
    bot: dict[str, Any] | None = None,
    ws_key: str = "",
) -> dict[str, str]:
    """Extract safe launch parameters (worktree, agent, model, effort) for open_clean_tab."""
    worktree_sel = _resolve_session_worktree_selector(rec, ws_key)
    raw_agent = ""
    if isinstance(rec, dict):
        opts = rec.get("options") if isinstance(rec.get("options"), dict) else {}
        raw_agent = str(opts.get("agent") or rec.get("provider") or "").strip().lower()
    if not raw_agent and isinstance(bot, dict):
        raw_agent = str(bot.get("agent") or "").strip().lower()
    agent_id = raw_agent if _SAFE_AGENT_ID_RE.fullmatch(raw_agent) else ""

    raw_model = _concrete_model(_record_option(rec, "model"))
    if not raw_model and isinstance(bot, dict):
        raw_model = _concrete_model(_read_launch_model(bot))
    model_id = raw_model.strip()
    if (
        not model_id
        or model_id.startswith("-")
        or any(ch.isspace() for ch in model_id)
        or not _SAFE_MODEL_RE.fullmatch(model_id)
    ):
        model_id = ""

    effort_val = ""
    if model_id:
        raw_effort = _record_option(rec, "effort").strip().lower()
        if not raw_effort and isinstance(bot, dict):
            raw_effort = _read_launch_effort(bot).strip().lower()
        if raw_effort in _SAFE_EFFORT_VALUES:
            effort_val = raw_effort

    return {
        "worktree": worktree_sel,
        "agent": agent_id,
        "model": model_id,
        "effort": effort_val,
    }


def _work_label(value: Any, default: str) -> str:
    raw = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]+", " ", str(value or ""))
    text = _public_label(redact_text(raw), 28) or default
    text = re.sub(r"[!-,/:-@\[-`{-~]", lambda m: chr(ord(m[0]) + 0xFEE0), text)
    return re.sub(r"www\.", "www．", text, flags=re.I)


def _safe_workspace_short_label(ws_key: str, folder_names: dict[str, str], rec: dict[str, Any] | None) -> str:
    if ws_key in folder_names:
        raw = folder_names[ws_key]
    elif "::" in ws_key:
        raw = Path(ws_key.split("::", 1)[1]).name or ws_key
    elif isinstance(rec, dict) and rec.get("launchDirectory"):
        raw = Path(str(rec["launchDirectory"])).name or ws_key
    else:
        raw = ws_key[:16]
    return _work_label(raw, "workspace")


def _restricted_handoff_names() -> set[str] | None:
    """An unavailable policy disables handoffs without interrupting diagnostics."""
    try:
        policy = json.loads(Path(__file__).with_name("handoff-policy.json").read_text(encoding="utf-8"))
        names = set()
        for key in ("suspended", "metered"):
            group = policy[key]
            if not isinstance(group, list) or not group or not all(isinstance(v, str) and v.strip() for v in group):
                return None
            names.update(v.strip().casefold() for v in group)
        return names
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _handoff_candidate(name: str, folder: str, restricted: set[str] | None) -> bool:
    return (
        restricted is not None
        and bool(re.fullmatch(r"[A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff._-]{0,79}", name))
        and name.casefold() not in restricted
        and folder.strip().casefold() not in restricted
    )


def _check_home_chat_bloat(paths: DoctorPaths, lang: str = "zh", *, home_only: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    profile_db = _resolve_support_file(paths, "profiles", "local-default", "profile-state.db")
    session_db = _resolve_support_file(paths, "agent-session-domain.db")
    p_conn = _open_sqlite_ro(profile_db)
    s_conn = _open_sqlite_ro(session_db)

    findings: list[dict[str, Any]] = []
    details: list[str] = []
    bot_chats: list[dict[str, Any]] = []
    work_tabs: list[dict[str, Any]] = []
    group_chats: list[dict[str, Any]] = []
    bot_count = 0
    group_member_count = 0
    group_max_kb = 0.0
    doctor_bot_name: str | None = None
    fallback_bot_name: str | None = None
    token_ledger = _empty_token_ledger()
    unassigned_workers: list[dict[str, Any]] = []
    provider_pools: list[dict[str, Any]] = []

    if p_conn is None or s_conn is None:
        if p_conn:
            p_conn.close()
        if s_conn:
            s_conn.close()
        return (
            {
                "id": "home_chat_bloat",
                "title": tr(lang, "Bot 主聊天与群成员会话", "Bot Home & Group Chats"),
                "status": "warning",
                "homeChatScan": "incomplete",
                "homeChatScanReason": "database_unavailable",
                "summary": tr(lang, "未能只读打开 Orca 本地会话库", "Unable to open Orca session DB (read-only)"),
                "details": [f"profile_db={p_conn is not None}, session_db={s_conn is not None}"],
            },
            [],
            {
                "botCount": 0,
                "doctorBotExists": False,
                "doctorBotName": None,
                "fallbackBotName": None,
                "botChats": [],
                "workTabs": [],
                "groupChats": [],
                "tokenLedgerSummary": token_ledger,
                "unassignedWorkers24h": unassigned_workers,
                "providerPools": provider_pools,
            },
        )

    failure_reason = "sqlite_error"
    try:
        bots = _load_profile_bots(p_conn, strict=True)
        bot_count = len(bots)
        bot_by_id: dict[str, dict[str, str]] = {}
        first_regular_name: str | None = None
        restricted = _restricted_handoff_names()
        max_kb = 0.0
        journal_cols = _sqlite_table_columns(s_conn, "journal_items", strict=True)
        if not {"session_id", "payload_json"}.issubset(journal_cols):
            failure_reason = "unsupported_journal_schema"
            raise sqlite3.OperationalError("Unsupported journal_items schema")
        now_ms = _now_ms()
        session_records = _load_agent_session_records(s_conn)
        missing_home_record = any(
            str(bot["chatSessionId"]) not in session_records
            for bot in bots
            if bot.get("chatSessionId")
        )
        cs_last_act_map, live_work_map = _load_chat_activity_maps(s_conn, journal_cols)
        home_keys = {f"folder:{b['folderWorkspaceId']}" for b in bots if b.get("folderWorkspaceId")}
        tab_groups = _workspace_tab_groups(p_conn, home_keys if home_only else None)
        open_tabs = [] if home_only else _extract_all_open_work_tabs(tab_groups)
        folder_names = {} if home_only else _workspace_names(p_conn)
        all_home_sids = {str(bot["chatSessionId"]) for bot in bots if bot.get("chatSessionId")}
        native_ids: set[str] = set()
        journal_only: set[str] = set()
        for sid in all_home_sids | {sid for sid, _ in open_tabs}:
            rec = session_records.get(sid)
            if not rec or _session_provider(rec) not in ("agy", "antigravity"):
                continue
            ids = _extract_provider_native_ids(rec)
            # A shared ID must still be accounted for on disk.
            journal_only.difference_update(ids)
            if (sid in all_home_sids and len(ids) == 1 and ids[0] not in native_ids
                    and _agy_home_without_turns(s_conn, journal_cols, sid, rec, ids[0])):
                journal_only.add(ids[0])
            native_ids.update(ids)
        agy_db_map, backend_complete = _index_agy_conversation_db_bytes(
            paths, native_ids, journal_only=frozenset(journal_only))
        all_fork_home_sids: set[str] = set()
        bot_by_folder_ws: dict[str, int] = {}
        turn_usage = _load_turn_usage_24h(s_conn, now_ms)
        session_owner = _attribute_bot_sessions(bots, session_records)
        sessions_by_bot: dict[int, list[str]] = {}
        for sid, owner in session_owner.items():
            sessions_by_bot.setdefault(owner, []).append(sid)
        for bot_index, b in enumerate(bots):
            bid = str(b.get("id") or "").strip()
            bname = str(b.get("name") or b.get("folder") or bid or "")
            bfolder = str(b.get("folder") or "")
            agent = str(b.get("agent") or "")
            if bid:
                bot_by_id[bid] = {
                    "name": bname,
                    "folder": bfolder,
                    "agent": agent,
                }
            candidate = bname.strip()
            if _handoff_candidate(candidate, bfolder, restricted):
                if candidate.casefold() in ("orca-doctor", "doctor"):
                    doctor_bot_name = candidate
                else:
                    if bfolder.strip().casefold() == "bot" and fallback_bot_name is None:
                        fallback_bot_name = candidate
                    if first_regular_name is None:
                        first_regular_name = candidate

            home_sid = str(b.get("chatSessionId") or "")
            folder_ws_id = str(b.get("folderWorkspaceId") or "")
            norm_fws = _normalize_workspace_id(folder_ws_id)
            if norm_fws:
                bot_by_folder_ws.setdefault(norm_fws, bot_index)
            home_rec = session_records.get(home_sid) if home_sid else None
            home_idle = _compute_session_idle_state(home_sid, home_rec, now_ms, cs_last_act_map, live_work_map)
            home_backend_mb = round(_max_backend_db_bytes(home_rec, agy_db_map) / 1048576.0, 1)
            new_chat_cmd = _home_chat_new_chat_command(bfolder)
            layer = _bot_layer_payload(
                b,
                home_rec,
                _sum_session_usage(sessions_by_bot.get(bot_index, []), turn_usage),
                lang,
            )
            if not home_sid:
                warn_kb = 350.0 if agent == "pi" else 450.0
                err_kb = 700.0 if agent == "pi" else 900.0
                bot_chats.append(
                    {
                        "name": bname,
                        "folder": bfolder,
                        "agent": agent or "unknown",
                        "homeSessionId": "",
                        "items": 0,
                        "kb": 0.0,
                        "payloadKb": 0.0,
                        "blobKb": 0.0,
                        "zstdKb": 0.0,
                        "textBlobKb": 0.0,
                        "blobShare": 0.0,
                        "backendDbMb": 0.0,
                        "idleMinutes": 9999.0,
                        "lastActivityAt": 0,
                        "liveWork": home_idle["liveWork"],
                        "lastState": None,
                        "lastOutcome": None,
                        "isIdle": False,
                        "copyCommand": new_chat_cmd,
                        "warnKb": warn_kb,
                        "errKb": err_kb,
                        "status": "ok",
                        "forkCount": 0,
                        **layer,
                    }
                )
                continue

            sizes = _session_journal_sizes(s_conn, home_sid, journal_cols)
            item_cnt = sizes["items"]
            total_bytes = sizes["totalBytes"]
            payload_bytes = sizes["payloadBytes"]
            zstd_bytes = sizes["zstdBytes"]
            text_blob_bytes = sizes["textBlobBytes"]
            blob_bytes = sizes["blobBytes"]
            kb = round(total_bytes / 1024.0, 1)
            payload_kb = round(payload_bytes / 1024.0, 1)
            zstd_kb = round(zstd_bytes / 1024.0, 1)
            text_blob_kb = round(text_blob_bytes / 1024.0, 1)
            blob_share = round(blob_bytes / total_bytes, 3) if total_bytes else 0.0
            new_chat_cmd = _home_chat_new_chat_command(bfolder)
            if kb > max_kb:
                max_kb = kb

            warn_kb = 350.0 if agent == "pi" else 450.0
            err_kb = 700.0 if agent == "pi" else 900.0
            if kb >= err_kb:
                findings.append(
                    {
                        "id": f"chat-bloat-{bfolder or bname}",
                        "dimension": "home_chat_bloat",
                        "severity": "error",
                        "title": tr(
                            lang,
                            f"{bname} 主聊天严重膨胀 ({kb} KB)",
                            f"{bname} Home Chat critically bloated ({kb} KB)",
                        ),
                        "hint": tr(
                            lang,
                            "复制命令新开主聊天；旧对话留在历史里，会话库不会被删除",
                            "Copy the command to start a new Home Chat; the old chat stays in history",
                        ),
                        "steps": [
                            tr(
                                lang,
                                "旧主聊天会留在历史里，会话库不会被删除。复制下面的命令再开一条主聊天，把重任务放到新对话。",
                                "The current Home Chat stays in history and the session database is not deleted. Copy the command to open a new Home Chat and keep heavy work there.",
                            )
                        ],
                        "copyCommands": [
                            {
                                "id": "new-chat",
                                "label": tr(lang, "复制新主聊天命令", "Copy new Home Chat command"),
                                "text": new_chat_cmd,
                            }
                        ],
                        "metric": {"currentKb": kb, "limitKb": err_kb},
                        "evidence": tr(
                            lang,
                            f"session={home_sid[:8]}, items={item_cnt}, total={total_bytes} (payload={payload_bytes}, zstd={zstd_bytes}, textBlob={text_blob_bytes}, blobShare={blob_share:.0%}, 阈值 {int(err_kb)} KB)",
                            f"session={home_sid[:8]}, items={item_cnt}, total={total_bytes} (payload={payload_bytes}, zstd={zstd_bytes}, textBlob={text_blob_bytes}, blobShare={blob_share:.0%}, limit {int(err_kb)} KB)",
                        ),
                        "fixable": False,
                        "fixAction": None,
                        "fixLabel": None,
                    }
                )
            elif kb >= warn_kb:
                findings.append(
                    {
                        "id": f"chat-bloat-{bfolder or bname}",
                        "dimension": "home_chat_bloat",
                        "severity": "warning",
                        "title": tr(
                            lang,
                            f"{bname} 主聊天体积偏高 ({kb} KB)",
                            f"{bname} Home Chat growing large ({kb} KB)",
                        ),
                        "hint": tr(
                            lang,
                            "复制命令新开主聊天；旧对话留在历史里，会话库不会被删除",
                            "Copy the command to start a new Home Chat; the old chat stays in history",
                        ),
                        "steps": [
                            tr(
                                lang,
                                "旧主聊天会留在历史里，会话库不会被删除。复制下面的命令再开一条主聊天，把重任务放到新对话。",
                                "The current Home Chat stays in history and the session database is not deleted. Copy the command to open a new Home Chat and keep heavy work there.",
                            )
                        ],
                        "copyCommands": [
                            {
                                "id": "new-chat",
                                "label": tr(lang, "复制新主聊天命令", "Copy new Home Chat command"),
                                "text": new_chat_cmd,
                            }
                        ],
                        "metric": {"currentKb": kb, "limitKb": warn_kb},
                        "evidence": tr(
                            lang,
                            f"session={home_sid[:8]}, items={item_cnt}, total={total_bytes} (payload={payload_bytes}, zstd={zstd_bytes}, textBlob={text_blob_bytes}, blobShare={blob_share:.0%}, 建议 < {int(warn_kb)} KB)",
                            f"session={home_sid[:8]}, items={item_cnt}, total={total_bytes} (payload={payload_bytes}, zstd={zstd_bytes}, textBlob={text_blob_bytes}, blobShare={blob_share:.0%}, target < {int(warn_kb)} KB)",
                        ),
                        "fixable": False,
                        "fixAction": None,
                        "fixLabel": None,
                    }
                )

            details.append(
                tr(
                    lang,
                    f"{bname} ({agent}): Home {item_cnt} 条 / {kb} KB（文本 {payload_kb} KB · zstd {zstd_kb} KB）",
                    f"{bname} ({agent}): Home {item_cnt} items / {kb} KB (text {payload_kb} KB · zstd {zstd_kb} KB)",
                )
            )

            tabs = tab_groups.get(f"folder:{folder_ws_id}", [])
            fork_homes: list[str] = []
            for t in tabs:
                if t.get("closed") or t.get("hidden"):
                    continue
                tid = str(t.get("id") or "")
                prefix = "structured-agent-session-"
                sid = str(t.get("entityId") or "")
                if not sid and tid.startswith(prefix):
                    sid = tid[len(prefix) :]
                if not sid or sid == home_sid:
                    continue
                if str(t.get("label") or "") == "Home":
                    fork_homes.append(sid[:8])
                    all_fork_home_sids.add(sid)
                    continue
                if session_records.get(sid, {}).get("conversationName") == "Home":
                    fork_homes.append(sid[:8])
                    all_fork_home_sids.add(sid)
            if fork_homes:
                findings.append(
                    {
                        "id": f"fork-home-{bfolder or bname}",
                        "dimension": "home_chat_bloat",
                        "severity": "warning",
                        "title": tr(
                            lang,
                            f"{bname} 存在分叉 Home 标签 ({', '.join(fork_homes)})",
                            f"{bname} has forked Home tab(s) ({', '.join(fork_homes)})",
                        ),
                        "evidence": tr(
                            lang,
                            "该标签并非 Bot 当前真主聊天，而是分叉支线，可在顶部标签栏点 × 或按 ⌘W 关闭。",
                            "Stale forked tab rather than active Home Chat; close via × or ⌘W in the bot tab bar.",
                        ),
                        "fixable": False,
                        "fixAction": None,
                        "fixLabel": None,
                    }
                )
                details.append(
                    tr(
                        lang,
                        f"  ↳ 分叉 Home 标签: {', '.join(fork_homes)}",
                        f"  ↳ Forked Home tab(s): {', '.join(fork_homes)}",
                    )
                )

            chat_status = "error" if kb >= err_kb else ("warning" if kb >= warn_kb else "ok")
            bot_chats.append(
                {
                    "name": bname,
                    "folder": bfolder,
                    "agent": agent or "unknown",
                    "homeSessionId": home_sid,
                    "items": item_cnt,
                    "kb": kb,
                    "payloadKb": payload_kb,
                    "blobKb": round(blob_bytes / 1024.0, 1),
                    "zstdKb": zstd_kb,
                    "textBlobKb": text_blob_kb,
                    "blobShare": blob_share,
                    "backendDbMb": home_backend_mb,
                    "idleMinutes": home_idle["idleMinutes"],
                    "lastActivityAt": home_idle["lastActivityAt"],
                    "liveWork": home_idle["liveWork"],
                    "lastState": home_idle["lastState"],
                    "lastOutcome": home_idle["lastOutcome"],
                    "isIdle": home_idle["isIdle"],
                    "copyCommand": new_chat_cmd,
                    "warnKb": warn_kb,
                    "errKb": err_kb,
                    "status": chat_status,
                    "forkCount": len(fork_homes),
                    **layer,
                }
            )
        bot_chats.sort(key=lambda x: (-float(x["kb"]), -int(x["items"]), str(x["name"])))
        if fallback_bot_name is None:
            fallback_bot_name = first_regular_name

        # Scan all open non-home sub-threads and workspace agent tabs (including on-disk backend DBs)
        work_deadline = time.monotonic() + 3.0
        work_complete = True
        for sid, ws_key in open_tabs:
            if time.monotonic() >= work_deadline:
                work_complete = False
                break
            if sid in all_home_sids or sid in all_fork_home_sids or sid.startswith("bot-group-"):
                continue
            rec = session_records.get(sid)
            if rec is None:
                work_complete = False
            elif rec.get("conversationName") == "Home":
                continue
            s_conn.set_progress_handler(lambda: int(time.monotonic() >= work_deadline), 1000)
            try:
                sizes = _session_journal_sizes(s_conn, sid, journal_cols)
            except sqlite3.OperationalError:
                work_complete = False
                break
            finally:
                s_conn.set_progress_handler(None, 0)
            journal_bytes = int(sizes["totalBytes"])
            journal_kb = round(journal_bytes / 1024.0, 1)
            backend_bytes = _max_backend_db_bytes(rec, agy_db_map)
            backend_mb = round(backend_bytes / 1048576.0, 1)
            effective_bytes = max(journal_bytes, backend_bytes)
            effective_kb = effective_bytes / 1024.0
            effective_mb = round(effective_bytes / 1048576.0, 1)
            idle_info = _compute_session_idle_state(sid, rec, now_ms, cs_last_act_map, live_work_map)

            owner_idx = session_owner.get(sid)
            if owner_idx is None:
                norm_ws = _normalize_workspace_id(ws_key)
                if norm_ws in bot_by_folder_ws:
                    owner_idx = bot_by_folder_ws[norm_ws]
            owner_bot = bots[owner_idx] if owner_idx is not None and 0 <= owner_idx < len(bots) else None
            if owner_bot:
                owner_name = _work_label(owner_bot.get("name") or owner_bot.get("folder"), "bot")
                tab_label = tr(lang, f"{owner_name} 支线 #{sid[:8]}", f"{owner_name} thread #{sid[:8]}")
                owner_kind = "bot_thread"
            else:
                ws_short = _safe_workspace_short_label(ws_key, folder_names, rec)
                tab_label = tr(lang, f"{ws_short} 标签 #{sid[:8]}", f"{ws_short} tab #{sid[:8]}")
                owner_kind = "workspace_tab"

            spec = _resolve_session_launch_spec(rec, owner_bot, ws_key)
            tab_status = (
                "error" if effective_bytes >= WORK_TAB_ERR_KB * 1024
                else "warning" if effective_bytes >= WORK_TAB_WARN_KB * 1024
                else "ok"
            )
            work_tabs.append(
                {
                    "sessionId": sid,
                    "label": tab_label,
                    "ownerKind": owner_kind,
                    "botName": owner_name if owner_bot else None,
                    "agent": spec["agent"] or _session_provider(rec),
                    "model": spec["model"] or None,
                    "items": int(sizes["items"]),
                    "journalKb": journal_kb,
                    "backendDbMb": backend_mb,
                    "effectiveMb": effective_mb,
                    "idleMinutes": idle_info["idleMinutes"],
                    "liveWork": idle_info["liveWork"],
                    "lastState": idle_info["lastState"],
                    "isIdle": idle_info["isIdle"],
                    "status": tab_status,
                }
            )
            if tab_status != "ok":
                is_err = tab_status == "error"
                limit_kb = WORK_TAB_ERR_KB if is_err else WORK_TAB_WARN_KB
                fid = "work-tab-bloat-" + hashlib.sha256(sid.encode("utf-8")).hexdigest()
                can_launch = bool(rec and spec["worktree"] and spec["agent"])
                handoff_prompt = tr(
                    lang,
                    "请暂停读取其他文件或加载图片。将任务目标、进展、约束、文件路径和下一步简要保存到当前工作区的 HANDOFF.md。请使用纯文本，省略长日志。保存后回复“已保存 HANDOFF.md”并暂停，便于在新对话中继续。",
                    "Stop loading extra files or images. Summarize the current goal, completed work, key constraints/file paths, and next steps into HANDOFF.md in this workspace (concise plain text, no long logs), then reply 'Saved HANDOFF.md' and stop so I can continue in a clean tab.",
                )
                idle_summary = (
                    tr(lang, f"空闲 {int(round(idle_info['idleMinutes']))}m", f"idle {int(round(idle_info['idleMinutes']))}m")
                    if idle_info["isIdle"]
                    else tr(lang, "活跃中", "active")
                )
                findings.append(
                    {
                        "id": fid,
                        "dimension": "home_chat_bloat",
                        "severity": "error" if is_err else "warning",
                        "title": tr(
                            lang,
                            f"{tab_label} 上下文与媒体库{'严重膨胀' if is_err else '体积偏高'} ({effective_mb} MiB)",
                            f"{tab_label} context & media DB {'critically bloated' if is_err else 'growing large'} ({effective_mb} MiB)",
                        ),
                        "summary": f"{tab_label} · {effective_mb} MiB · {idle_summary}",
                        "hint": tr(
                            lang,
                            "请先在原对话保存交接说明，再打开新对话并核对配置。",
                            "Save HANDOFF.md in the original chat, then open a new chat and verify its settings.",
                        ) if can_launch else tr(
                            lang, "无法核验启动配置。请复制交接提示，在原对话保存 HANDOFF.md。",
                            "Launch settings could not be verified. Copy the prompt to save HANDOFF.md in the original chat.",
                        ),
                        "steps": [
                            tr(
                                lang,
                                "将交接提示发到原对话，把目标、约束与进展保存到当前工作区的 HANDOFF.md。",
                                "Copy the HANDOFF.md prompt to the bloated tab so it saves goals, constraints, and progress to HANDOFF.md.",
                            ),
                            tr(
                                lang,
                                "点击「按相同配置新建对话」开始新对话。确认交接后再关闭旧标签页。",
                                "Click 'Open Clean Tab' to start a new chat. Confirm the handoff before closing the old tab.",
                            ) if can_launch else tr(
                                lang, "手动核对工作区和启动配置，再打开新对话。",
                                "Check the workspace and settings manually before starting a new chat.",
                            ),
                        ],
                        "copyCommands": [
                            {
                                "id": "copy-handoff-md",
                                "label": tr(lang, "复制交接提示 (HANDOFF.md)", "Copy HANDOFF.md Prompt"),
                                "text": handoff_prompt,
                            }
                        ],
                        "metric": {"currentKb": effective_kb, "limitKb": limit_kb},
                        "evidence": tr(
                            lang,
                            f"session={sid[:8]}, agent={spec['agent'] or 'unknown'}, effective={effective_mb} MiB (backendDb={backend_mb} MiB, journal={journal_kb} KB, items={sizes['items']}), idle={idle_info['idleMinutes']}m, isIdle={idle_info['isIdle']}, 阈值 {int(limit_kb // 1024)} MiB",
                            f"session={sid[:8]}, agent={spec['agent'] or 'unknown'}, effective={effective_mb} MiB (backendDb={backend_mb} MiB, journal={journal_kb} KB, items={sizes['items']}), idle={idle_info['idleMinutes']}m, isIdle={idle_info['isIdle']}, limit {int(limit_kb // 1024)} MiB",
                        ),
                        "fixable": can_launch,
                        "fixAction": f"open_clean_tab:{sid}" if can_launch else None,
                        "fixLabel": tr(lang, "按相同配置新建对话", "Open Clean Tab") if can_launch else None,
                    }
                )
                details.append(
                    tr(
                        lang,
                        f"{tab_label}: {effective_mb} MiB（底层库 {backend_mb} MiB · journal {journal_kb} KB · 空闲 {idle_info['idleMinutes']}m）",
                        f"{tab_label}: {effective_mb} MiB (backend DB {backend_mb} MiB · journal {journal_kb} KB · idle {idle_info['idleMinutes']}m)",
                    )
                )
        # An older journal can still supply byte counts. Unknown activity must
        # never make a session idle, or turn a partial scan into a clean bill.
        scan_reason = None
        if live_work_map is None:
            scan_reason = "missing_live_work"
        elif missing_home_record:
            scan_reason = "missing_home_record"
        elif not backend_complete:
            scan_reason = "backend_incomplete"
        elif not work_complete:
            scan_reason = "work_tabs_incomplete"
        if not backend_complete or not work_complete or scan_reason == "missing_home_record":
            findings.append({
                "id": "work-tab-scan-incomplete",
                "dimension": "home_chat_bloat",
                "severity": "warning",
                "title": tr(lang, "会话体积扫描不完整，请重试", "Chat size scan incomplete. Retry the scan."),
                "evidence": tr(lang, "部分会话或文件未能核实", "Some sessions or files could not be verified"),
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            })
        work_tabs.sort(key=lambda x: (-float(x["effectiveMb"]), -float(x["journalKb"]), str(x["sessionId"])))
        mismatch_finding = _layer_mismatch_finding(bot_chats, lang)
        if mismatch_finding:
            findings.append(mismatch_finding)
        unassigned_workers = _unassigned_worker_rollup(turn_usage, session_owner, session_records)
        token_ledger = _token_ledger_summary(bot_chats, unassigned_workers)
        if not home_only:
            provider_pools = _collect_provider_pools(paths)

            grp_findings, grp_details, group_chats, group_member_count, group_max_kb = (
                _check_active_group_member_bloat(paths, s_conn, bot_by_id, lang=lang)
            )
            findings.extend(grp_findings)
            details.extend(grp_details)
            frozen_findings, frozen_details = _check_group_frozen_payload_bloat(paths, lang=lang)
            findings.extend(frozen_findings)
            details.extend(frozen_details)
    except sqlite3.Error as exc:
        return (
            {
                "id": "home_chat_bloat",
                "title": tr(lang, "Bot 主聊天与群成员会话", "Bot Home & Group Chats"),
                "status": "warning",
                "homeChatScan": "incomplete",
                "homeChatScanReason": failure_reason,
                "summary": (
                    tr(lang, "会话日志缺少必要字段，无法核实体积", "Required journal columns are missing. Chat sizes are unavailable.")
                    if failure_reason == "unsupported_journal_schema" else
                    tr(lang, "无法完整读取会话库，请稍后重试", "Could not finish reading the session database. Retry shortly.")
                ),
                "details": [redact_text(str(exc))],
            },
            [],
            {
                "botCount": bot_count,
                "doctorBotExists": doctor_bot_name is not None,
                "doctorBotName": doctor_bot_name,
                "fallbackBotName": fallback_bot_name,
                "botChats": bot_chats,
                "workTabs": work_tabs,
                "groupChats": group_chats,
                "tokenLedgerSummary": token_ledger,
                "unassignedWorkers24h": unassigned_workers,
                "providerPools": provider_pools,
            },
        )
    finally:
        p_conn.close()
        s_conn.close()

    dim_status = "ok"
    if any(f["severity"] == "error" for f in findings):
        dim_status = "error"
    elif findings or scan_reason:
        dim_status = "warning"
    only_layer = bool(findings) and all(str(f.get("id") or "") == "bot-3layer-mismatch" for f in findings)
    if scan_reason == "missing_live_work":
        summary = tr(
            lang,
            "扫描不完整。旧版会话库缺少 journal_items.live_work，无法确认会话是否空闲。",
            "Scan incomplete. This older database lacks journal_items.live_work, so idle status is unknown.",
        )
        details.insert(0, summary)
    elif only_layer:
        summary = str(findings[0].get("summary") or "")
    elif dim_status == "ok":
        work_note_zh = f"、{len(work_tabs)} 个打开工作页" if work_tabs else ""
        work_note_en = f" & {len(work_tabs)} open work tab(s)" if work_tabs else ""
        if group_member_count > 0:
            summary = tr(
                lang,
                f"已巡检 {bot_count} 个 Bot 主聊天（最大 {round(max_kb, 1)} KB）、{group_member_count} 个现役群成员会话（最大 {round(group_max_kb, 1)} KB）{work_note_zh}，无膨胀",
                f"Audited {bot_count} bot Home Chats (max {round(max_kb, 1)} KB), {group_member_count} active group sessions (max {round(group_max_kb, 1)} KB){work_note_en}, healthy",
            )
        else:
            summary = tr(
                lang,
                f"已巡检 {bot_count} 个 Bot 主聊天（最大 {round(max_kb, 1)} KB）{work_note_zh}，无膨胀",
                f"Audited {bot_count} bot Home Chats (max {round(max_kb, 1)} KB){work_note_en}, healthy",
            )
    elif group_member_count > 0:
        summary = tr(
            lang,
            f"{bot_count} 个 Bot 与 {group_member_count} 个现役群成员会话中检出 {len(findings)} 项膨胀/标签提醒",
            f"{len(findings)} chat bloat / tab alert(s) across {bot_count} bots & {group_member_count} active group sessions",
        )
    else:
        summary = tr(
            lang,
            f"{bot_count} 个 Bot 中检出 {len(findings)} 项主聊天/标签提醒",
            f"{len(findings)} Home Chat / tab alert(s) across {bot_count} bots",
        )
    return (
        {
            "id": "home_chat_bloat",
            "title": tr(lang, "Bot 主聊天与群成员会话", "Bot Home & Group Chats"),
            "status": dim_status,
            "homeChatScan": "incomplete" if scan_reason else "complete",
            "homeChatScanReason": scan_reason,
            "summary": summary,
            "details": details,
        },
        findings,
        {
            "botCount": bot_count,
            "doctorBotExists": doctor_bot_name is not None,
            "doctorBotName": doctor_bot_name,
            "fallbackBotName": fallback_bot_name,
            "botChats": bot_chats,
            "workTabs": work_tabs,
            "groupChats": group_chats,
            "tokenLedgerSummary": token_ledger,
            "unassignedWorkers24h": unassigned_workers,
            "providerPools": provider_pools,
        },
    )


def _is_cancelled_automation_run(run: dict[str, Any]) -> bool:
    """Distinguish intentional/user cancellations from genuine automation failures."""
    st = str(run.get("status") or "").strip().lower()
    err = str(run.get("error") or "").strip().lower()
    if st in ("cancelled", "canceled"):
        return True
    if st in ("failed", "dispatch_failed"):
        return (
            err in ("cancelled", "canceled")
            or err.startswith(("cancelled ", "canceled ", "cancelled:", "canceled:"))
            or "cancelled before orca" in err
            or "canceled before orca" in err
            or "cancelled by user" in err
            or "canceled by user" in err
        )
    return False


def _check_automation_health(paths: DoctorPaths, lang: str = "zh") -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    empty_telemetry = {
        "enabledCount": 0,
        "cronCount": 0,
        "eventCount": 0,
        "onceCount": 0,
        "cronJobs": [],
        "collidingMinutes": [],
    }
    ok_list, res, err = _run_orca_json(paths, ["automations", "list", "--json"], timeout=10)
    if not ok_list or not isinstance(res, dict):
        return (
            {
                "id": "automation_health",
                "title": tr(lang, "自动化触发与调度", "Automation Triggers & Schedule"),
                "status": "warning",
                "summary": tr(lang, "无法获取自动化列表", "Unable to list automations"),
                "details": [redact_text(err)],
            },
            [],
            empty_telemetry,
        )

    listed = [a for a in (res.get("automations") or []) if isinstance(a, dict)]
    all_ids = (str(a.get("id") or "") for a in listed)
    ambiguous = _ambiguous_prefixes((key[:8], key) for key in all_ids)
    autos = [a for a in listed if a.get("enabled")]
    findings: list[dict[str, Any]] = []
    details: list[str] = []

    pi_schedules: list[tuple[str, str, set[int]]] = []
    cron_jobs: list[dict[str, Any]] = []
    colliding_set: set[int] = set()
    cron_count = 0
    event_count = 0
    once_count = 0
    to_check_runs: list[dict[str, Any]] = []

    for a in autos:
        aid = str(a.get("id") or "")
        name = str(a.get("name") or aid[:8])
        on_list = a.get("on")
        dups = find_duplicate_triggers(on_list)
        if dups:
            findings.append(
                {
                    "id": f"auto-dup-on-{aid}",
                    "legacyId": f"auto-dup-on-{aid[:8]}",
                    "legacyIdAmbiguous": aid[:8] in ambiguous,
                    "dimension": "automation_health",
                    "severity": "warning",
                    "title": tr(
                        lang,
                        f"自动化「{name}」存在重复触发器",
                        f"Duplicate trigger in automation \"{name}\"",
                    ),
                    "evidence": tr(
                        lang,
                        f"相同触发事件出现多次: {dups[0].get('source')}.{dups[0].get('event')}",
                        f"Repeated trigger event: {dups[0].get('source')}.{dups[0].get('event')}",
                    ),
                    "fixable": True,
                    "fixAction": f"dedupe_automation_triggers:{aid}",
                    "fixLabel": tr(lang, "去重触发器", "Dedupe Triggers"),
                }
            )

        once = a.get("once")
        if isinstance(on_list, list) and len(on_list) > 0:
            event_count += 1
        if isinstance(once, dict):
            once_count += 1
            if "by" not in once:
                findings.append(
                    {
                        "id": f"auto-once-no-by-{aid}",
                        "legacyId": f"auto-once-no-by-{aid[:8]}",
                        "legacyIdAmbiguous": aid[:8] in ambiguous,
                        "dimension": "automation_health",
                        "severity": "warning",
                        "title": tr(
                            lang,
                            f"一次性监听「{name}」缺少截止期限",
                            f"One-shot watch \"{name}\" missing deadline",
                        ),
                        "evidence": tr(
                            lang,
                            f"once={once} 无 --by 截止时间戳，存在长期悬空风险。",
                            f"once={once} has no --by deadline and may remain dangling.",
                        ),
                        "fixable": True,
                        "fixAction": f"add_once_deadline:{aid}",
                        "fixLabel": tr(lang, "补 7 天截止期", "Set 7d Deadline"),
                    }
                )

        rrule = a.get("rrule")
        if isinstance(rrule, str) and rrule.strip():
            cron_count += 1
            sched = _parse_cron_schedule(rrule)
            if sched is not None:
                cron_jobs.append(
                    {
                        "name": name,
                        "agent": str(a.get("agentId") or "unknown"),
                        "rrule": rrule.strip(),
                        "minutes": sched["minutes"][:24],
                        "hourly": sched["hourly"],
                        "hourSpec": sched["hourSpec"],
                    }
                )
        if a.get("agentId") == "pi" and isinstance(rrule, str):
            mins = _parse_cron_minutes(rrule)
            if mins is not None:
                pi_schedules.append((aid, name, mins))

        if a.get("lastRunAt"):
            to_check_runs.append(a)

    pi_schedules.sort(key=lambda item: item[0])
    for idx in range(len(pi_schedules)):
        aid1, name1, m1 = pi_schedules[idx]
        for jdx in range(idx + 1, len(pi_schedules)):
            aid2, name2, m2 = pi_schedules[jdx]
            overlap = sorted(m1 & m2)
            if overlap:
                colliding_set.update(overlap)
                findings.append(
                    {
                        "id": "auto-pi-collide-" + hashlib.sha256(json.dumps([aid1, aid2]).encode()).hexdigest(),
                        "dimension": "automation_health",
                        "severity": "warning",
                        "title": tr(
                            lang,
                            f"本地 pi 任务撞车：{name1} vs {name2}",
                            f"Local pi cron collision: {name1} vs {name2}",
                        ),
                        "evidence": tr(
                            lang,
                            f"共同触发分钟 {overlap[:6]}，单槽本地模型会排队互卡。",
                            f"Overlapping trigger minutes {overlap[:6]} contend on local single-slot runtime.",
                        ),
                        "fixable": True,
                        "fixAction": f"stagger_pi_schedule:{aid2}",
                        "fixLabel": tr(lang, "自动错峰调度", "Stagger Schedule"),
                    }
                )

    def _fetch_recent_runs(a: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        aid = str(a.get("id") or "")
        ok_r, r_res, _ = _run_orca_json(paths, ["automations", "runs", "--id", aid, "--limit", "5", "--json"], timeout=8)
        if not ok_r or not isinstance(r_res, dict):
            return a, []
        runs = [x for x in (r_res.get("runs") or []) if isinstance(x, dict)]
        return a, runs

    if to_check_runs:
        now_ms = int(time.time() * 1000)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for a, runs in pool.map(_fetch_recent_runs, to_check_runs):
                if not runs:
                    continue
                latest = runs[0]
                st = str(latest.get("status") or "")
                aid = str(a.get("id") or "")
                name = str(a.get("name") or aid[:8])
                if st in ("failed", "dispatch_failed") and not _is_cancelled_automation_run(latest):
                    err_msg = redact_text(str(latest.get("error") or st))[:160]
                    can_rerun = bool(RE_AUTOMATION_UUID.match(aid))
                    rnum = latest.get("runNumber")
                    suffix = f"-{rnum}" if rnum is not None else ""
                    findings.append(
                        {
                            "id": f"auto-fail-{aid}{suffix}",
                            "legacyId": f"auto-fail-{aid[:8]}{suffix}",
                            "legacyIdAmbiguous": aid[:8] in ambiguous,
                            "dimension": "automation_health",
                            "severity": "warning",
                            "title": tr(
                                lang,
                                f"自动化「{name}」最新一次运行失败",
                                f"Latest run failed for \"{name}\"",
                            ),
                            "evidence": f"run #{latest.get('runNumber')} status={st}: {err_msg}",
                            "fixable": can_rerun,
                            "fixAction": f"rerun_automation:{aid}" if can_rerun else None,
                            "fixLabel": tr(lang, "重新运行", "Run Again") if can_rerun else None,
                            "summary": tr(
                                lang,
                                f"第 {latest.get('runNumber')} 次运行失败（{st}）：{err_msg}",
                                f"Run #{latest.get('runNumber')} failed ({st}): {err_msg}",
                            ),
                        }
                    )
                run_ids = (str(r.get("id") or "") for r in runs)
                ambiguous_runs = _ambiguous_prefixes((key[:8], key) for key in run_ids)
                for sr in find_stuck_automation_runs(runs, now_ms):
                    rid = str(sr.get("id") or "")
                    rnum = sr.get("runNumber")
                    if not rid:
                        continue
                    findings.append(
                        {
                            "id": f"auto-stuck-{aid}-{rid}",
                            "legacyId": f"auto-stuck-{aid[:8]}-{rid[:8]}",
                            "legacyIdAmbiguous": aid[:8] in ambiguous or rid[:8] in ambiguous_runs,
                            "dimension": "automation_health",
                            "severity": "warning",
                            "title": tr(
                                lang,
                                f"自动化「{name}」运行 #{rnum} 停滞",
                                f"Automation \"{name}\" run #{rnum} stuck dispatched",
                            ),
                            "evidence": tr(
                                lang,
                                f"run={rid[:12]} 长期处于 dispatched 未结算（或已被后续 run 越过）。",
                                f"run={rid[:12]} remained dispatched past 90m or was superseded by newer runs.",
                            ),
                            "fixable": True,
                            "fixAction": f"cancel_stuck_automation_run:{aid}:{rid}",
                            "fixLabel": tr(lang, "取消停滞的运行", "Cancel Stuck Run"),
                        }
                    )

    details.append(
        tr(
            lang,
            f"已扫描 {len(autos)} 条启用自动化（其中 pi 定时 {len(pi_schedules)} 条，核对历史 {len(to_check_runs)} 条）",
            f"Scanned {len(autos)} enabled automations ({len(pi_schedules)} pi cron, {len(to_check_runs)} with runs)",
        )
    )
    for aid, name, mins in pi_schedules:
        details.append(f"pi cron {name}: minutes={sorted(mins)[:6]}")

    dim_status = "ok" if not findings else "warning"
    summary = (
        tr(
            lang,
            f"{len(autos)} 条启用自动化全部健康（无撞车、无重复触发、无最近失败）",
            f"{len(autos)} enabled automations healthy (no collisions, dupes, or recent failures)",
        )
        if dim_status == "ok"
        else tr(
            lang,
            f"{len(autos)} 条自动化检出 {len(findings)} 项调度或运行告警",
            f"{len(findings)} scheduling/run alert(s) across {len(autos)} automations",
        )
    )
    return (
        {
            "id": "automation_health",
            "title": tr(lang, "自动化触发与调度", "Automation Triggers & Schedule"),
            "status": dim_status,
            "summary": summary,
            "details": details,
        },
        findings,
        {
            "enabledCount": len(autos),
            "cronCount": cron_count,
            "eventCount": event_count,
            "onceCount": once_count,
            "cronJobs": cron_jobs,
            "collidingMinutes": sorted(colliding_set),
            "_enabledAutomations": autos,
        },
    )


def _plugin_install_mtime_ms(paths: DoctorPaths, plugin_key: str) -> int:
    pdir = paths.orca_support_dir / "plugins" / plugin_key
    if not pdir.exists():
        return 0
    best = int(pdir.stat().st_mtime * 1000)
    cur = pdir / "current"
    if cur.is_file():
        best = max(best, int(cur.stat().st_mtime * 1000))
        try:
            h = cur.read_text(encoding="utf-8").strip()
            hdir = pdir / h
            if hdir.exists():
                best = max(best, int(hdir.stat().st_mtime * 1000))
        except OSError:
            pass
    return best


def _check_plugin_health(paths: DoctorPaths, lang: str = "zh") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ok_list, res, err = _run_orca_json(paths, ["plugin", "list", "--json"], timeout=8)
    if not ok_list or not isinstance(res, dict):
        return (
            {
                "id": "plugin_health",
                "title": tr(lang, "插件状态与错误日志", "Plugins & Error Logs"),
                "status": "warning",
                "summary": tr(lang, "无法获取插件列表", "Unable to list installed plugins"),
                "details": [redact_text(err)],
            },
            [],
        )

    plugins = [p for p in (res.get("plugins") or []) if isinstance(p, dict)]
    findings: list[dict[str, Any]] = []
    details: list[str] = []
    active_to_check: list[dict[str, Any]] = []

    for pl in plugins:
        key = str(pl.get("pluginKey") or "")
        st = str(pl.get("status") or "")
        restarts = int(pl.get("restarts") or 0)
        details.append(f"{key} (v{pl.get('version')}): {st}, restarts={restarts}")
        if st == "disabled" or key in ("local.doctor", "n9896027.doctor"):
            continue
        if restarts > 0:
            can_disable = key not in PROTECTED_PLUGINS
            findings.append(
                {
                    "id": f"plugin-restart-{key}",
                    "dimension": "plugin_health",
                    "severity": "warning",
                    "title": tr(
                        lang,
                        f"插件 {key} 发生过异常重启 ({restarts} 次)",
                        f"Plugin {key} restarted abnormally ({restarts}x)",
                    ),
                    "evidence": tr(lang, f"当前状态 {st}，restarts={restarts}", f"status={st}, restarts={restarts}"),
                    "fixable": can_disable,
                    "fixAction": f"disable_faulty_plugin:{key}" if can_disable else None,
                    "fixLabel": tr(lang, "停用异常插件", "Disable Plugin") if can_disable else None,
                }
            )
        if pl.get("hasWorker"):
            active_to_check.append(pl)

    def _fetch_logs(pl: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        key = str(pl.get("pluginKey") or "")
        ok_l, l_res, _ = _run_orca_json(paths, ["plugin", "logs", key, "--json"], timeout=8)
        if not ok_l or not isinstance(l_res, dict):
            return pl, []
        return pl, [x for x in (l_res.get("lines") or []) if isinstance(x, dict)]

    if active_to_check:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for pl, lines in pool.map(_fetch_logs, active_to_check):
                key = str(pl.get("pluginKey") or "")
                install_ms = _plugin_install_mtime_ms(paths, key)
                recent_errs: list[str] = []
                for item in lines:
                    ts = int(item.get("ts") or 0)
                    msg = str(item.get("line") or "")
                    lvl = str(item.get("level") or "").lower()
                    if install_ms and ts and ts <= install_ms:
                        continue
                    if RE_BENIGN_ZERO_ERR.search(msg):
                        continue
                    if lvl == "error" or RE_ERROR_LOG.search(msg):
                        recent_errs.append(redact_text(msg)[:180])
                if recent_errs:
                    can_disable = key not in PROTECTED_PLUGINS
                    findings.append(
                        {
                            "id": f"plugin-err-{key}",
                            "dimension": "plugin_health",
                            "severity": "warning",
                            "title": tr(
                                lang,
                                f"插件 {key} 安装后存在 {len(recent_errs)} 条报错日志",
                                f"Plugin {key} logged {len(recent_errs)} error(s) since install",
                            ),
                            "evidence": recent_errs[-1],
                            "fixable": can_disable,
                            "fixAction": f"disable_faulty_plugin:{key}" if can_disable else None,
                            "fixLabel": tr(lang, "停用异常插件", "Disable Plugin") if can_disable else None,
                        }
                    )

    dim_status = "ok" if not findings else "warning"
    summary = (
        tr(
            lang,
            f"已检查 {len(plugins)} 个插件，活跃插件无新增错误日志",
            f"Checked {len(plugins)} plugins, no post-install worker errors",
        )
        if dim_status == "ok"
        else tr(
            lang,
            f"检出 {len(findings)} 项插件异常",
            f"{len(findings)} plugin alert(s) detected",
        )
    )
    return (
        {
            "id": "plugin_health",
            "title": tr(lang, "插件状态与错误日志", "Plugins & Error Logs"),
            "status": dim_status,
            "summary": summary,
            "details": details,
        },
        findings,
    )


def _sqlite_table_columns(
    conn: sqlite3.Connection, table_name: str, *, strict: bool = False,
) -> set[str]:
    """Return column names for table_name, or empty set if missing."""
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
        if not exists:
            return set()
        cols = conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
        return {str(c[1]) for c in cols if len(c) > 1 and c[1]}
    except sqlite3.Error:
        if strict:
            raise
        return set()


def _extract_journal_prose_text(payload_json: Any) -> str:
    """Extract assistant prose text from journal_items.payload_json."""
    if not isinstance(payload_json, str) or not payload_json.strip():
        return ""
    try:
        data = json.loads(payload_json)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    body = data.get("body")
    if isinstance(body, dict):
        blocks = body.get("blocks")
        if isinstance(blocks, list):
            parts = [
                blk["text"]
                for blk in blocks
                if isinstance(blk, dict) and isinstance(blk.get("text"), str) and blk["text"]
            ]
            if parts:
                joined = "\n".join(parts)
                if joined.strip():
                    return joined
        for key in ("text", "markdown", "content"):
            val = body.get(key)
            if isinstance(val, str) and val.strip():
                return val
    elif isinstance(body, str) and body.strip():
        return body
    top_text = data.get("text")
    if isinstance(top_text, str) and top_text.strip():
        return top_text
    return ""


def _sanitize_slug(raw: str) -> str:
    """Produce a lowercase ASCII slug safe for finding IDs."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", raw.strip()).strip("-").lower()


def _operation_token_from_turn(turn_id: str) -> str | None:
    """Pull an operation id out of a reply-intent turn id. `wake:<op>` is the mail form."""
    raw = turn_id[5:] if turn_id.startswith("wake:") else turn_id
    match = RE_OP_TOKEN.search(raw)
    if match:
        return match.group(1)
    return None


def _index_group_member_sessions(
    orch_conn: sqlite3.Connection,
    id_to_folder: dict[str, str],
    id_to_name: dict[str, str],
) -> dict[str, dict[str, str]]:
    """Map a member session id to its bot. Reads group records only."""
    indexed: dict[str, dict[str, str]] = {}
    if not {"id", "record"}.issubset(_sqlite_table_columns(orch_conn, "bot_groups")):
        return indexed
    for _gid, rec_s in orch_conn.execute("SELECT id, record FROM bot_groups").fetchall():
        try:
            rec = json.loads(rec_s)
        except (ValueError, TypeError):
            continue
        if not isinstance(rec, dict):
            continue
        members: list[Any] = []
        raw_members = rec.get("members")
        if isinstance(raw_members, list):
            members.extend(raw_members)
        threads = rec.get("threads")
        if isinstance(threads, list):
            for thread in threads:
                if isinstance(thread, dict) and isinstance(thread.get("members"), list):
                    members.extend(thread["members"])
        for mem in members:
            if not isinstance(mem, dict):
                continue
            sid = str(mem.get("sessionId") or "").strip()
            if not sid:
                continue
            bot_id = str(mem.get("botId") or "").strip()
            folder = id_to_folder.get(bot_id, "")
            name = str(id_to_name.get(bot_id) or mem.get("botName") or folder or "member").strip()
            indexed[sid] = {"bot_id": bot_id, "bot_folder": folder, "bot_name": name or "member"}
    return indexed


def _reply_intent_landed(
    orch_conn: sqlite3.Connection,
    reply_order: int,
    group_id: str,
    after_sequence: int,
    thread_id: str,
    *,
    match_thread: bool,
) -> bool:
    """True when a posted reply row owns this intent. Posted text is not read."""
    if match_thread:
        row = orch_conn.execute(
            """
            SELECT 1 FROM bot_group_posted_replies
            WHERE reply_order = ? AND group_id = ? AND after_sequence = ?
              AND coalesce(thread_id, '') = ?
            LIMIT 1
            """,
            (reply_order, group_id, after_sequence, thread_id),
        ).fetchone()
    else:
        row = orch_conn.execute(
            """
            SELECT 1 FROM bot_group_posted_replies
            WHERE reply_order = ? AND group_id = ? AND after_sequence = ?
            LIMIT 1
            """,
            (reply_order, group_id, after_sequence),
        ).fetchone()
    return row is not None


def _journal_prose_for_intent(
    rows: list[tuple[Any, ...]],
    turn_id: str,
    operation_id: str | None,
) -> str:
    """Longest assistant prose for this intent. The caller must not put it in the audit."""
    best = ""
    for journal_turn_id, turn_item_id, payload_json in rows:
        matched = False
        if isinstance(journal_turn_id, str) and journal_turn_id and journal_turn_id == turn_id:
            matched = True
        elif operation_id and isinstance(turn_item_id, str) and operation_id in turn_item_id:
            matched = True
        elif operation_id and isinstance(journal_turn_id, str) and (
            journal_turn_id == operation_id or journal_turn_id == f"wake:{operation_id}"
        ):
            matched = True
        elif isinstance(turn_item_id, str) and turn_id and turn_id in turn_item_id:
            matched = True
        if not matched:
            continue
        prose = _extract_journal_prose_text(payload_json).strip()
        if not prose or prose == "NO_REPLY":
            continue
        if len(prose) > len(best):
            best = prose
    return best


def _covered_reply_tokens(findings: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """Session and operation tokens already reported by the room-reply check."""
    covered: set[tuple[str, str]] = set()
    for finding in findings:
        for cmd in finding.get("copyCommands") or []:
            text = str(cmd.get("text") or "")
            session_match = re.search(r"--session\s+(\S+)", text)
            if not session_match:
                continue
            session_id = session_match.group(1)
            for op in re.findall(r"--operation\s+(\S+)", text):
                covered.add((session_id, op))
    return covered


def _check_unposted_reply_intents(
    paths: DoctorPaths,
    lang: str,
    group_names: dict[str, str],
    id_to_folder: dict[str, str],
    id_to_name: dict[str, str],
    already_findings: list[dict[str, Any]],
    now_ms: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Finished reply intents with journal text and no posted room reply.

    Compares bot_group_reply_intents, bot_group_posted_replies, and journal_items.
    The audit stores sizes and ids only.
    """
    cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    cutoff_ms = cur_ms - GROUP_REPLY_SWALLOWED_WINDOW_MS
    orch_conn = _open_sqlite_ro(paths.orca_support_dir / "orchestration.db")
    sess_conn = _open_sqlite_ro(paths.orca_support_dir / "agent-session-domain.db")
    if orch_conn is None or sess_conn is None:
        if orch_conn is not None:
            orch_conn.close()
        if sess_conn is not None:
            sess_conn.close()
        return [], []

    findings: list[dict[str, Any]] = []
    details: list[str] = []
    try:
        intent_cols = _sqlite_table_columns(orch_conn, "bot_group_reply_intents")
        posted_cols = _sqlite_table_columns(orch_conn, "bot_group_posted_replies")
        journal_cols = _sqlite_table_columns(sess_conn, "journal_items")
        if not {
            "reply_order",
            "session_id",
            "turn_id",
            "group_id",
            "after_sequence",
            "ended_at",
        }.issubset(intent_cols):
            return [], []
        if not {"reply_order", "group_id", "after_sequence"}.issubset(posted_cols):
            return [], []
        if not {"session_id", "assistant_prose", "payload_json"}.issubset(journal_cols):
            return [], []

        covered = _covered_reply_tokens(already_findings)
        session_bots = _index_group_member_sessions(orch_conn, id_to_folder, id_to_name)
        has_journal_turn = "turn_id" in journal_cols
        has_journal_item = "turn_item_id" in journal_cols
        match_thread = "thread_id" in posted_cols
        turn_sql = "turn_id" if has_journal_turn else "NULL"
        item_sql = "turn_item_id" if has_journal_item else "NULL"
        intent_thread_sql = "thread_id" if "thread_id" in intent_cols else "NULL"
        intent_rows = orch_conn.execute(
            f"""
            SELECT reply_order, session_id, turn_id, group_id, {intent_thread_sql}, after_sequence, ended_at
            FROM bot_group_reply_intents
            WHERE ended_at >= ?
            """,
            (cutoff_ms,),
        ).fetchall()

        journal_cache: dict[str, list[tuple[Any, ...]]] = {}

        def _journal_rows(session_id: str) -> list[tuple[Any, ...]]:
            cached = journal_cache.get(session_id)
            if cached is not None:
                return cached
            fetched = sess_conn.execute(
                f"SELECT {turn_sql}, {item_sql}, payload_json FROM journal_items "
                "WHERE session_id = ? AND assistant_prose = 1",
                (session_id,),
            ).fetchall()
            journal_cache[session_id] = fetched
            return fetched

        buckets: dict[tuple[str, str], dict[str, Any]] = {}
        for reply_order, session_id, turn_id, group_id, thread_id, after_sequence, ended_at in intent_rows:
            sid = str(session_id or "").strip()
            tid = str(turn_id or "").strip()
            gid = str(group_id or "").strip()
            if not sid or not tid or not gid:
                continue
            if not isinstance(ended_at, int) or isinstance(ended_at, bool) or ended_at <= 0:
                continue
            if not isinstance(reply_order, int) or isinstance(reply_order, bool):
                continue
            if not isinstance(after_sequence, int) or isinstance(after_sequence, bool):
                continue
            thread_key = str(thread_id or "")
            if _reply_intent_landed(
                orch_conn, reply_order, gid, after_sequence, thread_key, match_thread=match_thread
            ):
                continue
            operation_id = _operation_token_from_turn(tid)
            recovery_id = operation_id or tid
            if (sid, recovery_id) in covered:
                continue
            prose = _journal_prose_for_intent(_journal_rows(sid), tid, operation_id)
            if len(prose) < GROUP_REPLY_SWALLOWED_MIN_PROSE_CHARS:
                continue
            bot = session_bots.get(sid) or {}
            bot_name = str(bot.get("bot_name") or "member")
            gname = group_names.get(gid) or (gid[:8] if gid else "unknown")
            key = (gname, bot_name)
            excerpt_bytes = len(prose.encode("utf-8"))
            bucket = buckets.get(key)
            if bucket is None:
                buckets[key] = {
                    "group_id": gid,
                    "group_name": gname,
                    "bot_id": str(bot.get("bot_id") or ""),
                    "bot_folder": str(bot.get("bot_folder") or ""),
                    "bot_name": bot_name,
                    "session_id": sid,
                    "count": 1,
                    "latest_ended_at": int(ended_at),
                    "latest_turn_id": tid,
                    "excerpt_bytes": excerpt_bytes,
                    "recovery_id": recovery_id,
                }
            else:
                bucket["count"] += 1
                if int(ended_at) >= int(bucket["latest_ended_at"]):
                    bucket["latest_ended_at"] = int(ended_at)
                    bucket["latest_turn_id"] = tid
                    bucket["session_id"] = sid
                    bucket["recovery_id"] = recovery_id
                    bucket["bot_folder"] = str(bot.get("bot_folder") or bucket["bot_folder"])
                if excerpt_bytes > int(bucket["excerpt_bytes"]):
                    bucket["excerpt_bytes"] = excerpt_bytes

        for item in sorted(buckets.values(), key=lambda row: (row["group_name"], row["bot_name"])):
            safe_gname = redact_text(str(item["group_name"]))
            safe_bname = redact_text(str(item["bot_name"]))
            session_id = str(item["session_id"])
            recovery_id = str(item["recovery_id"])
            excerpt_kb = round(int(item["excerpt_bytes"]) / 1024.0, 1)
            cnt = int(item["count"])
            ended_at = int(item["latest_ended_at"])
            latest_str = datetime.datetime.fromtimestamp(ended_at / 1000.0, tz=local_tz()).strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            recover_cmd = _format_recover_reply_command(session_id, [recovery_id])
            jump_cmd = _format_jump_chat_command(session_id, str(item["bot_folder"]))
            copy_commands: list[dict[str, str]] = []
            if recover_cmd:
                copy_commands.append(
                    {
                        "id": "recover",
                        "label": tr(lang, "复制找回指令", "Copy recover command"),
                        "text": recover_cmd,
                    }
                )
            if jump_cmd:
                copy_commands.append(
                    {
                        "id": "jump",
                        "label": tr(lang, "复制直跳指令", "Copy jump command"),
                        "text": jump_cmd,
                    }
                )
            slug_source = str(item["bot_folder"] or item["bot_name"] or item["bot_id"] or session_id)
            slug = _sanitize_slug(slug_source) or hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:10]
            safe_summary = tr(
                lang,
                f"{safe_bname} · {cnt} 条回复未落地 · 摘录 {excerpt_kb} KB",
                f"{safe_bname} · {cnt} unposted · excerpt {excerpt_kb} KB",
            )
            copy_command = recover_cmd or jump_cmd or ""
            findings.append(
                {
                    "id": f"group-reply-unposted-{slug}",
                    "dimension": "soul_and_group_hygiene",
                    "severity": "warning",
                    "title": tr(
                        lang,
                        f"群聊「{safe_gname}」{safe_bname} 有 {cnt} 条回复已写完但未落地",
                        f'Group "{safe_gname}": {safe_bname} finished {cnt} reply(ies) that never landed',
                    ),
                    "evidence": tr(
                        lang,
                        f"近 6h 有 {cnt} 条成员会话已结束（最新 {latest_str}），journal 有完成文本（摘录 {excerpt_kb} KB），bot_group_posted_replies 没有对应落地行。",
                        f"{cnt} member turn(s) ended in 6h (latest {latest_str}) with journal text (excerpt {excerpt_kb} KB) and no bot_group_posted_replies row.",
                    ),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                    "groupKey": "group-reply-unposted",
                    "groupTitle": tr(lang, "群聊回复未落地", "Lost group replies"),
                    "hint": tr(
                        lang,
                        "可复制找回指令或直跳指令；体检结果只有体积和所属 Bot",
                        "Copy a recover or jump command; the audit keeps the size and the owning bot only",
                    ),
                    "summary": safe_summary,
                    "safeSummary": safe_summary,
                    "botName": safe_bname,
                    "copyCommands": copy_commands,
                    "lostReply": {
                        "groupId": str(item["group_id"]),
                        "groupName": safe_gname,
                        "missingReplyCount": cnt,
                        "latest": {
                            "sessionId": session_id,
                            "turnId": str(item["latest_turn_id"]),
                            "excerptKb": excerpt_kb,
                            "endedAt": ended_at,
                            "copyCommand": copy_command,
                            "botName": safe_bname,
                        },
                    },
                    "steps": [
                        tr(
                            lang,
                            "成员会话里已经有完成文本，但房间没有对应的已发布回复。",
                            "The member chat has the finished text, and the room has no posted reply for it.",
                        ),
                        tr(
                            lang,
                            "复制找回指令可在本机只读打印原文；复制直跳指令可打开该 Bot 的会话。两边都不把原文放进体检结果。",
                            "The recover command prints the text locally, read-only. The jump command opens that bot chat. Neither stores the text in the audit.",
                        ),
                    ],
                    "issueDraft": {
                        "title": "Group reply intent finished but no posted reply landed",
                        "body": "\n".join(
                            [
                                "## Summary",
                                "A member session finished a group reply (`bot_group_reply_intents.ended_at` is set) "
                                "and assistant text is stored in `journal_items`, but `bot_group_posted_replies` has "
                                "no row for that reply order.",
                                "",
                                f"Hits in this card: {cnt}. Largest excerpt: {excerpt_kb} KB.",
                                "No message text, group name, or bot name is included.",
                                "",
                                "_Generated by Doctor for Orca (read-only audit)._",
                            ]
                        ),
                    },
                }
            )
            details.append(
                tr(
                    lang,
                    f"群聊「{safe_gname}」{safe_bname}: {cnt} 条回复未落地（最新 {latest_str}，摘录 {excerpt_kb} KB）",
                    f'Group "{safe_gname}" {safe_bname}: {cnt} unposted reply(ies) (latest {latest_str}, excerpt {excerpt_kb} KB)',
                )
            )
    except sqlite3.Error:
        return [], []
    finally:
        orch_conn.close()
        sess_conn.close()
    return findings, details


def _check_group_reply_swallowed(
    paths: DoctorPaths,
    lang: str,
    group_names: dict[str, str],
    id_to_folder: dict[str, str],
    id_to_name: dict[str, str],
    now_ms: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Detect group turns where reply was swallowed (reply=None) despite persisted journal prose with torn UUID."""
    cur_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    cutoff_ms = cur_ms - GROUP_REPLY_SWALLOWED_WINDOW_MS

    orch_conn = _open_sqlite_ro(paths.orca_support_dir / "orchestration.db")
    sess_conn = _open_sqlite_ro(paths.orca_support_dir / "agent-session-domain.db")
    if orch_conn is None or sess_conn is None:
        if orch_conn is not None:
            orch_conn.close()
        if sess_conn is not None:
            sess_conn.close()
        return [], []

    findings: list[dict[str, Any]] = []
    details: list[str] = []
    try:
        bg_cols = _sqlite_table_columns(orch_conn, "bot_groups")
        msg_cols = _sqlite_table_columns(orch_conn, "bot_group_messages")
        journal_cols = _sqlite_table_columns(sess_conn, "journal_items")
        if (
            not {"id", "record"}.issubset(bg_cols)
            or not {"sequence", "record"}.issubset(msg_cols)
            or not {"session_id", "assistant_prose", "turn_item_id", "payload_json"}.issubset(journal_cols)
        ):
            return [], []

        resolved_groups = dict(group_names)
        if not resolved_groups:
            for gid, rec_s in orch_conn.execute("SELECT id, record FROM bot_groups").fetchall():
                try:
                    rec = json.loads(rec_s)
                except (ValueError, TypeError):
                    continue
                if isinstance(rec, dict) and gid:
                    resolved_groups[str(gid)] = str(rec.get("name") or str(gid)[:8])

        if "group_id" in msg_cols:
            msg_rows = orch_conn.execute(
                "SELECT group_id, record FROM bot_group_messages ORDER BY sequence DESC LIMIT ?",
                (GROUP_REPLY_SWALLOWED_MSG_LIMIT,),
            ).fetchall()
        else:
            msg_rows = [
                (None, r[0])
                for r in orch_conn.execute(
                    "SELECT record FROM bot_group_messages ORDER BY sequence DESC LIMIT ?",
                    (GROUP_REPLY_SWALLOWED_MSG_LIMIT,),
                ).fetchall()
            ]

        candidates_by_sid: dict[str, list[dict[str, Any]]] = {}
        for row_gid, rec_s in msg_rows:
            try:
                rec = json.loads(rec_s)
            except (ValueError, TypeError):
                continue
            if not isinstance(rec, dict):
                continue
            created_at = rec.get("createdAt")
            if not isinstance(created_at, (int, float)) or isinstance(created_at, bool):
                continue
            created_ms = int(created_at)
            if created_ms < cutoff_ms:
                continue
            gid = str(rec.get("groupId") or row_gid or "").strip()
            gname = resolved_groups.get(gid) or (gid[:8] if gid else "unknown")
            turns = rec.get("turns")
            if not isinstance(turns, list):
                continue
            for turn in turns:
                if not isinstance(turn, dict):
                    continue
                if not _reply_text_missing(turn.get("reply")):
                    continue
                if turn.get("outcome") != "success":
                    continue
                if turn.get("error") or turn.get("revoked"):
                    continue
                # Sub-bot mail replies legitimately carry an answer without a group reply
                if turn.get("answer"):
                    continue
                sid = str(turn.get("sessionId") or "").strip()
                op = str(turn.get("operationId") or "").strip()
                if not sid or not op:
                    continue
                m_op = RE_OP_TS_PREFIX.match(op)
                if not m_op:
                    continue
                op_ts = int(m_op.group(1))
                bot_id = str(turn.get("botId") or "").strip()
                bot_folder = id_to_folder.get(bot_id, "")
                bot_name = str(
                    turn.get("botName")
                    or id_to_name.get(bot_id)
                    or bot_folder
                    or (bot_id[:8] if bot_id else "unknown")
                ).strip()
                candidates_by_sid.setdefault(sid, []).append(
                    {
                        "op": op,
                        "op_ts": op_ts,
                        "created_ms": created_ms,
                        "group_id": gid,
                        "group_name": gname,
                        "bot_id": bot_id,
                        "bot_folder": bot_folder,
                        "bot_name": bot_name,
                        "session_id": sid,
                    }
                )

        if not candidates_by_sid:
            return [], []

        agg: dict[tuple[str, str], dict[str, Any]] = {}
        for sid, cand_list in candidates_by_sid.items():
            j_rows = sess_conn.execute(
                "SELECT turn_item_id, payload_json FROM journal_items WHERE session_id = ? AND assistant_prose = 1",
                (sid,),
            ).fetchall()
            # Deduplicate by tid_op within a session so multi-block/multi-row turns are counted once
            prose_by_tid: dict[str, tuple[int, int]] = {}
            for turn_item_id, payload_json in j_rows:
                if not isinstance(turn_item_id, str) or not turn_item_id:
                    continue
                m_tid = RE_OP_TOKEN.search(turn_item_id)
                if not m_tid:
                    continue
                tid_op = m_tid.group(1)
                prose = _extract_journal_prose_text(payload_json).strip()
                if not prose or prose == "NO_REPLY":
                    continue
                prose_len = len(prose)
                if prose_len < GROUP_REPLY_SWALLOWED_MIN_PROSE_CHARS:
                    continue
                tid_ts = int(tid_op[:13])
                prev = prose_by_tid.get(tid_op)
                if prev is None or prose_len > prev[1]:
                    prose_by_tid[tid_op] = (tid_ts, prose_len)

            for tid_op, (tid_ts, prose_len) in prose_by_tid.items():
                exact = next((cand for cand in cand_list if cand["op"] == tid_op), None)
                best_cand: dict[str, Any] | None = None
                best_delta: int | None = None
                match_kind = ""
                if exact is not None:
                    best_cand = exact
                    best_delta = 0
                    match_kind = "same-op"
                else:
                    for cand in cand_list:
                        delta_ms = tid_ts - cand["op_ts"]
                        if 0 <= delta_ms <= GROUP_REPLY_SWALLOWED_MAX_DELTA_MS:
                            if best_delta is None or delta_ms < best_delta:
                                best_delta = delta_ms
                                best_cand = cand
                                match_kind = "torn-uuid"
                if best_cand is None or best_delta is None or not match_kind:
                    continue
                key = (best_cand["group_name"], best_cand["bot_name"])
                recover_pair = (str(best_cand["session_id"]), tid_op)
                bucket = agg.get(key)
                if bucket is None:
                    agg[key] = {
                        "group_id": best_cand["group_id"],
                        "group_name": best_cand["group_name"],
                        "bot_id": best_cand["bot_id"],
                        "bot_folder": best_cand["bot_folder"],
                        "bot_name": best_cand["bot_name"],
                        "session_id": best_cand["session_id"],
                        "count": 1,
                        "latest_ts_ms": best_cand["created_ms"],
                        "max_prose_chars": prose_len,
                        "min_delta_ms": best_delta,
                        "max_delta_ms": best_delta,
                        "match_kinds": {match_kind},
                        "recover_pairs": [recover_pair],
                    }
                else:
                    bucket["count"] += 1
                    bucket["match_kinds"].add(match_kind)
                    if recover_pair not in bucket["recover_pairs"] and len(bucket["recover_pairs"]) < 6:
                        bucket["recover_pairs"].append(recover_pair)
                    if best_cand["created_ms"] > bucket["latest_ts_ms"]:
                        bucket["latest_ts_ms"] = best_cand["created_ms"]
                        bucket["session_id"] = best_cand["session_id"]
                        bucket["bot_folder"] = best_cand["bot_folder"]
                    if prose_len > bucket["max_prose_chars"]:
                        bucket["max_prose_chars"] = prose_len
                    if best_delta < bucket["min_delta_ms"]:
                        bucket["min_delta_ms"] = best_delta
                    if best_delta > bucket["max_delta_ms"]:
                        bucket["max_delta_ms"] = best_delta

        sorted_items = sorted(agg.values(), key=lambda x: (x["group_name"], x["bot_name"]))
        issue_draft = _build_reply_swallowed_issue_draft(sorted_items) if sorted_items else None
        base_slugs: list[str] = []
        slug_counts: dict[str, int] = {}
        for item in sorted_items:
            base = ""
            for cand_raw in (item["bot_folder"], item["bot_name"], item["bot_id"]):
                if cand_raw:
                    s = _sanitize_slug(cand_raw)
                    if s:
                        base = s
                        break
            if not base:
                base = hashlib.sha256(
                    f"{item['group_name']}:{item['bot_name']}".encode("utf-8")
                ).hexdigest()[:10]
            base_slugs.append(base)
            slug_counts[base] = slug_counts.get(base, 0) + 1

        for item, base_slug in zip(sorted_items, base_slugs):
            slug = base_slug
            if slug_counts[base_slug] > 1:
                g_slug = (
                    _sanitize_slug(item["group_name"])
                    or _sanitize_slug(item["group_id"][:8])
                    or hashlib.sha256(item["group_name"].encode("utf-8")).hexdigest()[:6]
                )
                slug = f"{base_slug}-{g_slug}"
            safe_gname = redact_text(item["group_name"])
            safe_bname = redact_text(item["bot_name"])
            latest_str = datetime.datetime.fromtimestamp(
                item["latest_ts_ms"] / 1000.0, tz=local_tz()
            ).strftime("%Y-%m-%d %H:%M:%S")
            min_d = item["min_delta_ms"]
            max_d = item["max_delta_ms"]
            delta_str = f"+{min_d}ms" if min_d == max_d else f"+{min_d}ms~+{max_d}ms"
            cnt = item["count"]
            max_chars = item["max_prose_chars"]
            torn = "torn-uuid" in item.get("match_kinds", set())
            pairs = list(item.get("recover_pairs") or [])
            session_for_cmd = str(item.get("session_id") or "")
            ops_for_session = [op for sid, op in pairs if sid == session_for_cmd]
            if not ops_for_session and pairs:
                session_for_cmd = str(pairs[0][0])
                ops_for_session = [op for sid, op in pairs if sid == session_for_cmd]
            recover_cmd = _format_recover_reply_command(session_for_cmd, ops_for_session)
            jump_cmd = _format_jump_chat_command(session_for_cmd, str(item.get("bot_folder") or ""))
            copy_commands: list[dict[str, str]] = []
            if recover_cmd:
                copy_commands.append(
                    {
                        "id": "recover",
                        "label": tr(lang, "复制找回指令", "Copy recover command"),
                        "text": recover_cmd,
                    }
                )
            if jump_cmd:
                copy_commands.append(
                    {
                        "id": "jump",
                        "label": tr(lang, "复制直跳指令", "Copy jump command"),
                        "text": jump_cmd,
                    }
                )
            safe_summary = tr(
                lang,
                f"{safe_bname} · {cnt} 条房间回复缺失 · 最长 {max_chars} 字符 · {delta_str}",
                f"{safe_bname} · {cnt} missing room reply(ies) · max {max_chars} chars · {delta_str}",
            )
            if torn:
                evidence = tr(
                    lang,
                    f"近 6h 命中 {cnt} 次（最新 {latest_str}），正文最长 {max_chars} 字符，偏差 {delta_str}（reply=null 但 journal 已保存，疑为操作 UUID 不一致）。",
                    f"{cnt} hit(s) in 6h (latest {latest_str}), max prose {max_chars} chars, delta {delta_str} (reply=null despite persisted journal prose; likely operation UUID mismatch).",
                )
            else:
                evidence = tr(
                    lang,
                    f"近 6h 命中 {cnt} 次（最新 {latest_str}），正文最长 {max_chars} 字符，偏差 {delta_str}（同一 operation id 的 journal 已有完成文本，房间 reply 仍为空）。",
                    f"{cnt} hit(s) in 6h (latest {latest_str}), max prose {max_chars} chars, delta {delta_str} (journal has completed text for the same operation id, but the room reply is empty).",
                )

            findings.append(
                {
                    "id": f"group-reply-swallowed-{slug}",
                    "dimension": "soul_and_group_hygiene",
                    "severity": "warning",
                    "title": tr(
                        lang,
                        f"群聊「{safe_gname}」{safe_bname} 近 6h 有 {cnt} 条回复疑被吞",
                        f'Group "{safe_gname}": {safe_bname} had {cnt} swallowed reply turn(s) in 6h',
                    ),
                    "evidence": evidence,
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                    "groupKey": "group-reply-swallowed",
                    "groupTitle": tr(
                        lang,
                        "群聊回复疑被吞（Orca 自身问题）",
                        "Group replies possibly dropped (Orca-side issue)",
                    ),
                    "hint": tr(
                        lang,
                        "可复制找回指令或直跳指令；匿名 Issue 草稿不含原文",
                        "Copy a recover or jump command; the anonymized issue draft has no message text",
                    ),
                    "summary": safe_summary,
                    "safeSummary": safe_summary,
                    "botName": safe_bname,
                    "copyCommands": copy_commands,
                    "steps": [
                        tr(
                            lang,
                            "Bot 已写好回复，但 Orca 没把它显示到群里；Doctor 无法修复这个写回问题",
                            "The bot wrote its reply but Orca did not show it in the group; Doctor cannot repair this write-back",
                        ),
                        tr(
                            lang,
                            "复制找回指令可在本机只读打印已保存原文；复制直跳指令可打开该 Bot 的会话。两边都不把原文放进体检结果",
                            "The recover command prints the landed text locally, read-only. The jump command opens that bot chat. Neither command stores the text in the audit result",
                        ),
                        tr(
                            lang,
                            "复制 Issue 草稿（已匿名，不含群名、Bot 名和消息内容），提交到 Orca 官方反馈渠道",
                            "Copy the anonymized issue draft (no group names, bot names, or message text) and file it with Orca",
                        ),
                    ],
                    "issueDraft": issue_draft,
                }
            )
            details.append(
                tr(
                    lang,
                    f"群聊「{safe_gname}」{safe_bname}: 近 6h 疑似吞回复 {cnt} 次（最新 {latest_str}，最长 {max_chars} 字符，偏差 {delta_str}）",
                    f'Group "{safe_gname}" {safe_bname}: {cnt} suspected swallowed reply(ies) in 6h (latest {latest_str}, max {max_chars} chars, delta {delta_str})',
                )
            )
    except sqlite3.Error:
        return [], []
    finally:
        orch_conn.close()
        sess_conn.close()

    return findings, details


def _check_soul_and_groups(paths: DoctorPaths, lang: str = "zh") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    details: list[str] = []

    id_to_folder: dict[str, str] = {}
    id_to_name: dict[str, str] = {}
    profile_db = paths.orca_support_dir / "profiles" / "local-default" / "profile-state.db"
    p_conn = _open_sqlite_ro(profile_db)
    if p_conn is not None:
        try:
            for b in _load_profile_bots(p_conn):
                bid = str(b.get("id") or "")
                bfolder = str(b.get("folder") or "")
                bname = str(b.get("name") or "")
                if bid and bfolder not in ("", ".", "..") and VALID_BOT_FOLDER_RE.fullmatch(bfolder):
                    id_to_folder[bid] = bfolder
                if bid and bname:
                    id_to_name[bid] = bname
        except sqlite3.Error:
            pass
        finally:
            p_conn.close()

    group_member_folders: list[str] = []
    seen_folders: set[str] = set()
    group_names: dict[str, str] = {}
    orch_db = paths.orca_support_dir / "orchestration.db"
    conn = _open_sqlite_ro(orch_db)
    group_count = 0
    if conn is not None:
        try:
            if {"id", "record"}.issubset(_sqlite_table_columns(conn, "bot_groups")):
                rows = conn.execute("SELECT id, record FROM bot_groups").fetchall()
                group_count = len(rows)
                for gid, rec_s in rows:
                    try:
                        rec = json.loads(rec_s)
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(rec, dict):
                        continue
                    gname = str(rec.get("name") or str(gid)[:8])
                    if gid:
                        group_names[str(gid)] = gname
                    reply_mode = rec.get("replyMode")
                    threads = rec.get("threads") or []
                    for mem in rec.get("members") or []:
                        if not isinstance(mem, dict):
                            continue
                        bid = str(mem.get("botId") or "")
                        bfolder = id_to_folder.get(bid, "")
                        if bfolder and bfolder not in seen_folders:
                            seen_folders.add(bfolder)
                            group_member_folders.append(bfolder)
                    details.append(
                        tr(
                            lang,
                            f"群聊「{gname}」: replyMode={reply_mode}, 子话题={len(threads)}",
                            f'Group "{gname}": replyMode={reply_mode}, threads={len(threads)}',
                        )
                    )
                    if not reply_mode:
                        findings.append(
                            {
                                "id": f"group-replymode-{str(gid)[:8]}",
                                "dimension": "soul_and_group_hygiene",
                                "severity": "warning",
                                "title": tr(
                                    lang,
                                    f"群聊「{gname}」未设定默认回复模式",
                                    f'Group "{gname}" missing default replyMode',
                                ),
                                "evidence": tr(
                                    lang,
                                    "replyMode 为空可能导致多人抢答或静默失败。",
                                    "Empty replyMode can trigger competing replies or silent drops.",
                                ),
                                "fixable": False,
                                "fixAction": None,
                                "fixLabel": None,
                            }
                        )
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    checked_souls = 0
    for folder in group_member_folders:
        soul_path = paths.orca_bots_dir / folder / "SOUL.md"
        try:
            txt = _read_single_link_file(soul_path)[0].decode("utf-8")
        except (OSError, UnicodeError):
            continue
        checked_souls += 1
        if "NO_REPLY" not in txt:
            findings.append(
                {
                    "id": f"soul-no-reply-{folder}",
                    "dimension": "soul_and_group_hygiene",
                    "severity": "warning",
                    "title": tr(
                        lang,
                        f"群成员 {folder} 缺少 NO_REPLY 静默纪律",
                        f"Group bot {folder} missing NO_REPLY silence rule",
                    ),
                    "evidence": tr(
                        lang,
                        f"{folder}/SOUL.md 未包含精确 NO_REPLY 约束（可能泄漏内部推理片段）。",
                        f"{folder}/SOUL.md lacks explicit NO_REPLY guard for silent group turns.",
                    ),
                    "fixable": True,
                    "fixAction": f"append_soul_no_reply_rule:{folder}",
                    "fixLabel": tr(lang, "补全 SOUL 规则", "Add NO_REPLY Rule"),
                }
            )
        else:
            details.append(f"{folder}/SOUL.md: NO_REPLY ok")

    swallowed_findings, swallowed_details = _check_group_reply_swallowed(
        paths, lang, group_names, id_to_folder, id_to_name
    )
    findings.extend(swallowed_findings)
    details.extend(swallowed_details)
    unposted_findings, unposted_details = _check_unposted_reply_intents(
        paths, lang, group_names, id_to_folder, id_to_name, swallowed_findings
    )
    findings.extend(unposted_findings)
    details.extend(unposted_details)

    dim_status = "ok" if not findings else "warning"
    summary = (
        tr(
            lang,
            f"{checked_souls} 份群成员 SOUL 与 {group_count} 个群聊全部合规",
            f"{checked_souls} group-bot SOUL(s) & {group_count} group(s) compliant",
        )
        if dim_status == "ok"
        else tr(
            lang,
            f"检出 {len(findings)} 项 SOUL/群聊异常",
            f"{len(findings)} SOUL/group hygiene issue(s)",
        )
    )
    return (
        {
            "id": "soul_and_group_hygiene",
            "title": tr(lang, "Bot SOUL 与群聊守则", "Bot SOUL & Group Rules"),
            "status": dim_status,
            "summary": summary,
            "details": details,
        },
        findings,
    )


def _check_mcp_privilege_boundary(paths: DoctorPaths, lang: str = "zh") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    details: list[str] = []

    def incomplete(key: str) -> None:
        findings.append({
            "id": "mcp-scan-incomplete-" + hashlib.sha256(key.encode()).hexdigest(),
            "dimension": "mcp_privilege_boundary", "severity": "warning",
            "title": tr(lang, "无法核验 MCP 配置", "MCP configuration could not be verified"),
            "evidence": tr(lang, "配置不可读、受保护或格式异常", "Unreadable, protected or invalid configuration"),
            "fixable": False, "fixAction": None, "fixLabel": None,
        })

    offline_checked = 0
    if _plain_dir(paths.orca_bots_dir):
        for entry in sorted(paths.orca_bots_dir.iterdir(), key=lambda x: x.name.lower()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            low = entry.name.lower()
            if not any(kw in low for kw in ("vault", "offline", "private")):
                continue
            offline_checked += 1
            tpath = entry / ".orca" / "bot-tools.json"
            if is_protected_path(tpath) or tpath.parent.is_symlink():
                incomplete(entry.name)
                continue
            if os.path.lexists(tpath):
                try:
                    raw = json.loads(_read_single_link_file(tpath)[0])
                    if not isinstance(raw, (dict, list)):
                        raise ValueError("Invalid tool configuration")
                    servers = raw.get("mcpServers") if isinstance(raw, dict) else raw
                    if servers:
                        findings.append(
                            {
                                "id": f"offline-bot-tools-{entry.name}",
                                "dimension": "mcp_privilege_boundary",
                                "severity": "error",
                                "title": tr(
                                    lang,
                                    f"离线隐私 Bot「{entry.name}」意外挂载外部工具",
                                    f"Offline privacy bot \"{entry.name}\" has external tools mounted",
                                ),
                                "evidence": tr(
                                    lang,
                                    "bot-tools.json 非空，违反纯离线沙箱隔离。",
                                    "Non-empty bot-tools.json breaks offline sandbox isolation.",
                                ),
                                "fixable": False,
                                "fixAction": None,
                                "fixLabel": None,
                            }
                        )
                        continue
                except (ValueError, OSError):
                    incomplete(entry.name)
                    continue
            details.append(
                tr(
                    lang,
                    f"离线 Bot {entry.name}: 0 外部工具 (合规)",
                    f"Offline bot {entry.name}: 0 external tools (isolated)",
                )
            )

    if os.path.lexists(paths.codex_config_path):
        try:
            txt = _read_single_link_file(paths.codex_config_path)[0].decode("utf-8")
        except (OSError, UnicodeError):
            incomplete("codex-global")
            txt = ""
        secs = parse_codex_mcp_sections(txt)
        for name in sorted(HIGH_PRIV_CODEX_MCP):
            if name not in secs:
                continue
            enabled = secs[name].get("enabled")
            if enabled is not False:
                findings.append(
                    {
                        "id": f"codex-mcp-open-{name}",
                        "dimension": "mcp_privilege_boundary",
                        "severity": "warning",
                        "title": tr(
                            lang,
                            f"Codex 全局高权限 MCP「{name}」未禁用",
                            f"High-privilege Codex global MCP \"{name}\" enabled",
                        ),
                        "evidence": tr(
                            lang,
                            f"config.toml [mcp_servers.{name}] enabled={enabled}，会被 Codex Bot 继承。",
                            f"config.toml [mcp_servers.{name}] enabled={enabled}; inherited by Codex workers.",
                        ),
                        "fixable": True,
                        "fixAction": f"tighten_codex_global_mcp:{name}",
                        "fixLabel": tr(lang, "禁用高权限 MCP", "Disable High-Priv MCP"),
                    }
                )
        details.append(
            tr(
                lang,
                f"Codex config.toml 已扫描 {len(secs)} 个 MCP 节头（已脱敏仅读 enabled）",
                f"Scanned {len(secs)} Codex config.toml MCP sections (enabled flags only)",
            )
        )
    else:
        details.append(tr(lang, "未发现 ~/.codex/config.toml", "~/.codex/config.toml not present"))

    dim_status = "ok"
    if any(f["severity"] == "error" for f in findings):
        dim_status = "error"
    elif findings:
        dim_status = "warning"
    real_violations = [
        f for f in findings if not str(f.get("id") or "").startswith("mcp-scan-incomplete")
    ]
    if dim_status == "ok":
        summary = tr(
            lang,
            f"隔离区检查 ({offline_checked}) · Codex 全局高权限 MCP 已全部收紧",
            f"Sandbox check ({offline_checked}) · High-privilege Codex MCPs disabled",
        )
    elif not real_violations:
        summary = tr(
            lang,
            "部分 MCP 配置未完成核验（未检出越权）",
            "Partial MCP verification (no boundary violations)",
        )
    else:
        summary = tr(
            lang,
            f"检出 {len(real_violations)} 项 MCP 越权边界告警",
            f"{len(real_violations)} MCP boundary alert(s)",
        )
    return (
        {
            "id": "mcp_privilege_boundary",
            "title": tr(lang, "MCP 最小权限与离线边界", "MCP Least-Privilege & Sandbox"),
            "status": dim_status,
            "summary": summary,
            "details": details,
        },
        findings,
    )


def _read_posix_system_baseline(mac_vitals: dict[str, Any]) -> None:
    """Populate lightweight read-only system metrics when CleanNest CLI is absent."""
    try:
        du = shutil.disk_usage(str(Path.home()))
        if du.total > 0:
            mac_vitals["diskFreeGb"] = round(du.free / 1e9, 1)
            mac_vitals["diskTotalGb"] = round(du.total / 1e9, 1)
            mac_vitals["diskUsedPercent"] = round(du.used * 100.0 / du.total, 1)
    except OSError:
        pass

    if hasattr(os, "getloadavg"):
        try:
            load1 = os.getloadavg()[0]
            cpus = max(1, os.cpu_count() or 1)
            mac_vitals["cpuPercent"] = round(min(100.0, (load1 / cpus) * 100.0), 1)
        except OSError:
            pass

    if sys.platform == "darwin":
        rc_vm, vm_out, _ = _run_cmd(["vm_stat"], timeout=3)
        if rc_vm == 0 and vm_out:
            m_ps = re.search(r"page size of (\d+) bytes", vm_out)
            page_sz = int(m_ps.group(1)) if m_ps else 16384
            free_pages = 0
            for key in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
                m_k = re.search(rf"{re.escape(key)}:\s+(\d+)", vm_out)
                if m_k:
                    free_pages += int(m_k.group(1))
            if free_pages > 0:
                mac_vitals["freeReclaimableGb"] = round((free_pages * page_sz) / 1e9, 1)
        rc_mp, mp_out, _ = _run_cmd(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], timeout=2)
        if rc_mp == 0 and mp_out.strip().isdigit():
            lvl = int(mp_out.strip())
            mac_vitals["memoryPressure"] = "normal" if lvl <= 1 else ("warn" if lvl == 2 else "critical")
        else:
            mac_vitals["memoryPressure"] = "normal"
    else:
        mac_vitals["memoryPressure"] = "normal"

    mac_vitals["available"] = True


def _check_mac_vitals_and_orphans(
    paths: DoctorPaths, lang: str = "zh"
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    details: list[str] = []
    cleannest_installed = os.path.isfile(paths.cleannest_bin)
    mac_vitals: dict[str, Any] = {
        "available": False,
        "cleannestInstalled": cleannest_installed,
        "tempNowC": None,
        "temp5mAvgC": None,
        "temp5mMinC": None,
        "temp5mMaxC": None,
        "thermalState": "unknown",
        "fanRpm": None,
        "cpuPercent": None,
        "memoryPressure": "unknown",
        "localModelGb": None,
        "freeReclaimableGb": None,
        "diskFreeGb": None,
        "diskTotalGb": None,
        "diskUsedPercent": None,
        "orphanMcpCount": None,
        "history30m": [],
        "memoryBuckets": [],
    }

    if not cleannest_installed:
        _read_posix_system_baseline(mac_vitals)
        mem_p = mac_vitals["memoryPressure"]
        if mem_p not in ("normal", "nominal", "unknown"):
            findings.append(
                {
                    "id": "mac-memory-pressure",
                    "dimension": "mac_vitals_and_orphans",
                    "severity": "warning",
                    "title": tr(lang, f"系统内存压力偏高 ({mem_p})", f"High memory pressure ({mem_p})"),
                    "evidence": tr(
                        lang,
                        f"可回收内存约 {mac_vitals['freeReclaimableGb']} GB · 磁盘余 {mac_vitals['diskFreeGb']} GB",
                        f"Free/reclaimable ~{mac_vitals['freeReclaimableGb']} GB · Disk free {mac_vitals['diskFreeGb']} GB",
                    ),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )
        details.append(
            tr(
                lang,
                f"系统基线: CPU 估算={mac_vitals['cpuPercent']}% · 可回收={mac_vitals['freeReclaimableGb']} GB · 磁盘余={mac_vitals['diskFreeGb']} GB",
                f"System baseline: CPU load={mac_vitals['cpuPercent']}% · Reclaimable={mac_vitals['freeReclaimableGb']} GB · Disk free={mac_vitals['diskFreeGb']} GB",
            )
        )
        details.append(
            tr(
                lang,
                "未检测到 CleanNest（brew install --cask n9896027/tap/cleannest）：安装后可解锁 Apple Silicon 30m 温度波形、内存光谱与孤儿 MCP 审计",
                "CleanNest not installed (brew install --cask n9896027/tap/cleannest): install to unlock 30m thermal curve, memory spectrum & orphan MCP audit",
            )
        )
        dim_status = "ok" if not findings else "warning"
        summary = (
            tr(
                lang,
                "基础系统指标正常 · 安装 CleanNest 可解锁硬件温度与孤儿审计",
                "System baseline OK · Install CleanNest for thermal telemetry & orphan audit",
            )
            if dim_status == "ok"
            else tr(lang, f"检出 {len(findings)} 项系统资源告警", f"{len(findings)} system resource alert(s)")
        )
        return (
            {
                "id": "mac_vitals_and_orphans",
                "title": tr(lang, "系统散热与孤儿进程", "System Vitals & Orphans"),
                "status": dim_status,
                "summary": summary,
                "details": details,
            },
            findings,
            mac_vitals,
        )

    def _run_cn(sub: str) -> tuple[int, dict[str, Any] | None]:
        rc, out, _ = _run_cmd([paths.cleannest_bin, sub, "--json"], timeout=10)
        if rc != 0 or not out.strip():
            return rc, None
        try:
            return rc, json.loads(out)
        except ValueError:
            return 1, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_st = pool.submit(_run_cn, "status")
        f_or = pool.submit(_run_cn, "orphans")
        _, st_data = f_st.result()
        _, or_data = f_or.result()

    history_30m: list[dict[str, Any]] = []
    memory_buckets: list[dict[str, Any]] = []

    if st_data:
        mac_vitals["available"] = True
        sys_i = st_data.get("system") or {}
        apfs = st_data.get("apfs") or {}
        buckets = (st_data.get("memory_sandbox") or {}).get("buckets") or []
        bmap = {b.get("kind"): round(float(b.get("bytes", 0)) / 1e9, 1) for b in buckets if isinstance(b, dict)}
        for b in buckets:
            if not isinstance(b, dict):
                continue
            b_bytes = float(b.get("bytes") or 0)
            if b_bytes <= 0:
                continue
            kind = str(b.get("kind") or "")
            raw_lbl = str(b.get("display_name") or kind)
            b_pair = BUCKET_LABELS.get(kind)
            lbl = tr(lang, b_pair[0], b_pair[1]) if b_pair else raw_lbl
            memory_buckets.append(
                {
                    "kind": kind,
                    "label": lbl,
                    "gb": round(b_bytes / 1e9, 1),
                    "share": round(float(b.get("share_of_total") or 0), 4),
                }
            )
        if sys_i.get("temperature_celsius") is not None:
            mac_vitals["tempNowC"] = round(float(sys_i["temperature_celsius"]), 1)
        mac_vitals["thermalState"] = str(sys_i.get("thermal_state") or "unknown")
        if sys_i.get("fan_rpm") is not None:
            mac_vitals["fanRpm"] = int(round(float(sys_i["fan_rpm"])))
        if sys_i.get("cpu_usage_percent") is not None:
            mac_vitals["cpuPercent"] = round(float(sys_i["cpu_usage_percent"]), 1)
        mac_vitals["memoryPressure"] = str(sys_i.get("memory_pressure") or "unknown")
        mac_vitals["localModelGb"] = bmap.get("localModelRuntime")
        mac_vitals["freeReclaimableGb"] = bmap.get("freeAndReclaimable")
        if apfs.get("available_bytes") is not None:
            mac_vitals["diskFreeGb"] = round(float(apfs["available_bytes"]) / 1e9, 1)
        if apfs.get("total_bytes"):
            total_b = float(apfs["total_bytes"])
            mac_vitals["diskTotalGb"] = round(total_b / 1e9, 1)
            if apfs.get("used_bytes") is not None and total_b > 0:
                mac_vitals["diskUsedPercent"] = round(float(apfs["used_bytes"]) * 100.0 / total_b, 1)

    m_conn = _open_sqlite_ro(paths.cleannest_metrics_db)
    if m_conn is not None:
        try:
            now_epoch = time.time()
            cutoff = now_epoch - 300.0
            temps = [
                float(r[0])
                for r in m_conn.execute(
                    "SELECT temperature_celsius FROM metric_samples WHERE sampled_at >= ? AND temperature_celsius IS NOT NULL",
                    (cutoff,),
                ).fetchall()
            ]
            if temps:
                mac_vitals["temp5mAvgC"] = round(sum(temps) / len(temps), 1)
                mac_vitals["temp5mMinC"] = round(min(temps), 1)
                mac_vitals["temp5mMaxC"] = round(max(temps), 1)

            rows_30m = m_conn.execute(
                "SELECT sampled_at, temperature_celsius, cpu_usage FROM metric_samples "
                "WHERE sampled_at >= ? AND temperature_celsius IS NOT NULL ORDER BY sampled_at ASC",
                (now_epoch - 1800.0,),
            ).fetchall()
            if rows_30m:
                if len(rows_30m) > 36:
                    step = len(rows_30m) / 36.0
                    sampled_rows = [rows_30m[int(i * step)] for i in range(35)]
                    sampled_rows.append(rows_30m[-1])
                else:
                    sampled_rows = list(rows_30m)
                history_30m = [
                    {
                        "ts": int(r[0]),
                        "tempC": round(float(r[1]), 1),
                        "cpuPct": round(float(r[2]), 1) if r[2] is not None else None,
                    }
                    for r in sampled_rows
                ]
        except sqlite3.Error:
            pass
        finally:
            m_conn.close()

    mac_vitals["history30m"] = history_30m
    mac_vitals["memoryBuckets"] = memory_buckets

    if or_data:
        mac_vitals["orphanMcpCount"] = int(or_data.get("orphan_count") or 0)

    t_now = mac_vitals["tempNowC"]
    t_avg = mac_vitals["temp5mAvgC"]
    thermal = mac_vitals["thermalState"]
    mem_p = mac_vitals["memoryPressure"]
    orphans = mac_vitals["orphanMcpCount"]

    if thermal not in ("nominal", "unknown") or (t_avg is not None and t_avg >= 75.0):
        findings.append(
            {
                "id": "mac-thermal-sustained",
                "dimension": "mac_vitals_and_orphans",
                "severity": "warning",
                "title": tr(
                    lang,
                    f"Mac 持续偏热（5 分钟均温 {t_avg}°C / {thermal}）",
                    f"Sustained high Mac temperature (5m avg {t_avg}°C / {thermal})",
                ),
                "evidence": f"TempNow={t_now}°C, Temp5mAvg={t_avg}°C, Fan={mac_vitals['fanRpm']} RPM",
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
                "hint": tr(
                    lang,
                    "温度降下来会自动消失；长时间偏热可暂停不用的本地模型或重任务",
                    "Clears once the Mac cools down; if it stays hot, pause unused local models or heavy jobs",
                ),
            }
        )
    if mem_p not in ("normal", "nominal", "unknown"):
        findings.append(
            {
                "id": "mac-memory-pressure",
                "dimension": "mac_vitals_and_orphans",
                "severity": "warning",
                "title": tr(lang, f"Mac 内存压力偏高 ({mem_p})", f"Elevated Mac memory pressure ({mem_p})"),
                "evidence": tr(
                    lang,
                    f"本地模型占 {mac_vitals['localModelGb']} GB, 可回收 {mac_vitals['freeReclaimableGb']} GB",
                    f"Local models {mac_vitals['localModelGb']} GB, reclaimable {mac_vitals['freeReclaimableGb']} GB",
                ),
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            }
        )
    if isinstance(orphans, int) and orphans > 0:
        findings.append(
            {
                "id": "mac-orphan-mcp",
                "dimension": "mac_vitals_and_orphans",
                "severity": "warning",
                "title": tr(
                    lang,
                    f"发现 {orphans} 个孤儿 Agent/MCP 进程",
                    f"{orphans} orphan Agent/MCP process(es) detected",
                ),
                "evidence": tr(
                    lang,
                    "可通过 cleannest orphans --json 查看详情并按证据链安全清理。",
                    "Run `cleannest orphans --json` to inspect PIDs and parent worktrees.",
                ),
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            }
        )

    pulse_note = ""
    if t_now is not None and t_now >= 75.0 and (t_avg is None or t_avg < 75.0):
        pulse_note = tr(lang, "（推理/编译瞬时脉冲，5m 稳态正常）", " (transient spike, 5m baseline nominal)")
    details.append(
        tr(
            lang,
            f"温度: Now={t_now}°C · 5mAvg={t_avg}°C{pulse_note} · Thermal={thermal} · Fan={mac_vitals['fanRpm']} RPM",
            f"Thermal: Now={t_now}°C · 5mAvg={t_avg}°C{pulse_note} · State={thermal} · Fan={mac_vitals['fanRpm']} RPM",
        )
    )
    details.append(
        tr(
            lang,
            f"内存与磁盘: 压力={mem_p} · 模型={mac_vitals['localModelGb']} GB · 可回收={mac_vitals['freeReclaimableGb']} GB · 磁盘余={mac_vitals['diskFreeGb']} GB",
            f"Memory & Disk: pressure={mem_p} · models={mac_vitals['localModelGb']} GB · free={mac_vitals['freeReclaimableGb']} GB · disk={mac_vitals['diskFreeGb']} GB",
        )
    )
    details.append(
        tr(
            lang,
            f"孤儿进程: {orphans if orphans is not None else 'N/A'}",
            f"Orphan processes: {orphans if orphans is not None else 'N/A'}",
        )
    )

    dim_status = "ok" if not findings else "warning"
    summary = (
        tr(
            lang,
            f"Now {t_now}°C / 5m 均值 {t_avg}°C{pulse_note} · 孤儿进程 {orphans}",
            f"Now {t_now}°C / 5m avg {t_avg}°C{pulse_note} · Orphans {orphans}",
        )
        if dim_status == "ok"
        else tr(
            lang,
            f"检出 {len(findings)} 项 Mac 散热/内存/孤儿告警",
            f"{len(findings)} Mac thermal/memory/orphan alert(s)",
        )
    )
    return (
        {
            "id": "mac_vitals_and_orphans",
            "title": tr(lang, "Mac 稳态散热与孤儿进程", "Mac Thermal & Orphans"),
            "status": dim_status,
            "summary": summary,
            "details": details,
        },
        findings,
        mac_vitals,
    )


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _parse_diagnostics_payload(res: Any) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], int]:
    if not isinstance(res, dict):
        return (
            {"mainMb": 0.0, "rendererMb": 0.0, "otherMb": 0.0, "totalMb": 0.0, "cpuPct": 0.0},
            {"cpuPercent": None, "memoryUsagePercent": None, "usedMemoryGb": None, "totalMemoryGb": None},
            [],
            0,
        )
    app = res.get("app") if isinstance(res.get("app"), dict) else {}
    main_d = app.get("main") if isinstance(app.get("main"), dict) else {}
    rend_d = app.get("renderer") if isinstance(app.get("renderer"), dict) else {}
    oth_d = app.get("other") if isinstance(app.get("other"), dict) else {}
    app_info = {
        "mainMb": round(_safe_float(main_d.get("memory")) / 1048576.0, 1),
        "rendererMb": round(_safe_float(rend_d.get("memory")) / 1048576.0, 1),
        "otherMb": round(_safe_float(oth_d.get("memory")) / 1048576.0, 1),
        "totalMb": round(_safe_float(app.get("memory")) / 1048576.0, 1),
        "cpuPct": round(_safe_float(app.get("cpu")), 1),
    }

    host = res.get("host") if isinstance(res.get("host"), dict) else {}
    total_b = _safe_float(host.get("totalMemory"))
    used_b = _safe_float(host.get("usedMemory"))
    mem_pct_raw = host.get("memoryUsagePercent")
    mem_pct = (
        round(_safe_float(mem_pct_raw), 1)
        if mem_pct_raw is not None
        else (round(used_b / total_b * 100.0, 1) if total_b > 0 else None)
    )
    cores = max(1, int(_safe_float(host.get("cpuCoreCount"), 1.0)))
    load_1m = _safe_float(host.get("loadAverage1m"))
    cpu_pct = min(100.0, round((load_1m / cores) * 100.0, 1)) if host.get("loadAverage1m") is not None else None
    host_info = {
        "cpuPercent": cpu_pct,
        "memoryUsagePercent": mem_pct,
        "usedMemoryGb": round(used_b / (1024**3), 1) if total_b > 0 else None,
        "totalMemoryGb": round(total_b / (1024**3), 1) if total_b > 0 else None,
    }

    ws_rows: list[dict[str, Any]] = []
    active_count = 0
    for wt in res.get("worktrees") or []:
        if not isinstance(wt, dict):
            continue
        mem_mb = round(_safe_float(wt.get("memory")) / 1048576.0, 1)
        wt_cpu = round(_safe_float(wt.get("cpu")), 1)
        sessions = wt.get("sessions") if isinstance(wt.get("sessions"), list) else []
        chats = wt.get("chats") if isinstance(wt.get("chats"), list) else []
        sess_cnt = len(sessions) + len(chats)
        if mem_mb > 0 or sess_cnt > 0:
            active_count += 1
        if mem_mb <= 0 and sess_cnt == 0:
            continue
        top_agent = ""
        top_chat_mem = -1.0
        for ch in chats:
            if not isinstance(ch, dict):
                continue
            ch_mem = _safe_float(ch.get("memory"))
            if ch_mem >= top_chat_mem:
                top_chat_mem = ch_mem
                top_agent = redact_text(str(ch.get("agent") or ""))[:24]
        ws_id = redact_text(str(wt.get("worktreeId") or ""))[:64]
        ws_name = redact_text(str(wt.get("worktreeName") or ws_id or "workspace"))[:48]
        repo_name = redact_text(str(wt.get("repoName") or ""))[:32]
        ws_rows.append(
            {
                "worktreeId": ws_id,
                "worktreeName": ws_name,
                "repoName": repo_name,
                "cpuPct": wt_cpu,
                "memoryMb": mem_mb,
                "sessionCount": sess_cnt,
                "topAgent": top_agent,
            }
        )
    ws_rows.sort(key=lambda x: (x["memoryMb"], x["cpuPct"]), reverse=True)
    return app_info, host_info, ws_rows[:6], active_count


def _collect_orca_runtime_and_fleet(
    paths: DoctorPaths, lang: str, include_fleet: bool = True
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    extra_findings: list[dict[str, Any]] = []
    ok_local, local_res, local_rt_id, local_err = _run_orca_envelope(
        paths, ["diagnostics", "memory", "--json"], timeout=10
    )
    app_info, host_info, busiest_ws, active_wt = _parse_diagnostics_payload(local_res if ok_local else None)

    if ok_local and app_info["rendererMb"] >= 2200.0:
        extra_findings.append(
            {
                "id": "orca-renderer-bloat",
                "dimension": "runtime_watchdog",
                "severity": "warning",
                "title": tr(
                    lang,
                    f"Orca 渲染进程内存偏高 ({app_info['rendererMb']:.0f} MiB)",
                    f"High Orca renderer memory ({app_info['rendererMb']:.0f} MiB)",
                ),
                "evidence": tr(
                    lang,
                    f"Main={app_info['mainMb']:.0f} MiB, Renderer={app_info['rendererMb']:.0f} MiB, Total={app_info['totalMb']:.0f} MiB",
                    f"Main={app_info['mainMb']:.0f} MiB, Renderer={app_info['rendererMb']:.0f} MiB, Total={app_info['totalMb']:.0f} MiB",
                ),
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            }
        )

    try:
        local_name = socket.gethostname().split(".")[0][:32] or tr(lang, "本机", "This Computer")
    except OSError:
        local_name = tr(lang, "本机", "This Computer")

    local_mem_pct = host_info["memoryUsagePercent"]
    local_cpu_pct = host_info["cpuPercent"]
    if not ok_local:
        local_status = "offline"
    elif (isinstance(local_mem_pct, float) and local_mem_pct >= 88.0) or (
        isinstance(local_cpu_pct, float) and local_cpu_pct >= 85.0
    ):
        local_status = "strained"
    else:
        local_status = "online"

    fleet_nodes: list[dict[str, Any]] = [
        {
            "id": "local",
            "name": local_name,
            "isLocal": True,
            "status": local_status,
            "cpuPercent": local_cpu_pct,
            "memoryUsagePercent": local_mem_pct,
            "usedMemoryGb": host_info["usedMemoryGb"],
            "totalMemoryGb": host_info["totalMemoryGb"],
            "activeWorktrees": active_wt,
            "orcaAppMb": app_info["totalMb"] if ok_local else None,
            "note": "" if ok_local else redact_text(local_err)[:120],
        }
    ]

    if include_fleet:
        ok_env, env_res, _, _ = _run_orca_envelope(paths, ["environment", "list", "--json"], timeout=8)
        raw_envs = env_res.get("environments") if isinstance(env_res, dict) else []
        candidates: list[tuple[str, str]] = []
        seen_keys: set[str] = set()
        for env_item in raw_envs if isinstance(raw_envs, list) else []:
            if not isinstance(env_item, dict):
                continue
            eid = str(env_item.get("id") or "").strip()
            if not eid:
                continue
            rt_id = str(env_item.get("runtimeId") or "").strip()
            if local_rt_id and rt_id and rt_id == local_rt_id:
                continue
            dedup_key = rt_id or eid
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            ename = redact_text(str(env_item.get("name") or eid))[:32]
            candidates.append((eid, ename))
            if len(candidates) >= 6:
                break

        def _probe_remote(item: tuple[str, str]) -> tuple[dict[str, Any], dict[str, Any] | None]:
            eid, ename = item
            ok_r, r_res, _, r_err = _run_orca_envelope(
                paths, ["--environment", eid, "diagnostics", "memory", "--json"], timeout=6
            )
            if not ok_r:
                return (
                    {
                        "id": eid,
                        "name": ename,
                        "isLocal": False,
                        "status": "offline",
                        "cpuPercent": None,
                        "memoryUsagePercent": None,
                        "usedMemoryGb": None,
                        "totalMemoryGb": None,
                        "activeWorktrees": 0,
                        "orcaAppMb": None,
                        "note": redact_text(r_err)[:120],
                    },
                    None,
                )
            r_app, r_host, _, r_active = _parse_diagnostics_payload(r_res)
            r_mem_pct = r_host["memoryUsagePercent"]
            r_cpu_pct = r_host["cpuPercent"]
            r_strained = (isinstance(r_mem_pct, float) and r_mem_pct >= 88.0) or (
                isinstance(r_cpu_pct, float) and r_cpu_pct >= 85.0
            )
            fnd = None
            if isinstance(r_mem_pct, float) and r_mem_pct >= 90.0:
                fnd = {
                    "id": f"fleet-strained-{eid[:8]}",
                    "dimension": "mac_vitals_and_orphans",
                    "severity": "warning",
                    "title": tr(
                        lang,
                        f"配对节点 {ename} 内存紧张 ({r_mem_pct:.1f}%)",
                        f"Paired node {ename} memory strained ({r_mem_pct:.1f}%)",
                    ),
                    "evidence": (
                        f"RAM {r_host['usedMemoryGb']}/{r_host['totalMemoryGb']} GB, activeWT={r_active}"
                    ),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            return (
                {
                    "id": eid,
                    "name": ename,
                    "isLocal": False,
                    "status": "strained" if r_strained else "online",
                    "cpuPercent": r_cpu_pct,
                    "memoryUsagePercent": r_mem_pct,
                    "usedMemoryGb": r_host["usedMemoryGb"],
                    "totalMemoryGb": r_host["totalMemoryGb"],
                    "activeWorktrees": r_active,
                    "orcaAppMb": r_app["totalMb"],
                    "note": "",
                },
                fnd,
            )

        if candidates:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as r_pool:
                for r_node, r_fnd in r_pool.map(_probe_remote, candidates):
                    fleet_nodes.append(r_node)
                    if r_fnd is not None:
                        extra_findings.append(r_fnd)

    return app_info, busiest_ws, fleet_nodes, extra_findings


def _get_trash_dir() -> Path:
    custom = os.environ.get("ORCA_DOCTOR_TRASH_DIR", "").strip()
    return Path(custom) if custom else (Path.home() / ".Trash")


def _move_to_trash(src: Path, trash_dir: Path | None = None) -> Path:
    """Safely move a verified non-symlink, non-protected file into Trash."""
    if not _plain_db_dir(src.parent) or src.is_symlink() or not src.is_file() or is_protected_path(src):
        raise ValueError(f"Unsafe or missing file for trash move: {src}")
    dest_dir = trash_dir or _get_trash_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    if not _plain_dir(dest_dir):
        raise ValueError("Unsafe trash directory")
    dest = dest_dir / src.name
    if os.path.lexists(dest):
        dest = dest_dir / f"{src.name}.{time.time_ns()}.{os.getpid()}"
    shutil.move(str(src), str(dest))
    return dest


def _load_profile_doc(conn: sqlite3.Connection, domain: str, *, strict: bool = False) -> Any:
    try:
        row = conn.execute("SELECT payload FROM profile_state_documents WHERE domain = ?", (domain,)).fetchone()
    except sqlite3.Error:
        if strict:
            raise
        return None
    if not row:
        return None
    try:
        return json.loads(row[0])
    except (TypeError, ValueError) as exc:
        if strict:
            raise sqlite3.OperationalError("Invalid profile document") from exc
        return None


def _extract_active_worktree_sets(wt_res: Any) -> tuple[int, set[str], set[str]]:
    """Extract live active worktree count, protected paths, and protected repo IDs."""
    active_wt_count = 0
    active_paths: set[str] = set()
    active_repo_ids: set[str] = set()
    if not isinstance(wt_res, dict):
        return 0, active_paths, active_repo_ids
    for w in wt_res.get("worktrees") or []:
        if not isinstance(w, dict):
            continue
        live_terms = w.get("liveTerminalCount")
        is_working = w.get("status") == "working" or (isinstance(live_terms, int) and live_terms > 0)
        if not is_working:
            agents = w.get("agents") or w.get("agentSessions") or []
            if any(isinstance(ag, dict) and ag.get("status") in ("working", "running", "active") for ag in agents):
                is_working = True
        if is_working:
            active_wt_count += 1
        ws_status = str(w.get("workspaceStatus") or "")
        # Protect explicitly active or in-progress worktrees (skip non-git root folder workspaces from masking child repos)
        is_folder_ws = w.get("workspaceKind") == "folder-workspace" or str(w.get("repoId") or "").startswith("folder-workspace:")
        if is_working or (ws_status in ("in-progress", "working", "running", "active") and not is_folder_ws):
            p = str(w.get("path") or "").strip()
            rid = str(w.get("repoId") or "").strip()
            if p and (w.get("branch") or is_working):
                active_paths.add(os.path.realpath(p))
            if rid:
                active_repo_ids.add(rid)
    return active_wt_count, active_paths, active_repo_ids


def _is_path_under_any(repo_path: str, active_paths: set[str]) -> bool:
    if not active_paths:
        return False
    rp = os.path.realpath(repo_path)
    for ap in active_paths:
        if rp == ap or ap.startswith(rp + os.sep):
            return True
    return False


def _collect_stale_git_repos(
    paths: DoctorPaths,
    active_wt_paths: set[str] | None = None,
    active_repo_ids: set[str] | None = None,
    stale_days: int = 14,
) -> list[dict[str, Any]]:
    """Find visible git repos that are clean, have no active worktree, and had no commit >= stale_days."""
    ok_r, r_res, _ = _run_orca_json(paths, ["repo", "list", "--json"], timeout=8)
    if not ok_r or not isinstance(r_res, dict):
        return []
    repos = r_res.get("repos")
    if not isinstance(repos, list):
        return []

    prot_paths = active_wt_paths or set()
    prot_ids = active_repo_ids or set()
    candidates: list[dict[str, Any]] = []
    for r in repos:
        if not isinstance(r, dict):
            continue
        if r.get("kind") != "git" or r.get("hiddenAt"):
            continue
        rid = str(r.get("id") or "").strip()
        rpath = str(r.get("path") or "").strip()
        if not rid or not rpath or rid in prot_ids or is_protected_path(rpath):
            continue
        if _is_path_under_any(rpath, prot_paths):
            continue
        rp_obj = Path(rpath)
        if not rp_obj.is_dir() or not (rp_obj / ".git").exists():
            continue
        candidates.append(
            {
                "id": rid,
                "displayName": redact_text(str(r.get("displayName") or rp_obj.name))[:40],
                "path": rpath,
            }
        )

    if not candidates:
        return []

    now_sec = time.time()
    cutoff_sec = stale_days * 86400

    def _inspect_repo(item: dict[str, Any]) -> dict[str, Any] | None:
        rpath = item["path"]
        rc_st, out_st, _ = _run_cmd(["git", "-C", rpath, "status", "--porcelain"], timeout=4)
        if rc_st != 0 or out_st.strip():
            return None
        rc_log, out_log, _ = _run_cmd(["git", "-C", rpath, "log", "-1", "--format=%ct"], timeout=4)
        raw_ts = out_log.strip()
        if rc_log != 0 or not raw_ts.isdigit():
            return None
        age_sec = now_sec - int(raw_ts)
        if age_sec < cutoff_sec:
            return None
        return {
            **item,
            "inactiveDays": int(age_sec // 86400),
        }

    stale: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(_inspect_repo, candidates):
            if res is not None:
                stale.append(res)
    stale.sort(key=lambda x: x["inactiveDays"], reverse=True)
    return stale


def _collect_reclaimable_files(paths: DoctorPaths) -> list[dict[str, Any]]:
    """Collect safe-to-trash rotated Orca logs and old profile DB backups (keeping 2 newest)."""
    items: list[dict[str, Any]] = []
    logs_dir = paths.orca_support_dir / "logs"
    if _plain_dir(paths.orca_support_dir) and _plain_dir(logs_dir):
        try:
            for p in sorted(logs_dir.iterdir()):
                if not p.is_file() or p.is_symlink() or is_protected_path(p):
                    continue
                if RE_ROTATED_LOG.match(p.name):
                    try:
                        sz = p.stat().st_size
                    except OSError:
                        continue
                    items.append(
                        {
                            "path": str(p),
                            "name": p.name,
                            "kind": "rotated_log",
                            "sizeBytes": sz,
                        }
                    )
        except OSError:
            pass

    prof_dir = paths.orca_support_dir / "profiles" / "local-default"
    if _plain_db_dir(prof_dir):
        backups: list[tuple[float, str, Path, int]] = []
        try:
            for p in prof_dir.iterdir():
                if not p.is_file() or p.is_symlink() or is_protected_path(p):
                    continue
                if p.name.startswith("profile-state.db.backup."):
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    backups.append((st.st_mtime, p.name, p, st.st_size))
        except OSError:
            pass
        backups.sort(key=lambda t: (t[0], t[1]), reverse=True)
        for _, name, p, sz in backups[2:]:
            items.append(
                {
                    "path": str(p),
                    "name": name,
                    "kind": "old_backup",
                    "sizeBytes": sz,
                }
            )
    return items


def _collect_releasable_workers(paths: DoctorPaths) -> list[dict[str, Any]]:
    """Collect settled local worker terminals in official reclaimable accounting state."""
    ok_w, w_res, _ = _run_orca_json(
        paths,
        ["orchestration", "worker-list", "--terminal-state", "reclaimable", "--json"],
        timeout=8,
    )
    if not ok_w or not isinstance(w_res, dict):
        return []
    workers = w_res.get("workers")
    if not isinstance(workers, list):
        return []
    out: list[dict[str, Any]] = []
    for w in workers:
        if not isinstance(w, dict):
            continue
        if w.get("terminalState") != "reclaimable":
            continue
        if w.get("liveness") != "exited":
            continue
        host = str(w.get("host") or "").strip()
        if host != "local":
            continue
        did = str(w.get("dispatchId") or "").strip()
        if not re.match(r"^ctx_[A-Za-z0-9_-]{4,64}$", did):
            continue
        out.append(
            {
                "dispatchId": did,
                "state": str(w.get("state") or ""),
                "agent": str(w.get("agent") or ""),
                "terminal": str(w.get("terminal") or ""),
            }
        )
    return out


BUILD_CACHE_DIRS = ("node_modules", ".next", "target", ".venv", ".build", "dist")
EXCLUSIVE_CACHE_WARN_BYTES = 64 * 1024 * 1024
_MAX_IDLE_WORKTREES = 40
_CACHE_SCAN_MAX_FILES = 50_000
_CACHE_SCAN_BUDGET_SECONDS = 2.0
_WORKTREE_BUSY_STATES = {"working", "running", "active", "in-progress"}
_RECLAIM_SELECTOR_DENY = {"current", "active"}
_PROTECTED_BRANCHES = {"main", "master", "trunk", "head"}
_CLEANNEST_SITE = "https://cleannest.si"
_GIT_SUBCOMMANDS = {"status", "rev-parse", "merge-base"}


def _git_ro(path: Path, args: list[str], timeout: float = 5) -> tuple[int, str, str]:
    """Read-only git. --no-optional-locks skips the optional index refresh write."""
    if not args or args[0] not in _GIT_SUBCOMMANDS:
        return 1, "", "refused git subcommand"
    return _run_cmd(["git", "--no-optional-locks", "-C", str(path), *args], timeout=timeout)


def _pr_record(entry: dict[str, Any]) -> dict[str, Any]:
    for key in ("linkedPR", "linkedPr", "pullRequest", "pr"):
        value = entry.get(key)
        if isinstance(value, dict):
            return value
    return {}


def _pr_is_merged(entry: dict[str, Any], pr: dict[str, Any]) -> bool:
    if entry.get("prMerged") is True or entry.get("merged") is True or pr.get("merged") is True:
        return True
    state = str(pr.get("state") or pr.get("status") or entry.get("prState") or "").strip().lower()
    return state == "merged"


def _is_main_worktree(entry: dict[str, Any]) -> bool:
    if any(entry.get(key) is True for key in ("isMain", "isMainWorktree", "main", "isPrimary")):
        return True
    role = str(entry.get("role") or entry.get("worktreeRole") or "").strip().lower()
    return role in {"main", "primary", "root"}


def _live_is_zero(entry: dict[str, Any]) -> bool:
    """True only when every present live counter is exactly zero. A missing counter fails closed."""
    # Attached PTY and an unverifiable terminal mean we cannot prove the worktree is idle.
    if entry.get("hasAttachedPty") is True:
        return False
    if entry.get("unverifiableTerminalCount") is not None:
        val = entry.get("unverifiableTerminalCount")
        if not (not isinstance(val, bool) and isinstance(val, int) and val == 0):
            return False
    verdict = entry.get("terminalVerdict")
    if verdict is not None:
        if not isinstance(verdict, str) or verdict.strip().lower() != "none":
            return False
    seen: list[int] = []
    for key in ("live", "liveTerminalCount", "liveCount"):
        if key not in entry or entry.get(key) is None:
            continue
        raw = entry.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, str)):
            return False
        if isinstance(raw, int):
            seen.append(raw)
            continue
        text = raw.strip()
        if not re.fullmatch(r"\d{1,6}", text):
            return False
        seen.append(int(text))
    return bool(seen) and all(value == 0 for value in seen)


def _worktree_is_busy(entry: dict[str, Any]) -> bool:
    # workspaceStatus is the board column and defaults to in-progress, so it is not a busy signal.
    for key in ("status", "sidebarStatus"):
        if str(entry.get(key) or "").strip().lower() in _WORKTREE_BUSY_STATES:
            return True
    agents = entry.get("agents") or entry.get("agentSessions") or []
    if not isinstance(agents, list):
        return False
    for agent in agents:
        if not isinstance(agent, dict):
            continue
        if str(agent.get("state") or "").strip().lower() in _WORKTREE_BUSY_STATES:
            return True
        if str(agent.get("status") or "").strip().lower() in _WORKTREE_BUSY_STATES:
            return True
        activity = agent.get("activity")
        if isinstance(activity, dict) and str(activity.get("status") or "").strip().lower() in _WORKTREE_BUSY_STATES:
            return True
    return False


def _worktree_selector(entry: dict[str, Any]) -> str:
    for key in ("worktreeId", "id", "selector"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _reclaim_command(selector: str) -> str | None:
    """Official managed remove. The selector is passed only via --worktree."""
    sel = selector.strip()
    if not sel or len(sel) > 200 or sel.startswith("-"):
        return None
    if sel.lower() in _RECLAIM_SELECTOR_DENY:
        return None
    if any(ch in sel for ch in "\n\r\x00"):
        return None
    if "--force" in sel.lower():
        return None
    command = f"orca worktree rm --worktree {shlex.quote(sel)} --delete-branch"
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    if parts != ["orca", "worktree", "rm", "--worktree", sel, "--delete-branch"]:
        return None
    if "--force" in command.lower():
        return None
    return command


def _git_worktree_clean(path: Path) -> bool:
    rc, out, _ = _git_ro(path, ["status", "--porcelain", "--untracked-files=all"])
    return rc == 0 and not out.strip()


def _git_head_sha(path: Path) -> str:
    rc, out, _ = _git_ro(path, ["rev-parse", "HEAD"])
    sha = out.strip().lower()
    if rc != 0 or not re.fullmatch(r"[0-9a-f]{7,64}", sha):
        return ""
    return sha


def _git_branch_name(path: Path) -> str:
    rc, out, _ = _git_ro(path, ["rev-parse", "--abbrev-ref", "HEAD"])
    if rc != 0:
        return ""
    return out.strip()


def _resolve_trunk_sha(path: Path, entry: dict[str, Any], pr: dict[str, Any]) -> str:
    names: list[str] = []
    for source in (entry, pr):
        for key in ("baseBranch", "baseRefName", "baseRef", "targetBranch"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                names.append(value.strip())
    names.extend(["main", "master", "trunk"])
    seen: set[str] = set()
    for name in names:
        if name in seen or name.startswith("-") or ".." in name.split("/"):
            continue
        seen.add(name)
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", name):
            continue
        # Prefer the remote trunk. A local base can lag behind the squash commit on origin.
        refs = [name]
        if not name.startswith("refs/") and not name.startswith("origin/"):
            refs.insert(0, f"refs/remotes/origin/{name}")
        for ref in refs:
            rc, out, _ = _git_ro(path, ["rev-parse", "--verify", "--quiet", ref])
            sha = out.strip().lower()
            if rc == 0 and re.fullmatch(r"[0-9a-f]{7,64}", sha):
                return sha
    return ""


def _normalize_sha(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip().lower()
    if re.fullmatch(r"[0-9a-f]{7,64}", text):
        return text
    return ""


def _sha_agrees(left: str, right: str) -> bool:
    """Case-insensitive full SHA match, including a shorter abbreviation of the same commit."""
    if not left or not right:
        return False
    if left == right:
        return True
    short, full = (left, right) if len(left) <= len(right) else (right, left)
    return len(short) >= 7 and full.startswith(short)


def _carried_head_matches(entry: dict[str, Any], pr: dict[str, Any], head: str) -> bool:
    """Fail closed when a recorded merge head is not the worktree HEAD."""
    carried: list[str] = []
    for source in (entry, pr):
        if not isinstance(source, dict):
            continue
        for key in ("headSha", "headRefOid"):
            if key not in source or source.get(key) in (None, ""):
                continue
            sha = _normalize_sha(source.get(key))
            if not sha:
                return False
            carried.append(sha)
    if not carried:
        return True
    if not head:
        return False
    head_norm = head.lower()
    return all(_sha_agrees(sha, head_norm) for sha in carried)


def _resolved_sha(path: Path, rev: str) -> str:
    rc, out, _ = _git_ro(path, ["rev-parse", "--verify", "--quiet", rev])
    sha = out.strip().lower()
    if rc == 0 and re.fullmatch(r"[0-9a-f]{7,64}", sha):
        return sha
    return ""


def _safe_branch_ref(branch: str) -> str:
    text = branch.strip()
    if not text or text.startswith("-") or ".." in text.split("/"):
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", text):
        return ""
    return text


def _upstream_contains_head(path: Path, branch: str) -> bool:
    """True when no upstream exists, or HEAD is an ancestor of that upstream.

    A non-zero result means the local branch has commits the upstream does not,
    so the worktree must not be reclaimed.
    """
    upstream = _resolved_sha(path, "@{upstream}")
    if not upstream:
        token = _safe_branch_ref(branch)
        if token:
            upstream = _resolved_sha(path, f"refs/remotes/origin/{token}")
    if not upstream:
        return True
    rc, _, _ = _git_ro(path, ["merge-base", "--is-ancestor", "HEAD", upstream])
    return rc == 0


def _classify_merged_head(
    path: Path,
    head: str,
    trunk: str,
    entry: dict[str, Any] | None = None,
    pr: dict[str, Any] | None = None,
    branch: str = "",
) -> str:
    """Return squash when HEAD is not in the trunk history, else merged.

    A squash merge writes a new trunk commit, so the worktree SHA differs from
    the trunk tip and `git branch --merged` does not see it. A normal merge
    leaves HEAD as an ancestor of the trunk tip.
    """
    if entry is not None and not _carried_head_matches(entry, pr or {}, head):
        return ""
    if branch and not _upstream_contains_head(path, branch):
        return ""
    if not head or not trunk or head == trunk:
        return ""
    rc, _, _ = _git_ro(path, ["merge-base", "--is-ancestor", head, trunk])
    if rc == 0:
        return "merged"
    # Exit 1 means "not an ancestor" (the squash case). Any other failure stays closed.
    if rc == 1:
        return "squash"
    return ""


def _load_worktree_rows(paths: DoctorPaths, wt_res: Any | None) -> list[dict[str, Any]]:
    if wt_res is None:
        ok, wt_res, _ = _run_orca_json(paths, ["worktree", "ps", "--since", "30d", "--json"], timeout=8)
        if not ok:
            return []
    if not isinstance(wt_res, dict):
        return []
    rows = wt_res.get("worktrees")
    if not isinstance(rows, list):
        return []
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = (_worktree_selector(row), str(row.get("path") or ""))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    # Drop the main checkout, folder workspaces, and bot home before the cap so they
    # cannot crowd real child worktrees out of the scan.
    candidates = [row for row in deduped if not _is_main_worktree(row) and not _is_folder_or_bot_home(row)]
    return candidates[:_MAX_IDLE_WORKTREES]


def _is_folder_or_bot_home(entry: dict[str, Any]) -> bool:
    if entry.get("workspaceKind") == "folder-workspace" or entry.get("botHome") is True:
        return True
    selector = _worktree_selector(entry)
    if selector.startswith("folder:"):
        return True
    if str(entry.get("repoId") or "").startswith("folder-workspace:"):
        return True
    return False


def _idle_child_path(entry: dict[str, Any]) -> Path | None:
    if _is_main_worktree(entry) or _is_folder_or_bot_home(entry):
        return None
    if not _live_is_zero(entry) or _worktree_is_busy(entry):
        return None
    raw = str(entry.get("path") or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    try:
        if path.is_symlink() or not path.is_dir() or is_protected_path(path):
            return None
    except OSError:
        return None
    if not (path / ".git").exists():
        return None
    return path


def _worktree_short_name(entry: dict[str, Any], path: Path | None = None) -> str:
    """Prefer a human label. Skip repoUuid::/path selectors that are not names."""
    for key in ("displayName", "worktreeName", "name"):
        value = entry.get(key)
        if not isinstance(value, str):
            continue
        text = value.strip()
        if not text or "::" in text:
            continue
        return text
    if path is not None and path.name:
        return path.name
    raw = str(entry.get("path") or "").strip()
    if raw:
        leaf = Path(raw).name
        if leaf and "::" not in leaf:
            return leaf
    return "worktree"


def _classify_reclaimable(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    reclaimable: list[dict[str, Any]] = []
    for entry in entries:
        if entry.get("defaultBranch") is True:
            continue
        path = _idle_child_path(entry)
        if path is None:
            continue
        pr = _pr_record(entry)
        if not _pr_is_merged(entry, pr):
            continue
        if not _git_worktree_clean(path):
            continue
        branch_raw = _git_branch_name(path)
        branch = branch_raw.lower()
        if not branch or branch in _PROTECTED_BRANCHES:
            continue
        head = _git_head_sha(path)
        trunk = _resolve_trunk_sha(path, entry, pr)
        kind = _classify_merged_head(path, head, trunk, entry, pr, branch_raw)
        if not kind:
            continue
        selector = _worktree_selector(entry)
        command = _reclaim_command(selector)
        if command is None:
            continue
        name = _worktree_short_name(entry, path)
        reclaimable.append(
            {
                "selector": selector,
                "worktreeId": redact_text(selector)[:80],
                "name": redact_text(name)[:48],
                "path": redact_text(str(path))[:240],
                "mergeKind": kind,
                "headSha": head,
                "trunkSha": trunk,
                "command": command,
            }
        )
    return reclaimable


def _collect_squash_reclaimable_worktrees(paths: DoctorPaths, wt_res: Any | None = None) -> list[dict[str, Any]]:
    """Read-only list of idle, clean, non-main worktrees whose linked PR is merged.

    Includes squash merges. This function does not delete files or write SQLite.
    """
    return _classify_reclaimable(_load_worktree_rows(paths, wt_res))


class _CacheScanBudget:
    """Stop a cache walk before it can approach the worker time limit."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.visited = 0
        self.truncated = False

    def note(self) -> bool:
        """Count one directory entry. Return True when the caller must stop."""
        if self.truncated:
            return True
        elapsed = time.monotonic() - self.started
        if self.visited >= _CACHE_SCAN_MAX_FILES or elapsed >= _CACHE_SCAN_BUDGET_SECONDS:
            self.truncated = True
            return True
        self.visited += 1
        return False


def _exclusive_dir_bytes(root: Path, seen: set[tuple[int, int]], budget: _CacheScanBudget) -> tuple[int, int]:
    """Sum regular-file bytes with one stat per directory entry.

    Symlinks are not followed. Hard links (st_nlink > 1) are excluded.
    Protected directories are skipped without being entered.
    """
    size = 0
    files = 0
    if is_protected_path(root):
        return size, files
    try:
        root_stat = os.lstat(root)
    except OSError:
        return size, files
    if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
        return size, files
    stack: list[str] = [os.fspath(root)]
    while stack:
        if budget.truncated:
            break
        current = stack.pop()
        try:
            scanned = os.scandir(current)
        except OSError:
            continue
        with scanned:
            for entry in scanned:
                if budget.note():
                    break
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                mode = st.st_mode
                if stat.S_ISLNK(mode):
                    continue
                if stat.S_ISDIR(mode):
                    if entry.name in PROTECTED_DIR_NAMES or is_protected_path(entry.path):
                        continue
                    stack.append(entry.path)
                    continue
                if not stat.S_ISREG(mode) or st.st_nlink > 1:
                    continue
                if is_protected_path(entry.path):
                    continue
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                seen.add(key)
                size += int(st.st_size)
                files += 1
    return size, files


def _scan_exclusive_build_caches(worktrees: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum regular-file bytes exclusive to the scanned cache directories.

    st_nlink > 1 files are shared (pnpm and other hardlink stores) and are not
    counted. Remaining files are counted once per (st_dev, st_ino). Symlinks
    are not followed. A file-count or time budget stops the walk early and
    marks the result truncated. This function only stats files.
    """
    seen: set[tuple[int, int]] = set()
    budget = _CacheScanBudget()
    rows: list[dict[str, Any]] = []
    total = 0
    for entry in worktrees:
        if budget.truncated or not isinstance(entry, dict):
            continue
        root = Path(str(entry.get("path") or ""))
        try:
            if root.is_symlink() or not root.is_dir():
                continue
        except OSError:
            continue
        label = entry.get("worktreeId") or entry.get("selector") or ""
        short_name = _worktree_short_name(entry, root)
        for name in BUILD_CACHE_DIRS:
            if budget.truncated:
                break
            candidate = root / name
            try:
                if candidate.is_symlink() or not candidate.is_dir():
                    continue
            except OSError:
                continue
            size, files = _exclusive_dir_bytes(candidate, seen, budget)
            if size <= 0:
                continue
            total += size
            rows.append(
                {
                    "worktreeId": redact_text(str(label))[:80],
                    "worktreeName": redact_text(short_name)[:48],
                    "path": redact_text(str(candidate))[:240],
                    "kind": name,
                    "exclusiveBytes": size,
                    "fileCount": files,
                }
            )
    rows.sort(key=lambda row: int(row["exclusiveBytes"]), reverse=True)
    return {
        "totalExclusiveBytes": total,
        "totalExclusiveMb": round(total / 1048576, 2),
        "items": rows[:24],
        "truncated": budget.truncated,
        "deletesFiles": False,
        "cleanNest": {
            "site": _CLEANNEST_SITE,
            "deletesFiles": False,
            "guidance": (
                "Open CleanNest at cleannest.si, or the local CleanNest app, and review these cache paths. "
                "Doctor does not delete files."
            ),
        },
    }


def _idle_cache_targets(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    for entry in entries:
        path = _idle_child_path(entry)
        if path is None:
            continue
        targets.append(
            {
                "path": str(path),
                "worktreeId": _worktree_selector(entry) or path.name,
                "displayName": _worktree_short_name(entry, path),
                "worktreeName": _worktree_short_name(entry, path),
            }
        )
    return targets


def _localize_cache_guidance(cache: dict[str, Any], lang: str) -> dict[str, Any]:
    localized = dict(cache)
    clean = dict(cache.get("cleanNest") or {})
    clean["guidance"] = tr(
        lang,
        "在 CleanNest（cleannest.si）或本机 CleanNest App 中查看这些缓存路径。Doctor 不删除文件。",
        "Open CleanNest at cleannest.si, or the local CleanNest app, and review these cache paths. Doctor does not delete files.",
    )
    clean["site"] = _CLEANNEST_SITE
    clean["deletesFiles"] = False
    localized["cleanNest"] = clean
    localized["deletesFiles"] = False
    return localized


def _empty_exclusive_cache() -> dict[str, Any]:
    return _scan_exclusive_build_caches([])


def _worktree_hygiene_findings(
    reclaimable: list[dict[str, Any]], cache: dict[str, Any], lang: str
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if reclaimable:
        squash_n = sum(1 for row in reclaimable if row.get("mergeKind") == "squash")
        commands = [str(row["command"]) for row in reclaimable if isinstance(row.get("command"), str)]
        findings.append(
            {
                "id": "squash-merged-idle-worktrees",
                "dimension": "mac_vitals_and_orphans",
                "severity": "warning",
                "title": tr(
                    lang,
                    f"可回收已合并闲置工作区（{len(reclaimable)}）",
                    f"Idle merged worktrees can be reclaimed ({len(reclaimable)})",
                ),
                "groupKey": "squash-merged-idle-worktrees",
                "groupTitle": tr(lang, "已合并闲置工作区", "Idle merged worktrees"),
                "summary": tr(
                    lang,
                    f"{len(reclaimable)} 个干净且无活动终端的子工作区，其中 {squash_n} 个是 Squash 合并（提交不同于主干）",
                    f"{len(reclaimable)} clean idle child worktree(s), {squash_n} squash-merged with a commit different from the trunk",
                ),
                "hint": tr(
                    lang,
                    "复制官方 orca worktree rm 命令。Doctor 只识别，不删除。",
                    "Copy the official orca worktree rm command. Doctor only identifies; it does not delete.",
                ),
                "evidence": " ; ".join(
                    f"{row['worktreeId']} {row['mergeKind']} {str(row['headSha'])[:12]}!={str(row['trunkSha'])[:12]}"
                    for row in reclaimable[:6]
                ),
                "steps": [
                    tr(
                        lang,
                        "再确认该工作区没有活动终端，并且没有未提交或未跟踪的改动。",
                        "Confirm again that the worktree has no live terminal and no uncommitted or untracked changes.",
                    ),
                    tr(
                        lang,
                        "只运行复制出来的官方命令。工作区变脏或仍有活动终端时 Orca 会拒绝。",
                        "Run only the copied official command. Orca refuses when the tree is dirty or a terminal is still live.",
                    ),
                ],
                "copyCommands": [
                    {
                        "id": f"reclaim-{idx}",
                        "label": tr(lang, "复制回收命令", "Copy reclaim command"),
                        "text": cmd,
                    }
                    for idx, cmd in enumerate(commands[:8], start=1)
                ],
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            }
        )
    total = int(cache.get("totalExclusiveBytes") or 0)
    if total >= EXCLUSIVE_CACHE_WARN_BYTES:
        top = cache.get("items") if isinstance(cache.get("items"), list) else []
        detail = ", ".join(
            f"{item.get('kind')} {round(int(item.get('exclusiveBytes') or 0) / 1048576, 1)} MiB"
            for item in top[:4]
            if isinstance(item, dict)
        )
        findings.append(
            {
                "id": "idle-worktree-exclusive-cache",
                "dimension": "mac_vitals_and_orphans",
                "severity": "warning",
                "title": tr(
                    lang,
                    f"闲置工作区独占构建缓存约 {round(total / 1048576, 1)} MiB",
                    f"Idle worktrees hold about {round(total / 1048576, 1)} MiB of exclusive build cache",
                ),
                "groupKey": "idle-worktree-exclusive-cache",
                "groupTitle": tr(lang, "独占构建缓存", "Exclusive build cache"),
                "summary": tr(
                    lang,
                    "统计已按 inode 去重，并排除了硬链接共享文件。"
                    + ("本次提前停止，数字只覆盖已扫描的部分。" if cache.get("truncated") else ""),
                    "The total dedupes inodes and excludes hardlinked shared files."
                    + (
                        " The scan stopped early, so the number covers only the part already read."
                        if cache.get("truncated")
                        else ""
                    ),
                ),
                "hint": tr(
                    lang,
                    "用 CleanNest 查看这些路径。Doctor 不删除文件。",
                    "Review these paths in CleanNest. Doctor does not delete files.",
                ),
                "evidence": detail or tr(lang, "无明细", "No breakdown"),
                "steps": [
                    tr(
                        lang,
                        "打开 cleannest.si 或本机 CleanNest，按列表核对缓存目录。",
                        "Open cleannest.si or the local CleanNest app and check the listed cache directories.",
                    )
                ],
                "copyCommands": [
                    {
                        "id": "cleannest-site",
                        "label": tr(lang, "复制 CleanNest 地址", "Copy CleanNest link"),
                        "text": _CLEANNEST_SITE,
                    }
                ],
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            }
        )
    return findings


def _build_worktree_hygiene(paths: DoctorPaths, wt_res: Any | None, lang: str) -> dict[str, Any]:
    """Read-only squash inventory and exclusive cache stats. No deletes and no SQLite writes."""
    try:
        loaded = _load_worktree_rows(paths, wt_res)
        reclaimable = _classify_reclaimable(loaded)
        cache = _localize_cache_guidance(_scan_exclusive_build_caches(_idle_cache_targets(loaded)), lang)
    except OSError:
        reclaimable = []
        cache = _localize_cache_guidance(_empty_exclusive_cache(), lang)
    report = {
        "readOnly": True,
        "deletesFiles": False,
        "writesSqlite": False,
        "squashReclaimable": reclaimable,
        "exclusiveBuildCache": cache,
    }
    return {"report": report, "findings": _worktree_hygiene_findings(reclaimable, cache, lang)}

def _manual_cleanup(preview: dict[str, Any], lang: str) -> dict[str, Any]:
    count = preview["count"]
    command = "orca workspace cleanup preview --json"
    message = tr(
        lang,
        f"未自动清理工作区。请手动核对候选项（{count} 项）：{command}。执行时会重新评估规则。",
        f"Workspace cleanup skipped. Review {count} candidate(s) manually with {command}. Rules are re-evaluated at execution.",
    )
    if preview.get("available") is False:
        message = tr(lang, f"无法核验清理预览，未自动清理工作区。请手动检查：{command}",
                     f"Preview unavailable. Workspace cleanup skipped. Check manually with {command}.")
    return {"id": "run_workspace_cleanup", "preview": preview, "message": message,
            "previewCommand": command, "manualCommand": "orca workspace cleanup run --json"}


def _collect_cleanup_candidates(paths: DoctorPaths) -> dict[str, Any]:
    """Preview Orca workspace cleanup candidates strictly read-only."""
    ok_c, c_res, _ = _run_orca_json(paths, ["workspace", "cleanup", "preview", "--json"], timeout=8)
    if not ok_c or not isinstance(c_res, dict):
        return {"count": 0, "reclaimMb": 0.0, "names": [], "available": False}
    rows = c_res.get("rows")
    if not isinstance(rows, list):
        return {"count": 0, "reclaimMb": 0.0, "names": [], "available": False}
    remove_rows = [
        r
        for r in rows
        if isinstance(r, dict) and isinstance(r.get("evaluation"), dict) and r["evaluation"].get("action") == "remove"
    ]
    total_bytes = sum(int(_safe_float(r.get("sizeBytes"), 0.0)) for r in remove_rows)
    names = [
        redact_text(f"{r.get('repoName') or ''}/{r.get('displayName') or ''}".strip("/"))[:40]
        for r in remove_rows[:4]
    ]
    return {
        "count": len(remove_rows),
        "reclaimMb": round(total_bytes / 1048576.0, 2),
        "names": [n for n in names if n],
    }


def _orphan_identity(pid: int, name: str) -> str | None:
    """Fail-closed ps check verifying ppid==1 and not a protected Orca/system process."""
    if pid <= 1 or pid == os.getpid() or pid == os.getppid():
        return None
    rc, out, _ = _run_cmd(["ps", "-o", "pid=,ppid=,lstart=,comm=,args=", "-p", str(pid)], timeout=4)
    if rc != 0 or not out.strip():
        return None
    line = out.strip()
    parts = line.split(None, 8)
    if len(parts) < 8 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    parsed_pid, ppid = int(parts[0]), int(parts[1])
    if parsed_pid != pid or ppid != 1:
        return None
    cmd_text = line.lower()
    if any(kw in cmd_text for kw in PROTECTED_ORPHAN_COMM_KEYWORDS):
        return None
    if not name or Path(parts[7]).name != name or not re.fullmatch(r"\d{2}:\d{2}:\d{2}", parts[5]):
        return None
    # Compare fresh samples without retaining command arguments in the report.
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def _collect_reapable_orphan_pids(paths: DoctorPaths) -> list[dict[str, Any]]:
    """Collect reapable orphan helper PIDs reported by CleanNest and double-checked via ps."""
    if not os.path.isfile(paths.cleannest_bin):
        return []
    rc, out, _ = _run_cmd([paths.cleannest_bin, "orphans", "--json"], timeout=6)
    if rc != 0 or not out.strip():
        return []
    try:
        data = json.loads(out)
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []
    raw_list: list[Any] = []
    for key in ("orphans", "reapable_orphans", "items"):
        val = data.get(key)
        if isinstance(val, list):
            raw_list.extend(val)
    seen_pids: set[int] = set()
    verified: list[dict[str, Any]] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        if item.get("is_reapable_orphan") is not True:
            continue
        pid_raw = item.get("pid")
        if not isinstance(pid_raw, int) or isinstance(pid_raw, bool) or pid_raw in seen_pids:
            continue
        seen_pids.add(pid_raw)
        process_name = str(item.get("process_name") or "")
        identity = _orphan_identity(pid_raw, process_name)
        if not identity:
            continue
        rss_bytes = _safe_float(item.get("rss_bytes") or item.get("memory_bytes") or 0.0)
        verified.append(
            {
                "pid": pid_raw,
                "processName": process_name,
                "identity": identity,
                "name": redact_text(str(item.get("display_name") or item.get("process_name") or f"pid-{pid_raw}"))[:40],
                "rssMb": round(rss_bytes / 1048576.0, 1),
            }
        )
    return verified


def _finalize_optimizer_with_process(
    opt_state: dict[str, Any],
    orca_process: dict[str, Any] | None,
    lang: str = "zh",
) -> dict[str, Any]:
    """Merge live Orca process footprint into optimizer state and compute smoothness score."""
    metrics = dict(opt_state.get("metrics") or {})
    main_mb = round(_safe_float((orca_process or {}).get("mainMb")), 1)
    renderer_mb = round(_safe_float((orca_process or {}).get("rendererMb")), 1)
    metrics["mainMb"] = main_mb
    metrics["rendererMb"] = renderer_mb

    setting_checks = list(opt_state.get("settingChecks") or [])
    auto_actions = list(opt_state.get("autoActions") or [])

    score = 100
    for sc in setting_checks:
        if sc.get("status") == "warn":
            score -= 10 if sc.get("id") in ("visual_blur", "tab_bloat") else 7

    if main_mb >= 700.0:
        score -= 12
    elif main_mb >= 450.0:
        score -= 6

    if renderer_mb >= 2200.0:
        score -= 12
    elif renderer_mb >= 1200.0:
        score -= 6

    session_total_mb = _safe_float(metrics.get("sessionDbMb")) + _safe_float(metrics.get("sessionWalMb"))
    if session_total_mb >= 200.0:
        score -= 8

    idle_repos = int(metrics.get("idleRepoCount") or 0)
    native_cleanup = metrics.get("nativeDiskCleanup") if isinstance(metrics.get("nativeDiskCleanup"), dict) else {}
    if idle_repos > 0 and not native_cleanup.get("active"):
        score -= min(10, idle_repos * 3)

    if _safe_float(metrics.get("rotatedLogMb")) >= 5.0:
        score -= 4

    if int(metrics.get("releasableWorkerCount") or 0) >= 5:
        score -= 6

    if any(a.get("id") == "sweep_orphan_mcps" for a in auto_actions):
        score -= 8

    score = max(0, min(100, int(round(score))))
    level = "smooth" if score >= 80 else ("moderate" if score >= 55 else "strained")

    actionable_count = len(auto_actions)
    total_reclaim_mb = round(sum(_safe_float(a.get("reclaimMb")) for a in auto_actions), 2)
    warn_settings_count = sum(1 for sc in setting_checks if sc.get("status") == "warn")

    if actionable_count > 0:
        reclaim_note = (
            tr(lang, f"（可释放 {total_reclaim_mb:.1f} MiB）", f" ({total_reclaim_mb:.1f} MiB reclaimable)")
            if total_reclaim_mb >= 0.1
            else ""
        )
        summary = tr(
            lang,
            f"可一键安全优化 {actionable_count} 项{reclaim_note} · {warn_settings_count} 项客户端设置待调优",
            f"{actionable_count} safe 1-click optimization(s) ready{reclaim_note} · {warn_settings_count} client setting(s) to tune",
        )
    elif warn_settings_count > 0:
        summary = tr(
            lang,
            f"在线项已精简 · {warn_settings_count} 项客户端设置可按下方路径调优",
            f"Online items lean · {warn_settings_count} client setting(s) can be tuned below",
        )
    else:
        summary = tr(
            lang,
            "Orca 运行态与客户端性能配置均已处于流畅推荐状态",
            "Both runtime hygiene and Orca performance settings are optimal",
        )

    return {
        "score": score,
        "level": level,
        "summary": summary,
        "actionableCount": actionable_count,
        "totalReclaimMb": total_reclaim_mb,
        "warnSettingsCount": warn_settings_count,
        "tunableSettingsCount": int(opt_state.get("tunableSettingsCount") or 0),
        "canRestoreSettings": bool(opt_state.get("canRestoreSettings")),
        "lastTuneSummary": opt_state.get("lastTuneSummary"),
        "metrics": metrics,
        "autoActions": auto_actions,
        "manualActions": opt_state.get("manualActions", []),
        "settingChecks": setting_checks,
    }


def _collect_performance_optimizer(
    paths: DoctorPaths,
    lang: str = "zh",
    orca_process: dict[str, Any] | None = None,
    active_wt_paths: set[str] | None = None,
    active_repo_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Read-only collection of Orca UI/process lag factors and safe online optimizations."""
    prof_dir = paths.orca_support_dir / "profiles" / "local-default"
    profile_db = prof_dir / "profile-state.db"

    settings: dict[str, Any] = {}
    ws_session: dict[str, Any] = {}
    folder_names: dict[str, str] = {}

    p_conn = _open_sqlite_ro(profile_db)
    if p_conn is not None:
        try:
            raw_set = _load_profile_doc(p_conn, "settings")
            if isinstance(raw_set, dict):
                settings = raw_set
            raw_ws = _load_profile_doc(p_conn, "workspaceSession")
            if isinstance(raw_ws, dict):
                ws_session = raw_ws
            raw_folders = _load_profile_doc(p_conn, "folderWorkspaces")
            if isinstance(raw_folders, list):
                for fw in raw_folders:
                    if isinstance(fw, dict) and fw.get("id") and fw.get("name"):
                        folder_names[f"folder:{fw['id']}"] = str(fw["name"])
        finally:
            p_conn.close()

    total_tabs = 0
    agent_tabs = 0
    busiest_ws_name: str | None = None
    busiest_ws_count = 0

    unified_tabs = ws_session.get("unifiedTabs")
    if isinstance(unified_tabs, dict):
        for wt_key, tab_list in unified_tabs.items():
            if not isinstance(tab_list, list) or not tab_list:
                continue
            cnt = len(tab_list)
            total_tabs += cnt
            for t in tab_list:
                if isinstance(t, dict) and (t.get("contentType") == "agent-session" or t.get("type") == "agent-session"):
                    agent_tabs += 1
            if cnt > busiest_ws_count:
                busiest_ws_count = cnt
                wt_str = str(wt_key or "")
                if wt_str in folder_names:
                    label = folder_names[wt_str]
                elif "::" in wt_str:
                    label = Path(wt_str.split("::", 1)[1]).name or wt_str
                else:
                    label = wt_str[:24]
                busiest_ws_name = redact_text(label)[:32]

    def _file_mb(p: Path) -> float:
        try:
            if not _plain_db_dir(p.parent):
                return 0.0
            info = p.lstat()
            return round(info.st_size / 1048576.0, 1) if stat.S_ISREG(info.st_mode) else 0.0
        except OSError:
            return 0.0

    session_db_path = paths.orca_support_dir / "agent-session-domain.db"
    if not session_db_path.is_file():
        session_db_path = prof_dir / "agent-session-domain.db"
    session_wal_path = Path(str(session_db_path) + "-wal")
    session_db_mb = _file_mb(session_db_path)
    session_wal_mb = _file_mb(session_wal_path)
    ai_vault_mb = _file_mb(paths.orca_support_dir / "ai-vault" / "session-search.sqlite")

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        f_repos = pool.submit(_collect_stale_git_repos, paths, active_wt_paths, active_repo_ids, 14)
        f_files = pool.submit(_collect_reclaimable_files, paths)
        f_workers = pool.submit(_collect_releasable_workers, paths)
        f_cleanup = pool.submit(_collect_cleanup_candidates, paths)
        f_orphans = pool.submit(_collect_reapable_orphan_pids, paths)

        stale_repos = f_repos.result()
        reclaim_files = f_files.result()
        releasable_workers = f_workers.result()
        cleanup_info = f_cleanup.result()
        reapable_orphans = f_orphans.result()

    rotated_log_bytes = sum(int(x.get("sizeBytes") or 0) for x in reclaim_files)
    rotated_log_mb = round(rotated_log_bytes / 1048576.0, 2)

    native_cleanup = _orca_native_disk_cleanup_active()
    folded_stale = 0
    folded_cleanup = 0
    auto_actions: list[dict[str, Any]] = []
    if reclaim_files:
        auto_actions.append(
            {
                "id": "trim_rotated_logs",
                "action": "trim_rotated_logs:auto",
                "title": tr(lang, "归档轮转日志与冗余库备份", "Archive rotated logs & old DB backups"),
                "detail": tr(
                    lang,
                    f"{len(reclaim_files)} 个历史文件（共 {rotated_log_mb:.1f} MiB，移入废纸篓可恢复，保留活跃日志与最新 2 份备份）",
                    f"{len(reclaim_files)} historical file(s) ({rotated_log_mb:.1f} MiB moved to Trash cleanly; keeps active logs & 2 newest backups)",
                ),
                "count": len(reclaim_files),
                "reclaimMb": rotated_log_mb,
                "reversible": True,
            }
        )

    if stale_repos:
        if native_cleanup:
            folded_stale = len(stale_repos)
        else:
            sample_txt = ", ".join(f"{r['displayName']} ({r['inactiveDays']}d)" for r in stale_repos[:3])
            if len(stale_repos) > 3:
                sample_txt += f" +{len(stale_repos) - 3}"
            auto_actions.append(
                {
                    "id": "hide_stale_repos",
                    "action": "hide_stale_repos:auto",
                    "title": tr(lang, "侧栏隐藏长期闲置 Git 仓库", "Hide stale clean Git repos from sidebar"),
                    "detail": tr(
                        lang,
                        f"{len(stale_repos)} 个超过 14 天未提交且无未提交改动的仓库：{sample_txt}（减少 git 轮询，可随时 unhide 恢复）",
                        f"{len(stale_repos)} clean repo(s) inactive ≥14d: {sample_txt} (cuts git polling; reversible via unhide)",
                    ),
                    "count": len(stale_repos),
                    "reclaimMb": 0.0,
                    "reversible": True,
                }
            )

    if releasable_workers:
        auto_actions.append(
            {
                "id": "release_settled_workers",
                "action": "release_settled_workers:auto",
                "title": tr(lang, "释放已结算 Worker 滞留终端", "Release reclaimable settled worker terminals"),
                "detail": tr(
                    lang,
                    f"{len(releasable_workers)} 个已结束 Worker 仍保留协调器自有终端句柄，可立即释放",
                    f"{len(releasable_workers)} finished worker(s) still hold reclaimable coordinator terminals",
                ),
                "count": len(releasable_workers),
                "reclaimMb": 0.0,
                "reversible": True,
            }
        )

    if native_cleanup:
        folded_cleanup = int(cleanup_info["count"])

    if reapable_orphans:
        orphan_mb = round(sum(_safe_float(o.get("rssMb")) for o in reapable_orphans), 1)
        sample_o = ", ".join(f"{o['name']}(#{o['pid']})" for o in reapable_orphans[:3])
        auto_actions.append(
            {
                "id": "sweep_orphan_mcps",
                "action": "sweep_orphan_mcps:auto",
                "title": tr(lang, "清退孤儿辅助子进程", "Sweep verified orphan helper processes"),
                "detail": tr(
                    lang,
                    f"{len(reapable_orphans)} 个 ppid=1 孤立子进程（{sample_o}，约 {orphan_mb:.0f} MiB RSS）",
                    f"{len(reapable_orphans)} verified ppid=1 orphan process(es): {sample_o} (~{orphan_mb:.0f} MiB RSS)",
                ),
                "count": len(reapable_orphans),
                "reclaimMb": orphan_mb,
                "reversible": False,
            }
        )

    # 6 项客户端流畅度设置真值核查（只读对照，用户调整后下次扫描自动变绿）
    win_mat = str(settings.get("windowMaterial") or "default")
    win_blur = bool(settings.get("windowBackgroundBlur", False))
    reduce_fx = bool(settings.get("reduceVisualEffects", False))
    blur_warn = win_mat == "blur" or win_blur or not reduce_fx

    ai_vault = settings.get("aiVaultSearch") if isinstance(settings.get("aiVaultSearch"), dict) else {}
    ai_enabled = bool(ai_vault.get("enabled", False))
    ai_days = ai_vault.get("historyDays")
    ai_days_unbounded = ai_days is None or (isinstance(ai_days, (int, float)) and ai_days > 30)
    ai_warn = ai_enabled and ai_days_unbounded

    chat_idle_min = _safe_float(settings.get("nativeChatIdleStopMinutes"), 30.0)
    hiber_on = bool(settings.get("experimentalAgentHibernation", False))
    hiber_ms = _safe_float(settings.get("agentHibernationIdleMs"), 1800000.0)
    hiber_min = round(hiber_ms / 60000.0, 1)
    idle_warn = chat_idle_min > 10.0 or hiber_ms > 600000.0 or not hiber_on

    show_ignored = bool(settings.get("showGitIgnoredFiles", False))
    pr_refresh = settings.get("prAutoRefresh")
    pr_refresh_str = str(pr_refresh) if pr_refresh is not None else "default"
    pr_warn = pr_refresh not in (False, "off", "manual", "minimal", "reduced", "none")

    tab_warn = total_tabs >= 20

    setting_checks = [
        {
            "id": "visual_blur",
            "status": "warn" if blur_warn else "ok",
            "title": tr(lang, "窗口毛玻璃与透明特效", "Window Blur & Transparency Effects"),
            "current": tr(
                lang,
                f"材质={win_mat} · 背景模糊={'开' if win_blur else '关'} · 减弱特效={'开' if reduce_fx else '关'}",
                f"material={win_mat} · blur={'on' if win_blur else 'off'} · reduceFX={'on' if reduce_fx else 'off'}",
            ),
            "recommended": tr(lang, "关闭背景模糊/毛玻璃，开启减弱视觉效果", "Disable window blur & enable Reduce Visual Effects"),
            "path": tr(
                lang,
                "设置 → 外观 → 窗口材质 / 减弱视觉效果",
                "Settings → Appearance → Window Material / Reduce Visual Effects",
            ),
        },
        {
            "id": "ai_vault_unbounded",
            "status": "warn" if ai_warn else "ok",
            "title": tr(lang, "AI Vault 全历史索引写入", "AI Vault Search History Scope"),
            "current": (
                tr(lang, f"已关闭（索引库 {ai_vault_mb:.1f} MiB）", f"Off ({ai_vault_mb:.1f} MiB DB)")
                if not ai_enabled
                else (
                    tr(lang, f"全历史永久索引（库 {ai_vault_mb:.1f} MiB）", f"Unlimited history ({ai_vault_mb:.1f} MiB DB)")
                    if ai_days is None
                    else tr(lang, f"保留 {int(ai_days)} 天（库 {ai_vault_mb:.1f} MiB）", f"{int(ai_days)}d window ({ai_vault_mb:.1f} MiB DB)")
                )
            ),
            "recommended": tr(lang, "限制为 30 天或按需关闭", "Limit history to 30 days or disable"),
            "path": tr(lang, "设置 → AI Vault 搜索 → 历史天数", "Settings → AI Vault Search → History Days"),
        },
        {
            "id": "idle_timeout_high",
            "status": "warn" if idle_warn else "ok",
            "title": tr(lang, "空闲聊天与 Agent 休眠阈值", "Idle Chat Stop & Agent Hibernation"),
            "current": tr(
                lang,
                f"聊天停止 {int(chat_idle_min)}m · Agent 休眠{'开' if hiber_on else '关'} ({hiber_min:g}m)",
                f"Chat idle {int(chat_idle_min)}m · Hibernation {'on' if hiber_on else 'off'} ({hiber_min:g}m)",
            ),
            "recommended": tr(lang, "空闲停止 ≤10m，开启 Agent 休眠 (10m)", "Idle stop ≤10m & enable Agent Hibernation (10m)"),
            "path": tr(
                lang,
                "设置 → Agents / 实验功能 → 空闲停止与休眠",
                "Settings → Agents / Labs → Idle Stop & Hibernation",
            ),
        },
        {
            "id": "git_ignored_files",
            "status": "warn" if show_ignored else "ok",
            "title": tr(lang, "文件树显示 Git 忽略文件", "Show Git-Ignored Files in Explorer"),
            "current": tr(lang, "开启（放大 node_modules/构建产物扫描）" if show_ignored else "已关闭", "On (adds scan overhead)" if show_ignored else "Off"),
            "recommended": tr(lang, "关闭以减轻文件树与 Git 负载", "Turn off to cut file-tree & git load"),
            "path": tr(lang, "设置 → 编辑器 / Git → 显示被忽略文件", "Settings → Editor / Git → Show Git-Ignored Files"),
        },
        {
            "id": "pr_auto_refresh",
            "status": "warn" if pr_warn else "ok",
            "title": tr(lang, "Pull Request 后台自动轮询", "PR Background Auto-Refresh"),
            "current": pr_refresh_str,
            "recommended": tr(lang, "改为 off（界面显示 Manual）", "Set to off (Manual)"),
            "path": tr(lang, "设置 → Git / PR → PR 自动刷新", "Settings → Git / PR → PR Auto-Refresh"),
        },
        {
            "id": "tab_bloat",
            "status": "warn" if tab_warn else "ok",
            "title": tr(lang, "工作区常驻标签页数量", "Open Workspace Tab Count"),
            "current": (
                tr(
                    lang,
                    f"共 {total_tabs} 个（Agent {agent_tabs} · {busiest_ws_name} 占 {busiest_ws_count}）",
                    f"{total_tabs} open ({agent_tabs} agent · {busiest_ws_count} in {busiest_ws_name})",
                )
                if busiest_ws_name
                else tr(lang, f"共 {total_tabs} 个（Agent {agent_tabs}）", f"{total_tabs} open ({agent_tabs} agent)")
            ),
            "recommended": tr(lang, "保持 ＜20 个标签，定期关闭闲置工作区会话", "Keep <20 tabs & close inactive tabs"),
            "path": tr(lang, "各工作区标签栏 → 右键关闭其他标签", "Workspace Tab Bar → Close Other Tabs"),
        },
    ]

    tunable_ids = {"visual_blur", "ai_vault_unbounded", "idle_timeout_high", "git_ignored_files", "pr_auto_refresh"}
    tunable_settings_count = sum(1 for sc in setting_checks if sc["id"] in tunable_ids and sc["status"] == "warn")

    base_state = {
        "tunableSettingsCount": tunable_settings_count,
        "metrics": {
            "totalTabs": total_tabs,
            "agentTabs": agent_tabs,
            "busiestTabWorkspace": busiest_ws_name,
            "busiestTabCount": busiest_ws_count,
            "sessionDbMb": session_db_mb,
            "sessionWalMb": session_wal_mb,
            "aiVaultDbMb": ai_vault_mb,
            "mainMb": 0.0,
            "rendererMb": 0.0,
            "idleRepoCount": len(stale_repos),
            "nativeDiskCleanup": {
                "active": native_cleanup,
                "orcaVersion": _read_orca_app_version(),
                "foldedStaleRepos": folded_stale,
                "foldedCleanupCount": folded_cleanup,
                "note": (
                    tr(
                        lang,
                        f"已折叠 {folded_stale} 个闲置仓库与 {folded_cleanup} 个工作区清理项，由 Orca v1.4.308+ Easier disk cleanup 承接",
                        f"Folded {folded_stale} stale repo(s) and {folded_cleanup} workspace cleanup item(s); Orca v1.4.308+ Easier disk cleanup owns them",
                    )
                    if native_cleanup and (folded_stale or folded_cleanup)
                    else ""
                ),
            },
            "rotatedLogMb": rotated_log_mb,
            "releasableWorkerCount": len(releasable_workers),
        },
        "autoActions": auto_actions,
        "manualActions": [_manual_cleanup(cleanup_info, lang)] if cleanup_info["count"] or cleanup_info.get("available") is False else [],
        "settingChecks": setting_checks,
    }
    return _finalize_optimizer_with_process(base_state, orca_process, lang)


def _collect_orca_usage_stats(paths: DoctorPaths, now_ms: int) -> dict[str, Any] | None:
    """Read numeric Human vs. AI worktime aggregates from local orca-stats.json (never emits PR URLs)."""
    stats_path = _resolve_support_file(paths, "orca-stats.json")
    if not stats_path.is_file() or is_protected_path(stats_path):
        return None
    try:
        data = json.loads(stats_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    agg = data.get("aggregates") if isinstance(data, dict) else None
    if not isinstance(agg, dict):
        return None
    raw_first = agg.get("firstEventAt")
    if not isinstance(raw_first, (int, float)) or isinstance(raw_first, bool):
        return None
    first_ms = int(raw_first)
    if first_ms <= 0 or first_ms > now_ms:
        return None

    def _nonneg_int(key: str) -> int:
        raw = agg.get(key)
        if raw is None or isinstance(raw, bool):
            return 0
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return 0

    agent_ms = _nonneg_int("totalAgentTimeMs")
    spawned = _nonneg_int("totalAgentsSpawned")
    prs = _nonneg_int("totalPRsCreated")
    if agent_ms <= 0 and spawned <= 0:
        return None

    human_ms = max(0, now_ms - first_ms)
    human_days = round(human_ms / 86_400_000.0, 2)
    agent_days = round(agent_ms / 86_400_000.0, 2)
    ratio = round(agent_ms / human_ms, 2) if human_ms >= 60_000 else None
    since_text = datetime.datetime.fromtimestamp(first_ms / 1000.0, tz=local_tz()).strftime("%Y-%m-%d %H:%M")
    return {
        "firstEventAt": first_ms,
        "sinceText": since_text,
        "humanTimeMs": human_ms,
        "agentTimeMs": agent_ms,
        "humanDays": human_days,
        "agentDays": agent_days,
        "parallelRatio": ratio,
        "totalAgentsSpawned": spawned,
        "totalPRsCreated": prs,
    }


def run_audit(
    paths: DoctorPaths, lang: str = "zh", watch_agents: list[str] | None = None, include_fleet: bool = True,
    skip_machine_tokens: bool = False,
) -> dict[str, Any]:
    """Execute read-only 7-dimension Orca ecosystem health check."""
    now_ms = _now_ms()
    now_text = datetime.datetime.now(tz=local_tz()).strftime("%Y-%m-%d %H:%M:%S")
    machine_token_usage = None
    if not skip_machine_tokens and _TOKEN_METER is not None:
        try:
            meter_home = paths.home or paths.orca_support_dir
            state_dir = Path(os.environ.get("ORCA_DOCTOR_STATE_DIR") or (meter_home / ".local" / "state" / "orca-doctor"))
            index_path = Path(os.environ["ORCA_DOCTOR_TOKEN_INDEX"]) if os.environ.get("ORCA_DOCTOR_TOKEN_INDEX") else state_dir / "token-usage-index.json"
            machine_token_usage = _TOKEN_METER.collect_machine_token_usage(home=meter_home, index_path=index_path, now_ms=now_ms)
        except Exception:
            machine_token_usage = {"status": "error", "partial": False, "totalTokens": 0, "engines": []}

    ok_wt, wt_res, _ = _run_orca_json(paths, ["worktree", "ps", "--since", "2h", "--json"], timeout=8)
    active_wt_count, active_wt_paths, active_repo_ids = _extract_active_worktree_sets(wt_res if ok_wt else None)

    with concurrent.futures.ThreadPoolExecutor(max_workers=9) as pool:
        f_rt = pool.submit(_check_runtime_watchdog, paths, lang, watch_agents)
        f_chat = pool.submit(_check_home_chat_bloat, paths, lang)
        f_auto = pool.submit(_check_automation_health, paths, lang)
        f_plug = pool.submit(_check_plugin_health, paths, lang)
        f_soul = pool.submit(_check_soul_and_groups, paths, lang)
        f_mcp = pool.submit(_check_mcp_privilege_boundary, paths, lang)
        f_mac = pool.submit(_check_mac_vitals_and_orphans, paths, lang)
        f_fleet = pool.submit(_collect_orca_runtime_and_fleet, paths, lang, include_fleet)
        f_opt = pool.submit(_collect_performance_optimizer, paths, lang, None, active_wt_paths, active_repo_ids)

        dim_rt, find_rt, rt_vitals = f_rt.result()
        dim_chat, find_chat, bot_vitals = f_chat.result()
        dim_auto, find_auto, auto_telemetry = f_auto.result()
        enabled_automations = auto_telemetry.pop("_enabledAutomations", [])
        dim_plug, find_plug = f_plug.result()
        dim_soul, find_soul = f_soul.result()
        dim_mcp, find_mcp = f_mcp.result()
        dim_mac, find_mac, mac_vitals = f_mac.result()
        orca_process, busiest_workspaces, fleet_nodes, extra_findings = f_fleet.result()
        optimizer_state = _finalize_optimizer_with_process(f_opt.result(), orca_process, lang)
        # Auto-Slim preview is read-only and folds into the existing optimizer and
        # mac-vitals telemetry so callers can render one disk-health card.
        auto_slim_preview = run_auto_slim(apply=False, scan=False)
        optimizer_state["autoSlim"] = auto_slim_preview
        mac_vitals["autoSlim"] = {
            "enabled": auto_slim_preview.get("enabled", True),
            "diskFreeGiB": auto_slim_preview.get("diskFreeBeforeGiB", 0),
            "reclaimableBytes": auto_slim_preview.get("reclaimableBytes", 0),
            "warningCount": len(auto_slim_preview.get("warnings") or []),
        }

    # Read-only worker early-failure, stale in-progress item, and default model/quota route health checks.
    if _WORKER_HEALTH is not None:
        oc_db = paths.opencode_db_path or (
            paths.home / ".local" / "share" / "opencode" / "opencode.db" if paths.home is not None else None
        )
        oc_log_dir = paths.opencode_log_dir or (
            paths.home / ".local" / "share" / "opencode" / "log" if paths.home is not None else None
        )
        oc_cfg_dir = paths.opencode_config_dir or (
            paths.home / ".config" / "opencode" if paths.home is not None else None
        )
        # Respect paths.quota_ledger_path strictly (get_paths() already resolves ORCA_DOCTOR_QUOTA_LEDGER).
        quota_ledger = paths.quota_ledger_path

        recent_route_errors: dict[str, list[dict[str, Any]]] = {}
        healthy_prov_ts: dict[str, int] = {}
        try:
            wh_findings, wh_details, recent_route_errors, healthy_prov_ts = _WORKER_HEALTH.check_worker_and_item_health(
                orca_support_dir=paths.orca_support_dir,
                opencode_db_path=oc_db,
                opencode_log_dir=oc_log_dir,
                now_ms=now_ms,
                lang=lang,
                active_worktree_paths=active_wt_paths,
                enabled_automations=enabled_automations,
                open_sqlite_ro=_open_sqlite_ro,
                resolve_support_file=lambda *parts: _resolve_support_file(paths, *parts),
                load_profile_bots=_load_profile_bots,
                is_protected_path=is_protected_path,
                redact_text=redact_text,
                home=paths.home,
            )
            if wh_findings:
                find_rt.extend(wh_findings)
                has_err = any(f.get("severity") == "error" for f in find_rt)
                dim_rt["status"] = "error" if has_err else ("warning" if dim_rt.get("status") == "ok" else dim_rt["status"])
                dim_rt["summary"] = tr(
                    lang,
                    f"发现 {len(find_rt)} 项 Runtime / 子代理异常",
                    f"{len(find_rt)} runtime/worker issue(s) detected",
                )
                dim_rt.setdefault("details", []).extend(wh_details)
        except Exception as exc:
            err_note = redact_text(str(exc))[:160]
            find_rt.append(
                {
                    "id": "worker-health-scan-incomplete",
                    "dimension": "runtime_watchdog",
                    "severity": "warning",
                    "title": tr(lang, "子代理与进行中任务健康检查未完整执行", "Worker and in-progress health scan incomplete"),
                    "evidence": tr(lang, f"只读巡检捕获异常并已隔离降级：{err_note}", f"Read-only check caught an isolated error: {err_note}"),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )
            if dim_rt.get("status") == "ok":
                dim_rt["status"] = "warning"
                dim_rt["summary"] = tr(lang, "子代理健康检查未完整执行", "Worker health scan incomplete")

        try:
            mr_findings, mr_details = _WORKER_HEALTH.check_model_route_health(
                opencode_config_dir=oc_cfg_dir,
                quota_ledger_path=quota_ledger,
                enabled_automations=enabled_automations,
                recent_route_errors=recent_route_errors,
                healthy_provider_ts=healthy_prov_ts,
                now_ms=now_ms,
                lang=lang,
                open_sqlite_ro=_open_sqlite_ro,
                resolve_support_file=lambda *parts: _resolve_support_file(paths, *parts),
                load_profile_bots=_load_profile_bots,
                read_launch_model=_read_launch_model,
                is_protected_path=is_protected_path,
                redact_text=redact_text,
                home=paths.home,
            )
            if mr_findings:
                find_auto.extend(mr_findings)
                has_err = any(f.get("severity") == "error" for f in find_auto)
                dim_auto["status"] = "error" if has_err else ("warning" if dim_auto.get("status") == "ok" else dim_auto["status"])
                dim_auto["summary"] = tr(
                    lang,
                    f"{auto_telemetry['enabledCount']} 条自动化与路由检出 {len(find_auto)} 项异常",
                    f"{len(find_auto)} scheduling/routing alert(s) across {auto_telemetry['enabledCount']} automations",
                )
                dim_auto.setdefault("details", []).extend(mr_details)
        except Exception as exc:
            err_note = redact_text(str(exc))[:160]
            find_auto.append(
                {
                    "id": "model-route-scan-incomplete",
                    "dimension": "automation_health",
                    "severity": "warning",
                    "title": tr(lang, "默认模型与额度路由健康检查未完整执行", "Default model and quota route scan incomplete"),
                    "evidence": tr(lang, f"只读巡检捕获异常并已隔离降级：{err_note}", f"Read-only check caught an isolated error: {err_note}"),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )
            if dim_auto.get("status") == "ok":
                dim_auto["status"] = "warning"
                dim_auto["summary"] = tr(lang, "模型与额度路由检查未完整执行", "Model/quota route scan incomplete")

    # Read-only inventory. The reclaim command is copyable guidance, not an auto-heal write.
    ok_idle, idle_res, _ = _run_orca_json(paths, ["worktree", "ps", "--since", "30d", "--json"], timeout=8)
    if ok_idle and isinstance(idle_res, dict):
        idle_payload: Any = idle_res
    elif ok_wt and isinstance(wt_res, dict):
        idle_payload = wt_res
    else:
        idle_payload = {"worktrees": []}
    hygiene = _build_worktree_hygiene(paths, idle_payload, lang)
    for finding in hygiene["findings"]:
        find_mac.append(finding)
        if dim_mac.get("status") == "ok":
            dim_mac["status"] = "warning"
            dim_mac["summary"] = finding["title"]
        dim_mac.setdefault("details", []).append(str(finding.get("evidence") or ""))

    for ef in extra_findings:
        if ef.get("dimension") == "runtime_watchdog":
            find_rt.append(ef)
            if dim_rt.get("status") == "ok":
                dim_rt["status"] = "warning"
                dim_rt["summary"] = ef["title"]
            dim_rt.setdefault("details", []).append(ef["evidence"])
        elif ef.get("dimension") == "mac_vitals_and_orphans":
            find_mac.append(ef)
            if dim_mac.get("status") == "ok":
                dim_mac["status"] = "warning"
            dim_mac.setdefault("details", []).append(f"{ef['title']} ({ef['evidence']})")

    bot_chats = bot_vitals.pop("botChats", [])
    work_tabs = bot_vitals.pop("workTabs", [])
    group_chats = bot_vitals.pop("groupChats", [])
    token_ledger = bot_vitals.pop("tokenLedgerSummary", None) or _empty_token_ledger()
    unassigned_workers = bot_vitals.pop("unassignedWorkers24h", [])
    provider_pools = bot_vitals.pop("providerPools", [])
    mac_history = mac_vitals.pop("history30m", [])
    memory_buckets = mac_vitals.pop("memoryBuckets", [])

    dimensions = [dim_rt, dim_chat, dim_auto, dim_plug, dim_soul, dim_mcp, dim_mac]
    findings = find_rt + find_chat + find_auto + find_plug + find_soul + find_mcp + find_mac
    findings.sort(key=lambda f: (0 if f.get("severity") == "error" else 1, 0 if f.get("fixable") else 1))

    err_count = sum(1 for f in findings if f.get("severity") == "error")
    warn_count = sum(1 for f in findings if f.get("severity") == "warning")
    fixable_count = sum(1 for f in findings if f.get("fixable"))
    passed_dims = sum(1 for d in dimensions if d.get("status") == "ok")

    overall = "healthy"
    if err_count > 0 or any(d.get("status") == "error" for d in dimensions):
        overall = "error"
    elif warn_count > 0 or any(d.get("status") == "warning" for d in dimensions):
        overall = "warning"

    return {
        "schemaVersion": 1,
        "language": "en" if lang == "en" else "zh",
        "generatedAt": now_ms,
        "generatedAtText": now_text,
        "status": overall,
        "summary": {
            "passedDimensions": passed_dims,
            "totalDimensions": len(dimensions),
            "errorCount": err_count,
            "warningCount": warn_count,
            "fixableCount": fixable_count,
        },
        "vitals": {
            "runtime": rt_vitals,
            "workers": {
                "botCount": bot_vitals["botCount"],
                "activeWorktreeCount": active_wt_count,
                "doctorBotExists": bot_vitals["doctorBotExists"],
                "doctorBotName": bot_vitals["doctorBotName"],
                "fallbackBotName": bot_vitals["fallbackBotName"],
            },
            "mac": mac_vitals,
        },
        "telemetry": {
            "macHistory": mac_history,
            "memoryBuckets": memory_buckets,
            "botChats": bot_chats,
            "workTabs": work_tabs,
            "groupChats": group_chats,
            "tokenLedgerSummary": token_ledger,
            "unassignedWorkers24h": unassigned_workers,
            "providerPools": provider_pools,
            "automations": auto_telemetry,
            "orcaProcess": orca_process,
            "busiestWorkspaces": busiest_workspaces,
            "fleetNodes": fleet_nodes,
            "optimizer": optimizer_state,
            "usageStats": _collect_orca_usage_stats(paths, now_ms),
            "machineTokenUsage": machine_token_usage,
            "worktreeHygiene": hygiene["report"],
        },
        "findings": findings,
        "dimensions": dimensions,
    }


def _resolve_session_id(paths: DoctorPaths, bot_name: str | None, session_id: str | None) -> tuple[str | None, str]:
    if session_id:
        return session_id.strip(), ""
    if not bot_name:
        return None, "Must provide --bot or --session"
    profile_db = paths.orca_support_dir / "profiles" / "local-default" / "profile-state.db"
    p_conn = _open_sqlite_ro(profile_db)
    if p_conn is None:
        return None, f"Unable to open {profile_db} read-only"
    try:
        target = bot_name.strip().lower()
        for b in _load_profile_bots(p_conn):
            if str(b.get("name") or "").lower() == target or str(b.get("folder") or "").lower() == target:
                return str(b.get("chatSessionId") or ""), ""
        return None, f"Bot not found: {bot_name}"
    finally:
        p_conn.close()


def run_inspect_chat(
    paths: DoctorPaths,
    bot_name: str | None,
    session_id: str | None,
    limit: int = 15,
    decompress_tools: int = 3,
) -> dict[str, Any]:
    """Read-only deep inspection of a bot Home Chat or explicit session ID."""
    sid, err = _resolve_session_id(paths, bot_name, session_id)
    if not sid:
        return {"ok": False, "error": err}
    session_db = paths.orca_support_dir / "agent-session-domain.db"
    conn = _open_sqlite_ro(session_db)
    if conn is None:
        return {"ok": False, "error": f"Unable to open {session_db} read-only"}
    try:
        rec_row = conn.execute("SELECT record_json FROM agent_session_records WHERE session_id=?", (sid,)).fetchone()
        record_meta: dict[str, Any] = {}
        if rec_row:
            raw_rec = json.loads(rec_row[0])
            record_meta = {
                "conversationName": raw_rec.get("conversationName"),
                "createdAt": raw_rec.get("createdAt"),
                "updatedAt": raw_rec.get("updatedAt"),
                "lastTurn": raw_rec.get("lastTurn"),
            }
            if isinstance(record_meta.get("lastTurn"), dict):
                lt = dict(record_meta["lastTurn"])
                for fk in ("prompt", "reply"):
                    if isinstance(lt.get(fk), str):
                        lt[fk] = redact_text(lt[fk])[:240]
                record_meta["lastTurn"] = lt

        breakdown = [
            {"kind": r[0], "role": r[1], "count": int(r[2]), "bytes": int(r[3] or 0)}
            for r in conn.execute(
                "SELECT kind, message_role, count(*), sum(length(payload_json)) "
                "FROM journal_items WHERE session_id=? GROUP BY kind, message_role",
                (sid,),
            ).fetchall()
        ]
        total_items = sum(x["count"] for x in breakdown)
        total_bytes = sum(x["bytes"] for x in breakdown)

        recent_rows = conn.execute(
            "SELECT ordinal, kind, message_role, length(payload_json), payload_json, output_blob "
            "FROM journal_items WHERE session_id=? ORDER BY ordinal DESC LIMIT ?",
            (sid, max(1, limit)),
        ).fetchall()

        recent_items: list[dict[str, Any]] = []
        decompressed_left = max(0, decompress_tools)
        for ord_, kind, role, sz, pjson, blob in recent_rows:
            preview = ""
            if pjson:
                try:
                    pj = json.loads(pjson)
                    body = pj.get("body") or {}
                    if kind == "tool-call":
                        preview = f"tool={body.get('name')} state={body.get('state')}"
                    elif isinstance(body.get("text"), str):
                        preview = redact_text(body["text"])[:200]
                    elif isinstance(body.get("blocks"), list) and body["blocks"]:
                        preview = redact_text(str(body["blocks"][0].get("text") or ""))[:200]
                    else:
                        preview = redact_text(str(body))[:160]
                except ValueError:
                    preview = redact_text(pjson)[:160]
            blob_text: str | None = None
            if blob and kind == "tool-call" and decompressed_left > 0:
                blob_text = decompress_output_blob(blob, max_chars=500)
                decompressed_left -= 1
            entry: dict[str, Any] = {
                "ordinal": int(ord_),
                "kind": kind,
                "role": role,
                "bytes": int(sz or 0),
                "preview": preview,
            }
            if blob_text is not None:
                entry["decompressedOutput"] = blob_text
            recent_items.append(entry)

        return {
            "ok": True,
            "sessionId": sid,
            "record": record_meta,
            "totalItems": total_items,
            "totalBytes": total_bytes,
            "breakdown": breakdown,
            "recentItems": list(reversed(recent_items)),
        }
    finally:
        conn.close()


def _format_on_spec(item: dict[str, Any]) -> str:
    src = str(item.get("source") or "")
    evt = str(item.get("event") or "")
    parts = [f"{src}.{evt}"]
    names = item.get("names") or {}
    in_list = item.get("in") or []
    if in_list:
        places = [str(names.get(x) or x) for x in in_list]
        parts.append("in=" + ",".join(places))
    if item.get("subject"):
        parts.append(f"subject={item['subject']}")
    if item.get("from"):
        from_vals = [str(names.get(x) or x) for x in item["from"]]
        parts.append("from=" + ",".join(from_vals))
    if item.get("contains"):
        c_val = str(item["contains"]).replace('"', "'")
        parts.append(f'contains="{c_val}"')
    return " ".join(parts)


def _read_single_link_file(path: Path) -> tuple[bytes, os.stat_result]:
    if not _plain_dir(path.parent) or is_protected_path(path):
        raise OSError("Unsafe edit path")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as fh:
        info = os.fstat(fh.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError("Expected a single-link regular file")
        return fh.read(), info


def _replace_checked(path: Path, expected: os.stat_result, data: bytes) -> os.stat_result:
    """Write beside the original. Reject known concurrent edits before replacement."""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fchmod(fh.fileno(), stat.S_IMODE(expected.st_mode))
            written = os.fstat(fh.fileno())
        current = path.lstat()
        if (not os.path.samestat(current, expected) or current.st_nlink != 1
                or current.st_mtime_ns != expected.st_mtime_ns or current.st_size != expected.st_size):
            raise OSError("Concurrent file change")
        os.replace(tmp, path)
        return written
    finally:
        Path(tmp).unlink(missing_ok=True)


def _simple_triggers(items: Any) -> bool:
    """Only rewrite triggers whose entire filter can round-trip through --on."""
    return isinstance(items, list) and all(
        isinstance(item, dict) and set(item) <= {"source", "event", "in"}
        and all(isinstance(item.get(k), str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]*", item[k])
                for k in ("source", "event"))
        and isinstance(item.get("in", []), list)
        and all(isinstance(place, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./:-]*", place)
                for place in item.get("in", []))
        for item in items
    )


SMART_HEAL_ALLOWED_KINDS = frozenset(
    {
        "cancel_stuck_automation_run",
        "rerun_automation",
        "dedupe_automation_triggers",
        "add_once_deadline",
        "stagger_pi_schedule",
        "move_automation_runs_in",
        "move_group_automations",
        "disable_faulty_plugin",
        "append_soul_no_reply_rule",
        "tighten_codex_global_mcp",
    }
)


def _is_smart_heal_allowed_action(action: str) -> bool:
    if not isinstance(action, str) or ":" not in action:
        return False
    if any(ord(c) < 32 for c in action):
        return False
    kind, target = action.split(":", 1)
    if action != f"{kind.strip()}:{target.strip()}" or not target.strip():
        return False
    if action == "optimize_all:safe":
        return True
    if action in {
        "trim_rotated_logs:auto",
        "hide_stale_repos:auto",
        "release_settled_workers:auto",
        "sweep_orphan_mcps:auto",
        "auto_slim:apply",
    }:
        return True
    return kind in SMART_HEAL_ALLOWED_KINDS


def _collect_smart_heal_plan(paths: DoctorPaths, lang: str = "zh") -> list[tuple[str, str]]:
    """Read-only collection of allowlisted low-risk reversible self-heal steps."""
    planned: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add_action(act: str, label: str) -> None:
        if not act or act in seen or not _is_smart_heal_allowed_action(act):
            return
        seen.add(act)
        planned.append((act, label))

    try:
        _, find_auto, auto_tele = _check_automation_health(paths, lang)
        enabled_autos = auto_tele.pop("_enabledAutomations", [])
    except Exception:
        find_auto = []
        enabled_autos = []

    for f in find_auto:
        act = str(f.get("fixAction") or "").strip()
        if f.get("fixable") and act:
            add_action(act, str(f.get("summary") or f.get("title") or act))

    try:
        _, find_home, _ = _check_home_chat_bloat(paths, lang, enabled_automations=enabled_autos)
    except Exception:
        find_home = []

    for f in find_home:
        gb = f.get("groupBloat") if isinstance(f.get("groupBloat"), dict) else None
        if gb and isinstance(gb.get("automations"), list):
            for auto in gb["automations"]:
                aid = str(auto.get("id") or "").strip()
                if aid and RE_AUTOMATION_UUID.fullmatch(aid):
                    name = str(auto.get("name") or aid[:8]).strip()
                    add_action(
                        f"move_automation_runs_in:{aid}",
                        tr(lang, f"迁走群内定时「{name}」", f'Move in-group schedule "{name}"'),
                    )

    for checker in (_check_plugin_health, _check_soul_and_group_hygiene, _check_mcp_privilege_boundary):
        try:
            _, checker_findings = checker(paths, lang)
        except Exception:
            checker_findings = []
        for f in checker_findings:
            act = str(f.get("fixAction") or "").strip()
            if f.get("fixable") and act:
                add_action(act, str(f.get("summary") or f.get("title") or act))

    try:
        has_opt = bool(
            _collect_reclaimable_files(paths)
            or _collect_releasable_workers(paths)
            or _collect_reapable_orphan_pids(paths)
        )
    except Exception:
        has_opt = False
    if has_opt:
        add_action("optimize_all:safe", tr(lang, "在线安全优化", "Safe online optimization"))

    return planned


def run_smart_heal(
    paths: DoctorPaths,
    lang: str = "zh",
    actions: list[str] | None = None,
) -> dict[str, Any]:
    """Run allowlisted low-risk reversible self-heal steps with per-step isolation and truthful reporting."""
    plan: list[tuple[str, str]] = []
    if actions is not None:
        seen: set[str] = set()
        for raw in actions:
            act = str(raw or "").strip()
            if not act or act in seen:
                continue
            if not _is_smart_heal_allowed_action(act):
                return {
                    "ok": False,
                    "action": "smart_heal_all:safe",
                    "totalCount": 0,
                    "succeededCount": 0,
                    "delegatedCount": 0,
                    "failedCount": 1,
                    "totalReclaimedMb": 0.0,
                    "steps": [
                        {
                            "action": act,
                            "label": act,
                            "status": "failed",
                            "message": tr(lang, f"动作不在安全自愈白名单中：{act}", f"Action is outside smart-heal allowlist: {act}"),
                            "reason": "ALLOWLIST_REJECTED",
                            "errorCode": "ALLOWLIST_REJECTED",
                        }
                    ],
                    "delegatedItems": [],
                    "message": tr(lang, f"拒绝执行非白名单动作：{act}", f"Rejected non-allowlisted action: {act}"),
                }
            seen.add(act)
            plan.append((act, act))
    else:
        plan = _collect_smart_heal_plan(paths, lang=lang)

    if not plan:
        return {
            "ok": True,
            "action": "smart_heal_all:safe",
            "totalCount": 0,
            "succeededCount": 0,
            "delegatedCount": 0,
            "failedCount": 0,
            "totalReclaimedMb": 0.0,
            "steps": [],
            "delegatedItems": [],
            "message": tr(lang, "当前没有需要自动处理的项目", "No auto-healable items right now"),
        }

    steps: list[dict[str, Any]] = []
    delegated_items: list[dict[str, Any]] = []
    succeeded = 0
    delegated = 0
    failed = 0
    total_mb = 0.0

    for act, label in plan:
        try:
            res = run_fix(paths, act, lang=lang)
        except Exception as exc:
            res = {
                "ok": False,
                "action": act,
                "reason": redact_text(str(exc)),
                "message": redact_text(str(exc)),
            }
        step_ok = bool(res.get("ok"))
        step_delegated = (not step_ok) and bool(res.get("delegationSuggested"))
        step_mb = round(_safe_float(res.get("totalReclaimedMb") or res.get("reclaimedMb")), 2)
        total_mb += step_mb
        status = "succeeded" if step_ok else ("delegated" if step_delegated else "failed")
        step_msg = str(res.get("humanMessage") or res.get("message") or "")
        entry: dict[str, Any] = {
            "action": act,
            "label": label,
            "status": status,
            "message": step_msg,
            "reclaimedMb": step_mb,
        }
        if res.get("reason"):
            entry["reason"] = str(res["reason"])
        if res.get("errorCode"):
            entry["errorCode"] = str(res["errorCode"])
        if step_delegated:
            entry["delegationSuggested"] = True
            if res.get("targetBot"):
                entry["targetBot"] = str(res["targetBot"])
            delegated += 1
            delegated_items.append(
                {
                    "action": act,
                    "label": label,
                    "reason": str(res.get("reason") or ""),
                    "errorCode": str(res.get("errorCode") or ""),
                    "targetBot": str(res.get("targetBot") or ""),
                    "message": step_msg,
                }
            )
        elif step_ok:
            succeeded += 1
        else:
            failed += 1
        steps.append(entry)

    total_mb = round(total_mb, 2)
    parts_zh: list[str] = []
    parts_en: list[str] = []
    if succeeded:
        parts_zh.append(f"成功 {succeeded} 项")
        parts_en.append(f"{succeeded} succeeded")
    if delegated:
        parts_zh.append(f"建议转交 AI 管家 {delegated} 项")
        parts_en.append(f"{delegated} suggested for AI Butler")
    if failed:
        parts_zh.append(f"失败 {failed} 项")
        parts_en.append(f"{failed} failed")
    summary_msg = tr(
        lang,
        f"一键智能修复完成：{' · '.join(parts_zh)}" + (f"（释放 {total_mb:.1f} MiB）" if total_mb >= 0.1 else ""),
        f"Smart heal finished: {' · '.join(parts_en)}" + (f" ({total_mb:.1f} MiB freed)" if total_mb >= 0.1 else ""),
    )
    return {
        "ok": failed == 0,
        "action": "smart_heal_all:safe",
        "totalCount": len(steps),
        "succeededCount": succeeded,
        "delegatedCount": delegated,
        "failedCount": failed,
        "totalReclaimedMb": total_mb,
        "steps": steps,
        "delegatedItems": delegated_items,
        "message": summary_msg,
    }


def run_fix(paths: DoctorPaths, action: str, lang: str = "zh") -> dict[str, Any]:
    """Execute strict allowlisted self-healing fixes only."""
    if ":" not in action:
        return {
            "ok": False,
            "action": action,
            "message": tr(lang, f"非法修复动作格式: {action}", f"Invalid fix action format: {action}"),
        }
    kind, target = action.split(":", 1)
    kind, target = kind.strip(), target.strip()
    if not target:
        return {"ok": False, "action": action, "message": tr(lang, "修复目标不能为空", "Fix target cannot be empty")}

    def unverified() -> dict[str, Any]:
        return {"ok": False, "action": action,
                "message": tr(lang, "目标或当前状态无法核实，请重新体检", "Target or state unverified. Rescan first.")}

    if action != f"{kind}:{target}" or any(ord(c) < 32 for c in action):
        return unverified()
    if kind == "auto_slim":
        if target not in {"apply", "dry-run", "preview"}:
            return unverified()
        res = run_auto_slim(apply=target == "apply", time_budget_sec=20.0 if target == "apply" else None)
        res["action"] = action
        return res

    if kind in {"dedupe_automation_triggers", "add_once_deadline", "stagger_pi_schedule", "move_automation_runs_in"}:
        if not RE_AUTOMATION_UUID.fullmatch(target):
            return unverified()

    def _verify_group_automation(aid: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        ok_a, a_res, err = _run_orca_json(paths, ["automations", "show", "--id", aid, "--json"], timeout=8)
        if not ok_a or not isinstance(a_res, dict):
            return None, {
                "ok": False,
                "action": action,
                "message": tr(lang, f"读取自动化失败: {err}", f"Failed to read automation: {err}"),
            }
        auto = a_res.get("automation")
        if not isinstance(auto, dict) or auto.get("id") != aid or not auto.get("enabled"):
            return None, unverified()
        bot_cfg = auto.get("bot") if isinstance(auto.get("bot"), dict) else {}
        chat_cfg = bot_cfg.get("chat") if isinstance(bot_cfg.get("chat"), dict) else {}
        bound_sid = str(chat_cfg.get("sessionId") or "").strip()
        if not bound_sid.startswith("bot-group-member-"):
            return None, unverified()
        bot_id = str(bot_cfg.get("botId") or "").strip()
        raw_bot_name = str(bot_cfg.get("botName") or "").strip()
        bot_name = redact_text(raw_bot_name)[:80] if raw_bot_name else (_lookup_bot_name_ro(paths, bot_id) if bot_id else "")
        results_to = str(bot_cfg.get("resultsTo") or "").strip().lower()
        has_schedule = bool(auto.get("rrule") or auto.get("schedule"))
        return {
            "id": aid,
            "name": redact_text(str(auto.get("name") or aid[:8])),
            "bound_sid": bound_sid,
            "already_new": str(bot_cfg.get("runsIn") or "").strip().lower() == "new",
            "results_to": results_to,
            "has_schedule": has_schedule,
            "bot_id": bot_id,
            "bot_name": bot_name,
        }, None

    def _build_move_cmd(aid: str, info: dict[str, Any] | None = None) -> list[str]:
        cmd = [paths.orca_bin, "automations", "edit", aid, "--runs-in", "new"]
        # Orca rejects `--runs-in new` combined with `--results-to thread` on scheduled automations.
        if info and info.get("results_to") == "thread" and info.get("has_schedule"):
            cmd.extend(["--results-to", "chat"])
        cmd.append("--json")
        return cmd

    def _edit_automation_runs_in_new(aid: str, info: dict[str, Any] | None = None) -> tuple[bool, str, str]:
        cmd = _build_move_cmd(aid, info)
        rc, ed_out, ed_err = _run_cmd(cmd, timeout=12)
        ok_ed, _, _, reason, err_code = _parse_orca_cli_output(rc, ed_out, ed_err, allow_empty_ok=True)
        if not ok_ed:
            return False, reason, err_code
        return True, "", ""

    def _move_cmd_hint(aid: str, info: dict[str, Any] | None = None) -> str:
        extra = " --results-to chat" if (info and info.get("results_to") == "thread" and info.get("has_schedule")) else ""
        return f"orca automations edit {aid} --runs-in new{extra}"

    if kind == "move_automation_runs_in":
        info, err_res = _verify_group_automation(target)
        if err_res is not None or info is None:
            return err_res or unverified()
        if info["already_new"]:
            return {
                "ok": True,
                "action": action,
                "movedCount": 0,
                "alreadyNewCount": 1,
                "movedIds": [],
                "message": tr(lang, "该自动化的运行位置已在新会话，无需迁移", "This automation already runs in a new session"),
            }
        ok_ed, reason, err_code = _edit_automation_runs_in_new(target, info)
        if not ok_ed:
            perm_blocked = _is_permission_boundary_error(err_code, reason)
            target_bot = str(info.get("bot_name") or "").strip()
            cmd_hint = _move_cmd_hint(target, info)
            bot_zh = f"（责任 Bot：{target_bot}）" if target_bot else ""
            bot_en = f" (owner bot: {target_bot})" if target_bot else ""
            human_msg = (
                tr(
                    lang,
                    f"「{info['name']}」受群聊权限策略保护，仅限主人或所属 Bot 本尊编辑，建议直接交给 AI 管家{bot_zh}代迁。",
                    f'"{info["name"]}" is protected by group-room edit permissions (owner or seat bot only); delegate it to the AI Butler{bot_en}.',
                )
                if perm_blocked
                else tr(
                    lang,
                    f"「{info['name']}」暂未迁成：{reason}",
                    f'Could not move "{info["name"]}": {reason}',
                )
            )
            return {
                "ok": False,
                "action": action,
                "movedCount": 0,
                "failedId": target,
                "errorCode": err_code,
                "reason": reason,
                "delegationSuggested": perm_blocked,
                "targetBot": target_bot,
                "humanMessage": human_msg,
                "message": tr(
                    lang,
                    (
                        f"{human_msg} 原因：{reason}（或手动执行 {cmd_hint}）"
                        if perm_blocked
                        else f"迁移运行位置失败：{reason}（可重试，或手动执行 {cmd_hint}）"
                    ),
                    (
                        f"{human_msg} Reason: {reason} (or run {cmd_hint} manually)"
                        if perm_blocked
                        else f"Failed to move run location: {reason} (retry, or run {cmd_hint} manually)"
                    ),
                ),
            }
        return {
            "ok": True,
            "action": action,
            "movedCount": 1,
            "alreadyNewCount": 0,
            "movedIds": [target],
            "message": tr(
                lang,
                f"已把「{info['name']}」的运行位置迁到新会话（原群座位 {_short_group_session_id(info['bound_sid'])}）；"
                f"旧群删除后不再复发。",
                f"Moved \"{info['name']}\" to a new run location (was group seat "
                f"{_short_group_session_id(info['bound_sid'])}); it will not regrow after the old group is deleted.",
            ),
        }

    if kind == "move_group_automations":
        raw_ids = target.split(",")
        if not raw_ids or len(raw_ids) > MAX_BATCH_MOVE_GROUP_AUTOMATIONS:
            return unverified()
        seen_ids: set[str] = set()
        batch_ids: list[str] = []
        for item in raw_ids:
            if not RE_AUTOMATION_UUID.fullmatch(item) or item in seen_ids:
                return unverified()
            seen_ids.add(item)
            batch_ids.append(item)
        # Phase 1: strictly read-only preflight every automation before changing anything.
        verified: list[dict[str, Any]] = []
        for aid in batch_ids:
            info, err_res = _verify_group_automation(aid)
            if err_res is not None or info is None:
                return err_res or unverified()
            verified.append(info)
        # Phase 2: apply sequentially and fail closed on the first error.
        moved_ids: list[str] = []
        already_new_ids: list[str] = []
        for info in verified:
            aid = info["id"]
            if info["already_new"]:
                already_new_ids.append(aid)
                continue
            ok_ed, reason, err_code = _edit_automation_runs_in_new(aid, info)
            if not ok_ed:
                perm_blocked = _is_permission_boundary_error(err_code, reason)
                target_bot = str(info.get("bot_name") or "").strip()
                cmd_hint = _move_cmd_hint(aid, info)
                done_zh = f"已安全迁移 {len(moved_ids)} 个，" if moved_ids else ""
                done_en = f"Moved {len(moved_ids)} schedule(s), then " if moved_ids else ""
                bot_zh = f"（责任 Bot：{target_bot}）" if target_bot else ""
                bot_en = f" (owner bot: {target_bot})" if target_bot else ""
                human_msg = (
                    tr(
                        lang,
                        f"{done_zh}「{info['name']}」受群聊权限策略保护，建议直接交给 AI 管家{bot_zh}代迁。",
                        f'{done_en}"{info["name"]}" is protected by group-room permissions; delegate it to the AI Butler{bot_en}.',
                    )
                    if perm_blocked
                    else tr(
                        lang,
                        f"{done_zh}迁移「{info['name']}」失败：{reason}",
                        f'{done_en}failed to move "{info["name"]}": {reason}',
                    )
                )
                return {
                    "ok": False,
                    "action": action,
                    "movedCount": len(moved_ids),
                    "movedIds": moved_ids,
                    "alreadyNewCount": len(already_new_ids),
                    "failedId": aid,
                    "errorCode": err_code,
                    "reason": reason,
                    "delegationSuggested": perm_blocked,
                    "targetBot": target_bot,
                    "humanMessage": human_msg,
                    "message": tr(
                        lang,
                        f"{done_zh}迁移「{info['name']}」失败：{reason}（已中止剩余项；可重试或手动执行 {cmd_hint}）",
                        f'{done_en}failed to move "{info["name"]}": {reason} (stopped remaining items; retry or run '
                        f"{cmd_hint})",
                    ),
                }
            moved_ids.append(aid)
        total_moved = len(moved_ids)
        if total_moved == 0:
            return {
                "ok": True,
                "action": action,
                "movedCount": 0,
                "alreadyNewCount": len(already_new_ids),
                "movedIds": [],
                "message": tr(
                    lang,
                    f"全部 {len(already_new_ids)} 个群内定时均已在新会话运行，无需迁移",
                    f"All {len(already_new_ids)} in-group schedule(s) already run in new sessions",
                ),
            }
        skip_zh = f"（另有 {len(already_new_ids)} 个已在新会话）" if already_new_ids else ""
        skip_en = f" ({len(already_new_ids)} already in new sessions)" if already_new_ids else ""
        return {
            "ok": True,
            "action": action,
            "movedCount": total_moved,
            "alreadyNewCount": len(already_new_ids),
            "movedIds": moved_ids,
            "message": tr(
                lang,
                f"已安全迁走 {total_moved} 个群内定时至新会话{skip_zh}",
                f"Moved {total_moved} in-group schedule(s) to new sessions{skip_en}",
            ),
        }

    if kind == "dedupe_automation_triggers":
        ok_a, a_res, err = _run_orca_json(paths, ["automations", "show", "--id", target, "--json"], timeout=8)
        if not ok_a or not isinstance(a_res, dict):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"读取自动化失败: {err}", f"Failed to read automation: {err}"),
            }
        auto = a_res.get("automation")
        if not isinstance(auto, dict) or auto.get("id") != target or not _simple_triggers(auto.get("on")):
            return unverified()
        on_list = auto["on"]
        grouped: dict[tuple[str, str, tuple[str, ...]], list[dict[str, Any]]] = {}
        order_keys: list[tuple[str, str, tuple[str, ...]]] = []
        for item in on_list:
            if not isinstance(item, dict):
                continue
            k = (
                str(item.get("source") or ""),
                str(item.get("event") or ""),
                tuple(sorted(str(x) for x in (item.get("in") or []))),
            )
            if k not in grouped:
                grouped[k] = []
                order_keys.append(k)
            grouped[k].append(item)
        kept = [grouped[k][0] for k in order_keys]
        if len(kept) == len(on_list):
            return {
                "ok": True,
                "action": action,
                "message": tr(lang, "未发现需要去重的重复触发器", "No duplicate triggers found"),
            }
        cmd = [paths.orca_bin, "automations", "edit", target]
        for item in kept:
            cmd.extend(["--on", _format_on_spec(item)])
        cmd.append("--json")
        rc, ed_out, ed_err = _run_cmd(cmd, timeout=12)
        ok_ed, _, _, ed_reason, ed_code = _parse_orca_cli_output(rc, ed_out, ed_err, allow_empty_ok=True)
        if not ok_ed:
            return {
                "ok": False,
                "action": action,
                "errorCode": ed_code,
                "reason": ed_reason,
                "message": tr(lang, f"去重执行失败: {ed_reason}", f"Deduplication failed: {ed_reason}"),
            }
        return {
            "ok": True,
            "action": action,
            "message": tr(
                lang,
                f"已去重触发器 ({len(on_list)} -> {len(kept)})",
                f"Deduplicated triggers ({len(on_list)} -> {len(kept)})",
            ),
        }

    if kind == "add_once_deadline":
        ok_a, a_res, err = _run_orca_json(paths, ["automations", "show", "--id", target, "--json"], timeout=8)
        if not ok_a or not isinstance(a_res, dict):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"读取自动化失败: {err}", f"Failed to read automation: {err}"),
            }
        auto = a_res.get("automation")
        if (not isinstance(auto, dict) or auto.get("id") != target
                or not isinstance(auto.get("once"), dict) or "by" in auto["once"]
                or not _simple_triggers(auto.get("on", []))):
            return unverified()
        cmd = [paths.orca_bin, "automations", "edit", target]
        for item in auto.get("on") or []:
            if isinstance(item, dict):
                cmd.extend(["--on", _format_on_spec(item)])
        deadline_dt = datetime.datetime.now(tz=local_tz()) + datetime.timedelta(days=7)
        deadline = deadline_dt.isoformat(timespec="seconds")
        cmd.extend(["--once", "--by", deadline, "--json"])
        rc, ed_out, ed_err = _run_cmd(cmd, timeout=12)
        ok_ed, _, _, ed_reason, ed_code = _parse_orca_cli_output(rc, ed_out, ed_err, allow_empty_ok=True)
        if not ok_ed:
            return {
                "ok": False,
                "action": action,
                "errorCode": ed_code,
                "reason": ed_reason,
                "message": tr(
                    lang, f"补齐截止期限失败: {ed_reason}", f"Failed to set deadline: {ed_reason}"
                ),
            }
        return {
            "ok": True,
            "action": action,
            "message": tr(lang, f"已补齐 7 天截止时间 ({deadline})", f"Added 7-day deadline ({deadline})"),
        }

    if kind == "stagger_pi_schedule":
        ok_l, l_res, err = _run_orca_json(paths, ["automations", "list", "--json"], timeout=8)
        if not ok_l or not isinstance(l_res, dict):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"读取自动化失败: {err}", f"Failed to list automations: {err}"),
            }
        autos = l_res.get("automations") or []
        target_auto = None
        used_mins: set[int] = set()
        for a in autos:
            if not isinstance(a, dict) or not a.get("enabled"):
                continue
            if a.get("id") == target:
                target_auto = a
                continue
            if a.get("agentId") == "pi" and isinstance(a.get("rrule"), str):
                ms = _parse_cron_minutes(a["rrule"])
                if ms:
                    used_mins |= ms
        if not target_auto or not isinstance(target_auto.get("rrule"), str):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, "未找到目标 pi 定时任务", "Target pi cron automation not found"),
            }
        parts = target_auto["rrule"].strip().split()
        if len(parts) != 5:
            return {
                "ok": False,
                "action": action,
                "message": tr(
                    lang,
                    f"暂不支持自动错峰非 5 段 cron: {target_auto['rrule']}",
                    f"Unsupported non-5-field cron: {target_auto['rrule']}",
                ),
            }
        cur_ms = _parse_cron_minutes(target_auto["rrule"])
        if (target_auto.get("agentId") != "pi" or not cur_ms or not cur_ms.intersection(used_mins)
                or (len(cur_ms) != 1 and (len(cur_ms) != 2 or max(cur_ms) - min(cur_ms) != 30))):
            return unverified()
        new_min_field: str | None = None
        if len(cur_ms) == 2 and sorted(cur_ms)[1] - sorted(cur_ms)[0] == 30:
            for m in range(5, 30, 5):
                if m not in used_mins and (m + 30) not in used_mins:
                    new_min_field = f"{m},{m + 30}"
                    break
        else:
            for m in range(5, 60, 5):
                if m not in used_mins:
                    new_min_field = str(m)
                    break
        if new_min_field is None:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, "无空闲 5 分钟错峰槽位", "No free 5-minute stagger slot available"),
            }
        new_cron = " ".join([new_min_field, *parts[1:]])
        rc, ed_out, ed_err = _run_cmd([paths.orca_bin, "automations", "edit", target, "--trigger", new_cron, "--json"], timeout=12)
        ok_ed, _, _, ed_reason, ed_code = _parse_orca_cli_output(rc, ed_out, ed_err, allow_empty_ok=True)
        if not ok_ed:
            return {
                "ok": False,
                "action": action,
                "errorCode": ed_code,
                "reason": ed_reason,
                "message": tr(lang, f"错峰更新失败: {ed_reason}", f"Stagger update failed: {ed_reason}"),
            }
        return {
            "ok": True,
            "action": action,
            "message": tr(lang, f"已将触发时间错峰为 {new_cron}", f"Staggered schedule to {new_cron}"),
        }

    if kind == "disable_faulty_plugin":
        if target in PROTECTED_PLUGINS:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"保护策略禁止停用核心插件 {target}", f"Protected plugin cannot be disabled: {target}"),
            }
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", target) or target.lower() in PROTECTED_PLUGINS:
            return unverified()
        _, faults = _check_plugin_health(paths, lang)
        if not any(f.get("fixable") and f.get("fixAction") == action for f in faults):
            return unverified()
        rc, dis_out, err = _run_cmd([paths.orca_bin, "plugin", "disable", target], timeout=10)
        if rc != 0:
            _, _, _, dis_reason, dis_code = _parse_orca_cli_output(rc, dis_out, err)
            return {
                "ok": False,
                "action": action,
                "errorCode": dis_code,
                "reason": dis_reason,
                "message": tr(lang, f"停用插件失败: {dis_reason}", f"Failed to disable plugin: {dis_reason}"),
            }
        return {
            "ok": True,
            "action": action,
            "message": tr(lang, f"已停用故障插件 {target}", f"Disabled faulty plugin {target}"),
        }

    if kind == "append_soul_no_reply_rule":
        if not VALID_BOT_FOLDER_RE.match(target) or target in (".", ".."):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法 Bot 目录名: {target}", f"Invalid bot folder name: {target}"),
            }
        if not _plain_dir(paths.orca_bots_dir):
            return unverified()
        bots_root = paths.orca_bots_dir.resolve()
        bot_dir = paths.orca_bots_dir / target
        if not bot_dir.is_dir() or bot_dir.is_symlink() or bot_dir.resolve().parent != bots_root:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"Bot 目录不可用: {target}", f"Bot folder unavailable: {target}"),
            }
        soul_path = bot_dir / "SOUL.md"
        if not soul_path.is_file() or soul_path.is_symlink() or is_protected_path(soul_path):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"SOUL 文件不可用: {soul_path}", f"SOUL file unavailable: {soul_path}"),
            }
        try:
            original, soul_stat = _read_single_link_file(soul_path)
            txt = original.decode("utf-8")
        except (OSError, UnicodeError):
            return unverified()
        if "NO_REPLY" in txt:
            return {
                "ok": True,
                "action": action,
                "message": tr(lang, f"{target}/SOUL.md 已包含所需条款", f"{target}/SOUL.md already has NO_REPLY rule"),
            }
        rule_line = tr(
            lang,
            "- 群聊静默纪律（防思考链泄漏）：在群聊被唤醒但无需发言时，最终回复必须且只能输出精确字符串 NO_REPLY；"
            "严禁把内部推理或思考过程写入响应正文。",
            "- Group silence discipline (prevent reasoning leaks): When woken in a group chat without needing to speak, "
            "output the exact string NO_REPLY only; never include internal reasoning in the message body.",
        )
        marker = "\n## Never"
        if marker in txt:
            new_txt = txt.replace(marker, f"\n{rule_line}\n{marker}", 1)
        else:
            new_txt = txt.rstrip() + "\n" + rule_line + "\n"
        try:
            _replace_checked(soul_path, soul_stat, new_txt.encode("utf-8"))
        except OSError:
            return unverified()
        return {
            "ok": True,
            "action": action,
            "message": tr(
                lang,
                f"已向 {target}/SOUL.md 追加群聊 NO_REPLY 约束",
                f"Added group NO_REPLY rule to {target}/SOUL.md",
            ),
        }

    if kind == "tighten_codex_global_mcp":
        if target not in HIGH_PRIV_CODEX_MCP:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非高权限白名单 MCP: {target}", f"Not an allowlisted high-priv MCP: {target}"),
            }
        cfg = paths.codex_config_path
        try:
            original, st = _read_single_link_file(cfg)
            text = original.decode("utf-8")
        except (OSError, UnicodeError):
            return unverified()
        if '"' * 3 in text or "'" * 3 in text:
            return unverified()
        lines = text.splitlines(keepends=True)
        header_match = f"[mcp_servers.{target}]"
        out_lines: list[str] = []
        i = 0
        found = False
        while i < len(lines):
            cur = lines[i]
            hdr = _codex_mcp_header(cur.strip())
            if hdr and hdr[0] == target and not hdr[1]:
                found = True
                out_lines.append(cur)
                i += 1
                sec_body: list[str] = []
                while i < len(lines) and not _RE_TOML_HEADER.match(lines[i].strip()):
                    sec_body.append(lines[i])
                    i += 1
                replaced = False
                newline = "\r\n" if cur.endswith("\r\n") or cur.endswith("\r") else "\n"
                enabled_line = "enabled = false" + newline
                new_body: list[str] = []
                for bl in sec_body:
                    if _RE_CODEX_ENABLED_KEY.match(bl.strip()):
                        new_body.append(enabled_line)
                        replaced = True
                    else:
                        new_body.append(bl)
                if not replaced:
                    new_body.insert(0, enabled_line)
                out_lines.extend(new_body)
            else:
                out_lines.append(cur)
                i += 1
        if not found:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"未在 config.toml 中找到节 {header_match}", f"Section {header_match} not found in config.toml"),
            }
        # Prove the rewrite before touching the file: the target is disabled and
        # every other MCP section keeps exactly its previous enabled flag.
        before_secs = parse_codex_mcp_sections(text)
        after_secs = parse_codex_mcp_sections("".join(out_lines))
        untouched_before = {k: v for k, v in before_secs.items() if k != target}
        untouched_after = {k: v for k, v in after_secs.items() if k != target}
        if after_secs.get(target, {}).get("enabled") is not False or untouched_after != untouched_before:
            return unverified()
        codex_bin = shutil.which("codex")
        verify = os.environ.get("ORCA_DOCTOR_SKIP_CODEX_VERIFY") != "1"
        if verify and not codex_bin:
            return unverified()
        day_tag = datetime.datetime.now(tz=local_tz()).strftime("%Y%m%d")
        try:
            backup_fd, backup = tempfile.mkstemp(prefix=f"{cfg.name}.bak.{day_tag}.", dir=cfg.parent)
            with os.fdopen(backup_fd, "wb") as fh:
                fh.write(original)
                fh.flush()
                os.fsync(fh.fileno())
            written = _replace_checked(cfg, st, "".join(out_lines).encode("utf-8"))
        except OSError:
            return unverified()

        if verify and codex_bin:
            verify_env = dict(os.environ)
            verify_env["CODEX_HOME"] = str(cfg.parent.resolve())
            rc_c, output, err_c = _run_cmd([codex_bin, "mcp", "list", "--json"], timeout=10, env=verify_env)
            try:
                servers = json.loads(output) if rc_c == 0 else None
            except ValueError:
                servers = None
            if not isinstance(servers, list) or not any(
                isinstance(row, dict) and row.get("name") == target and row.get("enabled") is False
                for row in servers
            ):
                try:
                    _replace_checked(cfg, written, original)
                except OSError:
                    return {"ok": False, "action": action, "message": tr(
                        lang, f"回滚中止，请核对备份 {Path(backup).name}",
                        f"Rollback aborted. Review backup {Path(backup).name}")}
                return {
                    "ok": False,
                    "action": action,
                    "message": tr(
                        lang,
                        f"codex 校验失败已从备份回滚: {redact_text(err_c)}",
                        f"codex verification failed, rolled back: {redact_text(err_c)}",
                    ),
                }
        return {
            "ok": True,
            "action": action,
            "message": tr(
                lang,
                f"已将全局 MCP [{target}] 设为 enabled = false（已备份）。Codex 桌面端升级或重装内置插件时可能重建该节，届时需再点一次。",
                f"Disabled global MCP [{target}] (backup saved). Codex desktop may rebuild this section after an upgrade; click again if it returns.",
            ),
        }

    if kind == "rerun_automation":
        if not RE_AUTOMATION_UUID.match(target):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法的自动化 ID: {target}", f"Invalid automation ID: {target}"),
            }
        ok_r, r_res, r_err = _run_orca_json(
            paths, ["automations", "runs", "--id", target, "--limit", "1", "--json"], timeout=8
        )
        if not ok_r or not isinstance(r_res, dict):
            return {
                "ok": False,
                "action": action,
                "message": tr(
                    lang,
                    f"读取运行历史失败，未重跑: {r_err}",
                    f"Failed to read run history; not rerun: {r_err}",
                ),
            }
        runs = r_res.get("runs")
        if not isinstance(runs, list) or len(runs) != 1 or not isinstance(runs[0], dict):
            return unverified()
        latest_status = str(runs[0].get("status") or "") if runs else ""
        if latest_status in AUTOMATION_ACTIVE_RUN_STATES:
            return {
                "ok": False,
                "action": action,
                "message": tr(
                    lang,
                    f"该自动化已有一次运行在进行中（{latest_status}），未重复触发",
                    f"A run is already in progress ({latest_status}); not starting another",
                ),
            }
        if (latest_status not in ("failed", "dispatch_failed") or _is_cancelled_automation_run(runs[0])
                or runs[0].get("automationId", target) != target):
            return unverified()
        ok_run, run_res, run_err = _run_orca_json(
            paths, ["automations", "run", "--id", target, "--json"], timeout=15
        )
        if not ok_run:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"重新运行失败: {run_err}", f"Rerun failed: {run_err}"),
            }
        run_num = ""
        if isinstance(run_res, dict):
            run_obj = run_res.get("run") if isinstance(run_res.get("run"), dict) else run_res
            if run_obj.get("runNumber") is not None:
                run_num = f" #{run_obj.get('runNumber')}"
        return {
            "ok": True,
            "action": action,
            "message": tr(
                lang,
                f"已重新运行该自动化{run_num}，可在自动化历史中查看进度",
                f"Started a new run{run_num}; follow it in the automation run history",
            ),
        }

    if kind == "cancel_stuck_automation_run":
        if ":" not in target:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, "缺少自动化 ID 或 Run ID", "Missing automation ID or run ID"),
            }
        aid, rid = target.split(":", 1)
        if not (re.match(r"^[A-Za-z0-9_-]{8,80}$", aid) and re.match(r"^[A-Za-z0-9_-]{8,80}$", rid)):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, "非法的自动化或 Run ID 格式", "Invalid automation or run ID format"),
            }
        if not RE_AUTOMATION_UUID.fullmatch(aid) or rid.startswith("-"):
            return unverified()
        ok, recent, _ = _run_orca_json(paths, ["automations", "runs", "--id", aid, "--limit", "5", "--json"], timeout=8)
        runs = recent.get("runs") if ok and isinstance(recent, dict) else None
        if (not isinstance(runs, list) or not all(isinstance(r, dict) and r.get("automationId", aid) == aid for r in runs)
                or sum(r.get("id") == rid for r in runs) != 1
                or not any(r.get("id") == rid for r in find_stuck_automation_runs(runs, _now_ms()))):
            return unverified()
        rc, cancel_out, err = _run_cmd([paths.orca_bin, "automations", "cancel-run", aid, "--run", rid, "--json"], timeout=10)
        ok_cancel, _, _, cancel_reason, cancel_code = _parse_orca_cli_output(rc, cancel_out, err, allow_empty_ok=True)
        if not ok_cancel:
            return {
                "ok": False,
                "action": action,
                "errorCode": cancel_code,
                "reason": cancel_reason,
                "message": tr(lang, f"取消停滞的运行失败: {cancel_reason}", f"Cancel stuck run failed: {cancel_reason}"),
            }
        return {
            "ok": True,
            "action": action,
            "message": tr(lang, f"已取消停滞的运行 {rid[:8]}", f"Cancelled stuck run {rid[:8]}"),
        }

    if kind == "stop_external_worker":
        if ":" not in target:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, "缺少 Dispatch ID 或 Terminal Handle", "Missing Dispatch ID or Terminal Handle"),
            }
        did, handle = target.split(":", 1)
        if not (did.startswith("ctx_") and re.match(r"^ctx_[A-Za-z0-9_-]{4,64}$", did)):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法 Dispatch ID: {did}", f"Invalid Dispatch ID: {did}"),
            }
        if not (handle.startswith("term_") and re.match(r"^term_[A-Za-z0-9_-]{4,80}$", handle)):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法 Terminal Handle: {handle}", f"Invalid Terminal Handle: {handle}"),
            }
        def manual() -> dict[str, Any]:
            return {"ok": False, "action": action, "message": tr(
                lang, f"未确认终端可安全关闭，请手动核验派发 {did} 与外部终端 {handle} 的归属和退出状态。",
                f"Manual review required. Check ownership and exit state for {did} and external terminal {handle}.",
            )}

        current, _ = _check_external_stuck_workers(paths, _now_ms(), lang)
        if not any(f.get("fixable") and f.get("fixAction") == action for f in current):
            return manual()

        def verified_result(args: list[str]) -> dict[str, Any] | None:
            rc, out, _ = _run_cmd([paths.orca_bin, *args, "--json"], timeout=10)
            try:
                envelope = json.loads(out) if rc == 0 else None
            except ValueError:
                return None
            if not isinstance(envelope, dict) or envelope.get("ok") is not True or envelope.get("error"):
                return None
            result = envelope.get("result")
            if not isinstance(result, dict) or result.get("terminalHandle") != handle:
                return None
            return result

        # A fence alone says nothing about exit. Never close after an unknown or already-issued stop.
        local = ["--environment", "local", "--dispatch", did]
        receipt = verified_result(["orchestration", "worker-stop", *local])
        if not receipt or receipt.get("dispatchId") != did or receipt.get("processAction") != "none":
            return manual()
        live = verified_result(["orchestration", "worker-show", *local, "--full"])
        if (not live or live.get("dispatchId") != did or live.get("host") != "local"
                or live.get("ownershipState") != "external" or live.get("liveness") != "exited"
                or live.get("keepOpen") is not False or live.get("stopReason") != "exited"):
            return manual()
        closed = verified_result(["terminal", "close", "--environment", "local", "--terminal", handle, "--tab"])
        if not closed:
            return manual()
        return {"ok": True, "action": action, "message": tr(
            lang, f"已核验派发 {did} 的进程退出并关闭外部终端 {handle}",
            f"Verified process exit for {did} and closed external terminal {handle}",
        )}

    if kind == "trim_rotated_logs":
        if target != "auto":
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法优化目标: {target}", f"Invalid optimize target: {target}"),
            }
        items = _collect_reclaimable_files(paths)
        if not items:
            return {
                "ok": True,
                "action": action,
                "movedCount": 0,
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    "没有可安全归档的轮转日志或冗余备份",
                    "No rotated logs or excess DB backups need archiving",
                ),
            }
        trash_dir = _get_trash_dir()
        moved_bytes = 0
        moved_names: list[str] = []
        errors: list[str] = []
        for item in items:
            src = Path(item["path"])
            try:
                _move_to_trash(src, trash_dir)
                moved_bytes += int(item.get("sizeBytes") or 0)
                moved_names.append(item["name"])
            except Exception as exc:
                errors.append(f"{item['name']}: {redact_text(str(exc))}")
        reclaimed_mb = round(moved_bytes / 1048576.0, 2)
        if not moved_names and errors:
            return {
                "ok": False,
                "action": action,
                "movedCount": 0,
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    f"归档轮转日志失败: {'; '.join(errors[:2])}",
                    f"Failed to archive rotated logs: {'; '.join(errors[:2])}",
                ),
            }
        err_suffix = (
            tr(lang, f"（{len(errors)} 项跳过）", f" ({len(errors)} skipped)") if errors else ""
        )
        return {
            "ok": len(errors) == 0,
            "action": action,
            "movedCount": len(moved_names),
            "reclaimedMb": reclaimed_mb,
            "movedFiles": moved_names,
            "message": tr(
                lang,
                f"已将 {len(moved_names)} 个历史日志/冗余备份移入废纸篓（释放 {reclaimed_mb:.1f} MiB，随时可恢复）{err_suffix}",
                f"Moved {len(moved_names)} rotated log/backup file(s) to Trash ({reclaimed_mb:.1f} MiB freed, reversible){err_suffix}",
            ),
        }

    if kind == "hide_stale_repos":
        if target != "auto":
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法优化目标: {target}", f"Invalid optimize target: {target}"),
            }
        ok_wt, wt_res, _ = _run_orca_json(paths, ["worktree", "ps", "--since", "2h", "--json"], timeout=8)
        rows = wt_res.get("worktrees") if ok_wt and isinstance(wt_res, dict) else None
        if not isinstance(rows, list) or not all(isinstance(w, dict) and w.get("path") and w.get("repoId") for w in rows):
            return unverified()
        _, active_wt_paths, active_repo_ids = _extract_active_worktree_sets(wt_res)
        stale = _collect_stale_git_repos(paths, active_wt_paths, active_repo_ids, stale_days=14)
        if not stale:
            return {
                "ok": True,
                "action": action,
                "hiddenRepos": [],
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    "当前没有符合条件的闲置 Git 仓库需要隐藏",
                    "No stale clean Git repositories need hiding",
                ),
            }
        hidden: list[dict[str, Any]] = []
        failed: list[str] = []
        for r in stale:
            ok_h, _, err_h = _run_orca_json(paths, ["repo", "hide", "--repo", f"id:{r['id']}", "--json"], timeout=8)
            if ok_h:
                hidden.append(r)
            else:
                failed.append(f"{r['displayName']}: {err_h or 'failed'}")
        if not hidden:
            return {
                "ok": False,
                "action": action,
                "hiddenRepos": [],
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    f"隐藏闲置仓库失败: {'; '.join(failed[:2])}",
                    f"Failed to hide stale repos: {'; '.join(failed[:2])}",
                ),
            }
        names = ", ".join(r["displayName"] for r in hidden[:4])
        if len(hidden) > 4:
            names += f" +{len(hidden) - 4}"
        first_unhide = f"orca repo unhide --repo id:{hidden[0]['id']}"
        return {
            "ok": len(failed) == 0,
            "action": action,
            "hiddenRepos": hidden,
            "reclaimedMb": 0.0,
            "message": tr(
                lang,
                f"已在侧栏隐藏 {len(hidden)} 个长期闲置 Git 仓库（{names}），可用 `{first_unhide}` 恢复",
                f"Hid {len(hidden)} stale Git repo(s) from sidebar ({names}); restore via `{first_unhide}`",
            ),
        }

    if kind == "release_settled_workers":
        if target != "auto":
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法优化目标: {target}", f"Invalid optimize target: {target}"),
            }
        workers = _collect_releasable_workers(paths)
        if not workers:
            return {
                "ok": True,
                "action": action,
                "releasedCount": 0,
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    "当前没有可释放的滞留 Worker 终端",
                    "No reclaimable settled worker terminals found",
                ),
            }
        released_ids: list[str] = []
        retained_ids: list[str] = []
        failed: list[str] = []
        for w in workers:
            did = w["dispatchId"]
            ok_rel, rel_res, err_rel = _run_orca_json(
                paths,
                ["orchestration", "worker-release", "--dispatch", did, "--json"],
                timeout=8,
            )
            if not ok_rel:
                failed.append(f"{did}: {err_rel or 'error'}")
                continue
            status_val = ""
            if isinstance(rel_res, dict):
                status_val = str(rel_res.get("terminalState") or rel_res.get("status") or "")
            if status_val == "retained":
                retained_ids.append(did)
            elif status_val == "released":
                released_ids.append(did)
            elif status_val != "already_released":
                failed.append(f"{did}: release not confirmed")
        if failed and not released_ids and not retained_ids:
            return {
                "ok": False,
                "action": action,
                "releasedCount": 0,
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    f"释放 Worker 终端失败: {'; '.join(failed[:2])}",
                    f"Failed to release worker terminals: {'; '.join(failed[:2])}",
                ),
            }
        return {
            "ok": len(failed) == 0,
            "action": action,
            "releasedCount": len(released_ids),
            "retainedCount": len(retained_ids),
            "reclaimedMb": 0.0,
            "message": tr(
                lang,
                f"已释放 {len(released_ids)} 个已结算 Worker 终端"
                + (f"（另有 {len(retained_ids)} 个被规则保留）" if retained_ids else ""),
                f"Released {len(released_ids)} settled worker terminal(s)"
                + (f" ({len(retained_ids)} retained by policy)" if retained_ids else ""),
            ),
        }

    if kind == "run_workspace_cleanup":
        if target != "auto":
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法优化目标: {target}", f"Invalid optimize target: {target}"),
            }
        # The host accepts neither a candidate list nor a snapshot token.
        preview = _collect_cleanup_candidates(paths)
        return {**_manual_cleanup(preview, lang), "ok": False, "action": action,
                "removedCount": 0, "reclaimedMb": 0.0}

    if kind == "sweep_orphan_mcps":
        if target != "auto":
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法优化目标: {target}", f"Invalid optimize target: {target}"),
            }
        orphans = _collect_reapable_orphan_pids(paths)
        if not orphans:
            return {
                "ok": True,
                "action": action,
                "terminatedPids": [],
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    "未检测到可安全清退的 ppid=1 孤立辅助子进程",
                    "No verified ppid=1 orphan helper processes found",
                ),
            }
        killed_pids: list[int] = []
        killed_mb = 0.0
        errors = []
        for o in orphans:
            pid = int(o["pid"])
            if _orphan_identity(pid, o["processName"]) != o["identity"]:
                continue
            try:
                os.kill(pid, signal.SIGTERM)
                killed_pids.append(pid)
                killed_mb += _safe_float(o.get("rssMb"))
            except ProcessLookupError:
                continue
            except OSError as exc:
                errors.append(f"#{pid}: {redact_text(str(exc))}")
        killed_mb = round(killed_mb, 1)
        if not killed_pids and errors:
            return {
                "ok": False,
                "action": action,
                "terminatedPids": [],
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    f"清退孤儿进程失败: {'; '.join(errors[:2])}",
                    f"Failed to sweep orphan processes: {'; '.join(errors[:2])}",
                ),
            }
        return {
            "ok": len(errors) == 0,
            "action": action,
            "terminatedPids": killed_pids,
            "reclaimedMb": killed_mb,
            "message": tr(
                lang,
                f"已安全结束 {len(killed_pids)} 个孤儿辅助子进程（约 {killed_mb:.1f} MiB RSS）",
                f"Terminated {len(killed_pids)} verified orphan helper process(es) (~{killed_mb:.1f} MiB RSS)",
            ),
        }

    if kind == "smart_heal_all":
        if target != "safe":
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法智能自愈范围: {target}", f"Invalid smart-heal scope: {target}"),
            }
        return run_smart_heal(paths, lang=lang)

    if kind == "optimize_all":
        if target != "safe":
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法优化模式: {target}", f"Invalid optimize scope: {target}"),
            }
        ok_wt, wt_res, _ = _run_orca_json(paths, ["worktree", "ps", "--since", "2h", "--json"], timeout=8)
        _, active_wt_paths, active_repo_ids = _extract_active_worktree_sets(wt_res if ok_wt else None)

        pending_actions: list[str] = []
        native_cleanup = _orca_native_disk_cleanup_active()
        if _collect_reclaimable_files(paths):
            pending_actions.append("trim_rotated_logs:auto")
        if not native_cleanup and _collect_stale_git_repos(paths, active_wt_paths, active_repo_ids, stale_days=14):
            pending_actions.append("hide_stale_repos:auto")
        if _collect_releasable_workers(paths):
            pending_actions.append("release_settled_workers:auto")
        preview = _collect_cleanup_candidates(paths)
        manual_actions = [_manual_cleanup(preview, lang)] if preview["count"] or preview.get("available") is False else []
        if _collect_reapable_orphan_pids(paths):
            pending_actions.append("sweep_orphan_mcps:auto")

        if not pending_actions:
            return {
                "ok": True,
                "action": action,
                "steps": [],
                "manualActions": manual_actions,
                "totalReclaimedMb": 0.0,
                "appliedCount": 0,
                "message": manual_actions[0]["message"] if manual_actions else tr(
                    lang,
                    "当前所有可在线优化项目均已处于精简状态",
                    "All safe online optimization targets are already clean",
                ),
            }

        steps: list[dict[str, Any]] = []
        all_ok = True
        total_mb = 0.0
        applied_count = 0
        for act in pending_actions:
            step_res = run_fix(paths, act, lang=lang)
            step_ok = bool(step_res.get("ok"))
            step_mb = round(_safe_float(step_res.get("reclaimedMb")), 2)
            total_mb += step_mb
            if step_ok:
                applied_count += 1
            else:
                all_ok = False
            steps.append(
                {
                    "action": act,
                    "ok": step_ok,
                    "message": str(step_res.get("message") or ""),
                    "reclaimedMb": step_mb,
                }
            )

        total_mb = round(total_mb, 2)
        step_msgs = [s["message"] for s in steps if s.get("message")]
        summary_msg = tr(
            lang,
            f"已完成 {applied_count}/{len(steps)} 项在线安全优化"
            + (f"（累计释放 {total_mb:.1f} MiB）" if total_mb >= 0.1 else "")
            + (f"：{'；'.join(step_msgs)}" if step_msgs else ""),
            f"Applied {applied_count}/{len(steps)} safe online optimization(s)"
            + (f" ({total_mb:.1f} MiB freed)" if total_mb >= 0.1 else "")
            + (f": {'; '.join(step_msgs)}" if step_msgs else ""),
        )
        return {
            "ok": all_ok,
            "action": action,
            "steps": steps,
            "totalReclaimedMb": total_mb,
            "appliedCount": applied_count,
            "manualActions": manual_actions,
            "message": " ".join([summary_msg, *(item["message"] for item in manual_actions)]),
        }

    if kind == "open_clean_tab":
        if target.startswith("-") or not _SAFE_SESSION_ID_RE.fullmatch(target):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"非法的会话 ID: {target}", f"Invalid session ID: {target}"),
            }
        profile_db = _resolve_support_file(paths, "profiles", "local-default", "profile-state.db")
        session_db = _resolve_support_file(paths, "agent-session-domain.db")
        p_conn = _open_sqlite_ro(profile_db)
        s_conn = _open_sqlite_ro(session_db)
        if p_conn is None or s_conn is None:
            if p_conn:
                p_conn.close()
            if s_conn:
                s_conn.close()
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, "未能只读打开 Orca 本地会话库", "Unable to open Orca session DB (read-only)"),
            }
        try:
            bots = _load_profile_bots(p_conn, strict=True)
            session_records = _load_agent_session_records(s_conn)
            rec = session_records.get(target)
            if rec is None:
                return {
                    "ok": False,
                    "action": action,
                    "message": tr(lang, f"未找到目标会话记录: {target[:8]}", f"Session record not found: {target[:8]}"),
                }
            tab_groups = _workspace_tab_groups(p_conn)
            open_tabs = _extract_all_open_work_tabs(tab_groups)
            ws_key = next((wk for s, wk in open_tabs if s == target), "")
            is_home = any(str(bot.get("chatSessionId") or "") == target for bot in bots)
            is_fork_home = rec.get("conversationName") == "Home" or any(
                not tab.get("closed") and not tab.get("hidden") and tab.get("label") == "Home"
                and str(tab.get("entityId") or str(tab.get("id") or "").removeprefix("structured-agent-session-")) == target
                for bot in bots
                for tab in tab_groups.get(f"folder:{bot.get('folderWorkspaceId')}", [])
            )
            if not ws_key or is_home or is_fork_home or target.startswith("bot-group-"):
                return {
                    "ok": False, "action": action,
                    "message": tr(lang, "目标不是打开的普通工作页", "Target is not an open work tab"),
                }
            session_owner = _attribute_bot_sessions(bots, {target: rec})
            owner_idx = session_owner.get(target)
            if owner_idx is None and ws_key:
                norm_ws = _normalize_workspace_id(ws_key)
                owner_idx = next(
                    (idx for idx, b in enumerate(bots) if _normalize_workspace_id(b.get("folderWorkspaceId")) == norm_ws),
                    None,
                )
            owner_bot = bots[owner_idx] if owner_idx is not None and 0 <= owner_idx < len(bots) else None
            spec = _resolve_session_launch_spec(rec, owner_bot, ws_key)
        except sqlite3.Error:
            return {"ok": False, "action": action,
                    "message": tr(lang, "暂时无法核验目标工作页", "Unable to verify the target work tab")}
        finally:
            p_conn.close()
            s_conn.close()

        if not spec["worktree"] or not spec["agent"]:
            return {
                "ok": False,
                "action": action,
                "message": tr(
                    lang,
                    f"会话 {target[:8]} 缺少可定位的工作区或 Agent 配置，无法自动新建同配置标签页",
                    f"Session {target[:8]} lacks a valid workspace selector or agent id",
                ),
            }
        cmd_args = [
            "agent",
            "launch",
            "--agent",
            spec["agent"],
            "--worktree",
            spec["worktree"],
        ]
        if spec["model"]:
            cmd_args.extend(["--model", spec["model"]])
            if spec["effort"]:
                cmd_args.extend(["--effort", spec["effort"]])
        cmd_args.extend(["--surface", "chat", "--focus", "--json"])
        ok_launch, launch_res, launch_err = _run_orca_json(paths, cmd_args, timeout=15)
        if not ok_launch:
            return {
                "ok": False,
                "action": action,
                "message": tr(
                    lang,
                    f"按相同配置新建对话失败: {launch_err or 'unknown'}",
                    f"Failed to launch clean matching tab: {launch_err or 'unknown'}",
                ),
            }
        return {
            "ok": True,
            "action": action,
            "launchSpec": spec,
            "launchResult": launch_res if isinstance(launch_res, dict) else {},
            "message": tr(
                lang,
                "已在工作页所在工作区请求启动，未提交提示词。请核对新页并在原页保存 HANDOFF.md，再关闭旧页。",
                "Launch requested without a prompt in the work tab's workspace. Verify the new tab and save HANDOFF.md before closing the old one.",
            ),
        }

    return {
        "ok": False,
        "action": action,
        "message": tr(lang, f"未在白名单内的修复动作: {kind}", f"Fix action not in allowlist: {kind}"),
    }


def _print_human_audit(res: dict[str, Any]) -> None:
    s = res["summary"]
    v = res["vitals"]
    mac = v["mac"]
    rt = v["runtime"]
    print(
        f"[Orca Doctor @ {res['generatedAtText']}] status={res['status']} "
        f"passed={s['passedDimensions']}/{s['totalDimensions']} err={s['errorCount']} "
        f"warn={s['warningCount']} fixable={s['fixableCount']}"
    )
    print(
        f"Vitals: app={rt['appRunning']} runtime={rt['runtimeReachable']} graph={rt['graphReady']} "
        f"activeWT={v['workers']['activeWorktreeCount']} bots={v['workers']['botCount']} "
        f"TempNow={mac['tempNowC']}C Temp5mAvg={mac['temp5mAvgC']}C orphans={mac['orphanMcpCount']}"
    )
    token_usage = (res.get("telemetry") or {}).get("machineTokenUsage")
    if isinstance(token_usage, dict):
        print(
            f"Machine tokens: total={token_usage.get('totalTokens', 0)} monthly={token_usage.get('monthlyTokens', 0)} "
            f"activeDays={token_usage.get('activeSpanDays', 0)} status={token_usage.get('status', 'unknown')}"
        )
    for d in res["dimensions"]:
        print(f"  - [{d['status'].upper():7s}] {d['title']}: {d['summary']}")
    if res["findings"]:
        print("Findings:")
        for f in res["findings"]:
            fix_hint = f" [fix={f['fixAction']}]" if f.get("fixable") else ""
            print(f"  * ({f['severity'].upper()}) {f['title']}{fix_hint} :: {f['evidence']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Orca Doctor: ecosystem auditor, inspector, and allowlisted fixer.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_audit = sub.add_parser("audit", help="Run read-only 7-dimension Orca ecosystem health check.")
    p_audit.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_audit.add_argument("--lang", choices=["zh", "en"], default="zh", help="Output language (zh or en).")
    p_audit.add_argument("--watch-agents", default="", help="Comma-separated custom LaunchAgent labels to watch.")
    p_audit.add_argument("--no-fleet", action="store_true", help="Skip paired remote server probes.")
    p_audit.add_argument("--home-chat-only", action="store_true", help="Emit Home Chat JSON only.")
    p_audit.add_argument("--skip-machine-tokens", action="store_true", help="Skip machine-wide token usage scan.")

    p_ins = sub.add_parser("inspect-chat", help="Read-only deep inspection of a bot Home Chat or session.")
    grp = p_ins.add_mutually_exclusive_group(required=True)
    grp.add_argument("--bot", help="Bot name or folder")
    grp.add_argument("--session", help="Explicit Orca session UUID")
    p_ins.add_argument("--limit", type=int, default=15)
    p_ins.add_argument("--decompress-tools", type=int, default=3)
    p_ins.add_argument("--json", action="store_true")

    p_rec = sub.add_parser(
        "recover-reply",
        help="Read-only print of assistant text that landed in a member journal but not in the group room.",
    )
    p_rec.add_argument("--session", required=True, help="Member session id")
    p_rec.add_argument("--operation", action="append", required=True, help="Operation id to recover (repeatable)")
    p_rec.add_argument("--json", action="store_true")

    p_fix = sub.add_parser("fix", help="Apply an allowlisted safe self-healing fix.")
    p_fix.add_argument("--action", required=True, help="Allowlisted <kind>:<target> action.")
    p_fix.add_argument("--lang", choices=["zh", "en"], default="zh", help="Output language (zh or en).")
    p_fix.add_argument("--json", action="store_true")

    p_opt = sub.add_parser("optimize", help="Run safe non-disruptive Orca performance optimization.")
    p_opt.add_argument(
        "--scope",
        choices=["safe", "logs", "repos", "workers", "cleanup", "orphans"],
        default="safe",
        help="Optimization scope (default: safe = all online allowlisted items).",
    )
    p_opt.add_argument("--lang", choices=["zh", "en"], default="zh", help="Output language (zh or en).")
    p_opt.add_argument("--json", action="store_true")

    p_slim = sub.add_parser("auto-slim", help="Preview or apply allowlisted background cache cleanup.")
    slim_mode = p_slim.add_mutually_exclusive_group(required=True)
    slim_mode.add_argument("--dry-run", action="store_true")
    slim_mode.add_argument("--apply", action="store_true")
    p_slim.add_argument("--min-free-gib", type=float, default=100)
    p_slim.add_argument("--min-reclaim-gib", type=float, default=15)
    p_slim.add_argument("--idle-hours", type=float, default=48)
    p_slim.add_argument("--time-budget-sec", type=float, default=None, help="Gracefully stop applying cleanup after this many seconds.")
    p_slim.add_argument("--skip-yellow", action="store_true", help="Skip heavy yellow-model warning scans.")
    p_slim.add_argument("--json", action="store_true")

    return parser


def main() -> int:
    args = build_parser().parse_args()
    paths = get_paths()

    if args.cmd == "audit":
        if args.home_chat_only:
            dim, findings, telemetry = _check_home_chat_bloat(paths, args.lang, home_only=True)
            print(json.dumps({"dimensions": [dim], "findings": findings, "telemetry": telemetry}, ensure_ascii=False))
            return {"ok": 0, "warning": 1, "error": 2}.get(dim.get("status", ""), 1)
        watch_list = [x.strip() for x in str(args.watch_agents or "").split(",") if x.strip()]
        res = run_audit(paths, lang=args.lang, watch_agents=watch_list, include_fleet=not args.no_fleet, skip_machine_tokens=args.skip_machine_tokens)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            _print_human_audit(res)
        return 0 if res["status"] == "healthy" else (2 if res["status"] == "error" else 1)

    if args.cmd == "inspect-chat":
        res = run_inspect_chat(paths, args.bot, args.session, limit=args.limit, decompress_tools=args.decompress_tools)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "recover-reply":
        res = run_recover_reply(paths, str(args.session), [str(op) for op in (args.operation or [])])
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        elif not res.get("ok"):
            print(res.get("message") or "recover failed")
        else:
            for item in res.get("items") or []:
                print(f"# session={args.session} operation={item.get('operationId')} chars={item.get('chars')}")
                print(item.get("text") or "")
        return 0 if res.get("ok") else 1

    if args.cmd == "fix":
        res = run_fix(paths, args.action, lang=args.lang)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "optimize":
        scope_map = {
            "safe": "optimize_all:safe",
            "logs": "trim_rotated_logs:auto",
            "repos": "hide_stale_repos:auto",
            "workers": "release_settled_workers:auto",
            "cleanup": "run_workspace_cleanup:auto",
            "orphans": "sweep_orphan_mcps:auto",
        }
        action = scope_map[args.scope]
        res = run_fix(paths, action, lang=args.lang)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(res.get("message") or "")
        return 0 if res.get("ok") else 1

    if args.cmd == "auto-slim":
        res = run_auto_slim(apply=bool(args.apply), min_free_gib=args.min_free_gib,
                            min_reclaim_gib=args.min_reclaim_gib, idle_hours=args.idle_hours,
                            time_budget_sec=args.time_budget_sec, skip_yellow=args.skip_yellow)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(res.get("message") or "")
            print(f"free={res.get('diskFreeBeforeGiB')} GiB reclaimable={res.get('reclaimableBytes', 0)} bytes")
        return 0 if res.get("ok") else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
