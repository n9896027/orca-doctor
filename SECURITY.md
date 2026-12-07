# Security Policy

## Architectural Safety Guarantees

Orca Doctor is designed with strict fail-closed and least-privilege constraints:

1. **Read-Only Telemetry**: All SQLite inspections open databases with `file:...?mode=ro` URI flags and never mutate Orca SQLite files directly.
2. **Allowlisted State Mutations**: `fix` actions are strictly restricted to an explicit allowlist (`dedupe_automation_triggers`, `add_once_deadline`, `stagger_pi_schedule`, `cancel_stuck_automation_run`, `stop_external_worker`, `disable_faulty_plugin`, `append_soul_no_reply_rule`, `tighten_codex_global_mcp`). Path-traversal checks (`VALID_BOT_FOLDER_RE`, symlink rejection, resolved parent containment) and `orca`/`codex` CLI verification apply before committing edits.
3. **Credential & Privacy Boundaries**: The diagnostic script explicitly skips `.env*`, `.secrets`, `MEMORY.md`, private keys/certificates, and directory segments matching `vault` or `secret`. Extracted tool logs and error messages are scrubbed through `redact_text()` before returning to the panel or notifications.

## Reporting a Vulnerability

If you discover a security issue (such as a credential leak in sanitization rules, path traversal, or unsafe command invocation), please open a private [GitHub Security Advisory](https://github.com/n9896027/orca-doctor/security/advisories/new) on `n9896027/orca-doctor` rather than posting exploit details in a public issue.
