# Security Policy

## Architectural Safety Guarantees

Orca Doctor is designed with strict fail-closed and least-privilege constraints:

1. **Read-Only Telemetry**: All SQLite inspections open databases strictly read-only via `file:...?mode=ro` URI flags (falling back to `immutable=1` only when cleanly closed with no non-empty `-wal` file) and **never write to any Orca SQLite database** (`profile-state.db`, `agent-session-domain.db`, `orchestration.db`), online or offline, nor quit/relaunch Orca to bypass DB locks.
2. **Allowlisted State Mutations**: Online `fix` and `optimize` actions strictly invoke official `orca` / `codex` CLI subcommands or reversible Trash moves (plus allowlisted `SOUL.md` rule appends / `codex` config edits with path-traversal guards, `VALID_BOT_FOLDER_RE`, symlink rejection, and `.bak` verification).
3. **Credential & Privacy Boundaries**: The diagnostic script explicitly skips `.env*`, `.secrets`, `MEMORY.md`, private keys/certificates, and directory segments matching `vault` or `secret`. Extracted tool logs and error messages are scrubbed through `redact_text()` before returning to the panel or notifications.

## Reporting a Vulnerability

If you discover a security issue (such as a credential leak in sanitization rules, path traversal, or unsafe command invocation), please open a private [GitHub Security Advisory](https://github.com/n9896027/orca-doctor/security/advisories/new) on `n9896027/orca-doctor` rather than posting exploit details in a public issue.
