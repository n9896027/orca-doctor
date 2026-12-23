# Security Policy

## Architectural Safety Guarantees

Orca Doctor is designed with strict fail-closed and least-privilege constraints:

1. **Read-Only Telemetry**: All SQLite inspections open databases strictly read-only via `file:...?mode=ro` URI flags (no `immutable=1` fallback, including when the WAL is empty) and **never write to any Orca SQLite database** (`profile-state.db`, `agent-session-domain.db`, `orchestration.db`), online or offline, nor quit/relaunch Orca to bypass DB locks.
2. **Allowlisted State Mutations**: Online actions can use official Orca or Codex commands, move selected logs and backups to Trash, append a group silence rule to a verified bot’s `SOUL.md`, edit an allowlisted MCP entry in Codex configuration with a private backup, or send `SIGTERM` to a rechecked orphan helper. SOUL edits and process signals have no automatic undo. Global workspace cleanup is preview-only. An external terminal requires a separate request and verified exit and ownership before closure.
3. **Credential & Privacy Boundaries**: The diagnostic script explicitly skips `.env*`, `.secrets`, `MEMORY.md`, private keys/certificates, and directory segments matching `vault` or `secret`. Extracted tool logs and error messages are scrubbed through `redact_text()` before returning to the panel or notifications.

## Reporting a Vulnerability

If you discover a security issue (such as a credential leak in sanitization rules, path traversal, or unsafe command invocation), please open a private [GitHub Security Advisory](https://github.com/n9896027/orca-doctor/security/advisories/new) on `n9896027/orca-doctor` rather than posting exploit details in a public issue.
