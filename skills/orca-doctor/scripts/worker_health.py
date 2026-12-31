#!/usr/bin/env python3
"""Read-only worker early-failure, stale in-progress item, and model/quota route health checks."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sqlite3
import stat
from pathlib import Path
from typing import Any, Callable, Iterable

# Detection windows, thresholds, and resource caps (explicit for unit tests and calibration).
WORKER_EARLY_FAILURE_WINDOW_MS = 24 * 3600 * 1000
ROUTE_ERROR_LOOKBACK_WINDOW_MS = 72 * 3600 * 1000
WORKER_EARLY_EXIT_MAX_SEC = 120.0
ITEM_DEAD_WORKER_GRACE_MS = 15 * 60 * 1000
ITEM_SILENT_STALE_MS = 2 * 3600 * 1000
ITEM_LEGACY_STALE_MS = 72 * 3600 * 1000
DISPATCH_STALE_MS = 2 * 3600 * 1000
OPENCODE_LOG_TAIL_BYTES = 4 * 1024 * 1024
OPENCODE_LOG_MAX_FILES = 3
MAX_CONFIG_FILE_BYTES = 2 * 1024 * 1024
MAX_PART_HINT_CHARS = 2000
MAX_FINDINGS_PER_CATEGORY = 10

IN_PROGRESS_ITEM_STATUSES = {"working", "in_progress"}
SETTLED_ITEM_STATUSES = {"done", "canceled", "cancelled"}
PASSIVE_ITEM_STATUSES = {"waiting", "needs_you", "needs-you", "planned", "done", "canceled", "cancelled"}
ACTIVE_DISPATCH_STATUSES = {"dispatched", "running", "working", "ready", "pending"}
FAILED_DISPATCH_STATUSES = {"failed", "error", "aborted", "crashed", "timed_out", "timeout"}
HEALTHY_DISPATCH_STATUSES = {"completed", "succeeded", "settled"}

RE_QUOTA_ERROR = re.compile(
    r"(?:usage\s+limit\s+reached|hit\s+its\s+usage\s+limit|quota\s+exceeded|"
    r"insufficient[_ ]quota|credit\s+balance|out\s+of\s+credits?|"
    r"billing\s+(?:limit|error|hard\s+limit|exceeded|inactive|exhausted)|"
    r"rate[_ ]limit(?:ed|\s+exceeded|\s+reached)?|\b429\b)",
    re.IGNORECASE,
)
RE_AUTH_ERROR = re.compile(
    r"(?:\b401\b|\b403\b|unauthorized|authentication\s+failed|invalid[_ ]api[_ ]key|"
    r"api[_ ]key\s+(?:is\s+)?invalid|token\s+expired|expired\s+token|"
    r"invalid[_ ]auth|incorrect\s+api\s+key)",
    re.IGNORECASE,
)
# Only match concrete model/provider routing failures (never transient 502/timeout AI_APICallError).
RE_MODEL_ROUTE_ERROR = re.compile(
    r"(?:model\s+not\s+found|provider\s+not\s+found|unsupported\s+model|"
    r"ProviderModelNotFoundError|unknown\s+model|invalid\s+model|"
    r"lost\s+track\s+of\s+its\s+models|model\s+(?:does\s+not\s+exist|is\s+not\s+supported)|"
    r"no\s+such\s+model)",
    re.IGNORECASE,
)
RE_CONTENT_SAFETY_400 = re.compile(
    r"(?:不安全或敏感内容|敏感内容|content[_ ]filter|safety\s+policy|moderation)",
    re.IGNORECASE,
)
RE_WORKSPACE_HINT = re.compile(
    r"(/(?:Users|home|var|tmp|private)/[^\s`'\"<>|]+/(?:\.orca/workspace/[^/\s`'\"<>|,;）)]+|orca/workspaces/[^/\s`'\"<>|,;）)]+/[^/\s`'\"<>|,;）)]+))"
)
RE_OPENCODE_LOG_KV = re.compile(r'([A-Za-z0-9_.-]+)=("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|\S+)')

QUOTA_FAILURE_KINDS = {"usagelimitreached", "quotaexceeded", "insufficient_quota", "ratelimit"}
AUTH_FAILURE_KINDS = {"authfailed", "unauthorized", "authenticationfailed", "invalidapikey"}
MODEL_FAILURE_KINDS = {"startfailed", "modelnotfound", "providernotfound", "unsupportedmodel"}


def _tr(lang: str, zh: str, en: str) -> str:
    return en if lang == "en" else zh


def _short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_optional_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _safe_id_prefix(obj: dict[str, Any], length: int = 8) -> str:
    return str(obj.get("id") or "").strip()[:length]


def _parse_ts_ms(val: Any) -> int | None:
    """Parse epoch ms/sec or ISO-8601 / SQLite UTC timestamp into epoch milliseconds."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        if num <= 0:
            return None
        if num < 10_000_000_000:
            return int(num * 1000)
        return int(num)
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s:
        return None
    if s.isdigit():
        return _parse_ts_ms(int(s))
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    elif " " in s and "T" not in s and "+" not in s[10:] and "-" not in s[10:]:
        s = s.replace(" ", "T", 1) + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def _is_safe_directory(
    dir_path: Path | None,
    is_protected_path: Callable[[str | Path], bool],
    home: Path | None = None,
) -> bool:
    """Verify directory exists and neither the directory nor its user-relative ancestors are symlinks."""
    if dir_path is None or is_protected_path(dir_path):
        return False
    try:
        info = dir_path.lstat()
        if not stat.S_ISDIR(info.st_mode):
            return False
    except OSError:
        return False

    # Check user-controlled ancestor chain below home (avoids flagging macOS /var -> /private/var).
    if home is not None:
        try:
            rel = dir_path.relative_to(home)
        except ValueError:
            rel = None
        if rel is not None:
            cur = home
            for part in rel.parts:
                cur = cur / part
                if is_protected_path(cur):
                    return False
                try:
                    cinfo = cur.lstat()
                    if not stat.S_ISDIR(cinfo.st_mode):
                        return False
                except OSError:
                    return False
            return True

    # For paths outside home, still ensure immediate parent is a real directory (not a symlink).
    parent = dir_path.parent
    if parent != dir_path:
        try:
            pinfo = parent.lstat()
            if not stat.S_ISDIR(pinfo.st_mode):
                return False
        except OSError:
            return False
    return True


def _is_safe_regular_file(
    path: Path,
    is_protected_path: Callable[[str | Path], bool],
    *,
    home: Path | None = None,
    max_bytes: int | None = None,
) -> bool:
    if is_protected_path(path):
        return False
    if not _is_safe_directory(path.parent, is_protected_path, home=home):
        return False
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        if max_bytes is not None and info.st_size > max_bytes:
            return False
        return True
    except OSError:
        return False


def _strip_jsonc_comments(raw: str) -> str:
    """State-machine stripper for //, /* */ comments and trailing commas outside string literals."""
    # Pass 1: strip // and /* */ comments while preserving string literals verbatim.
    no_comments: list[str] = []
    i, n = 0, len(raw)
    in_str = False
    esc = False
    while i < n:
        ch = raw[i]
        if in_str:
            no_comments.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            no_comments.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and raw[i + 1] == "/":
            i += 2
            while i < n and raw[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and raw[i + 1] == "*":
            i += 2
            while i + 1 < n and not (raw[i] == "*" and raw[i + 1] == "/"):
                i += 1
            i += 2 if i + 1 < n else 1
        else:
            no_comments.append(ch)
            i += 1

    # Pass 2: remove trailing commas before } or ] strictly outside string literals.
    text = "".join(no_comments)
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    esc = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
            out.append(ch)
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def classify_worker_error(text: str, failure_kind: str = "") -> str | None:
    """Classify fatal worker error into quota_exhausted / auth_failed / model_route_error."""
    fk = re.sub(r"[^a-z0-9_]+", "", str(failure_kind or "").strip().lower())
    msg = str(text or "").strip()
    if fk in QUOTA_FAILURE_KINDS or (msg and RE_QUOTA_ERROR.search(msg)):
        return "quota_exhausted"
    if fk in AUTH_FAILURE_KINDS or (msg and RE_AUTH_ERROR.search(msg)):
        return "auth_failed"
    if msg and RE_CONTENT_SAFETY_400.search(msg):
        return None
    if fk in MODEL_FAILURE_KINDS or (msg and RE_MODEL_ROUTE_ERROR.search(msg)):
        return "model_route_error"
    return None


def _normalize_model_spec(raw: Any) -> str:
    """Normalize a concrete model string (supporting JSON [provider, model] arrays)."""
    if isinstance(raw, list) and len(raw) >= 2:
        parts = [str(x).strip() for x in raw[:2] if str(x).strip()]
        return "/".join(parts)
    if not isinstance(raw, str):
        return ""
    s = raw.strip()
    if not s or s.lower() in {"default", "auto", "none", "null"}:
        return ""
    if s.startswith("["):
        try:
            arr = json.loads(s)
            if isinstance(arr, list) and len(arr) >= 2:
                parts = [str(x).strip() for x in arr[:2] if str(x).strip()]
                return "/".join(parts)
        except ValueError:
            pass
    return s


def _split_provider_model(spec: str) -> tuple[str, str]:
    clean = _normalize_model_spec(spec)
    if not clean:
        return "", ""
    if "/" in clean:
        prov, mod = clean.split("/", 1)
        return prov.strip().lower(), mod.strip()
    return "", clean


def _model_matches_target(configured: str, broken_provider: str, broken_model: str, *, match_provider_only: bool) -> bool:
    """Check whether a configured model string routes through a broken provider or provider/model."""
    cfg = _normalize_model_spec(configured)
    if not cfg:
        return False
    cfg_low = cfg.lower()
    cfg_prov, cfg_mod = _split_provider_model(cfg)
    bp = (broken_provider or "").strip().lower()
    bm = _normalize_model_spec(broken_model).lower()
    bm_prov, bm_mod = _split_provider_model(bm)
    if not bp and bm_prov:
        bp = bm_prov
    if bm and cfg_low == bm:
        return True
    if bm_mod and cfg_mod and cfg_mod.lower() == bm_mod.lower() and (not bp or not cfg_prov or cfg_prov == bp):
        return True
    if match_provider_only and bp and cfg_prov == bp:
        return True
    return False


def _sanitize_display_path(path: Path, home: Path | None) -> str:
    s = str(path)
    if home is not None:
        hs = str(home)
        if s == hs:
            return "~"
        if s.startswith(hs + os.sep):
            return "~" + s[len(hs):]
    return s


def _parse_opencode_log_line(line: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for m in RE_OPENCODE_LOG_KV.finditer(line):
        k = m.group(1)
        v = m.group(2)
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
            v = v[1:-1].replace('\\"', '"').replace("\\'", "'")
        fields[k] = v
    return fields


def _read_tail_lines(path: Path, max_bytes: int) -> list[str]:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
                fh.readline()
            data = fh.read()
        return data.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _extract_workspace_hint(text: str) -> str:
    if not text:
        return ""
    m = RE_WORKSPACE_HINT.search(text)
    if not m:
        return ""
    return m.group(1).rstrip("/.,;:)]}")


def _is_generic_directory(directory: str, home: Path | None) -> bool:
    d = (directory or "").strip().rstrip("/")
    if not d or d == "/":
        return True
    if home is not None and d == str(home).rstrip("/"):
        return True
    return False


def _is_internal_tool_free_dir(directory: str) -> bool:
    return "acp-tool-free" in (directory or "").lower()


def _worktree_segments(wt: str) -> tuple[set[str], set[str]]:
    """Extract normalized full path components and exact path/selector basenames from a worktree_id."""
    paths: set[str] = set()
    names: set[str] = set()
    raw = (wt or "").strip()
    if not raw:
        return paths, names
    for token in raw.split("::"):
        tok = token.strip().rstrip("/")
        if not tok:
            continue
        if tok.startswith("/"):
            paths.add(tok)
            base = Path(tok).name
            if base:
                names.add(base)
        elif ":" in tok:
            prefix, rest = tok.split(":", 1)
            if prefix in ("name", "workspace") and rest.strip():
                names.add(rest.strip())
        else:
            names.add(tok)
    return paths, names


def _worktree_matches(wt: str, *, full_path: str = "", name: str = "") -> bool:
    """Exact segment/path match against a worktree identifier (never raw substring match)."""
    if not wt:
        return False
    wt_paths, wt_names = _worktree_segments(wt)
    if full_path:
        norm = full_path.rstrip("/")
        if norm in wt_paths:
            return True
    if name:
        clean_name = name.strip().rstrip("/")
        if clean_name and clean_name in wt_names:
            return True
    return False


def _dispatch_terminal_healthy(d: dict[str, Any], lt_out: str) -> bool:
    """Return True when a dispatch settled cleanly despite any earlier retried last_failure."""
    return (
        (d["status"] in HEALTHY_DISPATCH_STATUSES or d["wd_state"] in HEALTHY_DISPATCH_STATUSES or lt_out == "success")
        and d["status"] not in FAILED_DISPATCH_STATUSES
        and d["wd_state"] not in FAILED_DISPATCH_STATUSES
        and lt_out not in ("failure", "error", "aborted")
    )


def _dispatch_is_failed(d: dict[str, Any], lt_out: str) -> bool:
    if _dispatch_terminal_healthy(d, lt_out):
        return False
    return (
        d["status"] in FAILED_DISPATCH_STATUSES
        or d["wd_state"] in FAILED_DISPATCH_STATUSES
        or lt_out in ("failure", "error", "aborted")
        or (
            d["status"] not in ACTIVE_DISPATCH_STATUSES
            and bool(d["last_failure"] or d["wd_last_error"])
        )
    )


def read_opencode_default_models(
    config_dir: Path | None,
    *,
    is_protected_path: Callable[[str | Path], bool],
    home: Path | None = None,
) -> list[dict[str, str]]:
    """Read ONLY model routing identifiers from opencode.jsonc/opencode.json (never credentials)."""
    if not _is_safe_directory(config_dir, is_protected_path, home=home):
        return []
    assert config_dir is not None
    entries: list[dict[str, str]] = []
    for fname in ("opencode.jsonc", "opencode.json"):
        p = config_dir / fname
        if not _is_safe_regular_file(p, is_protected_path, home=home, max_bytes=MAX_CONFIG_FILE_BYTES):
            continue
        try:
            raw = p.read_text(encoding="utf-8-sig", errors="replace")
            obj = json.loads(_strip_jsonc_comments(raw))
        except (OSError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        disp = _sanitize_display_path(p, home)
        for key in ("model", "small_model"):
            val = _normalize_model_spec(obj.get(key))
            if val:
                entries.append({"source": disp, "field": key, "agent": "opencode", "model": val})
        agents_cfg = obj.get("agent")
        if isinstance(agents_cfg, dict):
            for agent_name, cfg in agents_cfg.items():
                if isinstance(cfg, dict):
                    val = _normalize_model_spec(cfg.get("model"))
                    if val:
                        entries.append(
                            {
                                "source": disp,
                                "field": f"agent.{agent_name}.model",
                                "agent": "opencode",
                                "model": val,
                            }
                        )
        break
    return entries


def _parse_opencode_session_model(smod: Any) -> tuple[str, str]:
    if isinstance(smod, str) and smod.strip().startswith("{"):
        try:
            mo = json.loads(smod)
            if isinstance(mo, dict):
                return (
                    str(mo.get("providerID") or "").strip().lower(),
                    str(mo.get("id") or mo.get("modelID") or "").strip(),
                )
        except ValueError:
            return "", ""
    if isinstance(smod, str):
        return _split_provider_model(smod)
    return "", ""


def _collect_opencode_signals(
    opencode_db: Path | None,
    opencode_log_dir: Path | None,
    *,
    now_ms: int,
    open_sqlite_ro: Callable[[Path], sqlite3.Connection | None],
    is_protected_path: Callable[[str | Path], bool],
    redact_text: Callable[[str], str],
    home: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, int]]:
    """Collect OpenCode early-failure records (24h), route errors (72h), and healthy session timestamps."""
    cutoff_72h = now_ms - ROUTE_ERROR_LOOKBACK_WINDOW_MS
    cutoff_24h = now_ms - WORKER_EARLY_FAILURE_WINDOW_MS

    # 1. Scan recent OpenCode log files (tail-bounded) for stream/API errors.
    log_errors_by_sid: dict[str, dict[str, Any]] = {}
    route_events: list[dict[str, Any]] = []
    if _is_safe_directory(opencode_log_dir, is_protected_path, home=home):
        assert opencode_log_dir is not None
        try:
            log_files = sorted(
                (p for p in opencode_log_dir.glob("*.log") if _is_safe_regular_file(p, is_protected_path, home=home)),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:OPENCODE_LOG_MAX_FILES]
        except OSError:
            log_files = []

        for lf in log_files:
            try:
                if lf.stat().st_mtime * 1000 < cutoff_72h - 3600 * 1000:
                    continue
            except OSError:
                continue
            for line in _read_tail_lines(lf, OPENCODE_LOG_TAIL_BYTES):
                if "level=ERROR" not in line:
                    continue
                kv = _parse_opencode_log_line(line)
                ts_ms = _parse_ts_ms(kv.get("timestamp"))
                if ts_ms is None or ts_ms < cutoff_72h:
                    continue
                err_raw = kv.get("error.error") or kv.get("error") or kv.get("message") or ""
                category = classify_worker_error(err_raw)
                if not category:
                    continue
                prov = (kv.get("providerID") or kv.get("llm.provider") or "").strip().lower()
                mod = (kv.get("modelID") or kv.get("llm.model") or "").strip()
                full_model = f"{prov}/{mod}" if prov and mod else (mod or prov)
                sid = (kv.get("session.id") or kv.get("sessionID") or "").strip()
                run_id = (kv.get("run") or "").strip()
                is_small_title = kv.get("small") == "true" and kv.get("agent") == "title"
                redacted_err = redact_text(err_raw)[:220]

                route_events.append(
                    {
                        "source": "opencode_log",
                        "ts_ms": ts_ms,
                        "provider": prov,
                        "model": full_model,
                        "category": category,
                        "error": redacted_err,
                        "session_id": sid,
                        "run_id": run_id,
                    }
                )
                if sid and ts_ms >= cutoff_24h:
                    prev = log_errors_by_sid.get(sid)
                    prio = {"quota_exhausted": 3, "auth_failed": 2, "model_route_error": 1}.get(category, 0)
                    prev_prio = (
                        {"quota_exhausted": 3, "auth_failed": 2, "model_route_error": 1}.get(prev["category"], 0)
                        if prev
                        else -1
                    )
                    if prev is None or (prev.get("is_small_title") and not is_small_title) or (
                        bool(prev.get("is_small_title")) == is_small_title and prio > prev_prio
                    ):
                        log_errors_by_sid[sid] = {
                            "source": "opencode",
                            "session_id": sid,
                            "run_id": run_id,
                            "ts_ms": ts_ms,
                            "provider": prov,
                            "model": full_model,
                            "category": category,
                            "error": redacted_err,
                            "is_small_title": is_small_title,
                        }

    # 2. Cross-reference opencode.db (read-only) for session metadata, duration, output tokens, and DB-recorded errors.
    healthy_by_scope: dict[str, int] = {}
    session_meta: dict[str, dict[str, Any]] = {}
    db_error_sids: dict[str, dict[str, Any]] = {}
    if opencode_db is not None and _is_safe_directory(opencode_db.parent, is_protected_path, home=home):
        conn = open_sqlite_ro(opencode_db)
        if conn is not None:
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(session)").fetchall()}
                has_tok_col = "tokens_output" in cols
                if {"id", "time_created", "time_updated"}.issubset(cols):
                    sel_dir = "directory" if "directory" in cols else "''"
                    sel_tok = "tokens_output" if has_tok_col else "NULL"
                    sel_mod = "model" if "model" in cols else "''"
                    rows = conn.execute(
                        f"SELECT id, {sel_dir}, {sel_mod}, time_created, time_updated, {sel_tok} "
                        f"FROM session WHERE time_created >= ? ORDER BY time_created DESC LIMIT 500",
                        (cutoff_72h,),
                    ).fetchall()
                    for sid, sdir, smod, tc, tu, tout in rows:
                        tc_ms = _parse_ts_ms(tc) or 0
                        tu_ms = _parse_ts_ms(tu) or tc_ms
                        out_tok = _safe_optional_int(tout) if has_tok_col else None
                        sdir_s = str(sdir or "")
                        prov_s, mod_s = _parse_opencode_session_model(smod)
                        session_meta[str(sid)] = {
                            "directory": sdir_s,
                            "provider": prov_s,
                            "model": f"{prov_s}/{mod_s}" if prov_s and mod_s else mod_s,
                            "created_ms": tc_ms,
                            "updated_ms": tu_ms,
                            "duration_sec": max(0.0, (tu_ms - tc_ms) / 1000.0),
                            "tokens_output": out_tok,
                        }
                        if out_tok is not None and out_tok > 0 and not _is_internal_tool_free_dir(sdir_s):
                            if not _is_generic_directory(sdir_s, home):
                                healthy_by_scope[f"dir:{sdir_s}"] = max(
                                    healthy_by_scope.get(f"dir:{sdir_s}", 0), tu_ms
                                )
                            if prov_s:
                                healthy_by_scope[f"prov:{prov_s}"] = max(
                                    healthy_by_scope.get(f"prov:{prov_s}", 0), tu_ms
                                )

                # Check message table for DB-stored API errors (last 72h).
                mcols = {r[1] for r in conn.execute("PRAGMA table_info(message)").fetchall()}
                if {"session_id", "time_created", "data"}.issubset(mcols):
                    mrows = conn.execute(
                        "SELECT session_id, time_created, data FROM message "
                        "WHERE time_created >= ? AND data LIKE '%\"error\"%' "
                        "ORDER BY time_created DESC LIMIT 120",
                        (cutoff_72h,),
                    ).fetchall()
                    for sid, mtc, data in mrows:
                        ts_ms = _parse_ts_ms(mtc) or 0
                        try:
                            d = json.loads(data) if isinstance(data, str) else {}
                        except ValueError:
                            continue
                        if not isinstance(d, dict) or not d.get("error"):
                            continue
                        err_obj = d.get("error")
                        if isinstance(err_obj, dict):
                            err_name = str(err_obj.get("name") or "")
                            err_data = err_obj.get("data")
                            err_msg = (
                                str(err_data.get("message") or "") if isinstance(err_data, dict) else str(err_data or "")
                            )
                            status_code = err_data.get("statusCode") if isinstance(err_data, dict) else None
                            raw_err = f"{err_name}: {err_msg}" + (f" (HTTP {status_code})" if status_code else "")
                        else:
                            raw_err = str(err_obj)
                        category = classify_worker_error(raw_err)
                        if not category:
                            continue
                        prov = str(d.get("providerID") or "").strip().lower()
                        mod = str(d.get("modelID") or "").strip()
                        full_model = f"{prov}/{mod}" if prov and mod else (mod or prov)
                        redacted_err = redact_text(raw_err)[:220]
                        route_events.append(
                            {
                                "source": "opencode_db",
                                "ts_ms": ts_ms,
                                "provider": prov,
                                "model": full_model,
                                "category": category,
                                "error": redacted_err,
                                "session_id": str(sid),
                                "run_id": "",
                            }
                        )
                        if ts_ms >= cutoff_24h and str(sid) not in db_error_sids:
                            db_error_sids[str(sid)] = {
                                "source": "opencode",
                                "session_id": str(sid),
                                "run_id": "",
                                "ts_ms": ts_ms,
                                "provider": prov,
                                "model": full_model,
                                "category": category,
                                "error": redacted_err,
                                "is_small_title": False,
                            }

                # Fetch metadata by primary key for error sessions created earlier than 72h.
                all_err_sids = (set(log_errors_by_sid.keys()) | set(db_error_sids.keys())) - set(session_meta.keys())
                if all_err_sids and {"id", "time_created", "time_updated"}.issubset(cols):
                    sel_dir = "directory" if "directory" in cols else "''"
                    sel_tok = "tokens_output" if has_tok_col else "NULL"
                    sel_mod = "model" if "model" in cols else "''"
                    err_sid_list = list(all_err_sids)
                    for i in range(0, len(err_sid_list), 100):
                        chunk = err_sid_list[i : i + 100]
                        ph = ",".join("?" for _ in chunk)
                        for sid, sdir, smod, tc, tu, tout in conn.execute(
                            f"SELECT id, {sel_dir}, {sel_mod}, time_created, time_updated, {sel_tok} "
                            f"FROM session WHERE id IN ({ph})",
                            chunk,
                        ).fetchall():
                            tc_ms = _parse_ts_ms(tc) or 0
                            tu_ms = _parse_ts_ms(tu) or tc_ms
                            prov_s, mod_s = _parse_opencode_session_model(smod)
                            session_meta[str(sid)] = {
                                "directory": str(sdir or ""),
                                "provider": prov_s,
                                "model": f"{prov_s}/{mod_s}" if prov_s and mod_s else mod_s,
                                "created_ms": tc_ms,
                                "updated_ms": tu_ms,
                                "duration_sec": max(0.0, (tu_ms - tc_ms) / 1000.0),
                                "tokens_output": _safe_optional_int(tout) if has_tok_col else None,
                            }

                # Extract bounded workspace path hints from first user prompt (SQL-bounded SUBSTR).
                pcols = {r[1] for r in conn.execute("PRAGMA table_info(part)").fetchall()}
                if {"session_id", "data"}.issubset(pcols):
                    target_sids = set(log_errors_by_sid.keys()) | set(db_error_sids.keys())
                    for sid, meta in session_meta.items():
                        tok_val = meta.get("tokens_output")
                        if tok_val is not None and tok_val > 0 and _is_generic_directory(str(meta.get("directory") or ""), home):
                            target_sids.add(sid)
                    order_col = "time_created" if "time_created" in pcols else "rowid"
                    for sid in list(target_sids)[:80]:
                        prow = conn.execute(
                            f"SELECT SUBSTR(data, 1, {MAX_PART_HINT_CHARS}) FROM part "
                            f"WHERE session_id=? ORDER BY {order_col} ASC LIMIT 2",
                            (sid,),
                        ).fetchall()
                        for (pdata,) in prow:
                            if not isinstance(pdata, str):
                                continue
                            hint = _extract_workspace_hint(pdata)
                            if hint:
                                meta = session_meta.setdefault(sid, {})
                                meta["workspace_hint"] = hint
                                tok_val = meta.get("tokens_output")
                                if tok_val is not None and tok_val > 0:
                                    healthy_by_scope[f"ws:{hint}"] = max(
                                        healthy_by_scope.get(f"ws:{hint}", 0),
                                        _safe_int(meta.get("updated_ms") or meta.get("created_ms"), 0),
                                    )
                                break
            except sqlite3.Error:
                pass
            finally:
                conn.close()

    # Merge log & db early failure candidates (24h).
    merged_sids: dict[str, dict[str, Any]] = {}
    for sid, rec in db_error_sids.items():
        merged_sids[sid] = dict(rec)
    for sid, rec in log_errors_by_sid.items():
        if sid not in merged_sids:
            merged_sids[sid] = dict(rec)
        elif rec.get("run_id") and not merged_sids[sid].get("run_id"):
            merged_sids[sid]["run_id"] = rec["run_id"]

    early_failures: list[dict[str, Any]] = []
    for sid, rec in merged_sids.items():
        meta = session_meta.get(sid) or {}
        sdir = str(meta.get("directory") or "")
        if _is_internal_tool_free_dir(sdir):
            continue
        tok_val = meta.get("tokens_output")
        if tok_val is not None and tok_val > 0:
            continue
        created_ms = _safe_int(meta.get("created_ms"), 0)
        if created_ms and created_ms < cutoff_24h:
            continue
        dur_sec = meta.get("duration_sec")
        if created_ms:
            end_ms = max(_safe_int(meta.get("updated_ms"), 0), _safe_int(rec.get("ts_ms"), 0))
            dur_sec = max(0.0, (end_ms - created_ms) / 1000.0)
        if dur_sec is not None and dur_sec > WORKER_EARLY_EXIT_MAX_SEC:
            continue
        if rec.get("is_small_title") and (dur_sec is None or dur_sec > WORKER_EARLY_EXIT_MAX_SEC):
            continue
        rec["directory"] = sdir
        rec["workspace_hint"] = str(meta.get("workspace_hint") or "")
        rec["duration_sec"] = round(float(dur_sec), 1) if dur_sec is not None else None
        if not rec.get("model") and meta.get("model"):
            rec["model"] = meta["model"]
        if not rec.get("provider") and meta.get("provider"):
            rec["provider"] = meta["provider"]
        early_failures.append(rec)

    route_by_prov: dict[str, list[dict[str, Any]]] = {}
    for ev in route_events:
        key = ev.get("provider") or ev.get("model") or "unknown"
        route_by_prov.setdefault(key, []).append(ev)

    return early_failures, route_by_prov, healthy_by_scope


def _extract_session_status_error(
    session_conn: sqlite3.Connection | None, session_id: str, redact_text: Callable[[str], str]
) -> tuple[str, str]:
    """Read latest status/error item for one session from journal_items (indexed lookup)."""
    if session_conn is None or not session_id:
        return "", ""
    try:
        rows = session_conn.execute(
            "SELECT payload_json FROM journal_items WHERE session_id=? AND kind='status' "
            "ORDER BY ordinal DESC LIMIT 5",
            (session_id,),
        ).fetchall()
    except sqlite3.Error:
        return "", ""
    for (pj,) in rows:
        if not isinstance(pj, str):
            continue
        try:
            obj = json.loads(pj)
        except ValueError:
            continue
        body = obj.get("body") if isinstance(obj, dict) else None
        if not isinstance(body, dict):
            continue
        tone = str(body.get("tone") or "").lower()
        failure = body.get("failure") if isinstance(body.get("failure"), dict) else {}
        fkind = str(failure.get("kind") or "")
        detail = failure.get("detail") if isinstance(failure.get("detail"), dict) else {}
        parts = [str(body.get("text") or "").strip(), str(detail.get("text") or "").strip()]
        msg = " ".join(p for p in parts if p)
        if tone in ("error", "warning") or fkind or msg:
            return fkind, redact_text(msg)[:240]
    return "", ""


def _load_orca_session_map(
    session_conn: sqlite3.Connection | None, session_ids: Iterable[str]
) -> dict[str, dict[str, Any]]:
    """Load agent_session_records only for explicitly requested session IDs."""
    if session_conn is None:
        return {}
    ids = [s for s in dict.fromkeys(str(x).strip() for x in session_ids if x) if s]
    if not ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    try:
        for i in range(0, len(ids), 100):
            chunk = ids[i : i + 100]
            placeholders = ",".join("?" for _ in chunk)
            rows = session_conn.execute(
                f"SELECT session_id, record_json FROM agent_session_records WHERE session_id IN ({placeholders})",
                chunk,
            ).fetchall()
            for sid, rj in rows:
                try:
                    rec = json.loads(rj) if isinstance(rj, str) else {}
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    out[str(sid)] = rec
    except sqlite3.Error:
        pass
    return out


def _session_native_ids(rec: dict[str, Any]) -> list[str]:
    out: list[str] = []
    chain = rec.get("providerHandleChain")
    if isinstance(chain, list):
        for entry in chain:
            if not isinstance(entry, dict):
                continue
            handle = entry.get("handle")
            if isinstance(handle, dict):
                nid = str(handle.get("nativeId") or "").strip()
                if nid:
                    out.append(nid)
    return out


def _load_bot_name_map(
    profile_conn: sqlite3.Connection | None,
    load_profile_bots: Callable[[sqlite3.Connection], list[dict[str, Any]]],
) -> tuple[dict[str, str], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return (bot_id->name, bot_id->bot, folderWorkspaceId->bot)."""
    id_to_name: dict[str, str] = {}
    id_to_bot: dict[str, dict[str, Any]] = {}
    ws_to_bot: dict[str, dict[str, Any]] = {}
    if profile_conn is None:
        return id_to_name, id_to_bot, ws_to_bot
    try:
        bots = load_profile_bots(profile_conn)
    except Exception:
        bots = []
    for bot in bots:
        if not isinstance(bot, dict):
            continue
        bid = str(bot.get("id") or "").strip()
        name = str(bot.get("name") or bot.get("folder") or bid[:8]).strip()
        if bid:
            id_to_name[bid] = name
            id_to_bot[bid] = bot
        ws = str(bot.get("folderWorkspaceId") or "").strip()
        if ws:
            ws_to_bot[ws] = bot
            ws_to_bot[f"folder:{ws}"] = bot
    return id_to_name, id_to_bot, ws_to_bot


def _load_item_dispatch_index(
    items_conn: sqlite3.Connection | None,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Return (dispatch_id -> latest linked item info, item_uid -> active linked rows)."""
    dispatch_to_item: dict[str, dict[str, Any]] = {}
    item_links_by_uid: dict[str, list[dict[str, Any]]] = {}
    if items_conn is None:
        return dispatch_to_item, item_links_by_uid
    try:
        tables = {r[0] for r in items_conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()}
        if "items" not in tables or "item_links" not in tables:
            return dispatch_to_item, item_links_by_uid
        link_cols = {r[1] for r in items_conn.execute("PRAGMA table_info(item_links)").fetchall()}
        has_active_table = "active_item_links" in tables
        active_pairs: set[tuple[str, str, str]] | None = None
        if has_active_table:
            acols = {r[1] for r in items_conn.execute("PRAGMA table_info(active_item_links)").fetchall()}
            if {"item_uid", "kind", "ref"}.issubset(acols):
                active_pairs = {
                    (str(u or ""), str(k or ""), str(r or ""))
                    for u, k, r in items_conn.execute("SELECT item_uid, kind, ref FROM active_item_links").fetchall()
                }
        where_clauses: list[str] = []
        if "removed_event" in link_cols:
            where_clauses.append("l.removed_event IS NULL")
        where_sql = ("WHERE " + " AND ".join(where_clauses) + " ") if where_clauses else ""
        order_col = "l.added_event DESC" if "added_event" in link_cols else "l.rowid DESC"
        sel_added = "l.added_event" if "added_event" in link_cols else "0"
        rows = items_conn.execute(
            f"SELECT l.item_uid, l.kind, l.ref, {sel_added}, i.number, i.status, i.last_activity_at, i.updated_at "
            f"FROM item_links l JOIN items i ON l.item_uid = i.uid "
            f"{where_sql}ORDER BY {order_col}"
        ).fetchall()
        for uid, kind, ref, added_ev, num, status, laat, uat in rows:
            uid_s = str(uid or "")
            kind_s = str(kind or "")
            ref_s = str(ref or "")
            st_s = str(status or "").strip().lower()
            # Filter out soft-unlinked links for currently active items when active_item_links is present.
            if active_pairs is not None and st_s in IN_PROGRESS_ITEM_STATUSES:
                if (uid_s, kind_s, ref_s) not in active_pairs:
                    continue
            item_links_by_uid.setdefault(uid_s, []).append(
                {"kind": kind_s, "ref": ref_s, "added_event": _safe_int(added_ev, 0)}
            )
            if kind_s == "dispatch" and ref_s:
                dispatch_to_item.setdefault(
                    ref_s,
                    {
                        "uid": uid_s,
                        "number": num,
                        "status": st_s,
                        "last_activity_ms": _parse_ts_ms(laat) or _parse_ts_ms(uat) or 0,
                    },
                )
    except sqlite3.Error:
        pass
    return dispatch_to_item, item_links_by_uid


def _category_labels(lang: str, category: str) -> tuple[str, str]:
    """Return (category_label, hint) for a worker failure category."""
    if category == "quota_exhausted":
        return (
            _tr(lang, "额度耗尽", "Quota exhausted"),
            _tr(
                lang,
                "切换默认模型或充值/等待额度重置后，再重新派发子代理任务",
                "Switch the default model or wait for quota reset before re-dispatching the worker",
            ),
        )
    if category == "auth_failed":
        return (
            _tr(lang, "鉴权失败", "Authentication failed"),
            _tr(
                lang,
                "核对对应 Agent/Provider 的登录态或 API 凭据是否过期后重试",
                "Verify the agent/provider login session or API credential validity before retrying",
            ),
        )
    if category == "model_route_error":
        return (
            _tr(lang, "模型/路由报错", "Model/route error"),
            _tr(
                lang,
                "检查目标 Agent 的默认模型名与 Provider 配置是否有效并切换可用模型",
                "Check the target agent default model/provider configuration and switch to an available model",
            ),
        )
    return (
        _tr(lang, "启动即异常退出", "Early abnormal exit"),
        _tr(
            lang,
            "查看对应子代理会话日志定位启动失败原因后重新派发",
            "Inspect the worker session log for the startup crash cause and re-dispatch",
        ),
    )


def check_worker_and_item_health(
    *,
    orca_support_dir: Path,
    opencode_db_path: Path | None,
    opencode_log_dir: Path | None,
    now_ms: int,
    lang: str,
    active_worktree_paths: set[str],
    enabled_automations: list[dict[str, Any]] | None,
    open_sqlite_ro: Callable[[Path], sqlite3.Connection | None],
    resolve_support_file: Callable[..., Path],
    load_profile_bots: Callable[[sqlite3.Connection], list[dict[str, Any]]],
    is_protected_path: Callable[[str | Path], bool],
    redact_text: Callable[[str], str],
    home: Path | None = None,
) -> tuple[list[dict[str, Any]], list[str], dict[str, list[dict[str, Any]]], dict[str, int]]:
    """Run Capability 1 (early worker failures) and Capability 2 (stale/zombie in_progress items)."""
    findings: list[dict[str, Any]] = []
    details: list[str] = []
    cutoff_24h = now_ms - WORKER_EARLY_FAILURE_WINDOW_MS
    cutoff_72h = now_ms - ROUTE_ERROR_LOOKBACK_WINDOW_MS

    route_errors_by_prov: dict[str, list[dict[str, Any]]] = {}
    healthy_provider_ts: dict[str, int] = {}

    orch_conn: sqlite3.Connection | None = None
    session_conn: sqlite3.Connection | None = None
    items_conn: sqlite3.Connection | None = None
    profile_conn: sqlite3.Connection | None = None

    try:
        # Open all Orca databases inside try: so finally: guarantees every handle closes.
        orch_conn = open_sqlite_ro(resolve_support_file("orchestration.db"))
        session_conn = open_sqlite_ro(resolve_support_file("agent-session-domain.db"))
        items_conn = open_sqlite_ro(resolve_support_file("bot-items.sqlite"))
        profile_conn = open_sqlite_ro(resolve_support_file("profiles", "local-default", "profile-state.db"))

        bot_names, _id_to_bot, _ws_to_bot = _load_bot_name_map(profile_conn, load_profile_bots)
        dispatch_to_item, item_links_by_uid = _load_item_dispatch_index(items_conn)

        # 1. Collect OpenCode early-failure signals (logs + opencode.db).
        oc_early, oc_route_by_prov, oc_healthy_scopes = _collect_opencode_signals(
            opencode_db_path,
            opencode_log_dir,
            now_ms=now_ms,
            open_sqlite_ro=open_sqlite_ro,
            is_protected_path=is_protected_path,
            redact_text=redact_text,
            home=home,
        )
        for prov, evs in oc_route_by_prov.items():
            route_errors_by_prov.setdefault(prov, []).extend(evs)
        for scope, ts in oc_healthy_scopes.items():
            if scope.startswith("prov:"):
                prov = scope[5:]
                healthy_provider_ts[prov] = max(healthy_provider_ts.get(prov, 0), ts)

        # 2. Load recent dispatches + any dispatch linked to currently working items.
        dispatches: dict[str, dict[str, Any]] = {}
        wt_latest_healthy_ms: dict[str, int] = {}
        item_latest_healthy_dispatch_ms: dict[str, int] = {}

        def _row_to_dispatch(row: tuple[Any, ...]) -> dict[str, Any]:
            created_ms = _parse_ts_ms(row[8]) or _parse_ts_ms(row[6]) or 0
            return {
                "id": str(row[0] or ""),
                "task_id": str(row[1] or ""),
                "status": str(row[2] or "").strip().lower(),
                "last_failure": str(row[3] or "").strip(),
                "termination_reason": str(row[4] or "").strip(),
                "session_id": str(row[5] or "").strip(),
                "dispatched_ms": _parse_ts_ms(row[6]) or created_ms,
                "completed_ms": _parse_ts_ms(row[7]),
                "created_ms": created_ms,
                "heartbeat_ms": _parse_ts_ms(row[9]),
                "wd_state": str(row[10] or "").strip().lower(),
                "wd_stage": str(row[11] or "").strip().lower(),
                "wd_last_error": str(row[12] or "").strip(),
                "worktree_id": str(row[13] or "").strip(),
                "wd_updated_ms": _parse_ts_ms(row[14]),
                "start_options": str(row[15] or "") if len(row) > 15 else "",
            }

        if orch_conn is not None:
            try:
                tables = {r[0] for r in orch_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "dispatch_contexts" in tables:
                    has_wd = "worker_dispatches" in tables
                    wd_cols = (
                        {r[1] for r in orch_conn.execute("PRAGMA table_info(worker_dispatches)").fetchall()}
                        if has_wd
                        else set()
                    )
                    if has_wd:
                        sel_start_opts = "wd.start_options" if "start_options" in wd_cols else "''"
                        drows = orch_conn.execute(
                            "SELECT dc.id, dc.task_id, dc.status, dc.last_failure, dc.termination_reason, "
                            "dc.assignee_orca_session_id, dc.dispatched_at, dc.completed_at, dc.created_at, "
                            "dc.last_heartbeat_at, wd.state, wd.stage, wd.last_error, wd.worktree_id, wd.updated_at, "
                            f"{sel_start_opts} "
                            "FROM dispatch_contexts dc LEFT JOIN worker_dispatches wd ON dc.id = wd.dispatch_id "
                            "ORDER BY dc.created_at DESC LIMIT 400"
                        ).fetchall()
                    else:
                        drows = orch_conn.execute(
                            "SELECT id, task_id, status, last_failure, termination_reason, "
                            "assignee_orca_session_id, dispatched_at, completed_at, created_at, "
                            "last_heartbeat_at, '', '', '', '', '', '' "
                            "FROM dispatch_contexts ORDER BY created_at DESC LIMIT 400"
                        ).fetchall()
                    for row in drows:
                        d = _row_to_dispatch(row)
                        if d["id"]:
                            dispatches[d["id"]] = d
            except sqlite3.Error:
                pass

        working_items: list[dict[str, Any]] = []
        if items_conn is not None:
            try:
                itables = {r[0] for r in items_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "items" in itables:
                    irows = items_conn.execute(
                        "SELECT uid, number, owner_bot_id, chat_id, title, status, created_at, updated_at, last_activity_at "
                        "FROM items WHERE lower(status) IN ('working', 'in_progress') ORDER BY last_activity_at DESC"
                    ).fetchall()
                    for uid, num, bot_id, chat_id, title, st, cat, uat, laat in irows:
                        working_items.append(
                            {
                                "uid": str(uid or ""),
                                "number": num,
                                "owner_bot_id": str(bot_id or ""),
                                "chat_id": str(chat_id or ""),
                                "title": str(title or "").strip(),
                                "status": str(st or "").strip().lower(),
                                "created_ms": _parse_ts_ms(cat) or 0,
                                "updated_ms": _parse_ts_ms(uat) or 0,
                                "last_activity_ms": _parse_ts_ms(laat) or _parse_ts_ms(uat) or _parse_ts_ms(cat) or 0,
                            }
                        )
            except sqlite3.Error:
                pass

        # Ensure dispatches linked to working items are loaded even if older than latest 400.
        if orch_conn is not None and working_items:
            missing_dids: list[str] = []
            for it in working_items:
                for lk in item_links_by_uid.get(it["uid"], []):
                    if lk["kind"] == "dispatch" and lk["ref"] and lk["ref"] not in dispatches:
                        missing_dids.append(lk["ref"])
            if missing_dids:
                try:
                    tables = {r[0] for r in orch_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    has_wd = "worker_dispatches" in tables
                    wd_cols = (
                        {r[1] for r in orch_conn.execute("PRAGMA table_info(worker_dispatches)").fetchall()}
                        if has_wd
                        else set()
                    )
                    placeholders = ",".join("?" for _ in missing_dids[:100])
                    if has_wd:
                        sel_start_opts = "wd.start_options" if "start_options" in wd_cols else "''"
                        q = (
                            "SELECT dc.id, dc.task_id, dc.status, dc.last_failure, dc.termination_reason, "
                            "dc.assignee_orca_session_id, dc.dispatched_at, dc.completed_at, dc.created_at, "
                            "dc.last_heartbeat_at, wd.state, wd.stage, wd.last_error, wd.worktree_id, wd.updated_at, "
                            f"{sel_start_opts} "
                            f"FROM dispatch_contexts dc LEFT JOIN worker_dispatches wd ON dc.id = wd.dispatch_id "
                            f"WHERE dc.id IN ({placeholders})"
                        )
                    else:
                        q = (
                            "SELECT id, task_id, status, last_failure, termination_reason, "
                            "assignee_orca_session_id, dispatched_at, completed_at, created_at, "
                            "last_heartbeat_at, '', '', '', '', '', '' "
                            f"FROM dispatch_contexts WHERE id IN ({placeholders})"
                        )
                    for row in orch_conn.execute(q, missing_dids[:100]).fetchall():
                        d = _row_to_dispatch(row)
                        if d["id"]:
                            dispatches[d["id"]] = d
                except sqlite3.Error:
                    pass

        needed_sids = [d["session_id"] for d in dispatches.values() if d.get("session_id")] + [
            it["chat_id"] for it in working_items if it.get("chat_id")
        ]
        session_map = _load_orca_session_map(session_conn, needed_sids)

        # Inspect recent Orca agent_session_records (last 72h) for route error telemetry.
        if session_conn is not None:
            try:
                recent_srows = session_conn.execute(
                    "SELECT session_id, record_json FROM agent_session_records ORDER BY rowid DESC LIMIT 250"
                ).fetchall()
                for sid, rj in recent_srows:
                    try:
                        rec = json.loads(rj) if isinstance(rj, str) else {}
                    except ValueError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    uat = _parse_ts_ms(rec.get("updatedAt")) or _parse_ts_ms(rec.get("createdAt")) or 0
                    if uat < cutoff_72h:
                        continue
                    lt = rec.get("lastTurn") if isinstance(rec.get("lastTurn"), dict) else {}
                    outcome = str(lt.get("outcome") or "").strip().lower()
                    prov = str(rec.get("provider") or "").strip().lower()
                    opts = rec.get("options") if isinstance(rec.get("options"), dict) else {}
                    mod = _normalize_model_spec(opts.get("model"))
                    mod_prov, _ = _split_provider_model(mod)
                    eff_prov = mod_prov or prov
                    if outcome == "success" and eff_prov:
                        healthy_provider_ts[eff_prov] = max(healthy_provider_ts.get(eff_prov, 0), uat)
                    elif outcome in ("failure", "error", "aborted"):
                        fkind, fmsg = _extract_session_status_error(session_conn, str(sid), redact_text)
                        cat = classify_worker_error(fmsg, fkind)
                        if cat and eff_prov:
                            route_errors_by_prov.setdefault(eff_prov, []).append(
                                {
                                    "source": "orca_session",
                                    "ts_ms": uat,
                                    "provider": eff_prov,
                                    "model": mod or eff_prov,
                                    "category": cat,
                                    "error": redact_text(fmsg or fkind)[:220],
                                    "session_id": str(sid),
                                    "run_id": "",
                                }
                            )
            except sqlite3.Error:
                pass

        # Compute healthy dispatch timestamps per worktree / item / workspace path for noise suppression.
        native_to_dispatch: dict[str, dict[str, Any]] = {}
        healthy_ws_name_ts: dict[str, int] = {}
        healthy_ws_exact_names_ts: dict[str, int] = {}
        for did, d in dispatches.items():
            srec = session_map.get(d["session_id"]) or {}
            for nid in _session_native_ids(srec):
                native_to_dispatch[nid] = d
            lt = srec.get("lastTurn") if isinstance(srec.get("lastTurn"), dict) else {}
            lt_state = str(lt.get("state") or "").strip().lower()
            lt_out = str(lt.get("outcome") or "").strip().lower()
            is_terminal_healthy = _dispatch_terminal_healthy(d, lt_out)
            is_failed = _dispatch_is_failed(d, lt_out)
            is_healthy_or_active = is_terminal_healthy or (
                (not is_failed)
                and (
                    (d["status"] in ACTIVE_DISPATCH_STATUSES and (lt_state == "open" or lt_out == "success"))
                    or (d["wd_state"] == "ready" and lt_state == "open")
                )
            )
            if is_healthy_or_active:
                ts_ok = max(d["created_ms"], d["completed_ms"] or 0, _parse_ts_ms(srec.get("updatedAt")) or 0)
                wt = d.get("worktree_id") or ""
                if wt:
                    wt_latest_healthy_ms[wt] = max(wt_latest_healthy_ms.get(wt, 0), ts_ok)
                    wt_paths, wt_names = _worktree_segments(wt)
                    for wp in wt_paths:
                        healthy_ws_name_ts[wp] = max(healthy_ws_name_ts.get(wp, 0), ts_ok)
                    for wn in wt_names:
                        healthy_ws_exact_names_ts[wn] = max(healthy_ws_exact_names_ts.get(wn, 0), ts_ok)
                start_opts = d.get("start_options") or ""
                if start_opts and "name:" in start_opts:
                    m_opt_wt = re.search(r'"worktree"\s*:\s*"name:([^"]+)"', start_opts)
                    if m_opt_wt:
                        wt_name = m_opt_wt.group(1).strip()
                        if wt_name:
                            healthy_ws_exact_names_ts[wt_name] = max(
                                healthy_ws_exact_names_ts.get(wt_name, 0), ts_ok
                            )
                item_info = dispatch_to_item.get(did)
                if item_info:
                    uid = item_info["uid"]
                    item_latest_healthy_dispatch_ms[uid] = max(item_latest_healthy_dispatch_ms.get(uid, 0), ts_ok)

        def _workspace_recovered_after(ws_hint: str, directory: str, fail_ts: int) -> bool:
            if ws_hint:
                norm_hint = ws_hint.rstrip("/")
                if oc_healthy_scopes.get(f"ws:{norm_hint}", 0) > fail_ts:
                    return True
                if healthy_ws_name_ts.get(norm_hint, 0) > fail_ts:
                    return True
                ws_base = Path(norm_hint).name
                if ws_base and ws_base not in {"workspace", "workspaces", "home"}:
                    for k, ts in oc_healthy_scopes.items():
                        if k.startswith("ws:") and Path(k[3:].rstrip("/")).name == ws_base and ts > fail_ts:
                            return True
                    if healthy_ws_exact_names_ts.get(ws_base, 0) > fail_ts:
                        return True
            if directory and not _is_generic_directory(directory, home):
                norm_dir = directory.rstrip("/")
                if oc_healthy_scopes.get(f"dir:{norm_dir}", 0) > fail_ts:
                    return True
                if healthy_ws_name_ts.get(norm_dir, 0) > fail_ts:
                    return True
            return False

        # =====================================================================
        # CAPABILITY 1: Worker Early-Failure / Crash Detection (24h window)
        # =====================================================================
        early_findings: list[dict[str, Any]] = []
        reported_sids: set[str] = set()
        dead_worker_by_item_uid: dict[str, dict[str, Any]] = {}
        dead_worker_by_ws_hint: dict[str, dict[str, Any]] = {}

        # 1a. Orca dispatches failed early on startup (24h).
        for did, d in sorted(dispatches.items(), key=lambda kv: kv[1]["created_ms"], reverse=True):
            ref_ts = d["completed_ms"] or d["wd_updated_ms"] or d["created_ms"]
            if ref_ts < cutoff_24h:
                continue
            srec = session_map.get(d["session_id"]) or {}
            lt = srec.get("lastTurn") if isinstance(srec.get("lastTurn"), dict) else {}
            lt_out = str(lt.get("outcome") or "").strip().lower()

            # Healthy completed/succeeded dispatches with stale retry last_failure are never startup crashes.
            if _dispatch_terminal_healthy(d, lt_out):
                continue
            is_actually_failed = (
                d["status"] in FAILED_DISPATCH_STATUSES
                or d["wd_state"] in FAILED_DISPATCH_STATUSES
                or lt_out in ("failure", "error", "aborted")
            )
            if not is_actually_failed:
                continue

            s_created = _parse_ts_ms(srec.get("createdAt")) or d["created_ms"]
            s_updated = _parse_ts_ms(srec.get("updatedAt")) or ref_ts
            dur_sec = max(0.0, (s_updated - s_created) / 1000.0) if s_created else None

            raw_err = " ".join(p for p in (d["last_failure"], d["wd_last_error"], d["termination_reason"]) if p)
            fkind, status_msg = _extract_session_status_error(session_conn, d["session_id"], redact_text)
            if status_msg:
                raw_err = f"{raw_err} {status_msg}".strip()

            cat = classify_worker_error(raw_err, fkind)
            is_early_exit = dur_sec is None or dur_sec <= WORKER_EARLY_EXIT_MAX_SEC
            opts = srec.get("options") if isinstance(srec.get("options"), dict) else {}
            mod = _normalize_model_spec(opts.get("model"))
            prov = str(srec.get("provider") or "").strip().lower()
            mod_prov, _ = _split_provider_model(mod)
            eff_prov = mod_prov or prov
            err_clean = redact_text(raw_err or fkind or d["status"] or d["wd_state"])[:220]

            # Long-running failures still contribute provider error evidence to Capability 3.
            if cat and eff_prov:
                route_errors_by_prov.setdefault(eff_prov, []).append(
                    {
                        "source": "dispatch",
                        "ts_ms": ref_ts,
                        "provider": eff_prov,
                        "model": mod or eff_prov,
                        "category": cat,
                        "error": err_clean,
                        "session_id": d["session_id"],
                        "run_id": did,
                    }
                )

            effective_cat = cat or "early_exit"
            item_info = dispatch_to_item.get(did)
            if item_info:
                dead_worker_by_item_uid.setdefault(
                    item_info["uid"],
                    {
                        "id": did,
                        "ts_ms": ref_ts,
                        "category": effective_cat,
                        "error": err_clean,
                        "model": mod or eff_prov,
                        "duration_sec": round(dur_sec, 1) if dur_sec is not None else None,
                    },
                )

            # Only emit "failed immediately on startup" when it actually exited within the early window.
            if not is_early_exit:
                continue
            if not cat and dur_sec is None:
                continue

            if item_info:
                if item_info["status"] in SETTLED_ITEM_STATUSES:
                    continue
                if item_latest_healthy_dispatch_ms.get(item_info["uid"], 0) > ref_ts:
                    continue

            wt = d.get("worktree_id") or ""
            if wt and wt_latest_healthy_ms.get(wt, 0) > ref_ts:
                continue

            for nid in _session_native_ids(srec):
                reported_sids.add(nid)
            reported_sids.add(did)

            cat_lbl, hint = _category_labels(lang, effective_cat)
            dur_txt = f"{dur_sec:.0f}s" if dur_sec is not None else "?"
            did_safe = redact_text(did)
            sid_safe = redact_text(d["session_id"] or "-")
            model_txt = redact_text(mod or eff_prov or "unknown")
            item_tag = f" (item #{item_info['number']})" if item_info and item_info.get("number") else ""
            early_findings.append(
                {
                    "id": f"worker-early-failure-{_short_hash('dispatch:' + did)}",
                    "dimension": "runtime_watchdog",
                    "severity": "error" if cat in ("quota_exhausted", "auth_failed", "model_route_error") else "warning",
                    "title": redact_text(
                        _tr(
                            lang,
                            f"子代理 {did_safe}{item_tag} 启动即报错退出（{cat_lbl}）",
                            f"Worker {did_safe}{item_tag} failed immediately on startup ({cat_lbl})",
                        )
                    ),
                    "summary": redact_text(
                        _tr(
                            lang,
                            f"模型 {model_txt} · 存活 {dur_txt} · {err_clean[:120]}",
                            f"Model {model_txt} · lived {dur_txt} · {err_clean[:120]}",
                        )
                    ),
                    "evidence": redact_text(
                        f"dispatch={did_safe}, session={sid_safe}, model={model_txt}, duration={dur_txt}, category={effective_cat}, error={err_clean}"
                    ),
                    "hint": hint,
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )

        # 1b. OpenCode early failures (logs + opencode.db).
        for rec in sorted(oc_early, key=lambda x: _safe_int(x.get("ts_ms"), 0), reverse=True):
            sid = str(rec.get("session_id") or "")
            if not sid or sid in reported_sids:
                continue
            ts_ms = _safe_int(rec.get("ts_ms"), 0)
            linked_dispatch = native_to_dispatch.get(sid)
            item_info = dispatch_to_item.get(linked_dispatch["id"]) if linked_dispatch else None
            ws_hint = str(rec.get("workspace_hint") or "")
            sdir = str(rec.get("directory") or "")

            if ws_hint:
                dead_worker_by_ws_hint.setdefault(ws_hint, rec)
                ws_base = Path(ws_hint).name
                if ws_base:
                    dead_worker_by_ws_hint.setdefault(ws_base, rec)
            if item_info:
                dead_worker_by_item_uid.setdefault(
                    item_info["uid"],
                    {
                        "id": sid,
                        "ts_ms": ts_ms,
                        "category": rec["category"],
                        "error": redact_text(str(rec.get("error") or ""))[:220],
                        "model": rec.get("model") or rec.get("provider") or "opencode",
                        "duration_sec": rec.get("duration_sec"),
                    },
                )
                if item_info["status"] in SETTLED_ITEM_STATUSES:
                    continue
                if item_latest_healthy_dispatch_ms.get(item_info["uid"], 0) > ts_ms:
                    continue

            if linked_dispatch:
                wt = linked_dispatch.get("worktree_id") or ""
                if wt and wt_latest_healthy_ms.get(wt, 0) > ts_ms:
                    continue

            if _workspace_recovered_after(ws_hint, sdir, ts_ms):
                continue

            reported_sids.add(sid)
            cat = str(rec["category"])
            cat_lbl, hint = _category_labels(lang, cat)
            dur_val = rec.get("duration_sec")
            dur_txt = f"{dur_val:.0f}s" if isinstance(dur_val, (int, float)) else "?"
            model_txt = redact_text(str(rec.get("model") or rec.get("provider") or "opencode"))
            err_txt = redact_text(str(rec.get("error") or cat))[:220]
            sid_safe = redact_text(sid)
            run_tag = f"run={redact_text(str(rec['run_id']))}, " if rec.get("run_id") else ""
            item_tag = f" (item #{item_info['number']})" if item_info and item_info.get("number") else ""
            early_findings.append(
                {
                    "id": f"worker-early-failure-{_short_hash('opencode:' + sid)}",
                    "dimension": "runtime_watchdog",
                    "severity": "error" if cat in ("quota_exhausted", "auth_failed", "model_route_error") else "warning",
                    "title": redact_text(
                        _tr(
                            lang,
                            f"OpenCode 子代理 {sid_safe[:16]}{item_tag} 启动即报错退出（{cat_lbl}）",
                            f"OpenCode worker {sid_safe[:16]}{item_tag} failed on startup ({cat_lbl})",
                        )
                    ),
                    "summary": redact_text(
                        _tr(
                            lang,
                            f"模型 {model_txt} · 存活 {dur_txt} · {err_txt[:120]}",
                            f"Model {model_txt} · lived {dur_txt} · {err_txt[:120]}",
                        )
                    ),
                    "evidence": redact_text(
                        f"{run_tag}session={sid_safe}, model={model_txt}, duration={dur_txt}, category={cat}, error={err_txt}"
                    ),
                    "hint": hint,
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )

        findings.extend(early_findings[:MAX_FINDINGS_PER_CATEGORY])
        if early_findings:
            details.append(
                _tr(
                    lang,
                    f"子代理早死检测：24h 内检出 {len(early_findings)} 项未恢复的启动报错退出",
                    f"Worker early-failure check: {len(early_findings)} unresolved startup crash(es) in 24h",
                )
            )

        # =====================================================================
        # CAPABILITY 2: Stale / Zombie in_progress (working) Item Detection
        # =====================================================================
        enabled_auto_ids = {
            str(a.get("id") or "")
            for a in (enabled_automations or [])
            if isinstance(a, dict) and a.get("enabled") and a.get("id")
        }
        active_wt_norm = {str(p).rstrip("/") for p in active_worktree_paths if p}
        active_wt_names = {Path(p).name for p in active_wt_norm if Path(p).name}

        item_event_ws_hints: dict[str, str] = {}
        item_latest_event_ms: dict[str, int] = {}
        if items_conn is not None and working_items:
            try:
                itables = {r[0] for r in items_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "item_events" in itables:
                    for it in working_items:
                        erows = items_conn.execute(
                            "SELECT created_at, data FROM item_events WHERE item_uid=? ORDER BY id DESC LIMIT 6",
                            (it["uid"],),
                        ).fetchall()
                        for ev_ts, ev_data in erows:
                            ts_m = _parse_ts_ms(ev_ts) or 0
                            if ts_m > item_latest_event_ms.get(it["uid"], 0):
                                item_latest_event_ms[it["uid"]] = ts_m
                            if it["uid"] not in item_event_ws_hints and isinstance(ev_data, str):
                                hint = _extract_workspace_hint(ev_data)
                                if hint:
                                    item_event_ws_hints[it["uid"]] = hint
                                else:
                                    m_ws = re.search(r"(?:~/\.orca/workspace/|workspace\s+)([A-Za-z0-9._-]{3,80})", ev_data)
                                    if m_ws:
                                        item_event_ws_hints[it["uid"]] = m_ws.group(1)
            except sqlite3.Error:
                pass

        covered_dispatch_ids: set[str] = set()
        legacy_stale_items: list[dict[str, Any]] = []
        recent_item_findings: list[dict[str, Any]] = []

        for it in working_items:
            uid = it["uid"]
            num = it["number"]
            bot_label = redact_text(bot_names.get(it["owner_bot_id"], it["owner_bot_id"][:8] or "bot"))
            title_clean = redact_text(it["title"])[:80]
            links = item_links_by_uid.get(uid, [])
            linked_dids = [lk["ref"] for lk in links if lk["kind"] == "dispatch" and lk["ref"]]
            linked_aids = [lk["ref"] for lk in links if lk["kind"] == "automation" and lk["ref"]]
            covered_dispatch_ids.update(linked_dids)

            last_item_ms = max(it["last_activity_ms"], it["updated_ms"], item_latest_event_ms.get(uid, 0))
            item_silence_ms = max(0, now_ms - last_item_ms)

            has_live_worker = False
            latest_worker_activity_ms = 0
            dead_worker_info: dict[str, Any] | None = None
            has_newer_healthy_worker = False

            linked_dispatch_objs = [dispatches[d_id] for d_id in linked_dids if d_id in dispatches]
            linked_dispatch_objs.sort(key=lambda x: x["created_ms"], reverse=True)

            for idx, d in enumerate(linked_dispatch_objs):
                srec = session_map.get(d["session_id"]) or {}
                lt = srec.get("lastTurn") if isinstance(srec.get("lastTurn"), dict) else {}
                lt_state = str(lt.get("state") or "").strip().lower()
                lt_out = str(lt.get("outcome") or "").strip().lower()
                s_upd = _parse_ts_ms(srec.get("updatedAt")) or 0
                d_act = max(d["created_ms"], d["heartbeat_ms"] or 0, d["wd_updated_ms"] or 0, d["completed_ms"] or 0, s_upd)
                latest_worker_activity_ms = max(latest_worker_activity_ms, d_act)

                d_terminal_healthy = _dispatch_terminal_healthy(d, lt_out)
                d_failed = _dispatch_is_failed(d, lt_out)

                if idx == 0 and d_terminal_healthy:
                    has_newer_healthy_worker = True

                wt = d.get("worktree_id") or ""
                wt_active_now = False
                if wt and not d_failed:
                    for p in active_wt_norm:
                        if _worktree_matches(wt, full_path=p):
                            wt_active_now = True
                            break
                    if not wt_active_now:
                        for nm in active_wt_names:
                            if _worktree_matches(wt, name=nm):
                                wt_active_now = True
                                break

                if not d_failed and (
                    lt_state == "open"
                    or (d["status"] in ACTIVE_DISPATCH_STATUSES and (now_ms - d_act) < ITEM_SILENT_STALE_MS)
                    or (wt_active_now and d["status"] in ACTIVE_DISPATCH_STATUSES)
                ):
                    has_live_worker = True
                    if idx == 0:
                        has_newer_healthy_worker = True
                    break

                if idx == 0 and d_failed:
                    fkind, status_msg = _extract_session_status_error(session_conn, d["session_id"], redact_text)
                    raw_err = " ".join(p for p in (d["last_failure"], d["wd_last_error"], status_msg, d["termination_reason"]) if p)
                    dead_worker_info = {
                        "id": d["id"],
                        "ts_ms": d["completed_ms"] or d["wd_updated_ms"] or s_upd or d["created_ms"],
                        "category": classify_worker_error(raw_err, fkind) or "early_exit",
                        "error": redact_text(raw_err or d["status"] or d["wd_state"])[:200],
                    }

            # Fallback dead-worker lookup only when no newer healthy/completed worker superseded it.
            if dead_worker_info is None and not has_live_worker and not has_newer_healthy_worker:
                if uid in dead_worker_by_item_uid:
                    cand = dead_worker_by_item_uid[uid]
                    cand_ts = _safe_int(cand.get("ts_ms"), 0)
                    if (
                        item_latest_healthy_dispatch_ms.get(uid, 0) <= cand_ts
                        and cand_ts >= last_item_ms - 60_000
                    ):
                        dead_worker_info = cand
                elif uid in item_event_ws_hints:
                    ws_key = item_event_ws_hints[uid]
                    cand = dead_worker_by_ws_hint.get(ws_key) or dead_worker_by_ws_hint.get(Path(ws_key).name)
                    if cand:
                        cand_ts = _safe_int(cand.get("ts_ms"), 0)
                        if (
                            not _workspace_recovered_after(ws_key, "", cand_ts)
                            and item_latest_healthy_dispatch_ms.get(uid, 0) <= cand_ts
                            and cand_ts >= it["created_ms"] - 60_000
                            and last_item_ms <= cand_ts + 60_000
                        ):
                            dead_worker_info = {
                                "id": cand["session_id"],
                                "ts_ms": cand_ts,
                                "category": cand["category"],
                                "error": redact_text(str(cand.get("error") or ""))[:200],
                            }

            if has_live_worker:
                continue

            chat_rec = session_map.get(it["chat_id"]) or {}
            chat_lt = chat_rec.get("lastTurn") if isinstance(chat_rec.get("lastTurn"), dict) else {}
            chat_open = str(chat_lt.get("state") or "").strip().lower() == "open" and str(chat_lt.get("outcome") or "").lower() not in ("failure", "error")
            chat_upd = _parse_ts_ms(chat_rec.get("updatedAt")) or 0

            # Case A: Associated worker died/errored while item remains working past grace period.
            if dead_worker_info is not None:
                dead_ts = _safe_int(dead_worker_info.get("ts_ms"), 0)
                dead_age_ms = max(0, now_ms - dead_ts)
                if item_silence_ms >= ITEM_DEAD_WORKER_GRACE_MS and dead_age_ms >= ITEM_DEAD_WORKER_GRACE_MS:
                    if last_item_ms <= dead_ts + 60_000:
                        mins = int(item_silence_ms / 60_000)
                        age_txt = f"{mins / 60:.1f}h" if mins >= 90 else f"{mins}m"
                        cat_lbl, hint = _category_labels(lang, str(dead_worker_info.get("category") or "early_exit"))
                        err_disp = redact_text(str(dead_worker_info.get("error") or ""))[:200]
                        worker_disp = redact_text(str(dead_worker_info.get("id") or "-"))
                        recent_item_findings.append(
                            {
                                "id": f"item-dead-worker-{num}",
                                "dimension": "runtime_watchdog",
                                "severity": "error",
                                "title": redact_text(
                                    _tr(
                                        lang,
                                        f"任务 #{num} 关联子代理已报错退出，但状态仍挂 working（静默 {age_txt}）",
                                        f"Item #{num} worker exited with error while item remains working ({age_txt} silent)",
                                    )
                                ),
                                "summary": redact_text(
                                    _tr(
                                        lang,
                                        f"{bot_label} · 「{title_clean}」 · {cat_lbl}: {err_disp[:100]}",
                                        f"{bot_label} · \"{title_clean}\" · {cat_lbl}: {err_disp[:100]}",
                                    )
                                ),
                                "evidence": redact_text(
                                    f"item=#{num}, bot={bot_label}, status={it['status']}, silent={age_txt}, worker={worker_disp}, error={err_disp}"
                                ),
                                "hint": hint,
                                "fixable": False,
                                "fixAction": None,
                                "fixLabel": None,
                            }
                        )
                        continue

            # Automation-only tracking items with enabled automations do not trigger silent-stall warnings.
            if not linked_dids and linked_aids and any(aid in enabled_auto_ids for aid in linked_aids):
                continue

            if chat_open:
                continue
            effective_last_ms = max(last_item_ms, latest_worker_activity_ms)
            if chat_upd > 0 and (now_ms - chat_upd) < ITEM_SILENT_STALE_MS and str(chat_lt.get("outcome") or "").lower() not in ("failure", "error"):
                effective_last_ms = max(effective_last_ms, chat_upd)

            ws_hint = item_event_ws_hints.get(uid, "")
            if ws_hint:
                ws_base = Path(ws_hint).name
                if ws_hint.rstrip("/") in active_wt_norm or (ws_base and ws_base in active_wt_names):
                    continue

            effective_silence_ms = max(0, now_ms - effective_last_ms)
            if effective_silence_ms < ITEM_SILENT_STALE_MS:
                continue

            hours = effective_silence_ms / 3_600_000.0
            if effective_silence_ms >= ITEM_LEGACY_STALE_MS:
                legacy_stale_items.append({"number": num, "bot": bot_label, "hours": round(hours, 1), "title": title_clean})
                continue

            recent_item_findings.append(
                {
                    "id": f"item-stale-in-progress-{num}",
                    "dimension": "runtime_watchdog",
                    "severity": "warning",
                    "title": redact_text(
                        _tr(
                            lang,
                            f"任务 #{num} 挂在 working 超过 {hours:.1f}h 无进展（疑似静默挂死）",
                            f"Item #{num} stuck in working for {hours:.1f}h with no activity",
                        )
                    ),
                    "summary": redact_text(
                        _tr(
                            lang,
                            f"{bot_label} · 「{title_clean}」 · 无活跃子代理或近期会话输出",
                            f"{bot_label} · \"{title_clean}\" · no active worker or recent session activity",
                        )
                    ),
                    "evidence": redact_text(
                        f"item=#{num}, bot={bot_label}, status={it['status']}, silent={hours:.1f}h, linkedDispatches={len(linked_dids)}"
                    ),
                    "hint": _tr(
                        lang,
                        "核实该任务是否已中断或等待外部回复；若仍在等待请改为 waiting，已完工请结单，卡死请重启子代理",
                        "Verify if this item stalled or awaits external input; move to waiting, close if done, or restart the worker",
                    ),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )

        findings.extend(recent_item_findings[:MAX_FINDINGS_PER_CATEGORY])
        if legacy_stale_items:
            top_desc = redact_text(
                ", ".join(f"#{x['number']}({x['bot']} {x['hours']:.0f}h)" for x in legacy_stale_items[:5])
            )
            more = f" +{len(legacy_stale_items) - 5}" if len(legacy_stale_items) > 5 else ""
            findings.append(
                {
                    "id": "item-legacy-stale-summary",
                    "dimension": "runtime_watchdog",
                    "severity": "warning",
                    "title": _tr(
                        lang,
                        f"{len(legacy_stale_items)} 个历史任务停留在 working 超过 72h 未清理",
                        f"{len(legacy_stale_items)} legacy item(s) left in working for over 72h",
                    ),
                    "summary": f"{top_desc}{more}",
                    "evidence": _tr(
                        lang,
                        f"超过 72h 无活动的陈旧 working 任务：{top_desc}{more}（已聚合防刷屏）",
                        f"Legacy working items silent >=72h: {top_desc}{more} (aggregated to prevent alert fatigue)",
                    ),
                    "hint": _tr(
                        lang,
                        "按需复核这些历史单据，已完成的请关闭，暂缓的请改为 waiting",
                        "Review these legacy items and mark them done, canceled, or waiting as appropriate",
                    ),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )

        # Orphan active dispatches (not linked to any working item) stalled past threshold.
        orphan_dispatch_findings: list[dict[str, Any]] = []
        for did, d in sorted(dispatches.items(), key=lambda kv: kv[1]["created_ms"], reverse=True):
            if did in covered_dispatch_ids:
                continue
            if d["status"] not in ("dispatched", "running", "working"):
                continue
            if d["created_ms"] < cutoff_72h:
                continue
            srec = session_map.get(d["session_id"]) or {}
            lt = srec.get("lastTurn") if isinstance(srec.get("lastTurn"), dict) else {}
            lt_state = str(lt.get("state") or "").strip().lower()
            lt_out = str(lt.get("outcome") or "").strip().lower()
            if lt_state == "open":
                continue
            last_act = max(d["created_ms"], d["heartbeat_ms"] or 0, d["wd_updated_ms"] or 0, _parse_ts_ms(srec.get("updatedAt")) or 0)
            age_ms = max(0, now_ms - last_act)
            did_safe = redact_text(did)
            if lt_out in ("failure", "error", "aborted") and age_ms >= ITEM_DEAD_WORKER_GRACE_MS:
                hours = age_ms / 3_600_000.0
                orphan_dispatch_findings.append(
                    {
                        "id": f"dispatch-stale-{_short_hash(did)}",
                        "dimension": "runtime_watchdog",
                        "severity": "error",
                        "title": _tr(
                            lang,
                            f"派单 {did_safe} 关联会话已失败退出但仍挂 {d['status']}",
                            f"Dispatch {did_safe} remains {d['status']} after session failed",
                        ),
                        "evidence": redact_text(
                            f"dispatch={did_safe}, status={d['status']}, sessionOutcome={lt_out}, silent={hours:.1f}h"
                        ),
                        "hint": _tr(
                            lang,
                            "核实该派单状态并回收或重新派发子代理",
                            "Inspect the dispatch status and reclaim or re-dispatch the worker",
                        ),
                        "fixable": False,
                        "fixAction": None,
                        "fixLabel": None,
                    }
                )
            elif age_ms >= DISPATCH_STALE_MS:
                wt = d.get("worktree_id") or ""
                if wt and any(_worktree_matches(wt, full_path=p) for p in active_wt_norm):
                    continue
                hours = age_ms / 3_600_000.0
                orphan_dispatch_findings.append(
                    {
                        "id": f"dispatch-stale-{_short_hash(did)}",
                        "dimension": "runtime_watchdog",
                        "severity": "warning",
                        "title": _tr(
                            lang,
                            f"派单 {did_safe} 停滞于 {d['status']} 超过 {hours:.1f}h 无活动",
                            f"Dispatch {did_safe} stalled in {d['status']} for {hours:.1f}h",
                        ),
                        "evidence": redact_text(
                            f"dispatch={did_safe}, status={d['status']}, wdState={d['wd_state'] or '-'}, silent={hours:.1f}h"
                        ),
                        "hint": _tr(
                            lang,
                            "检查对应 worker 是否已结束但未发送 worker_done 回执",
                            "Check whether the worker exited without sending worker_done",
                        ),
                        "fixable": False,
                        "fixAction": None,
                        "fixLabel": None,
                    }
                )
        findings.extend(orphan_dispatch_findings[:MAX_FINDINGS_PER_CATEGORY])

        if recent_item_findings or legacy_stale_items or orphan_dispatch_findings:
            details.append(
                _tr(
                    lang,
                    f"进行中任务巡检：{len(working_items)} 个 working 任务中检出 {len(recent_item_findings)} 项近期异常、{len(legacy_stale_items)} 项陈旧单据、{len(orphan_dispatch_findings)} 项停滞派单",
                    f"In-progress scan: {len(recent_item_findings)} recent stale/dead item(s), {len(legacy_stale_items)} legacy item(s), {len(orphan_dispatch_findings)} stalled dispatch(es) across {len(working_items)} working items",
                )
            )
    finally:
        for conn in (orch_conn, session_conn, items_conn, profile_conn):
            if conn is not None:
                conn.close()

    return findings, details, route_errors_by_prov, healthy_provider_ts


def _read_quota_ledger(
    ledger_path: Path | None,
    *,
    is_protected_path: Callable[[str | Path], bool],
    home: Path | None = None,
) -> list[dict[str, Any]]:
    """Read optional external quota ledger JSON (ORCA_DOCTOR_QUOTA_LEDGER) safely with size/symlink guards."""
    if ledger_path is None or not _is_safe_regular_file(
        ledger_path, is_protected_path, home=home, max_bytes=MAX_CONFIG_FILE_BYTES
    ):
        return []
    try:
        obj = json.loads(ledger_path.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, ValueError):
        return []
    if not isinstance(obj, dict):
        return []
    bots = obj.get("bots")
    if not isinstance(bots, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in bots:
        if not isinstance(entry, dict):
            continue
        rem_raw = entry.get("remaining_pct")
        stop_raw = entry.get("stop_threshold_pct")
        try:
            rem = float(rem_raw) if rem_raw is not None and not isinstance(rem_raw, bool) else None
        except (TypeError, ValueError):
            rem = None
        try:
            stop = float(stop_raw) if stop_raw is not None and not isinstance(stop_raw, bool) else None
        except (TypeError, ValueError):
            stop = None
        out.append(
            {
                "id": str(entry.get("id") or "").strip(),
                "name": str(entry.get("name") or "").strip(),
                "engine": str(entry.get("engine") or entry.get("agent") or "").strip().lower(),
                "model": _normalize_model_spec(entry.get("model")),
                "enabled": entry.get("enabled") if isinstance(entry.get("enabled"), bool) else True,
                "remaining_pct": rem,
                "stop_threshold_pct": stop,
            }
        )
    return out


def check_model_route_health(
    *,
    opencode_config_dir: Path | None,
    quota_ledger_path: Path | None,
    enabled_automations: list[dict[str, Any]],
    recent_route_errors: dict[str, list[dict[str, Any]]],
    healthy_provider_ts: dict[str, int],
    now_ms: int,
    lang: str,
    open_sqlite_ro: Callable[[Path], sqlite3.Connection | None],
    resolve_support_file: Callable[..., Path],
    load_profile_bots: Callable[[sqlite3.Connection], list[dict[str, Any]]],
    read_launch_model: Callable[[dict[str, Any]], str],
    is_protected_path: Callable[[str | Path], bool],
    redact_text: Callable[[str], str],
    home: Path | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Run Capability 3: Default model & quota route health check (observed errors + optional quota ledger)."""
    findings: list[dict[str, Any]] = []
    details: list[str] = []

    default_configs = read_opencode_default_models(
        opencode_config_dir, is_protected_path=is_protected_path, home=home
    )
    opencode_global_model = next((c["model"] for c in default_configs if c["field"] == "model"), "")

    profile_conn: sqlite3.Connection | None = None
    active_bots: list[dict[str, Any]] = []
    ws_to_bot: dict[str, dict[str, Any]] = {}
    try:
        profile_conn = open_sqlite_ro(resolve_support_file("profiles", "local-default", "profile-state.db"))
        if profile_conn is not None:
            for bot in load_profile_bots(profile_conn):
                if not isinstance(bot, dict):
                    continue
                ws = str(bot.get("folderWorkspaceId") or "").strip()
                if ws:
                    ws_to_bot[ws] = bot
                    ws_to_bot[f"folder:{ws}"] = bot
                if not bot.get("paused"):
                    active_bots.append(bot)
    except Exception:
        pass
    finally:
        if profile_conn is not None:
            profile_conn.close()

    targets: list[dict[str, Any]] = []
    for cfg in default_configs:
        src_safe = redact_text(cfg["source"])
        fld_safe = redact_text(cfg["field"])
        targets.append(
            {
                "kind": "default_config",
                "label": f"{src_safe} ({fld_safe})",
                "agent": cfg["agent"],
                "model": cfg["model"],
                "bot_name": "",
                "bot_folder": "",
            }
        )
    for bot in active_bots:
        bname = str(bot.get("name") or bot.get("folder") or _safe_id_prefix(bot)).strip()
        bfolder = str(bot.get("folder") or "").strip()
        bagent = str(bot.get("agent") or "").strip().lower()
        bmodel = _normalize_model_spec(read_launch_model(bot))
        if not bmodel and bagent == "opencode" and opencode_global_model:
            bmodel = opencode_global_model
        targets.append(
            {
                "kind": "bot",
                "label": redact_text(f"Bot:{bname}"),
                "agent": bagent,
                "model": bmodel,
                "bot_name": bname,
                "bot_folder": bfolder,
            }
        )
    for auto in enabled_automations:
        if not isinstance(auto, dict) or not auto.get("enabled"):
            continue
        aname = redact_text(str(auto.get("name") or _safe_id_prefix(auto)).strip())
        aagent = str(auto.get("agentId") or "").strip().lower()
        amodel = _normalize_model_spec(auto.get("model"))
        owner_bot = ws_to_bot.get(str(auto.get("workspaceId") or "").strip())
        if not amodel and owner_bot is not None:
            if str(owner_bot.get("agent") or "").strip().lower() == aagent:
                amodel = _normalize_model_spec(read_launch_model(owner_bot))
        if not amodel and aagent == "opencode" and opencode_global_model:
            amodel = opencode_global_model
        targets.append(
            {
                "kind": "automation",
                "label": _tr(lang, f"自动化「{aname}」", f"Automation \"{aname}\""),
                "agent": aagent,
                "model": amodel,
                "bot_name": str(owner_bot.get("name") or "").strip() if owner_bot else "",
                "bot_folder": str(owner_bot.get("folder") or "").strip() if owner_bot else "",
            }
        )

    # =========================================================================
    # 3a. Cross-check observed 72h fatal errors against current active targets
    # =========================================================================
    cutoff_72h = now_ms - ROUTE_ERROR_LOOKBACK_WINDOW_MS
    broken_routes: dict[str, dict[str, Any]] = {}
    for prov_key, events in recent_route_errors.items():
        valid = [
            e
            for e in events
            if _safe_int(e.get("ts_ms"), 0) >= cutoff_72h
            and e.get("category") in ("quota_exhausted", "auth_failed", "model_route_error")
        ]
        if not valid:
            continue
        valid.sort(key=lambda e: _safe_int(e.get("ts_ms"), 0), reverse=True)
        latest = valid[0]
        prov = str(latest.get("provider") or prov_key).strip().lower()
        cat = str(latest["category"])
        latest_ts = _safe_int(latest.get("ts_ms"), 0)
        if healthy_provider_ts.get(prov, 0) > latest_ts:
            continue
        broken_routes[prov] = {
            "provider": prov,
            "model": _normalize_model_spec(latest.get("model")) or prov,
            "category": cat,
            "count": len(valid),
            "latest_ts": latest_ts,
            "error": redact_text(str(latest.get("error") or cat))[:200],
        }

    for prov, binfo in sorted(broken_routes.items()):
        cat = binfo["category"]
        match_prov_only = cat in ("quota_exhausted", "auth_failed")
        hit_defaults: list[str] = []
        hit_bots: list[str] = []
        hit_autos: list[str] = []
        for t in targets:
            matched = _model_matches_target(
                t["model"], prov, binfo["model"], match_provider_only=match_prov_only
            ) or (match_prov_only and not t["model"] and t["agent"] == prov)
            if not matched:
                continue
            if t["kind"] == "default_config":
                hit_defaults.append(redact_text(f"{t['label']} -> {t['model']}"))
            elif t["kind"] == "bot":
                hit_bots.append(redact_text(f"{t['bot_name']} ({t['model'] or t['agent']})"))
            elif t["kind"] == "automation":
                hit_autos.append(redact_text(t["label"]))

        if not (hit_defaults or hit_bots or hit_autos):
            continue

        cat_lbl, _ = _category_labels(lang, cat)
        affected_parts: list[str] = []
        if hit_defaults:
            affected_parts.append(_tr(lang, f"默认配置: {', '.join(hit_defaults[:3])}", f"Defaults: {', '.join(hit_defaults[:3])}"))
        if hit_bots:
            affected_parts.append(f"Bots: {', '.join(hit_bots[:4])}" + (f" +{len(hit_bots) - 4}" if len(hit_bots) > 4 else ""))
        if hit_autos:
            affected_parts.append(
                _tr(lang, f"启用自动化 {len(hit_autos)} 条（如 {hit_autos[0]}）", f"{len(hit_autos)} enabled automation(s) (e.g. {hit_autos[0]})")
            )
        affected_text = redact_text(" · ".join(affected_parts))
        model_disp = redact_text(binfo["model"])
        prov_disp = redact_text(prov)
        sev = "error" if (hit_defaults or cat in ("quota_exhausted", "auth_failed")) else "warning"
        findings.append(
            {
                "id": f"model-route-unhealthy-{_short_hash(prov + ':' + cat)}",
                "dimension": "automation_health",
                "severity": sev,
                "title": redact_text(
                    _tr(
                        lang,
                        f"模型路由仍指向近期故障池 {model_disp}（{cat_lbl}）",
                        f"Active model route still points to failing {model_disp} ({cat_lbl})",
                    )
                ),
                "summary": affected_text[:180],
                "evidence": redact_text(
                    _tr(
                        lang,
                        f"近 72h 实测 {binfo['count']} 次 {cat} 报错（{binfo['error']}）；当前仍命中：{affected_text}",
                        f"{binfo['count']} observed {cat} error(s) in 72h ({binfo['error']}); still referenced by: {affected_text}",
                    )
                ),
                "hint": redact_text(
                    _tr(
                        lang,
                        f"立即将默认模型配置或受影响 Bot/自动化切换至健康模型池（避开 {prov_disp}）",
                        f"Switch the default model config and affected bots/automations away from {prov_disp} to a healthy model pool",
                    )
                ),
                "fixable": False,
                "fixAction": None,
                "fixLabel": None,
            }
        )
        details.append(
            redact_text(
                _tr(
                    lang,
                    f"路由交叉校验命中：{model_disp} ({cat_lbl}) -> {affected_text}",
                    f"Route cross-check hit: {model_disp} ({cat_lbl}) -> {affected_text}",
                )
            )
        )

    # =========================================================================
    # 3b. Optional external quota ledger check (ORCA_DOCTOR_QUOTA_LEDGER)
    # =========================================================================
    ledger_bots = _read_quota_ledger(quota_ledger_path, is_protected_path=is_protected_path, home=home)
    if ledger_bots:
        # Track provider-level and engine-level health separately to prevent multi-provider engines from false-alarming.
        prov_has_healthy: dict[str, bool] = {}
        engine_has_healthy: dict[str, bool] = {}
        for lb in ledger_bots:
            lp, _ = _split_provider_model(lb["model"])
            eng = lb["engine"]
            rem = lb["remaining_pct"]
            stop = lb["stop_threshold_pct"]
            hit_stop = (rem is not None and stop is not None and rem <= stop) or (rem is not None and rem <= 0.0)
            is_healthy_entry = bool(lb["enabled"]) and not hit_stop
            if lp:
                if is_healthy_entry:
                    prov_has_healthy[lp] = True
                else:
                    prov_has_healthy.setdefault(lp, False)
            if eng:
                if is_healthy_entry:
                    engine_has_healthy[eng] = True
                else:
                    engine_has_healthy.setdefault(eng, False)

        ledger_hits: dict[str, dict[str, Any]] = {}
        for lb in ledger_bots:
            rem = lb["remaining_pct"]
            stop = lb["stop_threshold_pct"]
            is_disabled = lb["enabled"] is False
            is_stop = (rem is not None and stop is not None and rem <= stop) or (rem is not None and rem <= 0.0)
            if not (is_disabled or is_stop):
                continue

            reason = "disabled" if is_disabled else "stop_threshold"
            l_prov, _l_mod = _split_provider_model(lb["model"])
            l_engine = lb["engine"]
            l_name = lb["name"]
            l_id_short = lb["id"].split(":", 1)[-1] if ":" in lb["id"] else lb["id"]
            pool_key = lb["model"] or l_engine or l_name
            match_prov_only = bool(l_prov) and not prov_has_healthy.get(l_prov, False)

            hit_targets: list[str] = []
            for t in targets:
                if t["kind"] == "default_config":
                    if _model_matches_target(t["model"], l_prov, lb["model"], match_provider_only=match_prov_only):
                        hit_targets.append(redact_text(f"{t['label']} -> {t['model']}"))
                elif t["kind"] == "automation":
                    model_hit = bool(t["model"]) and _model_matches_target(
                        t["model"], l_prov, lb["model"], match_provider_only=match_prov_only
                    )
                    # Only fall back to owner-bot / engine matching when automation has no explicit resolved model.
                    bot_hit = (not t["model"]) and bool(t["bot_name"]) and t["bot_name"] in {l_name, l_id_short}
                    engine_hit = (
                        not t["model"]
                        and not l_prov
                        and bool(l_engine)
                        and t["agent"] == l_engine
                        and not engine_has_healthy.get(l_engine, False)
                    )
                    if model_hit or bot_hit or engine_hit:
                        hit_targets.append(redact_text(t["label"]))
                elif t["kind"] == "bot" and is_stop:
                    model_hit = bool(t["model"]) and _model_matches_target(
                        t["model"], l_prov, lb["model"], match_provider_only=match_prov_only
                    )
                    bot_hit = (not t["model"]) and (
                        t["bot_name"] in {l_name, l_id_short}
                        or (bool(t["bot_folder"]) and t["bot_folder"] in {l_name, l_id_short})
                    )
                    if model_hit or bot_hit:
                        hit_targets.append(redact_text(t["label"]))

            if not hit_targets:
                continue

            gkey = f"{reason}:{pool_key.lower()}"
            grp = ledger_hits.setdefault(
                gkey,
                {
                    "reason": reason,
                    "pool": pool_key,
                    "engine": l_engine,
                    "remaining_pct": rem,
                    "stop_threshold_pct": stop,
                    "ledger_names": [],
                    "targets": [],
                },
            )
            if l_name and l_name not in grp["ledger_names"]:
                grp["ledger_names"].append(l_name)
            for ht in hit_targets:
                if ht not in grp["targets"]:
                    grp["targets"].append(ht)

        for gkey, grp in sorted(ledger_hits.items()):
            reason = grp["reason"]
            pool_disp = redact_text(grp["pool"])
            t_list = grp["targets"]
            t_preview = redact_text(
                ", ".join(t_list[:4]) + (f" +{len(t_list) - 4}" if len(t_list) > 4 else "")
            )
            if reason == "disabled":
                title = redact_text(
                    _tr(
                        lang,
                        f"默认配置/自动化仍指向额度账本已停用池 {pool_disp}",
                        f"Default config/automation routes to ledger-disabled pool {pool_disp}",
                    )
                )
                cond_txt = _tr(lang, "账本状态 enabled=false（已停用）", "ledger enabled=false (disabled)")
                sev = "error"
            else:
                rem_s = f"{grp['remaining_pct']:.1f}%" if grp["remaining_pct"] is not None else "?"
                stop_s = f"{grp['stop_threshold_pct']:.1f}%" if grp["stop_threshold_pct"] is not None else "0%"
                title = redact_text(
                    _tr(
                        lang,
                        f"额度池 {pool_disp} 已触达急停线（剩余 {rem_s} ≤ {stop_s}），仍有活跃路由指向",
                        f"Quota pool {pool_disp} breached stop threshold ({rem_s} <= {stop_s}) with active routes",
                    )
                )
                cond_txt = _tr(
                    lang,
                    f"remaining_pct={rem_s} <= stop_threshold_pct={stop_s}",
                    f"remaining_pct={rem_s} <= stop_threshold_pct={stop_s}",
                )
                sev = "error" if (grp["remaining_pct"] is not None and grp["remaining_pct"] <= 0.0) else "warning"
            findings.append(
                {
                    "id": f"quota-ledger-route-{_short_hash(gkey)}",
                    "dimension": "automation_health",
                    "severity": sev,
                    "title": title,
                    "summary": redact_text(
                        _tr(
                            lang,
                            f"{cond_txt} · 命中 {len(t_list)} 处：{t_preview}",
                            f"{cond_txt} · {len(t_list)} route(s): {t_preview}",
                        )
                    ),
                    "evidence": redact_text(
                        f"ledgerPool={pool_disp} ({cond_txt}), affectedTargets={t_preview}"
                    ),
                    "hint": _tr(
                        lang,
                        "将受影响的默认配置或启用自动化切换至账本中余额充足的可用模型池，或暂停对应调度",
                        "Re-route the affected default config or enabled automations to a healthy pool in the quota ledger, or pause them",
                    ),
                    "fixable": False,
                    "fixAction": None,
                    "fixLabel": None,
                }
            )
            details.append(
                redact_text(
                    _tr(
                        lang,
                        f"额度账本核查命中：{pool_disp} ({cond_txt}) -> {t_preview}",
                        f"Quota ledger hit: {pool_disp} ({cond_txt}) -> {t_preview}",
                    )
                )
            )

    return findings, details
