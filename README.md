# Doctor for Orca

**Zero-token 7-dimension clinical diagnostics, 1-click safe online optimizer & read-only client settings audit, paired fleet & active workspace vitals, allowlisted self-healing, and live telemetry for [Orca](https://orca.dev).**  
**Orca 零 Token 常驻 7 维生态体检、流畅度一键在线优化与只读设置核查、免 SSH 配对机器与重度工作区监控、白名单原子自愈及双语遥测面板。**

### 一句话安装 / One-sentence install

在任意 Orca 对话框发送 / In any Orca chat, send:

```text
帮我安装并启用 Orca 插件 n9896027/orca-doctor
Install and enable the Orca plugin n9896027/orca-doctor
```

[Deep Link：Open in Orca](orca://plugins/n9896027.doctor?catalog=community) · [Orca 插件商店 / Plugin Store](https://orca.dev/plugins/n9896027/orca-doctor) · [GitHub Star](https://github.com/n9896027/orca-doctor)

```bash
orca plugin install n9896027/orca-doctor
```

最新正式版 / Latest release: [v1.4.4](https://github.com/n9896027/orca-doctor/releases/tag/v1.4.4)。所有 SQLite 检查严格只读，绝不写入 Orca 私有数据库，也不调用 `osascript` 强退或重启；6 项客户端设置只读核查提供精确 `Settings` 菜单路径与复制清单。<br>Every SQLite inspection is strictly read-only, with no writes to Orca private databases and no `osascript` quit or relaunch. The six client-settings audits provide exact `Settings` menu paths and a copyable checklist.

[![License: MIT](https://img.shields.io/badge/License-MIT-34d399.svg)](LICENSE)
[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.4.4-60a5fa.svg)](https://orca.dev/plugins/n9896027/orca-doctor)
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
### What's New in v1.4.4 (2026-12-12)

#### Added
- **Precision HUD Dual-Skin Interface (`A1 Obsidian Halo` ⇄ `A3 Forged Carbon Gold`)**: Re-engineered the `366px` sidebar UI into a borderless Precision HUD featuring a persistent `doctor.setSkin` theme switcher (`◆ 黑曜` / `◆ 碳金`). `A1` aligns with CleanNest's obsidian halo & 3D pearl slider track; `A3` features 2×2 twill carbon-fiber weave, brushed gunmetal bevels, platinum-champagne gradient numerals, 24/36-tick 18K gold machined scales, and a brushed gunmetal & 18K champagne-rimmed self-heal button. Deduplicated process memory readouts, unified stuck-automation + safe-cleanup actions into one primary CTA, collapsed healthy daemons to a single footer line, and merged Workspaces / Bot Gauges / Cron Schedule into a 3-in-1 segmented deck.
- **7-Dimension Labeled Micro-Keys & Inline Dimension Inspector**: Replaced ambiguous top-bar LED dashes with a 7-column labeled micro-key strip (`守护 / 聊天 / 调度 / 插件 / 守则 / 权限 / 散热` | `Core / Chat / Cron / Plug / SOUL / MCP / Mac`) that expands, switches, or dismisses an inline diagnostic inspector (`#dimInspector`) in place with direct one-click fix or card-locate actions.
- **4-Period Cron Schedule View & RFC 5545 iCal `RRULE` Support**: Extended `_parse_cron_schedule` to parse Orca's native `FREQ=DAILY/WEEKLY/HOURLY/MINUTELY` iCal rules alongside 5-field cron expressions, and organized the Cron tab into a lightweight 4-period busyness bar plus ascending Morning (`06–12`), Afternoon (`12–18`), Evening (`18–24`), Night (`00–06`), and 24h loop lists.
- **Human vs. AI Worktime & Parallel Ratio Telemetry**: Added read-only `_collect_orca_usage_stats` parsing numeric aggregates (`firstEventAt`, `totalAgentTimeMs`, `totalAgentsSpawned`, `totalPRsCreated`) from local `orca-stats.json` (never emitting `countedPRs` URLs) and surfaced the human-vs-agent ratio (`5.2d → 30.6d · 5.9×`) directly inside the hero dual-core pod.

#### Fixed
- **Calibrate Mobile Group Snapshot Limit to Real 4 MiB (4096 KB) Payload Cap**: Verified against Orca `v1.4.305` IPC limits (`4,194,304` bytes / 4.0 MiB in `reply_too_large`). Raised `GROUP_FROZEN_MOBILE_LAST40_ERR_KB` from `1500 KB` to `4096 KB` (with a `3072 KB` pre-warning tier and `4096 KB` scroll-back threshold), eliminating false-positive critical errors on healthy 2–3 MB groups.
- **Always Show Version Pill in Sidebar Header**: `#versionPill` was previously overwritten with polling seconds (`15s`) in `panel/doctor.js` and hidden below `378px` in `panel/doctor.css`, making it invisible in Orca's default `366px` sidebar. It now stays visible in a clean neutral badge beside the title (`Doctor v1.4.4`) while keeping poll interval info in its tooltip.
- **Stale Panel Reopen Guidance on Scan Timeout / Channel Close**: When the plugin is upgraded or restarted while an older panel instance remains open, clicking Scan now detects disconnected/timed-out IPC channels (28s guard) and explicitly instructs the user to click Orca's top-right `Doctor` toolbar button to close and reopen the panel.
- **Decluttered Sidebar UI & Triage Cards**: Removed the redundant verdict box at the top of the panel, aggregated stuck/broken automation runs into compact summary chips, shortened card hints/steps to eliminate duplicate text walls, and collapsed passed client-smoothness items into a single summary line with warning-first display.
- **Dismiss & Auto-Reopen for Non-Auto-Fixable Findings**: Added `doctor.dismissFinding` and `doctor.restoreDismissed` worker handlers with persistent storage (`doctor.dismissedFindings`). Users can mute non-auto-fixable cards, `trend-*` alerts, or `rerun_automation` alerts individually or via **Dismiss all**, while Doctor automatically resurfaces metric-backed findings if size regrows by >= 1.5x or when restored from the footer bar.
- **Ignore Cancelled Automation Runs & Align Warning Counts**: `_check_automation_health` now skips `cancelled`/`canceled` and Orca `"Cancelled before Orca saw it finish."` runs so cancelling a stuck run no longer immediately spawns a rerun warning (`auto-fail-<id>-<runNumber>`), excludes `rerun_automation` from blind batch "Fix all", shows exact per-dimension counts (`!2`) on the 7-pill strip, and auto-expands "Can wait" when no urgent/batch items remain.
- **Separate First-Screen Critical vs. Scroll-Back Frozen Snapshot Cards**: `_check_group_frozen_payload_bloat` now uses distinct `groupKey`s (`group-frozen-bloat` for first-screen errors vs. `group-frozen-page-bloat` for scroll-back warnings) with compact summaries and group-named self-heal steps, preventing low-urgency scroll-back warnings from mixing into critical first-screen action cards.

> Full release history: [CHANGELOG.md](CHANGELOG.md)
<!-- release-highlights:end -->

#### Earlier in v1.2.0 – v1.2.1

- **WAL Read Resilience (`v1.2.1`)**:
  - `_open_sqlite_ro()` safely falls back to `mode=ro&immutable=1` when inspecting cleanly closed WAL databases without `-shm`/`-wal`, and `_check_home_chat_bloat()` degrades gracefully on transient SQLite errors.
- **1-Click Safe Performance Optimizer & Read-Only Settings Audit (`v1.2.0`)**:
  - Computes a deterministic **Smoothness Score (0–100)** alongside compact pressure chips (`unifiedTabs` count & busiest workspace, `agent-session-domain.db` + `-wal`, `ai-vault/session-search.sqlite`, `Main` / `Renderer` RAM).
  - Executes 5 zero-disruption online cleanups via **`Doctor: 1-Click Safe Optimize`** (`doctor.optimize`) or CLI `optimize`.
  - Audits 6 high-impact Orca client settings strictly **read-only** from `profile-state.db`, surfacing recommended values, exact Orca `Settings` UI paths, and a one-click checklist copy button (no out-of-band DB writes or Orca restarts).

### Performance Optimizer & Read-Only Settings Audit

| Mode | Target | Behavior & Safety Guarantee | Reversible? |
| :--- | :--- | :--- | :--- |
| **Online (`optimize`)** | Rotated logs & old backups (`trim_rotated_logs:auto`) | Moves `logs/*.1\|.old\|.gz` and excess `profile-state.db.backup.*` to Trash while keeping active logs and the **2 newest backups** | Yes (Trash) |
| **Online (`optimize`)** | Stale clean Git repos (`hide_stale_repos:auto`) | Hides visible clean Git repos inactive ≥ 14 days with no active/in-progress worktrees via `orca repo hide` | Yes (`orca repo unhide`) |
| **Online (`optimize`)** | Reclaimable workers (`release_settled_workers:auto`) | Releases settled coordinator terminals reported under `--terminal-state reclaimable` via `orca orchestration worker-release` | — |
| **Online (`optimize`)** | Workspace cleanup (`run_workspace_cleanup:auto`) | Runs `orca workspace cleanup run` only when `preview` finds explicit `remove` candidates | Cleanup rule |
| **Online (`optimize`)** | Orphan helpers (`sweep_orphan_mcps:auto`) | Double-checks `ppid == 1` via `ps` (never touches `Orca`, `orcad`, `Antigravity`, `T3`, `CleanNest`, window services) before `SIGTERM` | — |
| **Read-Only Audit** | 5 Client UI/Index/Poll settings + open `unifiedTabs` | Reads `profile-state.db` (`?mode=ro`) to highlight heavy blur, unbounded AI Vault history, high idle timeouts, git-ignored scanning, auto PR polling, and ≥ 20 tabs with exact `Settings` menu paths & checklist copy | Manual in Orca UI |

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

- All SQLite inspections use strict read-only access (`?mode=ro`, safely falling back to `immutable=1` only when cleanly closed without non-empty `-wal` files) and **never write to any Orca private SQLite database** (`orchestration.db`, `profile-state.db`, `agent-session-domain.db`) or quit/relaunch Orca; online fixes run strictly through official `orca` CLI commands or reversible Trash moves.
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
```

---

## 简体中文说明

![简体中文实时遥测面板](assets/screenshot-zh.png)

> 官方插件市场页：**[Doctor for Orca — Orca Plugins](https://orca.dev/plugins/n9896027/orca-doctor)**

### 最近更新

- **`v1.4.4` 精密遥测 HUD 改版（双材质一键切换 + 原地 7 维快检 + 四时段定时视图 + 4 MiB 校准）**：重构右侧栏为精密遥测 HUD，支持顶栏一键切换并持久化 **A1 黑曜薄膜**（珠光描边 + 3D 珍珠游标尺）与 **A3 锻造碳金**（2×2 碳纤维斜纹 + 18K 黄金刻度与暗炮铜金边自愈按钮），新增只读人机工时与并行算力杠杆（如 `5.2天 → 30.6天 · 5.9×`）；顶栏升级为 **7 维明文微键 + 原地可开关快检卡**；定时面板补齐 RFC 5545 iCal `RRULE` 解析并按 **早/中/晚/夜** 轻量四时段展示忙闲峰区；对照 Orca `v1.4.305` 真实 4 MiB（4096 KB）上限校准群聊快照检测，跳过已取消自动化 run 防止假重跑告警，支持单条/全部忽略与 1.5 倍增长自动复出。
- **`v1.4.3` 不再让「移出再加回」撑爆手机端**：Orca 移出群成员时会把它的工具记录冻结进群消息（`frozenItems`），打开群聊时不裁剪（核验至 Orca 1.4.305）。Doctor 现在先按房间预估移出后的手机首屏体积，低于 1000 KB 才建议「移出再加回」，否则改为建议新建群组；已有冻结快照只在首屏超限时报故障，旧消息翻页超限降为可稍后，并估算再聊多少条手机端会自动恢复。Orca 升级到更新版本后，首屏超限项自动降为提醒并提示复核。
- **`v1.4.2` 严格只读合规版 & `frozenItems` 手机超限预检**：全面移除对 Orca 私有 SQLite（`orchestration.db` / `profile-state.db`）的离线直写与退出重拉辅助函数（`#10`）；保留只读的移群归档快照 `frozenItems` 手机超限检测（提供匿名上游 Issue 草稿与桌面端新建群组恢复指引）和 6 项客户端流畅度设置核查（附精确设置菜单路径与一键复制清单）。
- **`v1.4.0` 先分拣、少决策**：异常队列顶部只给一句结论（如「需要你处理 1 件 · Doctor 能代劳 1 件 · 1 件可以稍后」），下面分三层：**Doctor 能代劳**（一个「全部处理」按钮）、**需要你动手**（默认展开，每个问题一行加一句怎么做）、**可以稍后**（默认收起）。所有群会话过大合成一张卡，步骤、证据和会诊都收在「怎么做 / 详情」里。
- **`v1.3.0` 从「看病」到「治病」**：
  - **失败的自动化一键重跑**：最新一次运行失败时直接给「重新运行」按钮（官方 `orca automations run`），已有运行在进行中时拒绝重复触发。
  - **48 小时趋势预警**：每 30 分钟记一次会话库和渲染进程内存（只存在插件自己的存储里，保留 14 天），满 6 小时后显示增长量，会话库每天增长 ≥ 80 MB 或渲染进程涨到 1500 MB 以上时提前预警。
  - **群聊回复被吞的 Issue 草稿**：自动生成给 Orca 官方的问题报告，已匿名，不含群名、Bot 名和消息内容。

### 核心能力

1. **零 Token 7 维自检**：不调用大模型，常规巡检全程 `?mode=ro` 只读探测（绝不直写 Orca 私有数据库或退出重启 Orca；停机切换窗口遇到无非空 `-wal` 的库时安全回退 `immutable=1`），面板打开 `15s` 实时刷新 / 后台自动降档 `60s` 省流，状态栏实时绿/黄/红灯与 5 分钟平均温度提示。
2. **流畅度体检与一键在线优化（`v1.4.2` 纯只读合规版）**：
   - **在线零中断 5 项安全优化（`Doctor: 1-Click Safe Optimize`）**：计算 0–100 流畅度评分并追踪标签页、`agent-session-domain.db`、AI Vault 与进程内存压力；一键安全将轮转日志与超出最新 2 份的旧库备份移入废纸篓、侧栏隐藏 ≥14 天无未提交改动的闲置 Git 仓库（可用 `orca repo unhide` 恢复）、释放官方 `reclaimable` 滞留 Worker 终端、按规则预览清理过期 worktree、二次 `ps` `ppid=1` 校验清退孤儿进程。
   - **6 项客户端流畅度设置只读核查**：只读核查窗口毛玻璃、AI Vault 无限历史索引、聊天停止与 Agent 休眠阈值、显示 Git 忽略文件、PR 自动刷新与标签页数；列出对应 Orca 设置菜单精确路径并支持一键复制待调清单，改完后自动变绿。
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
```

### 测试验证与发布流水线

```bash
python3 -m unittest discover -s tests -v
orca plugin test .
orca plugin validate . --json
orca plugin check . --json

# 仅校验版本号与 README 零漂移（CI 门禁）
scripts/sync-release-metadata.sh --check

# 发布预检（--dry-run 零副作用校验：元数据同步、测试打包与本机插件对账）
scripts/release-pipeline.sh --dry-run

# 生成本地待确认发布产物（dist/release/v<version>/，含 .tar.gz/.zip/SHA256SUMS.txt/RELEASE_NOTES.md）
scripts/release-pipeline.sh
```

---

### Acknowledgments

Adaptive fast/slow polling, monotonic clock sleep-wake resilience, structured clone size guarding, and zero-SSH paired environment diagnostics draw inspiration from [`mswdev/orca-fleet-monitor`](https://github.com/mswdev/orca-fleet-monitor) (MIT).
