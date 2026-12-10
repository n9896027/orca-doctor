---
name: orca-doctor
description: Read-only 7-dimension diagnostics and allowlisted self-healing for Orca (ecosystem health, bot Home Chats & zstd tool blobs, stuck external workers, automation scheduling & CleanNest telemetry). Use when Orca hangs, stalls, shows ghost workers, bloats chat logs, or requires external recovery.
---

# Orca Doctor

Dual-mode **read-only diagnostics + allowlisted self-healing** skill for Orca runtime issues:
- **In-app**: Works alongside the `Orca Doctor` sidebar panel and your in-app `orca-doctor` diagnostics bot (or any fallback coordinator bot).
- **External rescue**: Runs offline via `orca_doctor_cli.py` from T3 Code, Codex, or an external terminal—no live Orca UI or LLM quota required.

## When to Use

- Orca feels sluggish, bot Home Chats hang or bloat, or automations trigger repeatedly / miss runs / collide on the same minute;
- A worker appears stuck or impossible to close in the UI (such as `ownership_state = 'external'` stale terminals) or automation runs hang in `dispatched`;
- Plugins emit repeated error logs, group chats leak internal reasoning without `NO_REPLY`, or high-privilege Codex MCPs need boundary checks;
- Investigating unknown errors via read-only queries against `profile-state.db`, `agent-session-domain.db`, and `orchestration.db`.

## Standard 4-Step Workflow

### 1. Run Zero-Token 7-Dimension Audit
```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang en --json
# Use --lang zh for Simplified Chinese output
```
Dimensions covered: `runtime_watchdog` (including stuck `external` terminals), `home_chat_bloat`, `automation_health` (duplicate triggers, missing `--by` deadlines, `pi` minute collisions, zombie `dispatched` runs), `plugin_health`, `soul_and_group_hygiene`, `mcp_privilege_boundary`, and `mac_vitals_and_orphans` (CleanNest telemetry with POSIX fallback).

### 2. Inspect Bot Home Chats & Decompress `zstd` Tool Output
```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py inspect-chat --bot <botFolder> --limit 15 --json
# Or target a specific session: --session <uuid>
```
Summarizes item counts, byte distribution, and safely decompresses & redacts `0x01 + zstd` framed tool output payloads.

### 3. Apply Allowlisted Self-Healing Only
```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py fix --action <kind>:<target> --lang en --json
```
Supported allowlisted actions:
- `dedupe_automation_triggers:<automationId>`
- `add_once_deadline:<automationId>`
- `stagger_pi_schedule:<automationId>`
- `cancel_stuck_automation_run:<automationId>:<runId>`
- `stop_external_worker:<dispatchId>:<terminalHandle>`
- `disable_faulty_plugin:<pluginKey>` (refuses to disable `local.doctor` / `n9896027.doctor`)
- `append_soul_no_reply_rule:<botFolder>`
- `tighten_codex_global_mcp:<mcpName>` (creates `.bak.YYYYMMDD` backup and verifies with `codex mcp list --json`, rolling back on failure)

### 4. Offline Safe Group Snapshot Trim (for Mobile `reply-too-large`)
If removing a heavy member bot leaves huge `turns[].frozenItems` inside `orchestration.db` (`bot_group_messages`), run:
```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py prune-group-frozen --preview --json
python3 skills/orca-doctor/scripts/orca_doctor_cli.py prune-group-frozen --apply --restart --json
```
This refuses to write while Orca is open unless `--restart` gracefully quits Orca and verifies `lsof` zero handles, creates a `sqlite3.backup()` copy first, strips only `turns[].frozenItems` (keeping 100% of message text, replies, and images), runs `PRAGMA integrity_check`, and relaunches Orca.

### 5. Investigate Unknown Failures
Consult [references/orca-internals.md](references/orca-internals.md) for table schemas and runtime paths. Always **report root cause and lowest-risk options for user confirmation before mutating non-allowlisted config**, and never kill active worktrees without checking `orca worktree ps --since 2h`.

## Hard Security Boundaries

- **Never write directly to Orca SQLite**: `orcad` owns in-memory state; all DB reads must use `?mode=ro`, and state changes must go through official `orca` CLI commands.
- **Zero credential access**: Never read or emit `.env*`, `.secrets`, `vault` / `secret` directories, `MEMORY.md`, private keys, or API tokens; always sanitize outputs through `redact_text()`.
- **Do not interrupt active workers**: Inspect `orca worktree ps --since 2h` before touching any terminal or process.
