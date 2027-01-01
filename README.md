# Doctor for Orca

**SSS–C brush-calligraphy token rank certification** (`帝 / 王 / 公 / 侯 / 伯 / 子` noble-title seals), **Auto-Slim 0-token safe disk hygiene**, **40/80 MiB work-tab bloat recovery**, and **seven read-only checks** with calm 4-level noise reduction and zero-`.pyc` integrity protection — all without model calls during scans.

**六档毛笔书法算力认证**（`SSS–C` + `帝 / 王 / 公 / 侯 / 伯 / 子` 专属爵位朱印）、**Auto-Slim 0-Token 磁盘自动瘦身**、**40/80 MiB 工作页膨胀止血**与 **7 项只读检查**（4 级静默降噪 + 零 `.pyc` 完整性保护），巡检全程零模型调用。

[Install in Orca · 在 Orca 中安装](orca://plugins/n9896027.doctor?catalog=community) · [Plugin Store · 插件商店](https://orca.dev/plugins/n9896027/orca-doctor) · [English](#english) · [简体中文](#简体中文) · [Release notes · 更新记录](#release-highlights)

最新正式版 / Latest release: [v1.9.1](https://github.com/n9896027/orca-doctor/releases/tag/v1.9.1)

[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.9.1-60a5fa.svg)](https://orca.dev/plugins/n9896027/orca-doctor)
[![License: MIT](https://img.shields.io/badge/License-MIT-34d399.svg)](LICENSE)

```bash
orca plugin install n9896027/orca-doctor
```

![Doctor for Orca v1.8.5 Dual-Skin Showcase](assets/cover.png)

## English

Open **Doctor** in the Orca sidebar. Switch skins (`◆ Obsidian` / `◆ Carbon Gold`) or languages (`EN` / `中`) in the top bar. It requires Orca **>=1.4.259** and Python 3. On macOS, [CleanNest](https://github.com/n9896027/CleanNest) optionally adds live thermal curves and unified memory breakdowns.

### Highlight 1 · SSS–C Brush-Calligraphy Token Rank Certification

Doctor aggregates local session logs across **Antigravity, Codex, Claude Code, OpenCode, and Pi** with machine-wide deduplication (zero cloud upload, zero message prose read) to compute your rolling 30-day monthly token run rate, exact local-day peak, and per-engine share. Each tier renders an offline pure-vector brush-calligraphy badge paired with a dedicated vermilion noble-title seal (`帝 / 王 / 公 / 侯 / 伯 / 子`, zero `<text>` or external font dependency; `SSS` carries a restrained double-frame Emperor seal).

| Rank | Seal | Monthly Run Rate | Title | Global Percentile |
| :---: | :---: | :--- | :--- | :--- |
| `SSS` | 帝 | ≥30B/mo | 24/7 Unattended Fleet | Top `<0.01%` |
| `SS` | 王 | 8B–30B/mo | Autonomous Fleet | Top `0.01%–0.1%` |
| `S` | 公 | 1.5B–8B/mo | Parallel Orchestrator | Top `0.1%–1%` |
| `A` | 侯 | 300M–1.5B/mo | Heavy Agentic Builder | Top `1%–5%` |
| `B` | 伯 | 50M–300M/mo | Daily Coding Mainstay | Top `5%–25%` |
| `C` | 子 | `<50M/mo` | Light Chat & Assist | Standard `75%` |

### Highlight 2 · Auto-Slim 0-Token Safe Disk Hygiene

Keep local disks lean without spending a single model token. Auto-Slim safely reclaims idle worktree build caches, Playwright `N-1` browser caches, unreferenced Hugging Face blobs, and retired MLX KV caches under a fail-closed open-handle guard, recording every run in a 100-entry JSONL audit ledger that can be paused or inspected anytime.

- **Plain-language metrics**: Displays **`Free / Slim / Review`** with full tooltips (lossless reclaimable cache vs. items needing manual review).
- **Clean dual-state footer**: Shows an actionable sized button (for example **`Slim now · 1.8G`**) whenever lossless space can be reclaimed, and hides the button at `0G` to show a calm **`All clear · Auto-slim active`** (or **`Nothing to slim right now`** when paused) status line.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshot-light.png">
  <img src="assets/screenshot-en.png" alt="English Doctor sidebar showing SS token rank with King seal, Auto-Slim disk hygiene, calm 4-level matrix and seven read-only checks">
</picture>

### Work-Tab Bloat Recovery & Reliable Handoff

**Work tabs · Warning at 40 MiB · Critical at 80 MiB**

A tab with a 2 MiB journal, a 36 MiB conversation database and a 6 MiB write-ahead log (WAL) measures **42 MiB**. Doctor compares the journal with the sampled database plus WAL and uses the larger value. The database check covers Antigravity SQLite conversations only. Home Chats and group sessions have separate limits.

- **One-click OS clipboard handoff**: **Copy Handoff** uses a 4-tier cascade (host API → `navigator.clipboard` → `copy`-event verified offscreen `textarea` → `trusted-worker` OS clipboard via `stdin` to `pbcopy` / `wl-copy` / `xclip` / `xsel` / `clip`) with an auto-select manual fallback box if no desktop clipboard exists.
- **Instant dismiss & persistent rotation**: Clicking **Open Clean Tab** requests a matching chat in the same workspace without sending a prompt, immediately dismisses the bloat card, and persists the rotated session size so rescans stay quiet unless the old tab grows significantly again or crosses into critical severity. Doctor leaves the original session open so you can save `HANDOFF.md` first.

### Seven read-only checks

The top 7-key strip uses calm 4-level signaling (`ok` / `advisory` / `warning` / `error`): pure trends, incomplete scans, light caches, and minor orphan counts stay visually calm without glowing yellow frames, while actionable issues and real faults remain highlighted.

| Check | What to look for |
| --- | --- |
| Runtime | Unreachable services, rising renderer memory, stalled external terminals, worker startup crashes and silently stalled `working`/`in_progress` items |
| Conversations | Large work tabs, Home Chat text and compressed tool output, group history and model changes |
| Automations | Repeated triggers, missing deadlines, overlapping schedules, failed/stalled runs and unhealthy default model or quota-ledger routes |
| Plugins | Restart loops and recurring errors in plugin logs |
| Bot and group rules | Missing reply rules and replies recorded locally but absent from the room |
| MCP permissions | Shared high-privilege tools and gaps in bot isolation (incomplete scans report truthfully without false violation claims) |
| System resources | Memory and disk pressure, orphaned helpers and paired server load |

The sidebar remembers dismissed alerts, rotated work tabs, and recent bot consultations. Older short IDs carry over only when they identify one automation or dispatch. If a prefix matches several items, review each alert separately.

### What can change

Doctor runs as a `trusted-worker` with your account’s access to the machine. Review the source and requested permissions before installation.

| Action | Effect |
| --- | --- |
| Scan | Reads SQLite with `mode=ro` and normal WAL coordination. No database edits, forced restarts or model calls. Paired server checks are on by default. Turn off `monitorPairedServers` to skip them. |
| Review cleanup | Shows eligible idle worktrees and estimates exclusive cache space, excluding shared hard links. Workspace cleanup is preview-only. Review the suggested command before running it yourself. |
| Fix or optimize | Selected actions can change schedules, disable a plugin, move logs or backups to Trash, release workers or send `SIGTERM` to verified orphan helpers. Editing a bot’s `SOUL.md` has no automatic undo. MCP configuration changes create a backup. |
| Ask a bot | Sends diagnostic details to the selected bot and may use its model quota. A separate action stops an external worker. |

### Read-only CLI

From the repository root, run the full audit without paired server probes, or inspect Home Chats alone.

```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang en --no-fleet --json
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang en --home-chat-only --json
```

Exit codes are **0** for healthy, **1** for warning and **2** for error. In `dimensions`, check `homeChatScan` before using the results. If it is `incomplete`, inspect `homeChatScanReason`. On older databases, `missing_live_work` means activity is unknown even when sizes are available. An empty list of findings alone cannot establish a clean scan.

<details>
<summary>Optional optimization · Changes local state</summary>

Review the actions above first. This command can move files to Trash, release workers and stop verified orphan helpers.

```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py optimize --scope safe --lang en --json
```

</details>

## 简体中文

在 Orca 侧栏打开 **Doctor**，顶栏支持随时切换双材质皮肤（`◆ 黑曜` / `◆ 碳金`）与中英文（`EN` / `中`）。运行环境为 Orca **>=1.4.259** 和 Python 3。macOS 用户可选装 [CleanNest](https://github.com/n9896027/CleanNest)，解锁 30 分钟硬件温度曲线与统一内存光谱。

### 核心卖点 ① · 六档毛笔书法算力认证（SSS–C + 帝王公侯伯子朱印）

离线聚合去重统计本机 **Antigravity、Codex、Claude Code、OpenCode、Pi** 等全引擎会话日志（绝不上传原文、绝不读取消息正文），实时核算近 30 天滚动月均 Token、本地单日高峰与各引擎占比。每一档均配有纯离线矢量毛笔书法大印记与专属爵位朱印（`帝 / 王 / 公 / 侯 / 伯 / 子`，零 `<text>`、零外部字体依赖；`SSS` 帝印配克制双框御印）。

| 档位 | 朱印 | 月均算力 | 认证称号 | 全球分位 |
| :---: | :---: | :--- | :--- | :--- |
| `SSS` | 帝 | ≥300亿/月 | 全时无人舰队 | 全球 Top `<0.01%` |
| `SS` | 王 | 80–300亿/月 | 自治舰队 | 全球 Top `0.01%–0.1%` |
| `S` | 公 | 15–80亿/月 | 多路并行编排 | 全球 Top `0.1%–1%` |
| `A` | 侯 | 3–15亿/月 | 重度开发单兵 | 全球 Top `1%–5%` |
| `B` | 伯 | 0.5–3亿/月 | 日常编码主力 | 全球 Top `5%–25%` |
| `C` | 子 | `<0.5亿/月` | 轻度对话辅助 | 全球常规 `75%` |

### 核心卖点 ② · Auto-Slim 0-Token 磁盘自动瘦身

后台 **0-Token** 安全回收闲置工作区构建缓存、旧版浏览器缓存（Playwright `N-1`）、孤立模型 blobs 与退役 MLX KV 缓存，内置文件句柄安全锁（fail-closed），保留最近 100 次瘦身操作台账，可随时溯源或一键暂停。

- **指标直白无黑话**：面板清晰展示 **`可用 / 可瘦 / 待确认`**，悬浮提示完整解释无损可清理缓存与需人工确认预警。
- **底部双态不矛盾**：存在无损可瘦空间时直接显示带容量的手动瘦身按钮（如 **`立即无损瘦身 · 1.8G`**）；可瘦容量为 `0G` 时自动隐藏按钮，切换为极简静默态 **`无需手动 · 自动守护中`**（暂停时显示 **`当前无可无损清理项`**）。

![Doctor 中文侧栏展示 SS 毛笔算力认证王印、Auto-Slim 自动瘦身、4 级降噪微键条与工作页止血](assets/screenshot-zh.png)

### 工作页膨胀止血与可靠一键交接

**工作标签页 · 40 MiB 预警 · 80 MiB 严重告警**

假设 Orca 日志占 2 MiB，底层会话数据库占 36 MiB，预写日志（WAL）占 6 MiB。Doctor 会将数据库和 WAL 的采样值相加，再与 Orca 日志比较，取较大值 **42 MiB**。底层文件检查仅覆盖 Antigravity 的 SQLite 会话。Bot 主聊天和群成员会话另有各自的阈值。

- **跨平台真剪贴板一键复制**：「复制交接提示」内置 4 级可靠复制管线（宿主原生 API → `navigator.clipboard` → 经 `copy` 事件核验的离屏 `textarea` → `trusted-worker` 经 `stdin` 无 shell 写入 macOS `pbcopy` / Linux `wl-copy`·`xclip`·`xsel` / Windows `clip`），仅当前后端全不可用时展示点击自动全选文本框。
- **新建对话即收起 + 持久化防复弹**：点击「按相同配置新建对话」在原工作区打开纯净对话后，告警卡片立即收起并持久化记录旧页轮换状态与当时字节体积，后续刷新不再重复打扰；仅当旧页继续显著膨胀或升级为严重告警时才重新预警。原对话保持打开，方便先保存 `HANDOFF.md`。

### 7 项只读检查

顶部 7 维微键采用克制的 4 级降噪信号（`ok` / `advisory` / `warning` / `error`）：纯趋势观察、扫描不完整、轻度缓存与少量孤儿静默展示为「可稍后」，绝不亮刺眼黄框黄光；真实故障与可一键修复项保持清晰警示。

| 检查项 | 可以发现的问题 |
| --- | --- |
| 运行状态 | 服务无法连接、渲染进程内存持续增长、外部终端停滞、子代理启动早死及进行中任务静默挂死 |
| 会话体积 | 工作标签页过大、主聊天文本或压缩工具输出堆积、群聊历史膨胀、模型配置变化 |
| 自动化 | 重复触发、缺少截止时间、定时任务冲突、运行失败或卡住、默认模型与额度路由指向故障/急停池 |
| 插件 | 反复重启、插件日志持续报错 |
| Bot 与群聊规则 | 缺少回复规则、本地已有记录但群里没有显示的回复 |
| MCP 权限 | 多个 Bot 共用高权限工具、隔离配置不当（仅扫描不全时如实提示，不误报越权） |
| 系统资源 | 内存或磁盘空间不足、辅助进程残留、配对服务器负载过高 |

侧栏会记住已忽略的提醒、已轮换的工作页和近期会诊记录。旧版短 ID 能唯一对应一条自动化或派发记录时，原有记录会自动沿用。若多个对象的前缀相同，提醒会保留，供你逐条核对。

### 哪些操作会改变系统？

Doctor 以 `trusted-worker` 方式运行，拥有当前用户在本机的访问权限。安装前请核对源码和所申请的权限。

| 操作 | 影响 |
| --- | --- |
| 扫描 | 以 `mode=ro` 读取 SQLite，保留正常的 WAL 协调机制。扫描不改数据库、不强制重启 Orca，也不调用模型。默认检查配对服务器，可关闭 `monitorPairedServers`。 |
| 查看清理建议 | 列出符合条件的闲置工作树，估算独占缓存占用，排除共享硬链接。工作区清理只提供预览，需自行核对并执行命令。 |
| 修复或优化 | 所选操作可能调整排期、停用插件、将日志或备份移入废纸篓、释放终端，或向核验过的孤立辅助进程发送 `SIGTERM`。修改 Bot 的 `SOUL.md` 无法自动撤销。修改 MCP 配置前会创建备份。 |
| 发起会诊 | 将诊断信息发送给指定 Bot，可能消耗模型额度。停止外部任务需要单独操作。 |

### 只读命令行

在仓库根目录运行。第一条检查全部 7 项并跳过配对服务器，第二条只检查 Bot 主聊天。

```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang zh --no-fleet --json
python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit --lang zh --home-chat-only --json
```

退出码 **0** 表示正常，**1** 表示预警，**2** 表示错误。读取结果时，先看 `dimensions` 中的 `homeChatScan`。若值为 `incomplete`，请查看 `homeChatScanReason`。旧库返回 `missing_live_work` 时，仍可查看已测得的体积，但无法确认会话是否空闲。即使告警列表为空，也不能据此判定扫描完整。

<details>
<summary>可选优化操作 · 会改变本机状态</summary>

请先核对上表中的操作范围。此命令可能将文件移入废纸篓、释放终端或停止已核验的孤立辅助进程。

```bash
python3 skills/orca-doctor/scripts/orca_doctor_cli.py optimize --scope safe --lang zh --json
```

</details>

<a id="release-highlights"></a>
<!-- release-highlights:start -->
### What's New in v1.9.1 (2027-01-01)

#### Added
- **Per-Room Group Bloat Deck & Structured Room Cards / 群聊膨胀总卡与高密度群子卡**: Group-chat bloat alerts now render as one structured card per room (group or thread) instead of flat per-member alerts. Rooms with Mobile first-screen freeze risk share a single top red do-not-remove banner (why removing a single bot freezes tool logs into group messages + the safe 3-step replacement path), followed by one high-density room card per group showing the room name and seat-severity pills (`严重 1 席` / `偏高 4 席`), a tabular-nums Mobile first-screen comparison (`187 KB → 10.68 MB`), a compact member table with size-to-limit ratios and true tool-output share (`工具 70%`), and collapsible details. Per-member telemetry (`telemetry.groupChats`) preserves fine-grained rows. / 群聊膨胀告警重构为高密度群子卡：具备手机首屏冻结爆雷风险的膨胀群共享顶部唯一 1 条红色禁令（说明为何不可移出单个 Bot 与安全三步路径），下方每个超标群独立成卡，主视野聚焦群名与席位胶囊、等宽对齐的手机首屏对比、紧凑成员表（含体积/上限与真实工具占比）及默认折叠详情；`telemetry.groupChats` 仍保留单成员细粒度数据。
- **In-Group Schedule Dark-Mine Cross-Scan / 群内定时暗雷交叉扫描**: The read-only audit cross-scans enabled automations still running inside an audited group's `bot-group-member-*` session (ignoring schedules already moved to `--runs-in new`). Bound schedules stand out in red with redacted names and short IDs, while rooms with none show a calm `0 in-group schedules` (`0 群内定时`) root-cause bar and omit schedule steps from their copyable swap list. / 只读体检交叉扫描仍在被巡检群成员座位运行的启用中自动化（自动忽略已迁至 `--runs-in new` 的任务）：有绑定时以红色暗雷条列出脱敏任务名与短 ID，无绑定时以中性条标注「0 群内定时」且换群清单绝不夹带无关定时套话。
- **Executable Exits: Allowlisted Move Fix & Batch Commands / 可执行出口：迁定时自愈与一键复制**: Rooms with 1 bound schedule offer an allowlisted `move_automation_runs_in` action backed strictly by `orca automations edit <id> --runs-in new` (zero new plugin permissions, never writes SQLite); rooms with 2+ bound schedules add a **Copy all schedule move commands** button with real IDs; every room card carries **Copy group swap list** with the full bot roster and exact steps. / 恰绑 1 条定时提供白名单自愈按钮（仅走 `orca automations edit <id> --runs-in new`，零新增权限、绝不写 SQLite）；≥2 条定时提供「复制全部迁移定时命令」真实命令组；每张群子卡均附「复制换群清单」。

#### Changed
- **Consistent Decimal-MB Units & True Tool Share / 统一十进制 MB 单位与真实工具占比**: Group-chat bloat cards, member rows, first-screen projections, and evidence now format every size and threshold through one formatter (integer KB below 1000 KB, two-decimal MB above) and compute `blobPct` against the member session's actual total bytes without double-counting `output_blob`, eliminating mixed KB/MiB unit mismatches while keeping the 1500/3500/800/1800 KB triggers untouched. / 群聊膨胀卡片全链路统一单套单位格式化器（不足 1000 KB 显示整数 KB，以上显示两位小数十进制 MB），并以成员真实总字节核算工具占比（绝不重复累加 `output_blob`），彻底消除 KB 与 MiB 混排导致的数值违和，同时保持 1500/3500/800/1800 KB 触发阈值零漂移。

> Full release history: [CHANGELOG.md](CHANGELOG.md)
<!-- release-highlights:end -->

## Development · 开发验证

<details>
<summary>Run the checks from a source checkout · 在源码目录运行检查</summary>

```bash
python3 -m pytest -q -ra
python3 -m unittest discover -s tests -v
orca plugin types .
npm install --prefix .orca/typecheck --no-save --no-package-lock --ignore-scripts --no-audit --no-fund @types/node@22.19.17
npm exec --yes --package typescript@5.9.3 -- tsc --noEmit
orca plugin test .
orca plugin validate . --json
orca plugin check . --json
bash scripts/sync-release-metadata.sh --check
```

</details>

[Security · 安全说明](SECURITY.md) · [CLI reference · 命令参考](skills/orca-doctor/SKILL.md) · [MIT license · 许可证](LICENSE)

Polling, wake detection and paired server monitoring draw on [orca-fleet-monitor](https://github.com/mswdev/orca-fleet-monitor) (MIT).
