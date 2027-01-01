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
- A worker appears stuck or impossible to close in the UI (such as `ownership_state = 'external'` stale terminals), crashes on startup due to quota/auth/model errors, leaves an `in_progress`/`working` item silently stalled, or automation runs hang in `dispatched`;
- Default agent model configs or enabled automations still point to a recently failing or quota-exhausted model pool (optionally cross-checked against an external `ORCA_DOCTOR_QUOTA_LEDGER` JSON file);
- Plugins emit repeated error logs, group chats leak internal reasoning without `NO_REPLY`, or high-privilege Codex MCPs need boundary checks;
- Investigating unknown errors via read-only queries against `profile-state.db`, `agent-session-domain.db`, `orchestration.db`, `bot-items.sqlite`, and local agent session logs/DBs.

## Standard 4-Step Workflow

### 1. Run Zero-Token 7-Dimension Audit
```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang en --json
# Use --lang zh for Simplified Chinese output
# Optional: cross-check active routes against an external JSON quota ledger
ORCA_DOCTOR_QUOTA_LEDGER=/path/to/quota-ledger.json python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang en --json
```
Dimensions covered: `runtime_watchdog` (including stuck `external` terminals, worker startup early-failure crash detection across Orca dispatches and OpenCode sessions/logs, and stale/zombie `working`/`in_progress` item detection with anti-noise suppression), `home_chat_bloat`, `automation_health` (duplicate triggers, missing `--by` deadlines, `pi` minute collisions, zombie `dispatched` runs, and default model / quota route health cross-checks), `plugin_health`, `soul_and_group_hygiene`, `mcp_privilege_boundary`, and `mac_vitals_and_orphans` (CleanNest telemetry with POSIX fallback). All new worker/item/route checks stay completely silent (0 extra findings) when healthy.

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
- `rerun_automation:<automationId>`
- `move_automation_runs_in:<automationId>` / `move_group_automations:<id1,id2,...>` (moves enabled group-seat automations to `--runs-in new`; automatically adjusts `--results-to chat` for scheduled thread jobs and returns structured `delegationSuggested` + owner `targetBot` if group-room permissions block direct editing)
- `smart_heal_all:safe` (allowlisted batch runner for low-risk reversible self-heal actions only, with per-step fail-closed isolation and structured receipts; excludes `open_clean_tab` and `stop_external_worker`)
- `stop_external_worker:<dispatchId>:<terminalHandle>` (explicit per-worker request, preserve the terminal unless current ownership and exit are confirmed)
- `disable_faulty_plugin:<pluginKey>` (refuses to disable `local.doctor` / `n9896027.doctor`)
- `append_soul_no_reply_rule:<botFolder>`
- `tighten_codex_global_mcp:<mcpName>` (creates a unique private backup and verifies with `codex mcp list --json` against the edited `CODEX_HOME`, rolling back on failure unless another edit intervened; Codex desktop rebuilds its bundled MCP sections on start after an upgrade, so a server that returns was re-enabled externally and is flagged as such until disabled again)
- `open_clean_tab:<sessionId>` (user-clicked launch of a matching clean chat tab in the same workspace via `orca agent launch --surface chat --focus`, never passing an auto-run `--prompt`)

### 4. Investigate Unknown Failures
Consult [references/orca-internals.md](references/orca-internals.md) for table schemas and runtime paths. Always **report root cause and lowest-risk options for user confirmation before mutating non-allowlisted config**, and never kill active worktrees without checking `orca worktree ps --since 2h`.

## Hard Security Boundaries

- **Never write directly to Orca SQLite**: `orcad` owns in-memory and WAL state; all DB reads in Doctor must use `?mode=ro`, never mutate `orchestration.db` / `profile-state.db` / `agent-session-domain.db` / `bot-items.sqlite` / local agent DBs (online or offline) or quit/relaunch Orca to bypass DB locks, and never retry with `immutable=1`.
- **Optimization boundaries**: Workspace cleanup is preview-only. Review host rules manually. Other actions include moving old logs and backups to Trash, hiding eligible repos on older hosts, releasing reclaimable workers and sending `SIGTERM` to verified orphan helpers.
- **Zero credential access**: Never read or emit `.env*`, `.secrets`, `vault` / `secret` directories, `MEMORY.md`, private keys, or API tokens; when reading agent model configs (such as `~/.config/opencode/opencode.jsonc`), extract only model routing identifiers (`model`, `small_model`, `agent.*.model`) and always sanitize outputs through `redact_text()`.
- **Do not interrupt active workers**: Inspect `orca worktree ps --since 2h` before touching any terminal or process.
