# Doctor for Orca

**Zero-token 7-dimension clinical health diagnostics, paired fleet & active workspace vitals, allowlisted 1-click self-healing, and live telemetry for [Orca](https://www.onorca.dev).**  
**Orca 零 Token 常驻 7 维生态体检、免 SSH 配对机器与重度工作区监控、白名单一键自愈及双语遥测面板。**

[![License: MIT](https://img.shields.io/badge/License-MIT-34d399.svg)](LICENSE)
[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.2.0-60a5fa.svg)](orca-plugin.json)
[![Language](https://img.shields.io/badge/UI-EN%20%2F%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-38bdf8.svg)](#bilingual-switch--中英双语切换)

![Doctor for Orca](assets/cover.png)

---

## English Overview

### Why Doctor for Orca?

When local AI workspaces, cron automations, paired remote Orca servers, and background MCP servers run around the clock, failures often happen silently—home chats bloat past context limits, `dispatched` automation runs stall, Electron renderer memory grows quietly, stale `external` worker terminals stay locked, or duplicate event triggers fire twice. Asking an LLM to inspect SQLite databases on every check wastes tokens and fails completely when the runtime itself hangs.

**Doctor for Orca** monitors all 7 ecosystem dimensions locally in Python with **zero LLM tokens**, polls your local host and paired Orca servers over Orca's native pairing channel (no SSH required), renders a compact dark/light clinical telemetry sidebar inside Orca, and fixes common faults atomically with one click.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshot-light.png">
  <img src="assets/screenshot-en.png" alt="Doctor for Orca Telemetry Overview">
</picture>

### What's New in v1.2.0

- **1-Click Safe Performance Optimizer**: Scores Orca UI/process smoothness (0–100) and executes 5 non-disruptive online cleanups cleanly (`trim_rotated_logs:auto` to Trash, `hide_stale_repos:auto` for clean ≥14d repos, `release_settled_workers:auto` for official `reclaimable` workers, `run_workspace_cleanup:auto`, and `sweep_orphan_mcps:auto`) via the **Performance Optimizer** card, `Doctor: 1-Click Safe Optimize`, or CLI `optimize`.
- **Safe Offline Auto-Tune for 5 Client Settings (`Doctor: Apply 5 Performance Settings & Restart Orca`)**: Audits 6 client settings (`windowMaterial`/`windowBackgroundBlur`/`reduceVisualEffects`, `aiVaultSearch.historyDays`, `nativeChatIdleStopMinutes`/`agentHibernationIdleMs`, `showGitIgnoredFiles`, `prAutoRefresh`, and open `unifiedTabs` bloat) and offers an inline-confirmed **Auto-Tune & Restart Orca** button that takes a SQLite backup, quits Orca gracefully, updates only the `settings` row with valid SHA-256 `content_hash` & `revision`, verifies integrity, and relaunches Orca—plus **Restore Settings Backup** rollback without touching chats or worktrees.

### What's New in v1.1.1

- **Paired Fleet & Active Workspaces**: Reads local `orca diagnostics memory --json` (`Main` / `Renderer` / `Helpers` breakdown + heaviest active worktrees by RAM and CPU) and auto-probes paired remote servers via `orca --environment <id>` (deduplicating repeated `runtimeId` entries and filtering local self-echoes).
- **Offline Last-Reading Cache**: When a paired server goes offline, retains its last known RAM/CPU snapshot and timestamp so issues never vanish silently.
- **Adaptive Fast / Slow Polling**: Sends lightweight panel visibility heartbeats (`15s` live updates while open; quiet `60s` background checks when hidden) using `.unref()` timers.
- **Monotonic Sleep-Wake Guard & Alert Throttling**: Detects clock jumps after sleep/wake to suppress transient false alarms (`45s` grace window) and caps notifications at 6 per hour. Includes **Test Alert** (`Doctor: Send Test Alert`) to verify OS notification delivery.
- **Light & Dark Theme Support**: Tuned `html.light` palette alongside dark instrument contrast.

### 7 Diagnostic Dimensions & Allowlisted Self-Healing

| # | Dimension | What It Inspects (Read-Only) | Allowlisted 1-Click Fix |
| :-: | :-- | :-- | :-- |
| 1 | **Runtime & Daemons** | Orca process/graph & `Renderer` memory health, auto-discovered `launchctl` AI daemons (`orca-watchdog`, `mlx-serve`, `ollama`, etc.), and stuck `external` worker terminals | `stop_external_worker` |
| 2 | **Bot Home Chats & Fork Tabs** | Context/byte growth across each bot's Home Chat and forked tabs | — (advisory threshold warning) |
| 3 | **Automation Triggers & Schedule** | Duplicate triggers, `--once` watches missing deadlines, `pi` minute collisions across a 60m clock dial, and hung `dispatched` runs | `dedupe_automation_triggers`, `add_once_deadline`, `stagger_pi_schedule`, `cancel_stuck_automation_run` |
| 4 | **Plugins & Error Logs** | Restart loops and filtered critical errors in Orca plugin logs | `disable_faulty_plugin` (never disables itself) |
| 5 | **Bot SOUL & Group Rules** | Group `replyMode` presence and `NO_REPLY` silence guard in group-member `SOUL.md` files | `append_soul_no_reply_rule` |
| 6 | **MCP Least-Privilege & Sandbox** | Symlink/sandbox isolation and high-privilege Codex global MCP entries (`enabled` flags only) | `tighten_codex_global_mcp` (creates `.bak` + verifies via `codex mcp list`) |
| 7 | **System Vitals & Fleet Pressure** | Thermal curve, unified memory spectrum, fan RPM, disk headroom, paired server RAM strain, and orphan MCP processes via CleanNest (or native POSIX baseline fallback) | — |

---

### CleanNest Companion Integration (Optional, Highly Recommended)

Doctor for Orca automatically detects **[CleanNest](https://github.com/n9896027/CleanNest)** ([cleannest.si](https://cleannest.si/)) on your Mac:

- **With CleanNest installed**: Unlocks a 30-minute thermal temperature spline, unified memory breakdown bar (Active / Wired / Local Model / Free Reclaimable), fan RPM, thermal state badge, and orphan MCP process counting right in your Orca sidebar.
- **Without CleanNest**: Gracefully falls back to native POSIX/macOS baseline metrics (`os.getloadavg`, `vm_stat`, `shutil.disk_usage`) with zero errors, and displays a compact companion install card:

```bash
brew install --cask n9896027/tap/cleannest
```

---

### Bilingual Switch / 中英双语切换

- **Instant Header Toggle**: Click the `EN` / `中` capsule in the panel header at any time—the UI, status bar, notifications, and Python audit engine re-sync immediately.
- **Plugin Settings**: Configure `language`, `fastRefreshSeconds` (10–60s), `refreshSeconds` (30–600s), and `monitorPairedServers` in Orca Plugin Settings.

### Read-Only & Security Model

- All Orca SQLite reads use immutable read-only mode (`?mode=ro`); worker state changes go exclusively through official `orca` CLI commands.
- Explicitly guards against accessing `.env*`, `.secrets`, `vault`/`secret` folders, private keys, and `MEMORY.md`, never exports chat thread titles in workspace metrics, and redacts tokens/API keys from tool output previews.
- See [SECURITY.md](SECURITY.md) for full details.

### Installation

#### From Orca Plugin Marketplace
Search for **Doctor for Orca** (`n9896027.doctor`) inside Orca's **Plugins** tab (`onorca.dev/plugins`) and click **Review & Install**, or run:

```bash
orca plugin install n9896027/orca-doctor
```

#### From Source (Local Dev)
```bash
git clone https://github.com/n9896027/orca-doctor.git
orca plugin install ./orca-doctor
```

#### External Emergency Rescue (When Orca Is Frozen)
```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang en --json
```

---

## 简体中文说明

![简体中文实时遥测面板](assets/screenshot-zh.png)

### 核心能力

1. **零 Token 7 维自检**：不调用大模型、不直写 Orca SQLite（全链路 `?mode=ro` 只读探测），面板打开 `15s` 实时刷新 / 后台自动降档 `60s` 省流 + 状态栏实时绿/黄/红灯与 5m 平均温度提示。
2. **流畅度体检与一键优化（v1.2.0 新增）**：
   - 在线零中断安全优化：轮转日志与冗余库备份安全移入废纸篓（保留最新 2 份）、侧栏隐藏 ≥14 天无未提交改动的闲置 Git 仓库（可 `unhide` 恢复）、释放官方 `reclaimable` 滞留 Worker、预览清理过期 worktree、二次 `ps` 校验清退孤儿进程；
   - 客户端 5 项高卡顿设置一键自动调优：先用 `sqlite3.backup()` 备份再优雅退出 Orca，离线更新 `windowMaterial: "off"`、`aiVaultSearch.historyDays: 30`、空闲/休眠 `10m`、关闭 `showGitIgnoredFiles`、设 `prAutoRefresh: "off"` 并校验 SHA-256 哈希与完整性后自动拉起 Orca，支持只回滚 `settings` 不丢其他工作区数据。
3. **免 SSH 编队与工作区监控（v1.1.1 新增）**：
   - 自动汇总本机 **Orca 三进程（Main / 渲染 / Helpers）**内存拆解与 Top 5 重度活跃工作区负载；
   - 通过 Orca 原生配对通道探测所有远程服务器（自动剔除本机自回环与重复 `runtimeId`），远程节点离线时自动保留断连前最后一次 CPU/RAM 读数；
   - 新增 **发送测试通知（Test Alert）** 按钮与命令，以及睡眠唤醒 45s 宽限期与每小时 6 条通知防打扰限流。
3. **CleanNest 联动 & 统一内存光谱**：接入 [CleanNest](https://github.com/n9896027/CleanNest) 展示 30m 核心热力波形与统一内存分层；未安装时使用 POSIX 系统基线零报错运行，并提供 `brew install --cask n9896027/tap/cleannest` 快捷安装卡。
4. **8 项白名单原子自愈**：重复触发器去重、一次性任务补 7 天 `--by` 截止期、自动错峰分钟数、清理僵尸 `dispatched` run、清理卡死 `external` 借壳终端、停用故障插件、补全群成员 `SOUL.md` `NO_REPLY` 条款、原子收紧高权限全局 MCP（写前 `.bak` 备份并用 `codex mcp list` 校验回滚）。
5. **双语一键切换 & 明暗主题**：顶栏 `EN / 中` 胶囊按钮随时切换中英文界面与底稿，同步适配 macOS 浅色/深色主题；也可一键创建专职 `orca-doctor` Bot 或外脑 CLI 开胸排查。

### 测试验证

```bash
python3 -m unittest discover -s tests -v
orca plugin test .
orca plugin validate . --json
```

---

### Acknowledgments

Adaptive fast/slow polling, monotonic clock sleep-wake resilience, structured clone size guarding, and zero-SSH paired environment diagnostics draw inspiration from [`mswdev/orca-fleet-monitor`](https://github.com/mswdev/orca-fleet-monitor) (MIT).
