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
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
AUTOMATION_ACTIVE_RUN_STATES = ("queued", "dispatching", "dispatched", "running", "pending")
GROUP_CHAT_ERR_KB = 3500.0
GROUP_CHAT_PI_WARN_KB = 800.0
GROUP_CHAT_PI_ERR_KB = 1800.0
GROUP_FROZEN_MOBILE_LAST40_ERR_KB = 1500.0
GROUP_FROZEN_MOBILE_LAST40_MIN_FROZEN_KB = 512.0
GROUP_FROZEN_TOTAL_ERR_KB = 4096.0
GROUP_FROZEN_TOTAL_WARN_KB = 1024.0
RE_OP_TOKEN = re.compile(r"(\d{13}-[0-9a-f]{16,})")
RE_OP_TS_PREFIX = re.compile(r"^(\d{13})(?:-|$)")

# Redaction patterns for common credentials/tokens
RE_REDACT_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bwt_[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE),
    re.compile(
        r"(?i)(\b(?:token|api[_-]?key|secret|password|passwd|auth|bearer)\b\s*[:=]\s*[\"']?)([^\s\"',;\]})]{4,})"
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
    """Scrub likely API keys, tokens, and bearer credentials from text output."""
    if not text:
        return ""
    out = text
    for idx, pat in enumerate(RE_REDACT_PATTERNS):
        if idx == len(RE_REDACT_PATTERNS) - 1:
            out = pat.sub(r"\1<REDACTED>", out)
        else:
            out = pat.sub("<REDACTED>", out)
    return out


@dataclass
class DoctorPaths:
    orca_bin: str
    cleannest_bin: str
    orca_support_dir: Path
    orca_bots_dir: Path
    codex_config_path: Path
    cleannest_metrics_db: Path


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
    return DoctorPaths(
        orca_bin=orca_bin,
        cleannest_bin=cn_bin,
        orca_support_dir=Path(
            os.environ.get("ORCA_DOCTOR_SUPPORT_DIR") or (home / "Library" / "Application Support" / "Orca")
        ),
        orca_bots_dir=Path(os.environ.get("ORCA_DOCTOR_BOTS_DIR") or (home / ".orca" / "bots")),
        codex_config_path=Path(os.environ.get("ORCA_DOCTOR_CODEX_CONFIG") or (home / ".codex" / "config.toml")),
        cleannest_metrics_db=Path(
            os.environ.get("ORCA_DOCTOR_CLEANNEST_DB")
            or (home / "Library" / "Application Support" / "CleanNest" / "metrics.sqlite3")
        ),
    )


def _run_cmd(cmd: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def _run_orca_envelope(paths: DoctorPaths, args: list[str], timeout: int = 12) -> tuple[bool, Any, str | None, str]:
    rc, out, err = _run_cmd([paths.orca_bin, *args], timeout=timeout)
    if rc != 0 or not out.strip():
        return False, None, None, redact_text((err or out or f"exit={rc}").strip())[:300]
    try:
        parsed = json.loads(out)
    except ValueError as exc:
        return False, None, None, f"invalid json: {exc}"
    if not isinstance(parsed, dict):
        return True, parsed, None, ""
    meta = parsed.get("_meta")
    rt_id = str(meta.get("runtimeId")).strip() if isinstance(meta, dict) and meta.get("runtimeId") else None
    ok = bool(parsed.get("ok", True))
    if not ok:
        err_obj = parsed.get("error")
        err_msg = (
            str(err_obj.get("message") or err_obj.get("code") or "")
            if isinstance(err_obj, dict)
            else str(err_obj or "")
        )
        return False, parsed.get("result"), rt_id, redact_text(err_msg)[:200]
    return True, parsed.get("result", parsed), rt_id, ""


def _run_orca_json(paths: DoctorPaths, args: list[str], timeout: int = 12) -> tuple[bool, Any, str]:
    ok, res, _, err = _run_orca_envelope(paths, args, timeout=timeout)
    return ok, res, err


def _resolve_support_file(paths: DoctorPaths, *parts: str) -> Path:
    """Resolve a file inside Orca's support directory with Orca/orca case fallback."""
    primary = paths.orca_support_dir.joinpath(*parts)
    if primary.exists():
        return primary
    dir_name = paths.orca_support_dir.name
    if dir_name in ("Orca", "orca"):
        alt_name = "orca" if dir_name == "Orca" else "Orca"
        alt = paths.orca_support_dir.parent / alt_name
        candidate = alt.joinpath(*parts)
        if candidate.exists():
            return candidate
    return primary


def _open_sqlite_ro(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.is_file() or is_protected_path(db_path):
        return None
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return conn
    except sqlite3.OperationalError:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        wal_path = Path(f"{db_path}-wal")
        try:
            has_live_wal = wal_path.exists() and wal_path.stat().st_size > 0
        except OSError:
            has_live_wal = True
        if has_live_wal:
            return None
        imm_conn: sqlite3.Connection | None = None
        try:
            imm_conn = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True, timeout=2.0)
            imm_conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            return imm_conn
        except sqlite3.Error:
            if imm_conn is not None:
                try:
                    imm_conn.close()
                except sqlite3.Error:
                    pass
            return None
    except sqlite3.Error:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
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
    """Parse 5-field cron expression into sorted trigger minutes and hourly cadence."""
    if not isinstance(expr, str):
        return None
    parts = expr.strip().split()
    if len(parts) != 5:
        return None
    mins = _parse_cron_minutes(expr)
    if mins is None:
        return None
    hour_spec = parts[1].strip()
    hourly = hour_spec == "*" or hour_spec.startswith("*/")
    return {
        "minutes": sorted(mins),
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


def parse_codex_mcp_sections(text: str) -> dict[str, dict[str, Any]]:
    """Safely parse top-level [mcp_servers.<name>] headers and only their enabled flag."""
    result: dict[str, dict[str, Any]] = {}
    cur_name: str | None = None
    in_subtable = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("[") and not line.startswith("[["):
            if line.startswith("[mcp_servers.") and line.endswith("]"):
                inner = line[len("[mcp_servers.") : -1].strip()
                if "." in inner:
                    # Skip sub-tables such as [mcp_servers.foo.env] and never inspect their values
                    cur_name = None
                    in_subtable = True
                else:
                    cur_name = inner.strip('"').strip("'")
                    in_subtable = False
                    result.setdefault(cur_name, {"enabled": None})
            else:
                cur_name = None
                in_subtable = False
            continue
        if cur_name and not in_subtable and line and not line.startswith("#"):
            m = re.match(r"^enabled\s*=\s*(true|false)\b", line, re.IGNORECASE)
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
            "WHERE d.state = 'ready' AND r.ownership_state = 'external' "
            "AND d.agent_terminal_handle LIKE 'term_%'"
        ).fetchall()
        for did, handle, upd in rows:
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
                        "id": f"external-worker-stuck-{str(did)[:12]}",
                        "dimension": "runtime_watchdog",
                        "severity": "warning",
                        "title": tr(
                            lang,
                            f"外部借壳终端 Worker {did} 疑死锁 ({age_min}m)",
                            f"External-terminal Worker {did} appears stalled ({age_min}m)",
                        ),
                        "evidence": tr(
                            lang,
                            f"terminal={handle} (external)，终端画面命中重连或超长卡死信号；仅停 Dispatch 无法销毁其 PTY。",
                            f"terminal={handle} (external) shows Reconnecting/stalled state; stopping Dispatch alone leaves the PTY alive.",
                        ),
                        "fixable": True,
                        "fixAction": f"stop_external_worker:{did}:{handle}",
                        "fixLabel": tr(lang, "强关死锁终端", "Force-Close Worker"),
                    }
                )
                details.append(
                    tr(
                        lang,
                        f"external worker 卡死告警: {did} ({handle}, {age_min}m)",
                        f"External worker stalled: {did} ({handle}, {age_min}m)",
                    )
                )
    except sqlite3.Error:
        pass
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
                f"Orca ready (PID {pid}) · 无僵尸借壳终端",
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


def _extract_unified_tabs(profile_conn: sqlite3.Connection, folder_ws_id: str) -> list[dict[str, Any]]:
    tabs: list[dict[str, Any]] = []
    if not folder_ws_id:
        return tabs
    ws_key = f"folder:{folder_ws_id}"
    part_key = json.dumps(["unifiedTabs", ws_key], ensure_ascii=False, separators=(",", ":"))
    row_part = profile_conn.execute(
        "SELECT payload FROM profile_state_document_parts WHERE domain='workspaceSession' AND part_key=?",
        (part_key,),
    ).fetchone()
    if not row_part:
        part_key_alt = json.dumps(["unifiedTabs", ws_key])
        row_part = profile_conn.execute(
            "SELECT payload FROM profile_state_document_parts WHERE domain='workspaceSession' AND part_key=?",
            (part_key_alt,),
        ).fetchone()
    if row_part:
        try:
            parsed = json.loads(row_part[0])
            if isinstance(parsed, list):
                tabs.extend(t for t in parsed if isinstance(t, dict))
        except ValueError:
            pass
    if not tabs:
        row_doc = profile_conn.execute(
            "SELECT payload FROM profile_state_documents WHERE domain='workspaceSession'"
        ).fetchone()
        if row_doc:
            try:
                ws_doc = json.loads(row_doc[0])
                ut = ws_doc.get("unifiedTabs") or {}
                if isinstance(ut, dict) and isinstance(ut.get(ws_key), list):
                    tabs.extend(t for t in ut[ws_key] if isinstance(t, dict))
            except ValueError:
                pass
    return tabs


def _load_profile_bots(profile_conn: sqlite3.Connection) -> list[dict[str, Any]]:
    bots: list[dict[str, Any]] = []
    for dom in ("bots", "botsNewerAgents"):
        row = profile_conn.execute(
            "SELECT payload FROM profile_state_documents WHERE domain=?", (dom,)
        ).fetchone()
        if row:
            try:
                data = json.loads(row[0])
                if isinstance(data, list):
                    bots.extend(b for b in data if isinstance(b, dict))
            except ValueError:
                pass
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
    """Format a KB amount compactly (KB below 1 MB, otherwise MB with one decimal)."""
    val = _safe_float(kb)
    if val >= 1024.0:
        return f"{val / 1024.0:.1f} MB"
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
            "(`turns[].frozenItems`). While incremental wake replies (`v$m`) strip `frozenItems` when over 512 KB, "
            "initial room open (`botGroups.read` / `S$m` fetching the latest 40 messages) returns unstripped "
            "`frozenItems` payloads.",
            "",
            "When opening that group on Orca Mobile, the oversized initial reply fails WebView bridge delivery with:",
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
            "`botGroups.read` should strip or omit oversized `turns[].frozenItems` (or load turn detail on demand via "
            "`turnRows`) so opening a group on Orca Mobile after removing a bot member never exceeds the bridge reply limit.",
            "",
            "_Generated by Doctor for Orca (read-only audit; no message content included)._",
        ]
    )
    return {
        "title": "Orca Mobile opens blank with BridgeReplyUndeliverableError (reply-too-large) after removing a bot from a group chat",
        "body": body,
    }


def _scan_group_frozen_stats(orch_conn: sqlite3.Connection) -> dict[str, Any]:
    """Read-only scan of bot_group_messages.turns[].frozenItems size across all groups & rooms."""
    bg_cols = _sqlite_table_columns(orch_conn, "bot_groups")
    msg_cols = _sqlite_table_columns(orch_conn, "bot_group_messages")
    if not {"id", "record"}.issubset(bg_cols) or not {"sequence", "id", "group_id", "record"}.issubset(msg_cols):
        return {
            "groups": [],
            "affectedGroups": 0,
            "affectedMessages": 0,
            "reclaimBytes": 0,
            "reclaimMb": 0.0,
        }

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

    by_group_rooms: dict[str, dict[str, list[tuple[int, int, int, int]]]] = {}
    by_group_totals: dict[str, dict[str, int]] = {}
    affected_messages = 0
    total_reclaim_bytes = 0

    for seq, gid, rec_s in orch_conn.execute(
        "SELECT sequence, group_id, record FROM bot_group_messages ORDER BY sequence ASC"
    ).fetchall():
        if not isinstance(rec_s, str):
            continue
        raw_bytes = len(rec_s.encode("utf-8"))
        group_key = str(gid or "").strip()
        if not group_key:
            continue
        if group_key not in group_names:
            group_names[group_key] = group_key[:8] or "unknown"

        thread_key = ""
        frozen_bytes = 0
        after_bytes = raw_bytes
        has_frozen = False
        try:
            rec = json.loads(rec_s)
        except (ValueError, TypeError):
            rec = None

        if isinstance(rec, dict):
            thread_key = str(rec.get("threadId") or "").strip()
            turns = rec.get("turns")
            if isinstance(turns, list):
                cleaned_turns = []
                for turn in turns:
                    if isinstance(turn, dict) and "frozenItems" in turn:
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
                    after_bytes = len(
                        json.dumps(rec_copy, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    )

        reclaim_delta = max(0, raw_bytes - after_bytes) if has_frozen else 0
        if has_frozen:
            affected_messages += 1
            total_reclaim_bytes += reclaim_delta

        totals = by_group_totals.setdefault(
            group_key,
            {"msg_count": 0, "total_bytes": 0, "total_after_bytes": 0, "total_frozen_bytes": 0, "frozen_msgs": 0},
        )
        totals["msg_count"] += 1
        totals["total_bytes"] += raw_bytes
        totals["total_after_bytes"] += after_bytes
        totals["total_frozen_bytes"] += frozen_bytes
        if has_frozen:
            totals["frozen_msgs"] += 1

        rooms = by_group_rooms.setdefault(group_key, {})
        rooms.setdefault(thread_key, []).append((int(seq or 0), raw_bytes, after_bytes, frozen_bytes))

    groups_out: list[dict[str, Any]] = []
    affected_groups = 0
    for gid, totals in by_group_totals.items():
        rooms = by_group_rooms.get(gid, {})
        max_last40_bytes = 0
        max_last40_after_bytes = 0
        max_last40_frozen_bytes = 0
        for room_msgs in rooms.values():
            last40 = room_msgs[-40:]
            b_sum = sum(m[1] for m in last40)
            a_sum = sum(m[2] for m in last40)
            f_sum = sum(m[3] for m in last40)
            if b_sum > max_last40_bytes:
                max_last40_bytes = b_sum
                max_last40_after_bytes = a_sum
                max_last40_frozen_bytes = f_sum
        if totals["frozen_msgs"] > 0:
            affected_groups += 1
        groups_out.append(
            {
                "groupId": gid,
                "groupName": group_names.get(gid, gid[:8]),
                "msgCount": totals["msg_count"],
                "frozenMessages": totals["frozen_msgs"],
                "totalKb": round(totals["total_bytes"] / 1024.0, 1),
                "totalAfterKb": round(totals["total_after_bytes"] / 1024.0, 1),
                "totalFrozenKb": round(totals["total_frozen_bytes"] / 1024.0, 1),
                "last40Kb": round(max_last40_bytes / 1024.0, 1),
                "last40WithoutFrozenKb": round(max_last40_after_bytes / 1024.0, 1),
                "last40FrozenKb": round(max_last40_frozen_bytes / 1024.0, 1),
                "reclaimBytes": max(0, totals["total_bytes"] - totals["total_after_bytes"]),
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
    """Audit bot_group_messages.turns[].frozenItems bloat that breaks Orca Mobile initial room loads."""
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

    over_items: list[dict[str, Any]] = []
    for g in groups:
        last40_kb = float(g.get("last40Kb") or 0.0)
        last40_frozen_kb = float(g.get("last40FrozenKb") or 0.0)
        total_frozen_kb = float(g.get("totalFrozenKb") or 0.0)
        is_err = (
            (
                last40_kb >= GROUP_FROZEN_MOBILE_LAST40_ERR_KB
                and last40_frozen_kb >= GROUP_FROZEN_MOBILE_LAST40_MIN_FROZEN_KB
            )
            or total_frozen_kb >= GROUP_FROZEN_TOTAL_ERR_KB
        )
        is_warn = not is_err and total_frozen_kb >= GROUP_FROZEN_TOTAL_WARN_KB
        if is_err or is_warn:
            over_items.append({**g, "severity": "error" if is_err else "warning"})

    if not over_items:
        max_frozen_kb = max((float(g.get("totalFrozenKb") or 0.0) for g in groups), default=0.0)
        return [], [
            tr(
                lang,
                f"群消息移群快照: 已巡检 {len(groups)} 个群组（最大快照残留 {round(max_frozen_kb, 1)} KB，无手机端超限风险）",
                f"Group frozen snapshots: audited {len(groups)} group(s) (max {round(max_frozen_kb, 1)} KB, Mobile-safe)",
            )
        ]

    draft = _build_frozen_items_mobile_issue_draft(over_items)
    findings: list[dict[str, Any]] = []
    details: list[str] = [
        tr(
            lang,
            f"群消息移群快照: {len(over_items)}/{len(groups)} 个群组存在大体积 frozenItems 历史快照（总计可回收 {stats['reclaimMb']} MB）",
            f"Group frozen snapshots: {len(over_items)}/{len(groups)} group(s) carry large frozenItems snapshots ({stats['reclaimMb']} MB reclaimable)",
        )
    ]
    used_ids: set[str] = set()
    for it in over_items:
        safe_gname = redact_text(str(it["groupName"]))
        is_err = it["severity"] == "error"
        gid = str(it["groupId"])
        short_gid = _sanitize_slug(gid[:8]) or hashlib.sha256(gid.encode("utf-8")).hexdigest()[:8]
        fid = f"group-frozen-bloat-{short_gid}"
        if fid in used_ids:
            fid = f"{fid}-{hashlib.sha256(gid.encode('utf-8')).hexdigest()[:6]}"
        used_ids.add(fid)

        last40_kb = float(it["last40Kb"])
        last40_after_kb = float(it["last40WithoutFrozenKb"])
        total_frozen_kb = float(it["totalFrozenKb"])
        last40_frozen_kb = float(it["last40FrozenKb"])
        frozen_msgs = int(it["frozenMessages"])
        msg_count = int(it["msgCount"])

        findings.append(
            {
                "id": fid,
                "dimension": "home_chat_bloat",
                "severity": "error" if is_err else "warning",
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
                "offlineAction": "prune_group_frozen",
                "groupKey": "group-frozen-bloat",
                "groupTitle": tr(
                    lang,
                    "群聊历史快照过大，手机端首屏易超限",
                    "Group frozen snapshots overflow Mobile bridge",
                ),
                "title": tr(
                    lang,
                    f"群聊「{safe_gname}」移群快照过大，手机端首屏超限 ({last40_kb} KB)"
                    if is_err
                    else f"群聊「{safe_gname}」残留移群工具快照 ({total_frozen_kb} KB)",
                    f'Group "{safe_gname}" frozen snapshots exceed Mobile reply limit ({last40_kb} KB)'
                    if is_err
                    else f'Group "{safe_gname}" retains frozen tool snapshots ({total_frozen_kb} KB)',
                ),
                "summary": tr(
                    lang,
                    f"{safe_gname} · 首屏40条 {_fmt_size_kb(last40_kb)}（快照占 {_fmt_size_kb(total_frozen_kb)}）",
                    f"{safe_gname} · last 40 {_fmt_size_kb(last40_kb)} (snapshots {_fmt_size_kb(total_frozen_kb)})",
                ),
                "hint": tr(
                    lang,
                    "点下方「停机瘦身并重启 Orca」：自动备份并剥离旧会话工具日志，群聊天正文 100% 保留（约 3–5 秒）",
                    'Click "Trim Snapshots & Restart Orca" below: backs up DB and strips archived tool logs while keeping 100% of chat text (~3–5s)',
                ),
                "steps": [
                    tr(
                        lang,
                        f"群「{safe_gname}」移出过重会话成员后，{frozen_msgs} 条群消息被写入 {_fmt_size_kb(total_frozen_kb)} 冻结工具日志（首屏 40 条达 {_fmt_size_kb(last40_kb)}，剥离后仅 {_fmt_size_kb(last40_after_kb)}）",
                        f'Group "{safe_gname}" stored {_fmt_size_kb(total_frozen_kb)} of frozenItems across {frozen_msgs} messages after removing bloated member session(s) (last 40: {_fmt_size_kb(last40_kb)} vs {_fmt_size_kb(last40_after_kb)} stripped)',
                    ),
                    tr(
                        lang,
                        "点击卡片下方「⚡ 停机瘦身并重启 Orca」：先完整备份 orchestration.db，再安全剥离 turns[].frozenItems，不删任何发言和回复",
                        'Click "⚡ Trim Snapshots & Restart Orca" below to backup orchestration.db, quit Orca cleanly, strip turns[].frozenItems without deleting any chat text, and relaunch',
                    ),
                    tr(
                        lang,
                        "若 Orca 无法打开：可在外部终端执行 python3 skills/orca-doctor/scripts/orca_doctor_cli.py prune-group-frozen --apply --restart",
                        "External terminal fallback: python3 skills/orca-doctor/scripts/orca_doctor_cli.py prune-group-frozen --apply --restart",
                    ),
                ],
                "evidence": tr(
                    lang,
                    f"group={short_gid}, msgs={msg_count}, frozen_msgs={frozen_msgs}, "
                    f"last40={last40_kb} KB (frozenItems={last40_frozen_kb} KB, stripped={last40_after_kb} KB), "
                    f"totalFrozen={total_frozen_kb} KB; Orca 移出群成员时把旧工具输出打包进 bot_group_messages.record.turns[].frozenItems，"
                    f"而 botGroups.read 首屏未自动裁剪该字段，导致手机端报 BridgeReplyUndeliverableError (reply-too-large)。",
                    f"group={short_gid}, msgs={msg_count}, frozen_msgs={frozen_msgs}, "
                    f"last40={last40_kb} KB (frozenItems={last40_frozen_kb} KB, stripped={last40_after_kb} KB), "
                    f"totalFrozen={total_frozen_kb} KB; removing a group member archives tool outputs into "
                    f"bot_group_messages.record.turns[].frozenItems, overflowing Orca Mobile bridge on initial load.",
                ),
                "metric": {
                    "currentKb": last40_kb if is_err else total_frozen_kb,
                    "limitKb": GROUP_FROZEN_MOBILE_LAST40_ERR_KB if is_err else GROUP_FROZEN_TOTAL_WARN_KB,
                },
                "issueDraft": draft,
            }
        )
        details.append(
            tr(
                lang,
                f"  ↳ 群聊「{safe_gname}」: 首屏40条 {last40_kb} KB（剥离后 {last40_after_kb} KB），总 frozenItems {total_frozen_kb} KB / {frozen_msgs} 条",
                f'  ↳ Group "{safe_gname}": last40 {last40_kb} KB ({last40_after_kb} KB stripped), total frozenItems {total_frozen_kb} KB / {frozen_msgs} msgs',
            )
        )
    return findings, details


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
                    "warn_kb": warn_kb,
                    "err_kb": err_kb,
                    "status": member_status,
                }
            )

        measured.sort(key=lambda x: (-float(x["kb"]), -int(x["items"]), str(x["group_name"]), str(x["bot_name"])))
        used_fids: set[str] = set()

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
                        "warnKb": m["warn_kb"],
                        "errKb": m["err_kb"],
                        "status": m["status"],
                    }
                )

            if m["status"] == "ok":
                continue

            short_gid = (
                _sanitize_slug(m["group_id"][:8])
                or hashlib.sha256(m["group_name"].encode("utf-8")).hexdigest()[:8]
            )
            bot_slug = (
                _sanitize_slug(m["bot_folder"])
                or _sanitize_slug(m["bot_name"])
                or _sanitize_slug(m["bot_id"][:8])
                or hashlib.sha256(f"{m['group_id']}:{m['bot_id']}:{m['session_id']}".encode("utf-8")).hexdigest()[:8]
            )
            if m["thread_id"]:
                short_tid = (
                    _sanitize_slug(m["thread_id"][:8])
                    or hashlib.sha256((m["thread_name"] or "").encode("utf-8")).hexdigest()[:6]
                )
                fid = f"group-chat-bloat-{short_gid}-t{short_tid}-{bot_slug}"
            else:
                fid = f"group-chat-bloat-{short_gid}-{bot_slug}"
            if fid in used_fids:
                suffix = (
                    _sanitize_slug(m["session_id"][-6:])
                    or hashlib.sha256(m["session_id"].encode("utf-8")).hexdigest()[:6]
                )
                fid = f"{fid}-{suffix}"
            used_fids.add(fid)

            scope_zh = (
                f"群聊「{safe_gname}」子话题「{safe_tname}」"
                if safe_tname
                else f"群聊「{safe_gname}」"
            )
            scope_en = (
                f'Group "{safe_gname}" thread "{safe_tname}"'
                if safe_tname
                else f'Group "{safe_gname}"'
            )
            blob_note_zh = f"（含 tool output_blob {m['blob_kb']} KB）" if m["blob_kb"] > 0 else ""
            blob_note_en = f" (incl. tool output_blob {m['blob_kb']} KB)" if m["blob_kb"] > 0 else ""
            is_err = m["status"] == "error"
            limit_tag_zh = f"阈值 {int(m['err_kb'])} KB" if is_err else f"建议 < {int(m['warn_kb'])} KB"
            limit_tag_en = f"limit {int(m['err_kb'])} KB" if is_err else f"target < {int(m['warn_kb'])} KB"

            findings.append(
                {
                    "id": fid,
                    "dimension": "home_chat_bloat",
                    "severity": "error" if is_err else "warning",
                    "title": tr(
                        lang,
                        f"{scope_zh}{safe_bname} 会话严重膨胀 ({m['kb']} KB)"
                        if is_err
                        else f"{scope_zh}{safe_bname} 会话体积偏高 ({m['kb']} KB)",
                        f"{scope_en} {safe_bname} session critically bloated ({m['kb']} KB)"
                        if is_err
                        else f"{scope_en} {safe_bname} session growing large ({m['kb']} KB)",
                    ),
                    "evidence": tr(
                        lang,
                        f"session={sid_short}, items={m['items']}, bytes={m['bytes']} ({limit_tag_zh}), "
                        f"{scope_zh}成员 {safe_bname}（{m['agent']}）当前 {m['kb']} KB / {m['items']} 条{blob_note_zh}"
                        f"（建议上限 < {int(m['warn_kb'])} KB / 严重阈值 {int(m['err_kb'])} KB）；"
                        f"请在群设置中将该 Bot 移出群聊再重新加回（若为群默认回复人则重新选回），"
                        f"即可在完整保留群历史消息的前提下刷新为 0 KB 新会话；重施工任务请改走独立 worker 或 --chat new。",
                        f"session={sid_short}, items={m['items']}, bytes={m['bytes']} ({limit_tag_en}), "
                        f"{scope_en} member {safe_bname} ({m['agent']}) is at {m['kb']} KB / {m['items']} items{blob_note_en} "
                        f"(target < {int(m['warn_kb'])} KB; critical >= {int(m['err_kb'])} KB). "
                        f"Remove this bot from the group in Group Settings and add it back "
                        f"(re-select it if it is the default replier) to reset its session to 0 KB "
                        f"while preserving full group history; route heavy tasks to an isolated worker or --chat new.",
                    ),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                    "groupKey": "group-chat-bloat",
                    "groupTitle": tr(lang, "Bot 群聊会话过大", "Bot group sessions too large"),
                    "summary": tr(
                        lang,
                        f"{safe_bname} · {safe_gname}" + (f" / {safe_tname}" if safe_tname else ""),
                        f"{safe_bname} · {safe_gname}" + (f" / {safe_tname}" if safe_tname else ""),
                    ),
                    "hint": tr(
                        lang,
                        "在群设置里把它移出再加回：会话清零、群历史保留，每个约 30 秒（加回重选默认回复人；若随后手机端报 reply-too-large，回 Doctor 点停机瘦身）",
                        "Remove and re-add in Group Settings: resets session & keeps history (~30s each; re-select default replier; if Mobile shows reply-too-large, trim snapshots in Doctor)",
                    ),
                    "steps": [
                        tr(
                            lang,
                            f"{scope_zh}：把「{safe_bname}」移出再加回",
                            f'{scope_en}: remove "{safe_bname}" and add it back',
                        ),
                    ],
                    "metric": {
                        "currentKb": m["kb"],
                        "limitKb": m["err_kb"] if is_err else m["warn_kb"],
                    },
                }
            )

        active_count = len(measured)
        details.append(
            tr(
                lang,
                f"现役群成员会话: 已巡检 {active_count} 个（最大 {round(max_kb, 1)} KB，告警 {len(findings)} 项）",
                f"Active group member sessions: audited {active_count} (max {round(max_kb, 1)} KB, {len(findings)} alert(s))",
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
            blob_suffix = f", blob {m['blob_kb']} KB" if m["blob_kb"] > 0 else ""
            details.append(
                tr(
                    lang,
                    f"  ↳ {scope_zh}{safe_bname} ({m['agent']}): {m['items']} 条 / {m['kb']} KB{blob_suffix} (上限 {int(m['warn_kb'])}/{int(m['err_kb'])} KB)",
                    f"  ↳ {scope_en} {safe_bname} ({m['agent']}): {m['items']} items / {m['kb']} KB{blob_suffix} (limit {int(m['warn_kb'])}/{int(m['err_kb'])} KB)",
                )
            )
    except sqlite3.Error:
        return [], [], [], 0, 0.0
    finally:
        orch_conn.close()

    return findings, details, group_chats, len(active_entries), max_kb


def _check_home_chat_bloat(paths: DoctorPaths, lang: str = "zh") -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    profile_db = _resolve_support_file(paths, "profiles", "local-default", "profile-state.db")
    session_db = _resolve_support_file(paths, "agent-session-domain.db")
    p_conn = _open_sqlite_ro(profile_db)
    s_conn = _open_sqlite_ro(session_db)

    findings: list[dict[str, Any]] = []
    details: list[str] = []
    bot_chats: list[dict[str, Any]] = []
    group_chats: list[dict[str, Any]] = []
    bot_count = 0
    group_member_count = 0
    group_max_kb = 0.0
    doctor_bot_name: str | None = None
    fallback_bot_name: str | None = None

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
                "summary": tr(lang, "未能只读打开 Orca 本地会话库", "Unable to open Orca session DB (read-only)"),
                "details": [f"profile_db={profile_db.is_file()}, session_db={session_db.is_file()}"],
            },
            [],
            {
                "botCount": 0,
                "doctorBotExists": False,
                "doctorBotName": None,
                "fallbackBotName": None,
                "botChats": [],
                "groupChats": [],
            },
        )

    try:
        bots = _load_profile_bots(p_conn)
        bot_count = len(bots)
        bot_by_id: dict[str, dict[str, str]] = {}
        first_regular_name: str | None = None
        max_kb = 0.0
        for b in bots:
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
            if bname.lower() in ("orca-doctor", "doctor"):
                doctor_bot_name = bname
            elif bname:
                if bfolder.lower() == "bot" and fallback_bot_name is None:
                    fallback_bot_name = bname
                if first_regular_name is None:
                    first_regular_name = bname

            home_sid = str(b.get("chatSessionId") or "")
            folder_ws_id = str(b.get("folderWorkspaceId") or "")
            if not home_sid:
                continue

            cnt_row = s_conn.execute(
                "SELECT count(*), coalesce(sum(length(payload_json)), 0) FROM journal_items WHERE session_id=?",
                (home_sid,),
            ).fetchone()
            item_cnt = int(cnt_row[0] or 0) if cnt_row else 0
            total_bytes = int(cnt_row[1] or 0) if cnt_row else 0
            kb = round(total_bytes / 1024.0, 1)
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
                        "evidence": tr(
                            lang,
                            f"session={home_sid[:8]}, items={item_cnt}, bytes={total_bytes} (阈值 {int(err_kb)} KB)",
                            f"session={home_sid[:8]}, items={item_cnt}, bytes={total_bytes} (limit {int(err_kb)} KB)",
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
                        "evidence": tr(
                            lang,
                            f"session={home_sid[:8]}, items={item_cnt}, bytes={total_bytes} (建议 < {int(warn_kb)} KB)",
                            f"session={home_sid[:8]}, items={item_cnt}, bytes={total_bytes} (target < {int(warn_kb)} KB)",
                        ),
                        "fixable": False,
                        "fixAction": None,
                        "fixLabel": None,
                    }
                )

            details.append(
                tr(
                    lang,
                    f"{bname} ({agent}): Home {item_cnt} 条 / {kb} KB",
                    f"{bname} ({agent}): Home {item_cnt} items / {kb} KB",
                )
            )

            tabs = _extract_unified_tabs(p_conn, folder_ws_id)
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
                    continue
                r_rec = s_conn.execute(
                    "SELECT record_json FROM agent_session_records WHERE session_id=?", (sid,)
                ).fetchone()
                if r_rec:
                    try:
                        rec = json.loads(r_rec[0])
                        if str(rec.get("conversationName") or "") == "Home":
                            fork_homes.append(sid[:8])
                    except ValueError:
                        pass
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
                    "agent": agent or "unknown",
                    "items": item_cnt,
                    "kb": kb,
                    "warnKb": warn_kb,
                    "errKb": err_kb,
                    "status": chat_status,
                    "forkCount": len(fork_homes),
                }
            )
        bot_chats.sort(key=lambda x: (-float(x["kb"]), -int(x["items"]), str(x["name"])))
        if fallback_bot_name is None:
            fallback_bot_name = first_regular_name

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
                "summary": tr(
                    lang,
                    "SQLite 暂不可只读访问（可能正在切换 WAL），请稍后重试",
                    "SQLite temporarily unreadable (likely switching WAL); retry shortly",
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
                "groupChats": group_chats,
            },
        )
    finally:
        p_conn.close()
        s_conn.close()

    dim_status = "ok"
    if any(f["severity"] == "error" for f in findings):
        dim_status = "error"
    elif findings:
        dim_status = "warning"
    if dim_status == "ok":
        if group_member_count > 0:
            summary = tr(
                lang,
                f"已巡检 {bot_count} 个 Bot 主聊天（最大 {round(max_kb, 1)} KB）与 {group_member_count} 个现役群成员会话（最大 {round(group_max_kb, 1)} KB），无膨胀",
                f"Audited {bot_count} bot Home Chats (max {round(max_kb, 1)} KB) & {group_member_count} active group sessions (max {round(group_max_kb, 1)} KB), healthy",
            )
        else:
            summary = tr(
                lang,
                f"已巡检 {bot_count} 个 Bot 主聊天（最大 {round(max_kb, 1)} KB），无膨胀",
                f"Audited {bot_count} bot Home Chats (max {round(max_kb, 1)} KB), healthy",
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
            "groupChats": group_chats,
        },
    )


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

    autos = [a for a in (res.get("automations") or []) if isinstance(a, dict) and a.get("enabled")]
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
                    "id": f"auto-dup-on-{aid[:8]}",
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
                        "id": f"auto-once-no-by-{aid[:8]}",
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

    for idx in range(len(pi_schedules)):
        aid1, name1, m1 = pi_schedules[idx]
        for jdx in range(idx + 1, len(pi_schedules)):
            aid2, name2, m2 = pi_schedules[jdx]
            overlap = sorted(m1 & m2)
            if overlap:
                colliding_set.update(overlap)
                findings.append(
                    {
                        "id": f"auto-pi-collide-{aid2[:8]}",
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
                if st in ("failed", "dispatch_failed"):
                    err_msg = redact_text(str(latest.get("error") or st))[:160]
                    can_rerun = bool(RE_AUTOMATION_UUID.match(aid))
                    findings.append(
                        {
                            "id": f"auto-fail-{aid[:8]}",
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
                for sr in find_stuck_automation_runs(runs, now_ms):
                    rid = str(sr.get("id") or "")
                    rnum = sr.get("runNumber")
                    if not rid:
                        continue
                    findings.append(
                        {
                            "id": f"auto-stuck-{aid[:8]}-{rid[:8]}",
                            "dimension": "automation_health",
                            "severity": "warning",
                            "title": tr(
                                lang,
                                f"自动化「{name}」run #{rnum} 悬空卡死",
                                f"Automation \"{name}\" run #{rnum} stuck dispatched",
                            ),
                            "evidence": tr(
                                lang,
                                f"run={rid[:12]} 长期处于 dispatched 未结算（或已被后续 run 越过）。",
                                f"run={rid[:12]} remained dispatched past 90m or was superseded by newer runs.",
                            ),
                            "fixable": True,
                            "fixAction": f"cancel_stuck_automation_run:{aid}:{rid}",
                            "fixLabel": tr(lang, "清理僵尸运行", "Cancel Stuck Run"),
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


def _sqlite_table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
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
                if turn.get("reply") is not None:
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
                best_cand: dict[str, Any] | None = None
                best_delta: int | None = None
                for cand in cand_list:
                    if tid_op == cand["op"]:
                        continue
                    delta_ms = tid_ts - cand["op_ts"]
                    if 0 <= delta_ms <= GROUP_REPLY_SWALLOWED_MAX_DELTA_MS:
                        if best_delta is None or delta_ms < best_delta:
                            best_delta = delta_ms
                            best_cand = cand
                if best_cand is None or best_delta is None:
                    continue
                key = (best_cand["group_name"], best_cand["bot_name"])
                bucket = agg.get(key)
                if bucket is None:
                    agg[key] = {
                        "group_id": best_cand["group_id"],
                        "group_name": best_cand["group_name"],
                        "bot_id": best_cand["bot_id"],
                        "bot_folder": best_cand["bot_folder"],
                        "bot_name": best_cand["bot_name"],
                        "count": 1,
                        "latest_ts_ms": best_cand["created_ms"],
                        "max_prose_chars": prose_len,
                        "min_delta_ms": best_delta,
                        "max_delta_ms": best_delta,
                    }
                else:
                    bucket["count"] += 1
                    if best_cand["created_ms"] > bucket["latest_ts_ms"]:
                        bucket["latest_ts_ms"] = best_cand["created_ms"]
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
                    "evidence": tr(
                        lang,
                        f"近 6h 命中 {cnt} 次（最新 {latest_str}），正文最长 {max_chars} 字符，偏差 {delta_str}（reply=null 但 journal 已落盘，疑为操作 UUID 撕裂）。",
                        f"{cnt} hit(s) in 6h (latest {latest_str}), max prose {max_chars} chars, delta {delta_str} (reply=null despite persisted journal prose; likely operation UUID mismatch).",
                    ),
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
                        "Orca 自己的问题，Doctor 修不了；需要时复制匿名报告发给 Orca",
                        "An Orca-side bug Doctor cannot fix; copy the anonymized report for Orca if needed",
                    ),
                    "summary": tr(
                        lang,
                        f"群聊「{safe_gname}」{safe_bname}：近 6h {cnt} 次，最新 {latest_str[11:16]}",
                        f'Group "{safe_gname}" {safe_bname}: {cnt} in 6h, latest {latest_str[11:16]}',
                    ),
                    "steps": [
                        tr(
                            lang,
                            "Bot 已写好回复，但 Orca 没把它显示到群里；Doctor 无法修复这个写回问题",
                            "The bot wrote its reply but Orca did not show it in the group; Doctor cannot repair this write-back",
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
                if bid and bfolder and VALID_BOT_FOLDER_RE.match(bfolder):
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
        if is_protected_path(soul_path) or soul_path.is_symlink() or not soul_path.is_file():
            continue
        checked_souls += 1
        txt = soul_path.read_text(encoding="utf-8", errors="ignore")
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

    offline_checked = 0
    if paths.orca_bots_dir.is_dir():
        for entry in sorted(paths.orca_bots_dir.iterdir(), key=lambda x: x.name.lower()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            low = entry.name.lower()
            if not any(kw in low for kw in ("vault", "offline", "private")):
                continue
            offline_checked += 1
            tpath = entry / ".orca" / "bot-tools.json"
            if tpath.is_file():
                try:
                    raw = json.loads(tpath.read_text(encoding="utf-8", errors="ignore"))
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
                except ValueError:
                    pass
            details.append(
                tr(
                    lang,
                    f"离线 Bot {entry.name}: 0 外部工具 (合规)",
                    f"Offline bot {entry.name}: 0 external tools (isolated)",
                )
            )

    if paths.codex_config_path.is_file():
        txt = paths.codex_config_path.read_text(encoding="utf-8", errors="ignore")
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
    summary = (
        tr(
            lang,
            f"隔离区检查 ({offline_checked}) · Codex 全局高权限 MCP 已全部收紧",
            f"Sandbox check ({offline_checked}) · High-privilege Codex MCPs disabled",
        )
        if dim_status == "ok"
        else tr(
            lang,
            f"检出 {len(findings)} 项 MCP 越权边界告警",
            f"{len(findings)} MCP boundary alert(s)",
        )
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
                    f"Orca 渲染进程内存偏高 ({app_info['rendererMb']:.0f} MB)",
                    f"High Orca renderer memory ({app_info['rendererMb']:.0f} MB)",
                ),
                "evidence": tr(
                    lang,
                    f"Main={app_info['mainMb']:.0f} MB, Renderer={app_info['rendererMb']:.0f} MB, Total={app_info['totalMb']:.0f} MB",
                    f"Main={app_info['mainMb']:.0f} MB, Renderer={app_info['rendererMb']:.0f} MB, Total={app_info['totalMb']:.0f} MB",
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
    if not src.is_file() or src.is_symlink() or is_protected_path(src):
        raise ValueError(f"Unsafe or missing file for trash move: {src}")
    dest_dir = trash_dir or _get_trash_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        dest = dest_dir / f"{src.name}.{int(time.time())}.{os.getpid()}"
    shutil.move(str(src), str(dest))
    return dest


def _load_profile_doc(conn: sqlite3.Connection, domain: str) -> Any:
    try:
        row = conn.execute("SELECT payload FROM profile_state_documents WHERE domain = ?", (domain,)).fetchone()
    except sqlite3.Error:
        return None
    if not row or not row[0]:
        return None
    try:
        return json.loads(row[0])
    except ValueError:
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
    if logs_dir.is_dir():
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
    if prof_dir.is_dir():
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
        if w.get("liveness") == "live":
            continue
        host = str(w.get("host") or "").strip()
        if host and host != "local":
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


def _collect_cleanup_candidates(paths: DoctorPaths) -> dict[str, Any]:
    """Preview Orca workspace cleanup candidates strictly read-only."""
    ok_c, c_res, _ = _run_orca_json(paths, ["workspace", "cleanup", "preview", "--json"], timeout=8)
    if not ok_c or not isinstance(c_res, dict):
        return {"count": 0, "reclaimMb": 0.0, "names": []}
    rows = c_res.get("rows")
    if not isinstance(rows, list):
        return {"count": 0, "reclaimMb": 0.0, "names": []}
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


def _verify_reapable_orphan_pid(pid: int) -> bool:
    """Fail-closed ps check verifying ppid==1 and not a protected Orca/system process."""
    if pid <= 1 or pid == os.getpid() or pid == os.getppid():
        return False
    rc, out, _ = _run_cmd(["ps", "-o", "pid=,ppid=,comm=,args=", "-p", str(pid)], timeout=4)
    if rc != 0 or not out.strip():
        return False
    line = out.strip()
    parts = line.split(None, 3)
    if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return False
    parsed_pid, ppid = int(parts[0]), int(parts[1])
    if parsed_pid != pid or ppid != 1:
        return False
    cmd_text = line.lower()
    if any(kw in cmd_text for kw in PROTECTED_ORPHAN_COMM_KEYWORDS):
        return False
    return True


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
        if not _verify_reapable_orphan_pid(pid_raw):
            continue
        rss_bytes = _safe_float(item.get("rss_bytes") or item.get("memory_bytes") or 0.0)
        verified.append(
            {
                "pid": pid_raw,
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
    if idle_repos > 0:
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
            tr(lang, f"（可释放 {total_reclaim_mb:.1f} MB）", f" ({total_reclaim_mb:.1f} MB reclaimable)")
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
            return round(p.stat().st_size / 1048576.0, 1) if p.is_file() else 0.0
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

    auto_actions: list[dict[str, Any]] = []
    if reclaim_files:
        auto_actions.append(
            {
                "id": "trim_rotated_logs",
                "action": "trim_rotated_logs:auto",
                "title": tr(lang, "归档轮转日志与冗余库备份", "Archive rotated logs & old DB backups"),
                "detail": tr(
                    lang,
                    f"{len(reclaim_files)} 个历史文件（共 {rotated_log_mb:.1f} MB，移入废纸篓可恢复，保留活跃日志与最新 2 份备份）",
                    f"{len(reclaim_files)} historical file(s) ({rotated_log_mb:.1f} MB moved to Trash cleanly; keeps active logs & 2 newest backups)",
                ),
                "count": len(reclaim_files),
                "reclaimMb": rotated_log_mb,
                "reversible": True,
            }
        )

    if stale_repos:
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

    if cleanup_info["count"] > 0:
        names_txt = ", ".join(cleanup_info["names"])
        auto_actions.append(
            {
                "id": "run_workspace_cleanup",
                "action": "run_workspace_cleanup:auto",
                "title": tr(lang, "清理符合规则的过期 Worktree", "Run eligible workspace worktree cleanup"),
                "detail": tr(
                    lang,
                    f"{cleanup_info['count']} 个待清理工作区（约 {cleanup_info['reclaimMb']:.1f} MB）：{names_txt}",
                    f"{cleanup_info['count']} eligible worktree(s) (~{cleanup_info['reclaimMb']:.1f} MB): {names_txt}",
                ),
                "count": cleanup_info["count"],
                "reclaimMb": cleanup_info["reclaimMb"],
                "reversible": False,
            }
        )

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
                    f"{len(reapable_orphans)} 个 ppid=1 孤立子进程（{sample_o}，约 {orphan_mb:.0f} MB RSS）",
                    f"{len(reapable_orphans)} verified ppid=1 orphan process(es): {sample_o} (~{orphan_mb:.0f} MB RSS)",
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
                tr(lang, f"已关闭（索引库 {ai_vault_mb:.1f} MB）", f"Off ({ai_vault_mb:.1f} MB DB)")
                if not ai_enabled
                else (
                    tr(lang, f"全历史永久索引（库 {ai_vault_mb:.1f} MB）", f"Unlimited history ({ai_vault_mb:.1f} MB DB)")
                    if ai_days is None
                    else tr(lang, f"保留 {int(ai_days)} 天（库 {ai_vault_mb:.1f} MB）", f"{int(ai_days)}d window ({ai_vault_mb:.1f} MB DB)")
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
    can_restore_settings = bool(_list_doctor_tune_backups(paths))
    last_tune_summary: str | None = None
    last_tune_file = paths.orca_support_dir / "logs" / "doctor-tune-last.json"
    if last_tune_file.is_file() and not last_tune_file.is_symlink() and not is_protected_path(last_tune_file):
        try:
            lt_data = json.loads(last_tune_file.read_text(encoding="utf-8"))
            if isinstance(lt_data, dict):
                raw_sum = lt_data.get("summary_en") if lang == "en" else lt_data.get("summary_zh")
                if not raw_sum:
                    raw_sum = lt_data.get("summary")
                if isinstance(raw_sum, str) and raw_sum.strip():
                    last_tune_summary = redact_text(raw_sum.strip())[:160]
        except Exception:
            last_tune_summary = None

    base_state = {
        "tunableSettingsCount": tunable_settings_count,
        "canRestoreSettings": can_restore_settings,
        "lastTuneSummary": last_tune_summary,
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
            "rotatedLogMb": rotated_log_mb,
            "releasableWorkerCount": len(releasable_workers),
        },
        "autoActions": auto_actions,
        "settingChecks": setting_checks,
    }
    return _finalize_optimizer_with_process(base_state, orca_process, lang)


def _list_doctor_tune_backups(paths: DoctorPaths) -> list[Path]:
    """List doctor offline setting backups sorted newest first."""
    prof_dir = paths.orca_support_dir / "profiles" / "local-default"
    if not prof_dir.is_dir():
        return []
    found: list[tuple[float, str, Path]] = []
    try:
        for p in prof_dir.iterdir():
            if not p.is_file() or p.is_symlink() or is_protected_path(p):
                continue
            if p.name.startswith("profile-state.db.doctor-tune-bak.") and p.name.endswith(".db"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                found.append((st.st_mtime, p.name, p))
    except OSError:
        return []
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [t[2] for t in found]


def _is_orca_db_busy(db_path: Path) -> tuple[bool, str]:
    """Return True if Orca app process or open SQLite file handles are present."""
    if os.environ.get("ORCA_DOCTOR_ASSUME_ORCA_STOPPED") == "1":
        return False, ""
    rc_pg, out_pg, _ = _run_cmd(["pgrep", "-x", "Orca"], timeout=4)
    if rc_pg == 0 and out_pg.strip():
        return True, "Orca app process running"
    lsof_bin = "/usr/sbin/lsof" if os.path.isfile("/usr/sbin/lsof") else shutil.which("lsof")
    if lsof_bin:
        targets = [str(db_path)]
        wal = Path(str(db_path) + "-wal")
        if wal.exists():
            targets.append(str(wal))
        rc_ls, out_ls, _ = _run_cmd([lsof_bin, "-t", *targets], timeout=4)
        if rc_ls == 0 and out_ls.strip():
            return True, f"{db_path.name} still open"
    return False, ""


def _graceful_stop_orca(db_path: Path, wait_seconds: float = 15.0) -> tuple[bool, str]:
    """Gracefully quit Orca.app via AppleScript and wait until SQLite handles close."""
    busy, reason = _is_orca_db_busy(db_path)
    if not busy:
        return True, ""
    if sys.platform == "darwin":
        _run_cmd(["osascript", "-e", 'tell application "Orca" to quit'], timeout=6)
    deadline = time.monotonic() + max(2.0, wait_seconds)
    while time.monotonic() < deadline:
        time.sleep(0.3)
        busy, reason = _is_orca_db_busy(db_path)
        if not busy:
            time.sleep(0.35)
            busy2, reason2 = _is_orca_db_busy(db_path)
            if not busy2:
                return True, ""
            reason = reason2
    return False, reason or "Orca did not exit cleanly within timeout"


def _build_tuned_settings_payload(settings: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Compute tuned performance settings dictionary and list of changed setting group keys."""
    updated = json.loads(json.dumps(settings, ensure_ascii=False))
    changed: list[str] = []

    if (
        updated.get("windowMaterial") != "off"
        or bool(updated.get("windowBackgroundBlur", False))
        or not bool(updated.get("reduceVisualEffects", False))
    ):
        updated["windowMaterial"] = "off"
        updated["windowBackgroundBlur"] = False
        updated["reduceVisualEffects"] = True
        changed.append("visual_blur")

    raw_vault = updated.get("aiVaultSearch")
    if isinstance(raw_vault, dict) and raw_vault.get("enabled") is True:
        cur_days = raw_vault.get("historyDays")
        if cur_days is None or (isinstance(cur_days, (int, float)) and cur_days > 30):
            vault_copy = dict(raw_vault)
            vault_copy["historyDays"] = 30
            updated["aiVaultSearch"] = vault_copy
            changed.append("ai_vault_unbounded")

    chat_idle = _safe_float(updated.get("nativeChatIdleStopMinutes"), 30.0)
    hiber_on = bool(updated.get("experimentalAgentHibernation", False))
    hiber_ms = _safe_float(updated.get("agentHibernationIdleMs"), 1800000.0)
    if chat_idle > 10.0 or not hiber_on or hiber_ms > 600000.0:
        if chat_idle > 10.0:
            updated["nativeChatIdleStopMinutes"] = 10
        updated["experimentalAgentHibernation"] = True
        if hiber_ms > 600000.0 or updated.get("agentHibernationIdleMs") is None:
            updated["agentHibernationIdleMs"] = 600000
        changed.append("idle_timeout_high")

    if bool(updated.get("showGitIgnoredFiles", False)):
        updated["showGitIgnoredFiles"] = False
        changed.append("git_ignored_files")

    if updated.get("prAutoRefresh") not in (False, "off", "manual", "minimal", "reduced", "none"):
        updated["prAutoRefresh"] = "off"
        changed.append("pr_auto_refresh")

    return updated, changed


def _write_profile_settings_offline(
    paths: DoctorPaths,
    db_path: Path,
    new_settings: dict[str, Any],
    make_backup: bool = True,
) -> dict[str, Any]:
    """Safely write profile_state_documents(domain='settings') offline with SHA-256 hash & revision bump."""
    busy, reason = _is_orca_db_busy(db_path)
    if busy:
        raise RuntimeError(f"Refused offline write while DB busy: {reason}")
    if not db_path.is_file() or is_protected_path(db_path):
        raise FileNotFoundError(f"profile-state.db unavailable: {db_path}")

    backup_path: Path | None = None
    if make_backup:
        backup_path = db_path.parent / f"profile-state.db.doctor-tune-bak.{int(time.time())}.{os.getpid()}.db"
        src_conn = sqlite3.connect(str(db_path), timeout=5.0)
        dst_conn = sqlite3.connect(str(backup_path), timeout=5.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()
        old_baks = _list_doctor_tune_backups(paths)[5:]
        trash_dir = _get_trash_dir()
        for old_p in old_baks:
            try:
                _move_to_trash(old_p, trash_dir)
            except Exception:
                pass

    new_payload = json.dumps(new_settings, ensure_ascii=False, separators=(",", ":"))
    new_hash = hashlib.sha256(new_payload.encode("utf-8")).hexdigest()
    now_ms = int(time.time() * 1000)

    conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    try:
        conn.execute("BEGIN EXCLUSIVE")
        doc_row = conn.execute(
            "SELECT revision FROM profile_state_documents WHERE domain = 'settings'"
        ).fetchone()
        if not doc_row:
            conn.execute("ROLLBACK")
            raise RuntimeError("settings document missing in profile-state.db")
        doc_rev = int(doc_row[0] or 0)
        meta_row = None
        has_meta_table = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='profile_state_meta'"
            ).fetchone()
            is not None
        )
        meta_rev = 0
        if has_meta_table:
            meta_row = conn.execute("SELECT value FROM profile_state_meta WHERE key = 'revision'").fetchone()
            if meta_row and str(meta_row[0] or "").isdigit():
                meta_rev = int(str(meta_row[0]))
        next_rev = max(doc_rev, meta_rev) + 1
        conn.execute(
            "UPDATE profile_state_documents SET payload = ?, revision = ?, updated_at = ?, content_hash = ? WHERE domain = 'settings'",
            (new_payload, next_rev, now_ms, new_hash),
        )
        if has_meta_table and meta_row is not None:
            conn.execute(
                "UPDATE profile_state_meta SET value = ? WHERE key = 'revision'",
                (str(next_rev),),
            )
        conn.execute("COMMIT")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        chk = conn.execute("PRAGMA integrity_check").fetchone()
        if not chk or chk[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed after write: {chk}")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    return {
        "revision": next_rev,
        "contentHash": new_hash,
        "backupPath": str(backup_path) if backup_path else None,
    }


def _relaunch_orca(paths: DoctorPaths) -> tuple[bool, str]:
    """Relaunch Orca desktop app preferring official `orca open --json`, with macOS app fallback."""
    if os.environ.get("ORCA_DOCTOR_SKIP_RELAUNCH") == "1":
        return True, "skipped"

    orca_available = bool(paths.orca_bin and (os.path.isfile(paths.orca_bin) or shutil.which(paths.orca_bin)))
    if orca_available:
        for attempt in range(2):
            rc, out, _ = _run_cmd([paths.orca_bin, "open", "--json"], timeout=25)
            ok_json = True
            if out.strip().startswith("{"):
                try:
                    parsed = json.loads(out)
                    if isinstance(parsed, dict) and parsed.get("ok") is False:
                        ok_json = False
                except ValueError:
                    pass
            if rc == 0 and ok_json:
                return True, "orca-open"
            if attempt == 0:
                time.sleep(1.0)

    if sys.platform == "darwin":
        app_target = "/Applications/Orca.app" if os.path.isdir("/Applications/Orca.app") else "Orca"
        _run_cmd(["open", "-a", app_target], timeout=8)
        time.sleep(1.5)
        rc_pg, out_pg, _ = _run_cmd(["pgrep", "-x", "Orca"], timeout=4)
        if rc_pg == 0 and out_pg.strip():
            return True, "open-app"
        return False, "failed"

    if orca_available:
        try:
            subprocess.Popen([paths.orca_bin, "open"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, "orca-open-bg"
        except OSError:
            return False, "failed"
    return False, "failed"


def run_tune_settings(
    paths: DoctorPaths,
    mode: str = "preview",
    restart: bool = False,
    detached_delay: float = 0.0,
    lang: str = "zh",
) -> dict[str, Any]:
    """Preview, offline-apply (with graceful Orca stop/relaunch), or restore settings row only."""
    if detached_delay > 0:
        time.sleep(min(float(detached_delay), 5.0))

    db_path = paths.orca_support_dir / "profiles" / "local-default" / "profile-state.db"
    p_conn = _open_sqlite_ro(db_path)
    if p_conn is None:
        return {
            "ok": False,
            "mode": mode,
            "scheduled": False,
            "changedKeys": [],
            "canRestore": False,
            "message": tr(lang, f"无法只读打开 {db_path}", f"Unable to open {db_path} read-only"),
        }
    try:
        raw_settings = _load_profile_doc(p_conn, "settings")
    finally:
        p_conn.close()

    if not isinstance(raw_settings, dict):
        return {
            "ok": False,
            "mode": mode,
            "scheduled": False,
            "changedKeys": [],
            "canRestore": False,
            "message": tr(lang, "profile-state.db 中缺少有效 settings 记录", "Missing settings payload in profile-state.db"),
        }

    tuned_settings, changed_keys = _build_tuned_settings_payload(raw_settings)
    backups = _list_doctor_tune_backups(paths)
    busy, _ = _is_orca_db_busy(db_path)

    if mode == "preview":
        return {
            "ok": True,
            "mode": "preview",
            "scheduled": False,
            "changedKeys": changed_keys,
            "canRestore": bool(backups),
            "latestBackup": str(backups[0]) if backups else None,
            "orcaRunning": busy,
            "message": tr(
                lang,
                f"待调优设置 {len(changed_keys)} 项" if changed_keys else "5 项客户端设置已达推荐状态",
                f"{len(changed_keys)} setting group(s) pending tune" if changed_keys else "All 5 client settings are already tuned",
            ),
        }

    def _record_last_tune(summary_zh: str, summary_en: str, kind: str) -> None:
        logs_dir = paths.orca_support_dir / "logs"
        try:
            logs_dir.mkdir(parents=True, exist_ok=True)
            rec_path = logs_dir / "doctor-tune-last.json"
            rec_path.write_text(
                json.dumps(
                    {
                        "mode": kind,
                        "ts": int(time.time() * 1000),
                        "tsText": datetime.datetime.now(tz=local_tz()).strftime("%Y-%m-%d %H:%M:%S"),
                        "summary_zh": summary_zh,
                        "summary_en": summary_en,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    if mode == "apply":
        if not changed_keys:
            return {
                "ok": True,
                "mode": "apply",
                "applied": False,
                "changedKeys": [],
                "message": tr(
                    lang,
                    "5 项客户端性能设置已全部处于推荐值，无需重启 Orca",
                    "All 5 client performance settings are already tuned; no Orca restart needed",
                ),
            }
        was_running = busy
        if busy and not restart:
            return {
                "ok": False,
                "mode": "apply",
                "applied": False,
                "changedKeys": changed_keys,
                "message": tr(
                    lang,
                    "Orca 正在运行中：请先退出 Orca 或加 --restart 参数后再写入 settings（Fail-Closed 拒绝运行时写库）",
                    "Orca is running: quit Orca first or pass --restart (fail-closed against live SQLite writes)",
                ),
            }
        if busy and restart:
            stopped, stop_err = _graceful_stop_orca(db_path, wait_seconds=15.0)
            if not stopped:
                return {
                    "ok": False,
                    "mode": "apply",
                    "applied": False,
                    "changedKeys": changed_keys,
                    "message": tr(
                        lang,
                        f"等待 Orca 优雅退出超时（未写入设置，请关闭拦截弹窗后重试）：{stop_err}",
                        f"Timed out waiting for graceful Orca quit (nothing written): {stop_err}",
                    ),
                }
        try:
            write_res = _write_profile_settings_offline(paths, db_path, tuned_settings, make_backup=True)
        except Exception as exc:
            if restart and was_running:
                _relaunch_orca(paths)
            return {
                "ok": False,
                "mode": "apply",
                "applied": False,
                "changedKeys": changed_keys,
                "message": tr(
                    lang,
                    f"离线写入设置失败（已中止未覆盖）：{redact_text(str(exc))}",
                    f"Offline settings write failed: {redact_text(str(exc))}",
                ),
            }
        relaunched = False
        relaunch_method = "none"
        if restart:
            relaunched, relaunch_method = _relaunch_orca(paths)
        now_s = datetime.datetime.now(tz=local_tz()).strftime("%H:%M:%S")
        if restart and not relaunched:
            msg_zh = f"于 {now_s} 自动调优 {len(changed_keys)} 项设置（rev={write_res['revision']}，已备份），但未能自动拉起 Orca，请手动打开 Orca 生效"
            msg_en = f"Auto-tuned {len(changed_keys)} setting group(s) at {now_s} (rev={write_res['revision']}, backup saved), but failed to relaunch Orca automatically; please open Orca manually"
        else:
            msg_zh = f"于 {now_s} 自动调优 {len(changed_keys)} 项设置并{'重启 Orca' if restart else '写入'}（rev={write_res['revision']}，已备份）"
            msg_en = f"Auto-tuned {len(changed_keys)} setting group(s) at {now_s}{' with Orca restart' if restart else ''} (rev={write_res['revision']}, backup saved)"
        _record_last_tune(msg_zh, msg_en, "apply")
        return {
            "ok": True,
            "mode": "apply",
            "applied": True,
            "relaunched": relaunched,
            "relaunchMethod": relaunch_method,
            "changedKeys": changed_keys,
            "revision": write_res["revision"],
            "contentHash": write_res["contentHash"],
            "backupPath": write_res["backupPath"],
            "message": tr(lang, msg_zh, msg_en),
        }

    if mode == "restore":
        if not backups:
            return {
                "ok": False,
                "mode": "restore",
                "applied": False,
                "message": tr(
                    lang,
                    "未找到可用的 settings 调优备份文件（doctor-tune-bak）",
                    "No doctor-tune settings backup file found",
                ),
            }
        latest_bak = backups[0]
        bak_conn = _open_sqlite_ro(latest_bak)
        if bak_conn is None:
            return {
                "ok": False,
                "mode": "restore",
                "applied": False,
                "message": tr(lang, f"无法打开备份文件: {latest_bak}", f"Unable to open backup: {latest_bak}"),
            }
        try:
            restored_settings = _load_profile_doc(bak_conn, "settings")
        finally:
            bak_conn.close()
        if not isinstance(restored_settings, dict):
            return {
                "ok": False,
                "mode": "restore",
                "applied": False,
                "message": tr(lang, "备份文件中缺少有效 settings 记录", "Backup lacks a valid settings document"),
            }
        was_running = busy
        if busy and not restart:
            return {
                "ok": False,
                "mode": "restore",
                "applied": False,
                "message": tr(
                    lang,
                    "Orca 正在运行中：请先退出 Orca 或加 --restart 参数后再恢复 settings",
                    "Orca is running: quit Orca first or pass --restart before restoring settings",
                ),
            }
        if busy and restart:
            stopped, stop_err = _graceful_stop_orca(db_path, wait_seconds=15.0)
            if not stopped:
                return {
                    "ok": False,
                    "mode": "restore",
                    "applied": False,
                    "message": tr(
                        lang,
                        f"等待 Orca 优雅退出超时（未回滚设置）：{stop_err}",
                        f"Timed out waiting for graceful Orca quit (restore aborted): {stop_err}",
                    ),
                }
        try:
            write_res = _write_profile_settings_offline(paths, db_path, restored_settings, make_backup=False)
        except Exception as exc:
            if restart and was_running:
                _relaunch_orca(paths)
            return {
                "ok": False,
                "mode": "restore",
                "applied": False,
                "message": tr(
                    lang,
                    f"恢复 settings 备份失败：{redact_text(str(exc))}",
                    f"Failed to restore settings backup: {redact_text(str(exc))}",
                ),
            }
        relaunched = False
        relaunch_method = "none"
        if restart:
            relaunched, relaunch_method = _relaunch_orca(paths)
        now_s = datetime.datetime.now(tz=local_tz()).strftime("%H:%M:%S")
        if restart and not relaunched:
            msg_zh = f"于 {now_s} 从 {latest_bak.name} 精准恢复 settings 备份（rev={write_res['revision']}），但未能自动拉起 Orca，请手动打开 Orca 生效"
            msg_en = f"Restored settings row from {latest_bak.name} at {now_s} (rev={write_res['revision']}), but failed to relaunch Orca automatically; please open Orca manually"
        else:
            msg_zh = f"于 {now_s} 从 {latest_bak.name} 精准恢复 settings 备份{'并重启 Orca' if restart else ''}（rev={write_res['revision']}，其他工作区数据未受影响）"
            msg_en = f"Restored settings row from {latest_bak.name} at {now_s}{' with Orca restart' if restart else ''} (rev={write_res['revision']})"
        _record_last_tune(msg_zh, msg_en, "restore")
        return {
            "ok": True,
            "mode": "restore",
            "applied": True,
            "relaunched": relaunched,
            "relaunchMethod": relaunch_method,
            "restoredFrom": str(latest_bak),
            "revision": write_res["revision"],
            "contentHash": write_res["contentHash"],
            "message": tr(lang, msg_zh, msg_en),
        }

    return {
        "ok": False,
        "mode": mode,
        "message": tr(lang, f"未知调优模式: {mode}", f"Unknown tune mode: {mode}"),
    }


def _list_doctor_frozen_backups(orch_db: Path) -> list[Path]:
    """List doctor offline group-frozen backup DBs sorted newest first."""
    parent = orch_db.parent
    if not parent.is_dir():
        return []
    found: list[tuple[float, str, Path]] = []
    try:
        for p in parent.iterdir():
            if not p.is_file() or p.is_symlink() or is_protected_path(p):
                continue
            if p.name.startswith("orchestration.db.doctor-frozen-bak.") and p.name.endswith(".db"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                found.append((st.st_mtime, p.name, p))
    except OSError:
        return []
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [t[2] for t in found]


def _prune_group_frozen_offline(
    paths: DoctorPaths,
    orch_db: Path,
    make_backup: bool = True,
) -> dict[str, Any]:
    """Safely strip turns[].frozenItems from orchestration.db offline with backup + integrity verify."""
    busy, reason = _is_orca_db_busy(orch_db)
    if busy:
        raise RuntimeError(f"Refused offline write while DB busy: {reason}")
    if not orch_db.is_file() or is_protected_path(orch_db):
        raise FileNotFoundError(f"orchestration.db unavailable: {orch_db}")

    backup_path: Path | None = None
    if make_backup:
        backup_path = orch_db.parent / f"orchestration.db.doctor-frozen-bak.{int(time.time())}.{os.getpid()}.db"
        src_conn = sqlite3.connect(str(orch_db), timeout=5.0)
        dst_conn = sqlite3.connect(str(backup_path), timeout=5.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()
        old_baks = _list_doctor_frozen_backups(orch_db)[2:]
        trash_dir = _get_trash_dir()
        for old_p in old_baks:
            try:
                _move_to_trash(old_p, trash_dir)
            except Exception:
                pass

    conn = sqlite3.connect(str(orch_db), timeout=5.0, isolation_level=None)
    updated_rows = 0
    freed_bytes = 0
    touched_groups: set[str] = set()
    try:
        conn.execute("BEGIN EXCLUSIVE")
        rows = conn.execute(
            "SELECT sequence, group_id, record FROM bot_group_messages ORDER BY sequence ASC"
        ).fetchall()
        for seq, gid, rec_s in rows:
            if not isinstance(rec_s, str):
                continue
            try:
                rec = json.loads(rec_s)
            except (ValueError, TypeError):
                continue
            if not isinstance(rec, dict):
                continue
            turns = rec.get("turns")
            if not isinstance(turns, list):
                continue
            changed = False
            new_turns = []
            for turn in turns:
                if isinstance(turn, dict) and "frozenItems" in turn:
                    changed = True
                    turn_copy = dict(turn)
                    turn_copy.pop("frozenItems", None)
                    new_turns.append(turn_copy)
                else:
                    new_turns.append(turn)
            if not changed:
                continue
            rec["turns"] = new_turns
            new_s = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
            freed_bytes += max(0, len(rec_s.encode("utf-8")) - len(new_s.encode("utf-8")))
            conn.execute("UPDATE bot_group_messages SET record = ? WHERE sequence = ?", (new_s, seq))
            updated_rows += 1
            if gid:
                touched_groups.add(str(gid))

        conn.execute("COMMIT")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        chk = conn.execute("PRAGMA integrity_check").fetchone()
        if not chk or chk[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed after prune: {chk}")
        fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_rows:
            raise RuntimeError(f"SQLite foreign_key_check failed after prune: {len(fk_rows)} violation(s)")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        try:
            conn.close()
        except sqlite3.Error:
            pass
        if backup_path and backup_path.is_file():
            try:
                src_bak = sqlite3.connect(str(backup_path), timeout=5.0)
                dst_orig = sqlite3.connect(str(orch_db), timeout=5.0)
                try:
                    src_bak.backup(dst_orig)
                    dst_orig.commit()
                finally:
                    dst_orig.close()
                    src_bak.close()
            except Exception:
                pass
        raise
    else:
        conn.close()

    return {
        "affectedGroups": len(touched_groups),
        "affectedMessages": updated_rows,
        "reclaimBytes": freed_bytes,
        "reclaimMb": round(freed_bytes / (1024.0 * 1024.0), 2),
        "backupPath": str(backup_path) if backup_path else None,
    }


def run_prune_group_frozen(
    paths: DoctorPaths,
    mode: str = "preview",
    restart: bool = False,
    detached_delay: float = 0.0,
    lang: str = "zh",
) -> dict[str, Any]:
    """Preview or offline-strip turns[].frozenItems in orchestration.db with backup & graceful restart."""
    if detached_delay > 0:
        time.sleep(min(float(detached_delay), 5.0))

    orch_db = _resolve_support_file(paths, "orchestration.db")
    o_conn = _open_sqlite_ro(orch_db)
    if o_conn is None:
        return {
            "ok": False,
            "mode": mode,
            "scheduled": False,
            "affectedGroups": 0,
            "affectedMessages": 0,
            "reclaimMb": 0.0,
            "groups": [],
            "message": tr(lang, f"无法只读打开 {orch_db}", f"Unable to open {orch_db} read-only"),
        }
    try:
        stats = _scan_group_frozen_stats(o_conn)
    finally:
        o_conn.close()

    affected_groups = int(stats.get("affectedGroups") or 0)
    affected_messages = int(stats.get("affectedMessages") or 0)
    reclaim_mb = float(stats.get("reclaimMb") or 0.0)
    busy, _ = _is_orca_db_busy(orch_db)

    if mode == "preview":
        safe_groups = [
            {
                "groupName": redact_text(str(g.get("groupName") or "")),
                "msgCount": int(g.get("msgCount") or 0),
                "frozenMessages": int(g.get("frozenMessages") or 0),
                "last40Kb": float(g.get("last40Kb") or 0.0),
                "last40WithoutFrozenKb": float(g.get("last40WithoutFrozenKb") or 0.0),
                "totalFrozenKb": float(g.get("totalFrozenKb") or 0.0),
            }
            for g in (stats.get("groups") or [])
            if int(g.get("frozenMessages") or 0) > 0
        ]
        return {
            "ok": True,
            "mode": "preview",
            "scheduled": False,
            "affectedGroups": affected_groups,
            "affectedMessages": affected_messages,
            "reclaimBytes": int(stats.get("reclaimBytes") or 0),
            "reclaimMb": reclaim_mb,
            "groups": safe_groups,
            "orcaRunning": busy,
            "message": tr(
                lang,
                f"待瘦身 {affected_groups} 个群 / {affected_messages} 条消息（预计释放 {reclaim_mb} MB）"
                if affected_messages > 0
                else "所有群消息均无冗余 frozenItems 工具快照",
                f"{affected_groups} group(s) / {affected_messages} message(s) pending trim (~{reclaim_mb} MB reclaimable)"
                if affected_messages > 0
                else "No redundant frozenItems snapshots found in group messages",
            ),
        }

    if mode == "apply":
        if affected_messages == 0:
            return {
                "ok": True,
                "mode": "apply",
                "applied": False,
                "affectedGroups": 0,
                "affectedMessages": 0,
                "reclaimMb": 0.0,
                "message": tr(
                    lang,
                    "所有群消息已无冗余 frozenItems 工具快照，无需重启 Orca",
                    "All group messages are already clean of frozenItems; no Orca restart needed",
                ),
            }
        was_running = busy
        if busy and not restart:
            return {
                "ok": False,
                "mode": "apply",
                "applied": False,
                "affectedGroups": affected_groups,
                "affectedMessages": affected_messages,
                "reclaimMb": reclaim_mb,
                "message": tr(
                    lang,
                    "Orca 正在运行中：请先退出 Orca 或加 --restart 参数后再瘦身 orchestration.db（Fail-Closed 拒绝运行时写库）",
                    "Orca is running: quit Orca first or pass --restart (fail-closed against live SQLite writes)",
                ),
            }
        if busy and restart:
            stopped, stop_err = _graceful_stop_orca(orch_db, wait_seconds=15.0)
            if not stopped:
                return {
                    "ok": False,
                    "mode": "apply",
                    "applied": False,
                    "affectedGroups": affected_groups,
                    "affectedMessages": affected_messages,
                    "reclaimMb": reclaim_mb,
                    "message": tr(
                        lang,
                        f"等待 Orca 优雅退出超时（未修改 orchestration.db，请关闭拦截弹窗后重试）：{stop_err}",
                        f"Timed out waiting for graceful Orca quit (orchestration.db untouched): {stop_err}",
                    ),
                }
        try:
            prune_res = _prune_group_frozen_offline(paths, orch_db, make_backup=True)
        except Exception as exc:
            if restart and was_running:
                _relaunch_orca(paths)
            return {
                "ok": False,
                "mode": "apply",
                "applied": False,
                "affectedGroups": affected_groups,
                "affectedMessages": affected_messages,
                "reclaimMb": reclaim_mb,
                "message": tr(
                    lang,
                    f"离线瘦身 orchestration.db 失败（已回滚/中止）：{redact_text(str(exc))}",
                    f"Offline orchestration.db trim failed: {redact_text(str(exc))}",
                ),
            }
        relaunched = False
        relaunch_method = "none"
        if restart:
            relaunched, relaunch_method = _relaunch_orca(paths)
        done_groups = int(prune_res["affectedGroups"])
        done_msgs = int(prune_res["affectedMessages"])
        done_mb = float(prune_res["reclaimMb"])
        if restart and not relaunched:
            msg_zh = (
                f"已备份并瘦身 {done_groups} 个群（{done_msgs} 条消息，释放 {done_mb} MB），"
                "但未能自动拉起 Orca，请手动打开 Orca 生效"
            )
            msg_en = (
                f"Backed up DB and trimmed {done_msgs} messages across {done_groups} group(s) "
                f"(reclaimed {done_mb} MB), but failed to relaunch Orca automatically"
            )
        else:
            msg_zh = (
                f"已备份并瘦身 {done_groups} 个群（{done_msgs} 条消息，释放 {done_mb} MB）"
                f"{'并已重开 Orca' if restart else ''}；群聊正文与回复 100% 保留"
            )
            msg_en = (
                f"Backed up DB and trimmed {done_msgs} messages across {done_groups} group(s) "
                f"(reclaimed {done_mb} MB){' and relaunched Orca' if restart else ''}; chat text kept 100%"
            )
        return {
            "ok": True,
            "mode": "apply",
            "applied": True,
            "relaunched": relaunched,
            "relaunchMethod": relaunch_method,
            "affectedGroups": done_groups,
            "affectedMessages": done_msgs,
            "reclaimBytes": prune_res["reclaimBytes"],
            "reclaimMb": done_mb,
            "backupPath": prune_res["backupPath"],
            "message": tr(lang, msg_zh, msg_en),
        }

    return {
        "ok": False,
        "mode": mode,
        "message": tr(lang, f"未知瘦身模式: {mode}", f"Unknown prune mode: {mode}"),
    }


def run_audit(
    paths: DoctorPaths, lang: str = "zh", watch_agents: list[str] | None = None, include_fleet: bool = True
) -> dict[str, Any]:
    """Execute read-only 7-dimension Orca ecosystem health check."""
    now_ms = int(time.time() * 1000)
    now_text = datetime.datetime.now(tz=local_tz()).strftime("%Y-%m-%d %H:%M:%S")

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
        dim_plug, find_plug = f_plug.result()
        dim_soul, find_soul = f_soul.result()
        dim_mcp, find_mcp = f_mcp.result()
        dim_mac, find_mac, mac_vitals = f_mac.result()
        orca_process, busiest_workspaces, fleet_nodes, extra_findings = f_fleet.result()
        optimizer_state = _finalize_optimizer_with_process(f_opt.result(), orca_process, lang)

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
    group_chats = bot_vitals.pop("groupChats", [])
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
            "groupChats": group_chats,
            "automations": auto_telemetry,
            "orcaProcess": orca_process,
            "busiestWorkspaces": busiest_workspaces,
            "fleetNodes": fleet_nodes,
            "optimizer": optimizer_state,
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

    if kind == "dedupe_automation_triggers":
        ok_a, a_res, err = _run_orca_json(paths, ["automations", "show", "--id", target, "--json"], timeout=8)
        if not ok_a or not isinstance(a_res, dict):
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"读取自动化失败: {err}", f"Failed to read automation: {err}"),
            }
        auto = a_res.get("automation") or {}
        on_list = auto.get("on") or []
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
        kept = []
        for k in order_keys:
            cands = grouped[k]
            preferred = [c for c in cands if not c.get("fromOwner") and not c.get("from")]
            kept.append(preferred[0] if preferred else cands[0])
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
        rc, _, ed_err = _run_cmd(cmd, timeout=12)
        if rc != 0:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"去重执行失败: {redact_text(ed_err)}", f"Deduplication failed: {redact_text(ed_err)}"),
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
        auto = a_res.get("automation") or {}
        cmd = [paths.orca_bin, "automations", "edit", target]
        for item in auto.get("on") or []:
            if isinstance(item, dict):
                cmd.extend(["--on", _format_on_spec(item)])
        deadline_dt = datetime.datetime.now(tz=local_tz()) + datetime.timedelta(days=7)
        deadline = deadline_dt.isoformat(timespec="seconds")
        cmd.extend(["--once", "--by", deadline, "--json"])
        rc, _, ed_err = _run_cmd(cmd, timeout=12)
        if rc != 0:
            return {
                "ok": False,
                "action": action,
                "message": tr(
                    lang, f"补齐截止期限失败: {redact_text(ed_err)}", f"Failed to set deadline: {redact_text(ed_err)}"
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
        cur_ms = _parse_cron_minutes(target_auto["rrule"]) or {0}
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
        rc, _, ed_err = _run_cmd([paths.orca_bin, "automations", "edit", target, "--trigger", new_cron, "--json"], timeout=12)
        if rc != 0:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"错峰更新失败: {redact_text(ed_err)}", f"Stagger update failed: {redact_text(ed_err)}"),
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
        rc, _, err = _run_cmd([paths.orca_bin, "plugin", "disable", target], timeout=10)
        if rc != 0:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"停用插件失败: {redact_text(err)}", f"Failed to disable plugin: {redact_text(err)}"),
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
        txt = soul_path.read_text(encoding="utf-8")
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
        soul_path.write_text(new_txt, encoding="utf-8")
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
        if not cfg.is_file():
            return {"ok": False, "action": action, "message": tr(lang, f"未找到 {cfg}", f"Not found: {cfg}")}
        day_tag = datetime.datetime.now(tz=local_tz()).strftime("%Y%m%d")
        bak = cfg.with_name(f"{cfg.name}.bak.{day_tag}")
        shutil.copy2(cfg, bak)
        st = os.stat(cfg)
        lines = cfg.read_text(encoding="utf-8").splitlines(keepends=True)
        header_match = f"[mcp_servers.{target}]"
        out_lines: list[str] = []
        i = 0
        found = False
        while i < len(lines):
            cur = lines[i]
            s = cur.strip()
            if s == header_match or s == f'[mcp_servers."{target}"]':
                found = True
                out_lines.append(cur)
                i += 1
                sec_body: list[str] = []
                while i < len(lines) and not (lines[i].strip().startswith("[") and not lines[i].strip().startswith("[[")):
                    sec_body.append(lines[i])
                    i += 1
                replaced = False
                new_body: list[str] = []
                for bl in sec_body:
                    if re.match(r"^\s*enabled\s*=", bl):
                        new_body.append("enabled = false\n")
                        replaced = True
                    else:
                        new_body.append(bl)
                if not replaced:
                    new_body.insert(0, "enabled = false\n")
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
        fd, tmp = tempfile.mkstemp(prefix=".config.toml.", dir=str(cfg.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.writelines(out_lines)
            os.chmod(tmp, stat.S_IMODE(st.st_mode))
            os.replace(tmp, cfg)
        except Exception as exc:
            if os.path.exists(tmp):
                os.unlink(tmp)
            shutil.copy2(bak, cfg)
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"写入失败已回滚: {exc}", f"Write failed, rolled back: {exc}"),
            }

        codex_bin = shutil.which("codex")
        if codex_bin and os.environ.get("ORCA_DOCTOR_SKIP_CODEX_VERIFY") != "1":
            rc_c, _, err_c = _run_cmd([codex_bin, "mcp", "list", "--json"], timeout=10)
            if rc_c != 0:
                shutil.copy2(bak, cfg)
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
                f"已将全局 MCP [{target}] 设为 enabled = false（已备份）",
                f"Disabled global MCP [{target}] (backup saved)",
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
        runs = [x for x in (r_res.get("runs") or []) if isinstance(x, dict)]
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
        rc, _, err = _run_cmd([paths.orca_bin, "automations", "cancel-run", aid, "--run", rid, "--json"], timeout=10)
        if rc != 0:
            return {
                "ok": False,
                "action": action,
                "message": tr(lang, f"清理僵尸运行失败: {redact_text(err)}", f"Cancel stuck run failed: {redact_text(err)}"),
            }
        return {
            "ok": True,
            "action": action,
            "message": tr(lang, f"已清理僵尸运行 {rid[:8]}", f"Cancelled stuck run {rid[:8]}"),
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
        rc_ws, _, err_ws = _run_cmd(
            [paths.orca_bin, "orchestration", "worker-stop", "--environment", "local", "--dispatch", did, "--json"],
            timeout=10,
        )
        rc_tc, _, err_tc = _run_cmd(
            [paths.orca_bin, "terminal", "close", "--environment", "local", "--terminal", handle, "--tab", "--json"],
            timeout=10,
        )
        if rc_tc != 0:
            return {
                "ok": False,
                "action": action,
                "message": tr(
                    lang,
                    f"关闭外部终端 {handle} 失败 (worker-stop rc={rc_ws}): {redact_text(err_tc or err_ws)}",
                    f"Failed to close external terminal {handle} (worker-stop rc={rc_ws}): {redact_text(err_tc or err_ws)}",
                ),
            }
        return {
            "ok": True,
            "action": action,
            "message": tr(
                lang,
                f"已双步强关借壳 Worker {did} 与终端 {handle}",
                f"Stopped external worker {did} and closed terminal {handle}",
            ),
        }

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
                f"已将 {len(moved_names)} 个历史日志/冗余备份移入废纸篓（释放 {reclaimed_mb:.1f} MB，随时可恢复）{err_suffix}",
                f"Moved {len(moved_names)} rotated log/backup file(s) to Trash ({reclaimed_mb:.1f} MB freed, reversible){err_suffix}",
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
        _, active_wt_paths, active_repo_ids = _extract_active_worktree_sets(wt_res if ok_wt else None)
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
            else:
                released_ids.append(did)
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
        preview = _collect_cleanup_candidates(paths)
        if preview["count"] == 0:
            return {
                "ok": True,
                "action": action,
                "removedCount": 0,
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    "当前没有符合 Orca 清理规则的过期工作区",
                    "No eligible expired worktrees to clean up",
                ),
            }
        ok_cl, cl_res, err_cl = _run_orca_json(paths, ["workspace", "cleanup", "run", "--json"], timeout=20)
        if not ok_cl:
            return {
                "ok": False,
                "action": action,
                "removedCount": 0,
                "reclaimedMb": 0.0,
                "message": tr(
                    lang,
                    f"执行工作区清理失败: {err_cl or 'unknown'}",
                    f"Workspace cleanup run failed: {err_cl or 'unknown'}",
                ),
            }
        removed_rows = (cl_res.get("removed") if isinstance(cl_res, dict) else None) or []
        removed_cnt = len(removed_rows) if isinstance(removed_rows, list) and removed_rows else preview["count"]
        return {
            "ok": True,
            "action": action,
            "removedCount": removed_cnt,
            "reclaimedMb": preview["reclaimMb"],
            "message": tr(
                lang,
                f"已完成过期 Worktree 清理（移除 {removed_cnt} 项，释放约 {preview['reclaimMb']:.1f} MB）",
                f"Cleaned up {removed_cnt} expired worktree(s) (~{preview['reclaimMb']:.1f} MB freed)",
            ),
        }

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
            if not _verify_reapable_orphan_pid(pid):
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
                f"已安全结束 {len(killed_pids)} 个孤儿辅助子进程（约 {killed_mb:.1f} MB RSS）",
                f"Terminated {len(killed_pids)} verified orphan helper process(es) (~{killed_mb:.1f} MB RSS)",
            ),
        }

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
        if _collect_reclaimable_files(paths):
            pending_actions.append("trim_rotated_logs:auto")
        if _collect_stale_git_repos(paths, active_wt_paths, active_repo_ids, stale_days=14):
            pending_actions.append("hide_stale_repos:auto")
        if _collect_releasable_workers(paths):
            pending_actions.append("release_settled_workers:auto")
        if _collect_cleanup_candidates(paths)["count"] > 0:
            pending_actions.append("run_workspace_cleanup:auto")
        if _collect_reapable_orphan_pids(paths):
            pending_actions.append("sweep_orphan_mcps:auto")

        if not pending_actions:
            return {
                "ok": True,
                "action": action,
                "steps": [],
                "totalReclaimedMb": 0.0,
                "appliedCount": 0,
                "message": tr(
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
            + (f"（累计释放 {total_mb:.1f} MB）" if total_mb >= 0.1 else "")
            + (f"：{'；'.join(step_msgs)}" if step_msgs else ""),
            f"Applied {applied_count}/{len(steps)} safe online optimization(s)"
            + (f" ({total_mb:.1f} MB freed)" if total_mb >= 0.1 else "")
            + (f": {'; '.join(step_msgs)}" if step_msgs else ""),
        )
        return {
            "ok": all_ok,
            "action": action,
            "steps": steps,
            "totalReclaimedMb": total_mb,
            "appliedCount": applied_count,
            "message": summary_msg,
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
    for d in res["dimensions"]:
        print(f"  - [{d['status'].upper():7s}] {d['title']}: {d['summary']}")
    if res["findings"]:
        print("Findings:")
        for f in res["findings"]:
            fix_hint = f" [fix={f['fixAction']}]" if f.get("fixable") else ""
            print(f"  * ({f['severity'].upper()}) {f['title']}{fix_hint} :: {f['evidence']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Orca Doctor: ecosystem auditor, inspector, and allowlisted fixer.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_audit = sub.add_parser("audit", help="Run read-only 7-dimension Orca ecosystem health check.")
    p_audit.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_audit.add_argument("--lang", choices=["zh", "en"], default="zh", help="Output language (zh or en).")
    p_audit.add_argument("--watch-agents", default="", help="Comma-separated custom LaunchAgent labels to watch.")
    p_audit.add_argument("--no-fleet", action="store_true", help="Skip paired remote server probes.")

    p_ins = sub.add_parser("inspect-chat", help="Read-only deep inspection of a bot Home Chat or session.")
    grp = p_ins.add_mutually_exclusive_group(required=True)
    grp.add_argument("--bot", help="Bot name or folder")
    grp.add_argument("--session", help="Explicit Orca session UUID")
    p_ins.add_argument("--limit", type=int, default=15)
    p_ins.add_argument("--decompress-tools", type=int, default=3)
    p_ins.add_argument("--json", action="store_true")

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

    p_tune = sub.add_parser("tune-settings", help="Preview, offline-apply (graceful Orca restart), or restore performance settings.")
    tgrp = p_tune.add_mutually_exclusive_group()
    tgrp.add_argument("--preview", action="store_true", help="Preview pending settings changes (read-only).")
    tgrp.add_argument("--apply", action="store_true", help="Apply recommended performance settings to profile-state.db offline.")
    tgrp.add_argument("--restore", action="store_true", help="Restore settings row from the latest doctor-tune backup.")
    p_tune.add_argument("--restart", action="store_true", help="Gracefully quit Orca before offline DB write and relaunch after.")
    p_tune.add_argument("--detached-delay", type=float, default=0.0, help="Delay seconds before quitting Orca.")
    p_tune.add_argument("--lang", choices=["zh", "en"], default="zh", help="Output language (zh or en).")
    p_tune.add_argument("--json", action="store_true")

    p_prune = sub.add_parser(
        "prune-group-frozen",
        help="Preview or offline-strip archived turns[].frozenItems from orchestration.db with backup & graceful Orca restart.",
    )
    pgrp = p_prune.add_mutually_exclusive_group()
    pgrp.add_argument("--preview", action="store_true", help="Preview reclaimable group frozenItems snapshots (read-only).")
    pgrp.add_argument("--apply", action="store_true", help="Strip turns[].frozenItems from orchestration.db offline.")
    p_prune.add_argument("--restart", action="store_true", help="Gracefully quit Orca before offline DB write and relaunch after.")
    p_prune.add_argument("--detached-delay", type=float, default=0.0, help="Delay seconds before quitting Orca.")
    p_prune.add_argument("--lang", choices=["zh", "en"], default="zh", help="Output language (zh or en).")
    p_prune.add_argument("--json", action="store_true")

    args = parser.parse_args()
    paths = get_paths()

    if args.cmd == "audit":
        watch_list = [x.strip() for x in str(args.watch_agents or "").split(",") if x.strip()]
        res = run_audit(paths, lang=args.lang, watch_agents=watch_list, include_fleet=not args.no_fleet)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            _print_human_audit(res)
        return 0 if res["status"] == "healthy" else (2 if res["status"] == "error" else 1)

    if args.cmd == "inspect-chat":
        res = run_inspect_chat(paths, args.bot, args.session, limit=args.limit, decompress_tools=args.decompress_tools)
        print(json.dumps(res, ensure_ascii=False, indent=2))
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

    if args.cmd == "tune-settings":
        t_mode = "restore" if args.restore else ("apply" if args.apply else "preview")
        res = run_tune_settings(
            paths,
            mode=t_mode,
            restart=bool(args.restart),
            detached_delay=float(args.detached_delay or 0.0),
            lang=args.lang,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(res.get("message") or "")
        return 0 if res.get("ok") else 1

    if args.cmd == "prune-group-frozen":
        p_mode = "apply" if args.apply else "preview"
        res = run_prune_group_frozen(
            paths,
            mode=p_mode,
            restart=bool(args.restart),
            detached_delay=float(args.detached_delay or 0.0),
            lang=args.lang,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(res.get("message") or "")
        return 0 if res.get("ok") else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
