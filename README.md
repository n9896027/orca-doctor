# Doctor for Orca

**Companion SRE bay for [Orca](https://orca.dev) v1.4.308+ multi-bot fleets: zero-token diagnostics, lost group-reply recovery, Home Chat text-vs-zstd sizing, read-only reclaim for merged idle worktrees, exclusive build-cache stats, allowlisted self-healing, and a dual-skin telemetry sidebar.**  
**Orca v1.4.308+ 多 Bot 舰队伴生 SRE 舱：零 Token 只读体检、群聊漏显找回、主聊天文本与 zstd 体积对照、已合并闲置工作区只读回收引导、独占构建缓存统计、白名单自愈，以及黑曜 / 碳金双皮肤遥测侧栏。**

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

最新正式版 / Latest release: [v1.7.0](https://github.com/n9896027/orca-doctor/releases/tag/v1.7.0)。所有 SQLite 检查严格只读，绝不写入 Orca 私有数据库，也不调用 `osascript` 强退或重启；6 项客户端设置只读核查提供精确 `Settings` 菜单路径与复制清单。<br>Every SQLite inspection is strictly read-only, with no writes to Orca private databases and no `osascript` quit or relaunch. The six client-settings audits provide exact `Settings` menu paths and a copyable checklist.

[![License: MIT](https://img.shields.io/badge/License-MIT-34d399.svg)](LICENSE)
[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.7.0-60a5fa.svg)](https://orca.dev/plugins/n9896027/orca-doctor)
[![Language](https://img.shields.io/badge/UI-EN%20%2F%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-38bdf8.svg)](#material-skins--bilingual-switch--双材质皮肤与中英切换)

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
### What's New in v1.7.0 (2026-12-14)

#### Added
- **Idle Squash-Merged Worktree Reclaim (Read-Only)**: Detects clean, idle non-main Git child worktrees whose linked pull request is merged (including squash merges where `HEAD` is not a trunk ancestor), while fail-closed protecting attached PTYs, unverifiable terminals, active agents (`state`/`status`/`activity.status`), default branches, mismatched `headSha`/`headRefOid`, and branches ahead of their upstream. Generates copyable official commands (`orca worktree rm --worktree <selector> --delete-branch`, never `--force`) without deleting files or writing SQLite.
- **Exclusive Build-Cache Telemetry & CleanNest Guidance**: Scans idle child worktrees for build caches (`node_modules`, `.next`, `target`, `.venv`, etc.) using single-stat `os.scandir` with `(st_dev, st_ino)` deduplication and `st_nlink > 1` hard-link exclusion, bounded by a 50,000-entry / 2-second scan budget (`truncated` flag). Surfaces `<workspace>/<kind>` breakdowns in the bilingual sidebar panel (`Idle worktrees` / `闲置工作区`) and directs review/cleanup to CleanNest (`https://cleannest.si`) without deleting files.

> Full release history: [CHANGELOG.md](CHANGELOG.md)
<!-- release-highlights:end -->

#### Highlights in v1.5.0 – v1.6.0

- **3-Layer Bot Inspector, 24h Context Ledger & Mismatch Alerts (`v1.6.0`)**: Bot Gauges show each bot's agent, launch model, launch effort, and the live home-session model and effort, including drift. A read-only 24-hour `contextUsage` ledger covers reported, estimated, and turns-only rows, and rolls unassigned child-worktree workers up by provider. Five generic mismatch rules highlight the offending layer and offer a copyable `orca bot set` command. Rules read agent, model, effort, and 24-hour turn counts only.
- **Lost Group-Reply Inspector & Home Chat Text-vs-zstd Sizing (`v1.5.0`)**: Compares reply intent with replies already posted. The sidebar shows excerpt size and the owning bot, with copyable recover and open commands, and audit results omit message text. Home Chat size splits plain journal text from zstd tool blobs, and a bloated chat offers `orca bot new-chat` while the previous chat stays in history.

#### Highlights in v1.4.3 – v1.4.4

- **Dual-Skin Precision HUD (`A1 Obsidian Halo` ⇄ `A3 Forged Carbon Gold`)**: Persistent `◆ 黑曜` / `◆ 碳金` switcher in the `366px` sidebar header; includes a read-only human-vs-AI worktime leverage gauge (`5.2d → 30.6d · 5.9×`), a 3-in-1 Workspaces / Bot Gauges / Cron deck, and brushed gunmetal / champagne-rimmed self-heal controls.
- **7-Dimension Inline Inspector & 4-Period Cron View**: 7 labeled micro-keys open and dismiss an inline inspector (`#dimInspector`) in place; `_parse_cron_schedule` parses Orca's native RFC 5545 `FREQ=DAILY/WEEKLY/HOURLY` rules alongside 5-field crons to render an ascending **Morning (`06–12`) / Noon (`12–18`) / Evening (`18–24`) / Night (`00–06`)** busyness schedule.
- **Real 4 MiB Group Snapshot Cap & Safe Member Removal Preflight (`v1.4.3–v1.4.4`)**: Calibrated Mobile first-screen overflow checks to Orca `v1.4.305`'s 4 MiB (4096 KB) limit, added preflight freeze estimates before suggesting "remove & re-add", skipped cancelled runs, and added persistent non-auto-fixable dismissal with 1.5× auto-reopen.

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
| **Online (`optimize`)** | Stale clean Git repos (`hide_stale_repos:auto`) | Hides visible clean Git repos inactive ≥ 14 days with no active/in-progress worktrees via `orca repo hide`. Folded on Orca v1.4.308+, where Easier disk cleanup owns this | Yes (`orca repo unhide`) |
| **Online (`optimize`)** | Reclaimable workers (`release_settled_workers:auto`) | Releases settled coordinator terminals reported under `--terminal-state reclaimable` via `orca orchestration worker-release` | — |
| **Online (`optimize`)** | Workspace cleanup (`run_workspace_cleanup:auto`) | Runs `orca workspace cleanup run` only when `preview` finds explicit `remove` candidates. Folded on Orca v1.4.308+, where Easier disk cleanup owns this | Cleanup rule |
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

Doctor for Orca automatically detects **[CleanNest](https://github.com/n9896027/CleanNest)** ([cleannest.si](https://cleannest.si/)) on your Mac. On v1.7.0, Doctor also reports a read-only exclusive build-cache total for idle worktrees, skips hard-linked blocks with `st_nlink > 1`, and sends cleanup review to [CleanNest](https://cleannest.si/) without deleting files.

- **With CleanNest installed**: Unlocks a 30-minute thermal temperature spline, unified memory breakdown bar (Active / Wired / Local Model / Free Reclaimable), fan RPM, thermal state badge, and orphan MCP process counting right in your Orca sidebar.
- **Without CleanNest**: Gracefully falls back to native POSIX/macOS baseline metrics (`os.getloadavg`, `vm_stat`, `shutil.disk_usage`) with zero errors, and displays a compact companion install card:

```bash
brew install --cask n9896027/tap/cleannest
```

---

### Material Skins & Bilingual Switch / 双材质皮肤与中英切换

- **Persistent Dual Skins (`A1 Obsidian Halo` ⇄ `A3 Forged Carbon Gold`)**: Click **`◆ 黑曜`** / **`◆ 碳金`** (`◆ Obsidian` / `◆ Carbon`) in the top bar to switch instantly between halo-rimmed obsidian and 2×2 carbon-fiber weave with 18K machined scales (`doctor.setSkin`).
- **Instant Language Toggle**: Click the `EN` / `中` capsule in the panel header at any time—the UI, status bar, notifications, and Python audit engine re-sync immediately.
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

- **`v1.7.0` 已合并闲置工作区只读回收引导与独占构建缓存统计**：
  - **已合并闲置子工作区只读回收**：只读识别关联 PR 已合并、工作树干净的闲置子工作区，包括传统 `git branch --merged` 认不出的 Squash 合并。活跃 PTY、不可核验的终端、运行中的 Agent、默认主干分支、合并头失配，以及合并后新增的未推送本地提交，一律 Fail-Closed，不给出回收命令。只提供可复制的官方受管命令 `orca worktree rm --worktree <selector> --delete-branch`（绝不带 `--force`），不直接删文件，也不写 SQLite。
  - **闲置工作区独占构建缓存统计（联动 CleanNest）**：用 `os.scandir` 扫描闲置子工作区的 `node_modules`、`.next`、`target`、`.venv` 等缓存，每个条目只 `stat` 一次；按 `(st_dev, st_ino)` 去重，`st_nlink > 1` 的硬链接共享块不计入，避免 pnpm 等硬链接把体积报大。单次扫描最多 50,000 条、最长 2 秒。双语侧栏新增「闲置工作区 / Idle worktrees」抽屉，按 `<工作区名>/<缓存类型>` 列出，并引导到 [CleanNest](https://cleannest.si) 核对后再清理；Doctor 不删文件。
- **`v1.6.0` 三层 Bot 配置与 24 小时上下文账本**：Bot 水位新增「三层 & Token」和「会话体积」两个子视图。三层视图显示每个 Bot 的 Agent、启动模型、启动力度，以及主会话当前模型与力度（含漂移）。只读汇总最近 24 小时每轮 `contextUsage`（已上报、估算，或只有轮次没有 token 时如实显示 N/A），并把未归属的子工作区 worker 按提供方合计。五条通用错配规则（已退出的 Argon、高频重型 Carbon、过高力度、未钉选模型、主会话漂移）高亮对应层并给出可复制的 `orca bot set` 命令。规则只看 agent、模型、力度和 24 小时轮次，不按 Bot 名字写死。引擎水位只显示提供方、套餐和用量百分比。
- **`v1.5.0` 多 Bot 舰队伴生 SRE 舱**：在 Orca v1.4.308+ 上折叠通用工作区清理和闲置仓库隐藏，改由系统自带的 Easier disk cleanup 承接。新增群聊漏显找回（对照回复意图与已发布回复，侧栏只显示摘录体积和所属 Bot，可复制找回指令和直跳指令，体检结果不含原文）以及主聊天文本 / zstd 工具体积对照，并提供 `orca bot new-chat`（旧主聊天留在历史里）。僵尸外部 worker、卡死调度和孤儿 MCP 清理仍保留。侧栏继续使用黑曜与碳金两套皮肤。
- **`v1.4.5` 商店与文档视觉焕新**：将 [cover.png](assets/cover.png)、[screenshot-zh.png](assets/screenshot-zh.png)、[screenshot-en.png](assets/screenshot-en.png)、[screenshot-light.png](assets/screenshot-light.png) 全部重制为最新 **A1 黑曜 ⇄ A3 锻造碳金** 实装界面（脱敏示范数据），同步更新 Orca 插件商店图注与双材质切换指引。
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
   - **在线零中断安全优化（`Doctor: 1-Click Safe Optimize`）**：计算 0–100 流畅度评分并追踪标签页、`agent-session-domain.db`、AI Vault 与进程内存压力；将轮转日志与超出最新 2 份的旧库备份移入废纸篓、释放官方 `reclaimable` 滞留 Worker 终端、二次 `ps` `ppid=1` 校验清退孤儿进程。闲置 Git 仓库隐藏和过期 worktree 清理在 Orca v1.4.308 之前仍可执行；v1.4.308+ 由系统 Easier disk cleanup 承接，Doctor 不再把它们放进优化队列。
   - **6 项客户端流畅度设置只读核查**：只读核查窗口毛玻璃、AI Vault 无限历史索引、聊天停止与 Agent 休眠阈值、显示 Git 忽略文件、PR 自动刷新与标签页数；列出对应 Orca 设置菜单精确路径并支持一键复制待调清单，改完后自动变绿。
3. **免 SSH 编队与工作区监控**：
   - 自动汇总本机 **Orca 三进程（Main / 渲染 / Helpers）**内存拆解与 Top 5 重度活跃工作区负载；
   - 通过 Orca 原生配对通道探测远程服务器（自动剔除本机自回环与重复 `runtimeId`），离线节点保留断连前最后一次 CPU/RAM 读数；
   - 内置 **发送测试通知（Test Alert）**、睡眠唤醒 45s 宽限期与每小时 6 条通知防打扰限流。
4. **CleanNest 联动 & 统一内存光谱**：接入 [CleanNest](https://github.com/n9896027/CleanNest) 展示 30m 核心热力波形与统一内存分层；未安装时使用 POSIX 系统基线零报错运行，并提供 `brew install --cask n9896027/tap/cleannest` 快捷安装卡。自 `v1.7.0` 起另统计闲置工作区的独占构建缓存（只读，`st_nlink > 1` 的硬链接共享块不计入），清理请到 [CleanNest](https://cleannest.si) 核对；Doctor 不删文件。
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
