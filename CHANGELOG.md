# Changelog

## [1.1.1] - 2026-12-08

### Added
- **Paired Fleet & Active Workspaces Monitoring**: Probes this computer (`Main`, `Renderer`, `Helpers` process breakdown, busiest active worktrees/chats by RAM & CPU) and paired remote Orca servers via `orca environment list --json` and `orca --environment <id> diagnostics memory --json` (zero SSH, automatic `runtimeId` loopback & duplicate filtering).
- **Last Known Reading Retention**: When a paired remote server drops offline, the panel preserves its most recent known CPU/RAM telemetry and age instead of showing a blank card.
- **Adaptive Fast/Slow Polling & Monotonic Sleep-Wake Guard**: Panel visibility heartbeats (`doctor.heartbeat`) accelerate refreshes to `15s` while visible and drop back to `60s` (`refreshSeconds`) in the background; monotonic clock jump detection suppresses post-wake notification storms and enforces a 6-alerts/hour cap.
- **Precise Panel Open & One-Click Test Alert**: `show` command discovers this installation's `pluginKey` via `orca plugin list --json` and calls `orca plugin open <key> --panel doctor`; added **Test Alert** button & `Doctor: Send Test Alert` command to verify OS notification delivery end-to-end.
- **Native Light & Dark Theme Showcase**: Refined `html.light` palette and added `assets/screenshot-light.png` plus `$schema` validation to `orca-plugin.json`.
- **Real Orca CLI in GitHub Actions CI**: CI downloads and SHA-512 verifies `orca-ide_1.4.295_amd64.deb` to run `orca plugin types .`, `orca plugin validate . --json`, and `orca plugin test .` alongside Python unit tests.

## [1.0.1] - 2026-12-08

### Changed
- Renamed marketplace display name from `Orca Doctor` to **Doctor for Orca** (`id: "doctor"`) to comply with Orca Community Plugins reserved-name rules (`name` cannot start with `Orca`).
- Streamlined sidebar panel header and command titles (`Doctor`, `Doctor: Open Clinical Panel`, `Doctor: Run Ecosystem Health Scan`) and regenerated `1600x1000` cover artwork & bilingual screenshots.
- Added automated reserved-name checks to GitHub Actions CI.

## [1.0.0] - 2026-12-08

### Added
- **Bilingual Support (`en` / `zh`)**: Live `EN / 中` toggle pill in the panel header, automatic Orca/browser locale detection on first launch, persistent `language` setting (`auto` / `en` / `zh`), and matching `--lang` output across Python CLI, status bar, notifications, and diagnostic handoffs.
- **Orca Community Marketplace Readiness**: Manifest v2 metadata (`orca-plugin.json`), MIT `LICENSE`, `SECURITY.md`, GitHub Actions CI, `1600x1000` cover artwork, and bilingual panel screenshots.
- **CleanNest Ecosystem Integration**:
  - When [CleanNest](https://github.com/n9896027/CleanNest) is installed, displays a 30m thermal curve, unified memory spectrum, fan RPM, and orphan MCP audit with a quick launch link.
  - When CleanNest is not installed, gracefully falls back to native POSIX baseline metrics (load, reclaimable RAM, free disk) and displays a compact companion install card (`brew install --cask n9896027/tap/cleannest`).
- **Zero-Hardcoding Environment Discovery**: Auto-discovers Orca launchd agents alongside optional `watchedLaunchAgents` configuration, dynamically discovers group-member `SOUL.md` files via SQLite mapping, and automatically selects an available fallback coordinator bot when `consultBot` is left empty.
- **Expanded Verification**: Added Python tests for English POSIX fallback and `NO_REPLY` path-traversal rejection plus TypeScript worker tests for live language switching and dynamic bot fallback.
