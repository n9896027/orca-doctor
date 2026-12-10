# Doctor for Orca

**Zero-token 7-dimension clinical diagnostics, 1-click performance optimizer & offline client auto-tuning, paired fleet & active workspace vitals, allowlisted self-healing, and live telemetry for [Orca](https://orca.dev).**  
**Orca 零 Token 常驻 7 维生态体检、流畅度一键优化与客户端设置自动调优、免 SSH 配对机器与重度工作区监控、白名单原子自愈及双语遥测面板。**

[![License: MIT](https://img.shields.io/badge/License-MIT-34d399.svg)](LICENSE)
[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.3.0-60a5fa.svg)](https://orca.dev/plugins/n9896027/orca-doctor)
[![Language](https://img.shields.io/badge/UI-EN%20%2F%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-38bdf8.svg)](#bilingual-switch--中英双语切换)

![Doctor for Orca](assets/cover.png)

---

## English Overview

### Why Doctor for Orca?

When local AI workspaces, cron automations, paired remote Orca servers, and background MCP servers run around the clock, failures and UI sluggishness often build up silently—home chats bloat past context limits, `dispatched` automation runs stall, `Main` / `Renderer` processes and WAL files swell, idle clean Git repos keep triggering background `git` polling, or heavy blur/history indexing settings drag down responsiveness.

**Doctor for Orca** monitors all 7 ecosystem dimensions locally in Python with **zero LLM tokens**, scores UI/process smoothness (0–100), polls your local host and paired Orca servers over Orca's native pairing channel (no SSH required), renders a compact dark/light clinical telemetry sidebar inside Orca, and resolves common faults and performance bottlenecks with one click.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshot-light.png">
  <img src="assets/screenshot-en.png" alt="Doctor for Orca Telemetry Overview">
</picture>

<!-- release-highlights:start -->
### What's New in v1.3.0 (2026-12-10)

#### Added
- **From Detect to Fix: One-Click Rerun for Failed Automations (`rerun_automation`)**: When an automation's latest run ended in `failed` / `dispatch_failed`, the finding now carries a **Run Again** button that calls the official `orca automations run --id <uuid> --json`, refusing malformed IDs and never starting a second run while one is still `queued` / `dispatching` / `running`.
- **Active Group Member Session Bloat Check (PR #6)**: `home_chat_bloat` audits every active `bot-group-member-*` session (excluding `formerSessionIds`) strictly read-only, with tool `output_blob` size breakdown and separate cloud / local `pi` thresholds.
- **Root-Cause Cards with Steps and Folded Evidence**: Findings now carry `summary`, `steps`, `groupKey`, and `metric`. The action queue merges findings that share a cause into one card (for example, all bloated members of the same group), shows a one-line summary with a size meter per member, lists ordered manual steps with **Copy steps**, and folds raw evidence by default.
- **Quick-Fix Bar**: Pending safe online optimizations (such as rotated logs and old DB backups) surface at the top of the action queue with a single **Fix now** button.
- **48h Trend Tracking and Early Warnings**: The worker records session DB (+WAL) and renderer memory at most every 30 minutes in plugin storage (14-day retention). After 6 hours of history it shows `Session DB 48h +N MB` and raises warnings when the session DB grows ≥ 80 MB/day or the renderer grows ≥ 500 MB to ≥ 1500 MB, keeping summary and dimension counts consistent.
- **Anonymized Orca Issue Draft for Swallowed Group Replies**: `group_reply_swallowed` findings include a ready-to-file issue draft (Orca and macOS versions, hit counts, timing deltas) with **no group names, bot names, or message text**, available via **Copy issue draft**.

> Full release history: [CHANGELOG.md](CHANGELOG.md)
<!-- release-highlights:end -->

#### Earlier in v1.2.0 – v1.2.1

- **Reliable Relaunch & WAL Read Resilience (`v1.2.1`)**:
  - `tune-settings --restart` prioritizes official `orca open --json` (with retry and `/Applications/Orca.app` + `pgrep` fallback on macOS) and truthfully reports relaunch status.
  - `_open_sqlite_ro()` safely falls back to `mode=ro&immutable=1` when inspecting cleanly closed WAL databases without `-shm`/`-wal` during Orca restart windows, and `_check_home_chat_bloat()` degrades gracefully on transient SQLite errors.
- **1-Click Safe Performance Optimizer (`v1.2.0`)**:
  - Computes a deterministic **Smoothness Score (0–100)** alongside compact pressure chips (`unifiedTabs` count & busiest workspace, `agent-session-domain.db` + `-wal`, `ai-vault/session-search.sqlite`, `Main` / `Renderer` RAM).
  - Executes 5 zero-disruption online cleanups via **`Doctor: 1-Click Safe Optimize`** (`doctor.optimize`) or CLI `optimize`.
- **Safe Offline Auto-Tune for 5 Client Settings & Precision Rollback (`v1.2.0`)**:
  - Audits 6 high-impact Orca client settings and provides an inline-confirmed **`Auto-Tune & Restart Orca`** action (`Doctor: Apply 5 Performance Settings & Restart Orca`) that creates a consistent SQLite backup, quits Orca gracefully (fail-closed if handles remain open), updates only the `settings` row with valid SHA-256 `content_hash` & incremented `revision`, verifies `PRAGMA integrity_check`, and relaunches Orca.
  - Includes **`Restore Settings Backup`** (`--restore`), which restores strictly the `settings` document without rewinding workspaces, tabs, or chat histories created afterward.

### Performance Optimizer & Client Auto-Tune

| Mode | Target | Behavior & Safety Guarantee | Reversible? |
| :--- | :--- | :--- | :--- |
| **Online (`optimize`)** | Rotated logs & old backups (`trim_rotated_logs:auto`) | Moves `logs/*.1\|.old\|.gz` and excess `profile-state.db.backup.*` to Trash while keeping active logs and the **2 newest backups** | Yes (Trash) |
| **Online (`optimize`)** | Stale clean Git repos (`hide_stale_repos:auto`) | Hides visible clean Git repos inactive ≥ 14 days with no active/in-progress worktrees via `orca repo hide` | Yes (`orca repo unhide`) |
| **Online (`optimize`)** | Reclaimable workers (`release_settled_workers:auto`) | Releases settled coordinator terminals reported under `--terminal-state reclaimable` via `orca orchestration worker-release` | — |
| **Online (`optimize`)** | Workspace cleanup (`run_workspace_cleanup:auto`) | Runs `orca workspace cleanup run` only when `preview` finds explicit `remove` candidates | Cleanup rule |
| **Online (`optimize`)** | Orphan helpers (`sweep_orphan_mcps:auto`) | Double-checks `ppid == 1` via `ps` (never touches `Orca`, `orcad`, `Antigravity`, `T3`, `CleanNest`, window services) before `SIGTERM` | — |
| **Offline (`tune-settings`)** | 5 Client UI/Index/Poll settings | Sets `windowMaterial: "off"`, `windowBackgroundBlur: false`, `reduceVisualEffects: true`, `aiVaultSearch.historyDays: 30`, `nativeChatIdleStopMinutes: 10`, `experimentalAgentHibernation: true`, `agentHibernationIdleMs: 600000`, `showGitIgnoredFiles: false`, `prAutoRefresh: "off"` | Yes (`--restore`, `settings` row only) |
| **Advisory only** | Open `unifiedTabs` count | Audited in real time (warns when ≥ 20 open tabs); Doctor **never** force-closes your workspace tabs | Manual |

### 7 Diagnostic Dimensions & Allowlisted Self-Healing

| # | Dimension | What It Inspects (Read-Only) | Allowlisted 1-Click Fix |
| :-: | :-- | :-- | :-- |
| 1 | **Runtime & Daemons** | Orca process/graph & `Renderer` memory health, auto-discovered `launchctl` AI daemons (`orca-watchdog`, `mlx-serve`, `ollama`, etc.), and stuck `external` worker terminals | `stop_external_worker` |
| 2 | **Bot Home Chats & Fork Tabs** | Context/byte growth across each bot's Home Chat and forked tabs (with WAL/transient SQLite resilience) | — (advisory threshold warning) |
| 3 | **Automation Triggers & Schedule** | Duplicate triggers, `--once` watches missing deadlines, `pi` minute collisions across a 60m clock dial, and hung `dispatched` runs | `dedupe_automation_triggers`, `add_once_deadline`, `stagger_pi_schedule`, `cancel_stuck_automation_run` |
| 4 | **Plugins & Error Logs** | Restart loops and filtered critical errors in Orca plugin logs | `disable_faulty_plugin` (never disables itself) |
| 5 | **Bot SOUL & Group Rules** | Group `replyMode` presence, `NO_REPLY` silence guard in group-member `SOUL.md` files, and read-only last-6h swallowed group-reply (`group_reply_swallowed`) detection | `append_soul_no_reply_rule` |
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

- Routine auditing and telemetry use strict read-only SQLite access (`?mode=ro`, safely falling back to `immutable=1` only when cleanly closed without non-empty `-wal` files); online fixes run strictly through official `orca` CLI commands or reversible Trash moves.
- Offline settings tuning (`tune-settings --apply --restart`) refuses writes while `Orca` is running or holds `lsof` DB handles, takes a consistent `sqlite3.backup()`, updates only the `settings` document with exact SHA-256 `content_hash` + `revision`, runs `wal_checkpoint(TRUNCATE)` & `PRAGMA integrity_check`, and relaunches Orca.
- Explicitly guards against accessing `.env*`, `.secrets`, `vault`/`secret` folders, private keys, and `MEMORY.md`, never exports chat thread titles in workspace metrics, and redacts tokens/API keys from tool output previews.
- See [SECURITY.md](SECURITY.md) for full details.

### Installation

#### From Orca Plugin Marketplace
Open **[Doctor for Orca on Orca Plugins](https://orca.dev/plugins/n9896027/orca-doctor)** or search for **Doctor for Orca** inside Orca's **Plugins** tab and click **Review & Install**, or run:

```bash
orca plugin install n9896027/orca-doctor
```

#### From Source (Local Dev)
```bash
git clone https://github.com/n9896027/orca-doctor.git
orca plugin install ./orca-doctor
```

#### CLI Usage & External Emergency Rescue (When Orca Is Frozen)
```bash
# Read-only 7-dimension + optimizer audit
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang en --json

# 1-click non-disruptive online cleanup (logs/backups to Trash, stale clean repos, reclaimable workers, cleanup, orphans)
python3 skills/orca-doctor/scripts/orca_doctor_cli.py optimize --scope safe --lang en --json

# Preview / Apply / Restore the 5 offline client performance settings (graceful Orca restart + backup)
python3 skills/orca-doctor/scripts/orca_doctor_cli.py tune-settings --preview --lang en --json
python3 skills/orca-doctor/scripts/orca_doctor_cli.py tune-settings --apply --restart --lang en --json
python3 skills/orca-doctor/scripts/orca_doctor_cli.py tune-settings --restore --restart --lang en --json
```

---

## 简体中文说明

![简体中文实时遥测面板](assets/screenshot-zh.png)

> 官方插件市场页：**[Doctor for Orca — Orca Plugins](https://orca.dev/plugins/n9896027/orca-doctor)**

### 核心能力

0. **从「看病」到「治病」（`v1.3.0` 新增）**：
   - **失败的自动化一键重跑**：最新一次运行失败时直接给「重新运行」按钮（官方 `orca automations run`），已有运行在进行中时拒绝重复触发。
   - **同根因合并成一张卡**：同一个群里多个成员会话膨胀合并显示，每个成员一行摘要和体积条；卡片给出分步处理办法（可「复制步骤」），原始证据默认折叠。
   - **一键处理条**：旧日志、旧库备份等可安全清理的项目直接显示在异常队列顶部。
   - **48 小时趋势预警**：每 30 分钟记一次会话库和渲染进程内存（只存在插件自己的存储里，保留 14 天），满 6 小时后显示增长量，会话库每天增长 ≥ 80 MB 或渲染进程涨到 1500 MB 以上时提前预警。
   - **群聊回复被吞的 Issue 草稿**：自动生成给 Orca 官方的问题报告，已匿名，不含群名、Bot 名和消息内容。
1. **零 Token 7 维自检**：不调用大模型，常规巡检全程 `?mode=ro` 只读探测（停机切换窗口遇到无非空 `-wal` 的库时安全回退 `immutable=1`），面板打开 `15s` 实时刷新 / 后台自动降档 `60s` 省流，状态栏实时绿/黄/红灯与 5 分钟平均温度提示。
2. **流畅度体检与一键优化（`v1.2.0 – v1.2.1` 新增）**：
   - **在线零中断 5 项安全优化（`Doctor: 1-Click Safe Optimize`）**：计算 0–100 流畅度评分并追踪标签页、`agent-session-domain.db`、AI Vault 与进程内存压力；一键安全将轮转日志与超出最新 2 份的旧库备份移入废纸篓、侧栏隐藏 ≥14 天无未提交改动的闲置 Git 仓库（可用 `orca repo unhide` 恢复）、释放官方 `reclaimable` 滞留 Worker 终端、按规则预览清理过期 worktree、二次 `ps` `ppid=1` 校验清退孤儿进程。
   - **5 项客户端设置自动调优与精准回滚（`Doctor: Apply 5 Performance Settings & Restart Orca`）**：实时监测窗口毛玻璃、AI Vault 无限历史索引、聊天停止与 Agent 休眠阈值、显示 Git 忽略文件、PR 自动刷新与标签页数；点击按钮并二次确认后，先用 `sqlite3.backup()` 备份再优雅退出 Orca（`lsof` 严格判空防写坏），写入推荐配置、递增 `revision` 并重算 SHA-256 `content_hash`、通过完整度校验后优先通过 `orca open` 自动重开 Orca（`v1.2.1` 增强拉起可靠性）；随时支持 **「↩ 恢复设置备份」**，仅回滚 `settings` 单行而不影响之后新建的任何工作区或聊天。
3. **免 SSH 编队与工作区监控**：
   - 自动汇总本机 **Orca 三进程（Main / 渲染 / Helpers）**内存拆解与 Top 5 重度活跃工作区负载；
   - 通过 Orca 原生配对通道探测远程服务器（自动剔除本机自回环与重复 `runtimeId`），离线节点保留断连前最后一次 CPU/RAM 读数；
   - 内置 **发送测试通知（Test Alert）**、睡眠唤醒 45s 宽限期与每小时 6 条通知防打扰限流。
4. **CleanNest 联动 & 统一内存光谱**：接入 [CleanNest](https://github.com/n9896027/CleanNest) 展示 30m 核心热力波形与统一内存分层；未安装时使用 POSIX 系统基线零报错运行，并提供 `brew install --cask n9896027/tap/cleannest` 快捷安装卡。
5. **全链路白名单原子自愈与双语主题**：重复触发器去重、一次性任务补 7 天 `--by` 截止期、Cron 错峰、清理僵尸 `dispatched` run、清理卡死 `external` 终端、停用故障插件、补全群成员 `SOUL.md` `NO_REPLY` 条款、原子收紧高权限全局 MCP（`.bak` 备份并用 `codex mcp list` 校验回滚）；顶栏 `EN / 中` 一键切换，适配深色/浅色主题。

### 外部命令行快捷操作

```bash
# 全量只读体检与流畅度评分
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang zh --json

# 零中断一键安全清理（日志/备份进废纸篓、隐藏闲置仓、释放 reclaimable worker）
python3 skills/orca-doctor/scripts/orca_doctor_cli.py optimize --scope safe --lang zh --json

# 预览 / 一键自动调优 5 项客户端设置并平滑重启 / 仅回滚 settings 备份
python3 skills/orca-doctor/scripts/orca_doctor_cli.py tune-settings --preview --lang zh --json
python3 skills/orca-doctor/scripts/orca_doctor_cli.py tune-settings --apply --restart --lang zh --json
python3 skills/orca-doctor/scripts/orca_doctor_cli.py tune-settings --restore --restart --lang zh --json
```

### 测试验证与发版一键二连

```bash
python3 -m unittest discover -s tests -v
orca plugin test .
orca plugin validate . --json
orca plugin check . --json

# 仅校验版本号与 README 零漂移（CI 门禁）
scripts/sync-release-metadata.sh --check

# 发版一键二连（--dry-run 零副作用预检：第一连同步/测试/打包校验 + 第二连本机 local.doctor 只读对账）
scripts/release-pipeline.sh --dry-run

# 生成本地待确认发布产物（dist/release/v<version>/，含 .tar.gz/.zip/SHA256SUMS.txt/RELEASE_NOTES.md）
scripts/release-pipeline.sh
```

---

### Acknowledgments

Adaptive fast/slow polling, monotonic clock sleep-wake resilience, structured clone size guarding, and zero-SSH paired environment diagnostics draw inspiration from [`mswdev/orca-fleet-monitor`](https://github.com/mswdev/orca-fleet-monitor) (MIT).
