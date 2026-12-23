#!/usr/bin/env python3
"""Read-only machine-wide token usage ledger for Doctor for Orca."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True
import datetime
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Iterable

ENGINE_NAMES = ("antigravity", "codex", "claude", "pi", "opencode", "other")
EXCLUDED_PROVIDERS = {"codex", "antigravity", "agy", "opencode", "pi", "claude"}
DAY_MS = 86_400_000
MIN_TS_MS = 1_577_836_800_000  # 2020-01-01 UTC


def _number(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError):
        return 0


def _timestamp(value: Any, now_ms: int | None = None) -> int | None:
    """Parse valid Unix seconds/milliseconds or ISO-8601 timestamps."""
    if isinstance(value, dict):
        for key in ("timestamp", "created_at", "createdAt", "time", "ts", "event_time", "eventTime", "time_created", "time_updated"):
            if key in value:
                parsed = _timestamp(value[key], now_ms)
                if parsed is not None:
                    return parsed
        return None
    parsed: int | None = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        n = float(value)
        if n > 0:
            parsed = int(n * 1000 if n < 10_000_000_000 else n)
    elif isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            n = float(raw)
            if n > 0:
                parsed = int(n * 1000 if n < 10_000_000_000 else n)
        except ValueError:
            try:
                dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                parsed = int(dt.timestamp() * 1000)
            except ValueError:
                parsed = None
    if parsed is None:
        return None
    limit = (_number(now_ms) or int(time.time() * 1000)) + DAY_MS
    return parsed if MIN_TS_MS <= parsed <= limit else None


def _empty_summary() -> dict[str, Any]:
    return {"total_tokens": 0, "output_tokens": 0, "first_ts_ms": 0, "last_ts_ms": 0, "window30d_tokens": 0, "earliest30d_ms": 0, "daily": {}}


def _merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out = {"total_tokens": a["total_tokens"] + b["total_tokens"], "output_tokens": a["output_tokens"] + b["output_tokens"], "first_ts_ms": 0, "last_ts_ms": max(a["last_ts_ms"], b["last_ts_ms"]), "window30d_tokens": a["window30d_tokens"] + b["window30d_tokens"], "earliest30d_ms": 0, "daily": {}}
    firsts = [x for x in (a["first_ts_ms"], b["first_ts_ms"]) if x]
    windows = [x for x in (a["earliest30d_ms"], b["earliest30d_ms"]) if x]
    out["first_ts_ms"] = min(firsts) if firsts else 0
    out["earliest30d_ms"] = min(windows) if windows else 0
    for day, count in (a.get("daily") or {}).items(): out["daily"][day] = out["daily"].get(day, 0) + _number(count)
    for day, count in (b.get("daily") or {}).items(): out["daily"][day] = out["daily"].get(day, 0) + _number(count)
    return out


def _local_day(ts_ms: int) -> str:
    return datetime.datetime.fromtimestamp(ts_ms / 1000).date().isoformat()


def _usage_total(usage: dict[str, Any], *, antigravity: bool = False) -> tuple[int, int]:
    if _number(usage.get("totalTokens")):
        return _number(usage.get("totalTokens")), _number(usage.get("outputTokens", usage.get("output")))
    keys = ("input_tokens", "cache_read_tokens", "output_tokens") if antigravity else ("input_tokens", "cache_read_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
    total = sum(_number(usage.get(k)) for k in keys)
    if not total:
        total = sum(_number(usage.get(k)) for k in ("input", "output", "cacheRead", "cacheWrite", "reasoning"))
    return total, _number(usage.get("output_tokens", usage.get("output", usage.get("outputTokens"))))


def _read_lines(path: Path) -> Iterable[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if isinstance(row, dict):
                    yield row
    except (OSError, UnicodeError):
        return


def _walk_token_records(value: Any, now_ms: int, parent_ts: int | None = None) -> Iterable[tuple[dict[str, Any], int | None]]:
    if isinstance(value, dict):
        own_ts = _timestamp(value, now_ms) or parent_ts
        if {str(k) for k in value} & {"input_tokens", "cache_read_tokens", "output_tokens", "cache_creation_input_tokens", "total_tokens", "totalTokens"}:
            yield value, own_ts
        for child in value.values():
            yield from _walk_token_records(child, now_ms, own_ts)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_token_records(child, now_ms, parent_ts)


def _add_event(out: dict[str, Any], total: int, output: int, ts: int | None, now_ms: int) -> None:
    out["total_tokens"] += total
    out["output_tokens"] += output
    if ts is None:
        return
    out["daily"][_local_day(ts)] = out["daily"].get(_local_day(ts), 0) + total
    out["first_ts_ms"] = ts if not out["first_ts_ms"] else min(out["first_ts_ms"], ts)
    out["last_ts_ms"] = max(out["last_ts_ms"], ts)
    if ts >= now_ms - 30 * DAY_MS:
        out["window30d_tokens"] += total
        out["earliest30d_ms"] = ts if not out["earliest30d_ms"] else min(out["earliest30d_ms"], ts)


def _json_summary(path: Path, kind: str, now_ms: int) -> dict[str, int]:
    out = _empty_summary()
    records: list[tuple[dict[str, Any], int | None]] = []
    if kind in {"antigravity", "claude", "pi"}:
        # Streaming frames can repeat one message. Keep its largest usage frame and
        # carry forward a valid timestamp when the largest frame omitted it.
        by_id: dict[str, tuple[dict[str, Any], int | None, int, int]] = {}
        anonymous: list[tuple[dict[str, Any], int | None]] = []
        for row in _read_lines(path):
            msg = row.get("message") if isinstance(row.get("message"), dict) else row
            row_id = row.get("id") or (msg.get("id") if isinstance(msg, dict) else None)
            for usage, ts in _walk_token_records(row, now_ms):
                total, _ = _usage_total(usage, antigravity=kind == "antigravity")
                if not total:
                    continue
                if row_id is None:
                    anonymous.append((usage, ts))
                    continue
                key = str(row_id)
                old = by_id.get(key)
                if old is None or total > old[2] or (total == old[2] and ts is not None and old[1] is None):
                    by_id[key] = (usage, ts or (old[1] if old else None), total, 0)
        records = [(u, ts) for u, ts, _, _ in by_id.values()] + anonymous
    else:
        for row in _read_lines(path):
            if kind == "pi":
                msg = row.get("message") if isinstance(row.get("message"), dict) else row
                usage = msg.get("usage") if isinstance(msg, dict) else None
                if isinstance(usage, dict):
                    records.append((usage, _timestamp(row, now_ms) or _timestamp(msg, now_ms)))
            elif kind == "codex":
                payload = row.get("payload") if isinstance(row.get("payload"), dict) else row
                if payload.get("type") == "token_count":
                    info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
                    usage = info.get("total_token_usage") if isinstance(info.get("total_token_usage"), dict) else {}
                    records.append((usage, _timestamp(row, now_ms)))
            else:
                records.extend(_walk_token_records(row, now_ms))
    if kind == "codex":
        previous_total = 0
        previous_output = 0
        last_ts = 0
        for usage, ts in records:
            current_total = _number(usage.get("total_tokens"))
            current_output = _number(usage.get("output_tokens"))
            delta = max(0, current_total - previous_total)
            output_delta = max(0, current_output - previous_output)
            event_ts = ts or last_ts or None
            _add_event(out, delta, output_delta, event_ts, now_ms)
            if ts:
                last_ts = ts
            previous_total = current_total
            previous_output = current_output
        return out
    for usage, ts in records:
        total, output = _usage_total(usage, antigravity=kind == "antigravity")
        _add_event(out, total, output, ts, now_ms)
    return out


def _safe_files(root: Path, pattern: str, recursive: bool = False) -> list[Path]:
    try:
        values = list(root.rglob(pattern) if recursive else root.glob(pattern))
    except OSError:
        return []
    return sorted(p for p in values if p.is_file() and not p.is_symlink())


def _antigravity_files(home: Path) -> list[Path]:
    roots = [home / "Library/Application Support/orca/agy-sessions", home / ".gemini/antigravity"]
    result: list[Path] = []
    seen_realpaths: set[str] = set()
    seen_brain_ids: set[str] = set()
    for root in roots:
        pattern = "*/brain/*/.system_generated/logs/transcript.jsonl" if root.name == "agy-sessions" else "brain/*/.system_generated/logs/transcript.jsonl"
        for path in _safe_files(root, pattern):
            real = os.path.realpath(path)
            brain = path.parent.parent.parent
            if brain.parent.name != "brain":
                continue
            brain_id = brain.name
            if real in seen_realpaths or brain_id in seen_brain_ids:
                continue
            seen_realpaths.add(real)
            seen_brain_ids.add(brain_id)
            result.append(path)
    return sorted(result)


def _source_files(home: Path) -> dict[str, list[Path]]:
    return {"antigravity": _antigravity_files(home), "codex": _safe_files(home / ".codex/sessions", "*.jsonl", recursive=True), "claude": _safe_files(home / ".claude/projects", "*.jsonl", recursive=True), "pi": _safe_files(home / ".pi/agent/sessions", "*.jsonl", recursive=True)}


def _opencode_summary(path: Path, now_ms: int) -> dict[str, int]:
    out = _empty_summary()
    if not path.is_file() or path.is_symlink():
        return out
    try:
        uri = "file:" + path.absolute().as_posix() + "?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(session)")}
            needed = [c for c in ("tokens_input", "tokens_output", "tokens_reasoning", "tokens_cache_read", "tokens_cache_write") if c in cols]
            if not needed:
                return out
            times = [c for c in ("time_created", "time_updated", "created_at", "updated_at") if c in cols]
            query = "SELECT " + ",".join([f"COALESCE({c},0)" for c in needed] + [*(times or ["NULL"])]) + " FROM session"
            for row in conn.execute(query):
                total = sum(_number(row[i]) for i in range(len(needed)))
                output = sum(_number(row[needed.index(c)]) for c in ("tokens_output", "tokens_reasoning") if c in needed)
                ts = None
                for i in range(len(needed), len(row)):
                    ts = _timestamp(row[i], now_ms)
                    if ts is not None:
                        break
                _add_event(out, total, output, ts, now_ms)
    except sqlite3.Error:
        return _empty_summary()
    return out


def _provider(value: Any) -> str:
    found: list[str] = []
    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for key, child in obj.items():
                if str(key).lower() in {"provider", "source", "providername", "provider_name"} and isinstance(child, str):
                    found.append(child)
                walk(child)
        elif isinstance(obj, list):
            for child in obj:
                walk(child)
    walk(value)
    return found[0].strip().lower() if found else ""


def _other_summary(path: Path, now_ms: int) -> dict[str, int]:
    out = _empty_summary()
    if not path.is_file() or path.is_symlink():
        return out
    try:
        uri = "file:" + path.absolute().as_posix() + "?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1.0) as conn:
            tables = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "agent_session_records" not in tables or "journal_items" not in tables:
                return out
            record_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(agent_session_records)")}
            journal_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(journal_items)")}
            if not {"session_id", "record_json"}.issubset(record_cols) or "session_id" not in journal_cols or "wire_bytes" not in journal_cols:
                return out
            session_ids: set[str] = set()
            for sid, raw in conn.execute("SELECT session_id, record_json FROM agent_session_records"):
                try:
                    record = json.loads(raw) if isinstance(raw, str) else raw
                except (TypeError, ValueError):
                    continue
                if _provider(record) not in EXCLUDED_PROVIDERS:
                    session_ids.add(str(sid))
            if not session_ids:
                return out
            ts_col = "turn_completed_at" if "turn_completed_at" in journal_cols else None
            select = "wire_bytes" + (", turn_completed_at" if ts_col else "")
            for sid in session_ids:
                session_ts = None
                if ts_col:
                    marker = conn.execute("SELECT MAX(turn_completed_at) FROM journal_items WHERE session_id = ?", (sid,)).fetchone()
                    session_ts = _timestamp(marker[0], now_ms) if marker else None
                if session_ts is None and "journal_chat_state" in tables:
                    state_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(journal_chat_state)")}
                    activity_col = next((c for c in ("last_activity_at", "updated_at", "lastActivityAt") if c in state_cols), None)
                    if activity_col:
                        activity = conn.execute(f"SELECT MAX({activity_col}) FROM journal_chat_state WHERE session_id = ?", (sid,)).fetchone()
                        session_ts = _timestamp(activity[0], now_ms) if activity else None
                for row in conn.execute(f"SELECT {select} FROM journal_items WHERE session_id = ?", (sid,)):
                    ts = (_timestamp(row[1], now_ms) if ts_col else None) or session_ts
                    _add_event(out, _number(row[0]) // 4, 0, ts, now_ms)
    except sqlite3.Error:
        return _empty_summary()
    return out


GRADE_SCALE = ["SSS", "SS", "S", "A", "B", "C"]


def grade_for_monthly(monthly_tokens: float) -> str:
    if monthly_tokens >= 30_000_000_000: return "SSS"
    if monthly_tokens >= 8_000_000_000: return "SS"
    if monthly_tokens >= 1_500_000_000: return "S"
    if monthly_tokens >= 300_000_000: return "A"
    if monthly_tokens >= 50_000_000: return "B"
    return "C"


def tier_for_monthly(monthly_tokens: float) -> dict[str, str]:
    grade = grade_for_monthly(monthly_tokens)
    copy = {
        "SSS": ("SSS级 全时无人舰队 · 全球 Top <0.01%", "SSS-Tier 24/7 Unattended Fleet · Global Top <0.01%"),
        "SS": ("SS级 自治舰队 · 全球 Top 0.01%–0.1%", "SS-Tier Autonomous Fleet · Global Top 0.01%–0.1%"),
        "S": ("S级 多路并行编排 · 全球 Top 0.1%–1%", "S-Tier Parallel Orchestrator · Global Top 0.1%–1%"),
        "A": ("A级 重度开发单兵 · 全球 Top 1%–5%", "A-Tier Heavy Agentic Builder · Global Top 1%–5%"),
        "B": ("B级 日常编码主力 · 全球 Top 5%–25%", "B-Tier Daily Coding Mainstay · Global Top 5%–25%"),
        "C": ("C级 轻度对话辅助 · 全球常规 75%", "C-Tier Light Chat & Assist · Global Mainstream 75%"),
    }
    zh, en = copy[grade]
    return {"zh": zh, "en": en}


def _load_index(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def _save_index(path: Path, index: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".token-idx-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(index, ensure_ascii=False, sort_keys=True))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp_name, path)
        finally:
            try: os.unlink(temp_name)
            except FileNotFoundError: pass
    except OSError:
        pass


def collect_machine_token_usage(home: Path | str | None = None, *, index_path: Path | str | None = None, time_budget_sec: float = 4.0, now_ms: int | None = None) -> dict[str, Any]:
    home = Path(home) if home is not None else Path.home()
    now = _number(now_ms) or int(time.time() * 1000)
    state_dir = Path(os.environ.get("ORCA_DOCTOR_STATE_DIR") or (home / ".local/state/orca-doctor"))
    index_file = Path(index_path) if index_path is not None else Path(os.environ.get("ORCA_DOCTOR_TOKEN_INDEX") or (state_dir / "token-usage-index.json"))
    started = time.monotonic()
    old = _load_index(index_file)
    cached = old.get("files") if isinstance(old.get("files"), dict) and old.get("schemaVersion") == 3 else {}
    window_unchanged = abs(now - _number(old.get("windowAnchorMs"))) < DAY_MS
    files = _source_files(home)
    files.update({"opencode": [home / ".local/share/opencode/opencode.db"], "other": [home / "Library/Application Support/orca/agent-session-domain.db"]})
    current_keys: set[str] = set(); dirty = old.get("schemaVersion") != 3; partial = False
    summaries = {k: _empty_summary() for k in ENGINE_NAMES}
    parsers = {"antigravity": "antigravity", "codex": "codex", "claude": "claude", "pi": "pi"}
    for engine, paths in files.items():
        for path in paths:
            try: st = path.stat()
            except OSError: continue
            key = f"{engine}:{os.path.realpath(path)}"; current_keys.add(key)
            fp = {"mtime_ns": st.st_mtime_ns, "size": st.st_size}
            old_item = cached.get(key) if isinstance(cached.get(key), dict) else None
            if old_item and window_unchanged and old_item.get("mtime_ns") == fp["mtime_ns"] and old_item.get("size") == fp["size"]:
                summary = {k: _number(old_item.get(k)) for k in _empty_summary() if k != "daily"}
                summary["daily"] = {str(day): _number(count) for day, count in (old_item.get("daily") or {}).items()}
            elif time.monotonic() - started >= max(0.0, float(time_budget_sec)):
                partial = True; dirty = True; continue
            else:
                summary = (_opencode_summary(path, now) if engine == "opencode" else _other_summary(path, now) if engine == "other" else _json_summary(path, parsers[engine], now))
                cached[key] = {**fp, **summary}; dirty = True
            summaries[engine] = _merge(summaries[engine], summary)
    if not partial:
        trimmed = {k: v for k, v in cached.items() if k in current_keys}
        if trimmed != cached: dirty = True
        cached = trimmed
    if dirty:
        _save_index(index_file, {"schemaVersion": 3, "partial": partial, "windowAnchorMs": now, "files": cached})
    total = sum(v["total_tokens"] for v in summaries.values()); output = sum(v["output_tokens"] for v in summaries.values())
    firsts = [v["first_ts_ms"] for v in summaries.values() if v["first_ts_ms"]]; lasts = [v["last_ts_ms"] for v in summaries.values() if v["last_ts_ms"]]
    earliest = min(firsts) if firsts else 0; latest = max(lasts) if lasts else 0
    window = sum(v["window30d_tokens"] for v in summaries.values()); window_firsts = [v["earliest30d_ms"] for v in summaries.values() if v["earliest30d_ms"]]
    earliest30d = min(window_firsts) if window_firsts else 0
    active = max(3.0, min(30.0, (now - earliest30d) / DAY_MS)) if earliest30d else 3.0
    monthly = window / active * 30.0 if window else 0.0; tier = tier_for_monthly(monthly); grade = grade_for_monthly(monthly)
    daily_totals: dict[str, int] = {}
    for summary in summaries.values():
        for day, count in (summary.get("daily") or {}).items(): daily_totals[day] = daily_totals.get(day, 0) + _number(count)
    peak_daily_date = max(daily_totals, key=lambda day: (daily_totals[day], day)) if daily_totals else None
    peak_daily_tokens = daily_totals.get(peak_daily_date, 0) if peak_daily_date else 0
    return {"status": "partial" if partial else ("empty" if total <= 0 else "ok"), "partial": partial, "schemaVersion": 3, "totalTokens": total, "outputTokens": output, "window30dTokens": window, "earliestEventMs": earliest, "earliest30dMs": earliest30d, "latestEventMs": latest, "activeSpanDays": round(active, 2), "samplePeriodShort": active <= 3.0 and bool(earliest30d), "monthlyTokens": round(monthly, 2), "monthlyYi": round(monthly / 1e8, 3), "monthlyBillions": round(monthly / 1e9, 3), "peakDailyTokens": peak_daily_tokens, "peakDailyYi": round(peak_daily_tokens / 1e8, 3), "peakDailyBillions": round(peak_daily_tokens / 1e9, 3), "peakDailyDate": peak_daily_date, "grade": grade, "gradeScale": GRADE_SCALE, "tier": tier, "tierZh": tier["zh"], "tierEn": tier["en"], "note": {"zh": "本机全引擎去重实测 · 按全球 ~2500 万 AI 开发者幂律分布估算", "en": "Machine-wide deduplicated ledger · Power-law estimate over ~25M global AI devs"}, "engines": [{"id": k, "totalTokens": v["total_tokens"], "outputTokens": v["output_tokens"], "window30dTokens": v["window30d_tokens"], "share": round(v["total_tokens"] / total * 100, 2) if total else 0.0, "estimatedTokens": k == "other"} for k, v in summaries.items()]}

measure_machine_token_usage = collect_machine_token_usage
