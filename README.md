# Doctor for Orca

**SSS–C brush-calligraphy token rank certification** (`帝 / 王 / 公 / 侯 / 伯 / 子` noble-title seals), **Auto-Slim 0-token safe disk hygiene**, **40/80 MiB work-tab bloat recovery**, and **seven read-only checks** with calm 4-level noise reduction and zero-`.pyc` integrity protection — all without model calls during scans.

**六档毛笔书法算力认证**（`SSS–C` + `帝 / 王 / 公 / 侯 / 伯 / 子` 专属爵位朱印）、**Auto-Slim 0-Token 磁盘自动瘦身**、**40/80 MiB 工作页膨胀止血**与 **7 项只读检查**（4 级静默降噪 + 零 `.pyc` 完整性保护），巡检全程零模型调用。

[Install in Orca · 在 Orca 中安装](orca://plugins/n9896027.doctor?catalog=community) · [Plugin Store · 插件商店](https://orca.dev/plugins/n9896027/orca-doctor) · [English](#english) · [简体中文](#简体中文) · [Release notes · 更新记录](#release-highlights)

最新正式版 / Latest release: [v1.8.6](https://github.com/n9896027/orca-doctor/releases/tag/v1.8.6)

[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.8.6-60a5fa.svg)](https://orca.dev/plugins/n9896027/orca-doctor)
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
| Runtime | Unreachable services, rising renderer memory and stalled external terminals |
| Conversations | Large work tabs, Home Chat text and compressed tool output, group history and model changes |
| Automations | Repeated triggers, missing deadlines, overlapping schedules and failed or stalled runs |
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
| 运行状态 | 服务无法连接、渲染进程内存持续增长、外部终端停滞 |
| 会话体积 | 工作标签页过大、主聊天文本或压缩工具输出堆积、群聊历史膨胀、模型配置变化 |
| 自动化 | 重复触发、缺少截止时间、定时任务冲突、运行失败或卡住 |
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
### What's New in v1.8.6 (2026-12-24)

#### Added
- **Permanent Mute for Codex-Managed High-Privilege MCPs / Codex 托管高权限 MCP 一键永久静默**: High-privilege Codex global MCP alerts now offer a **Mute forever** (`永久静默`) button on the merged self-heal strip. A muted server stays off the cards and out of the self-heal count across rescans, Orca restarts, and later `config.toml` rewrites, and it is restored from the existing muted-items (`N 已忽略 ↺`) control. / 高权限 Codex 全局 MCP 告警新增「永久静默」按钮：静默后在重扫、Orca 重启及 `config.toml` 再次被改写后都不再出卡片、不计入一键自愈数量，可通过既有「已忽略 ↺」入口随时恢复检测。
- **Revert Tracking After Codex Desktop Rebuilds / 桌面端重建后的反弹提示**: When a server that Doctor already disabled comes back because the Codex desktop app rebuilt its section, the card now says when it was disabled, why it returned, and that it can be disabled again or muted for good. / 当已禁用的服务被 Codex 桌面端重建而重新出现时，卡片会说明上次禁用时间、复发原因，以及可再次禁用或永久静默。

#### Changed
- **Clearer Merged Self-Heal Strip / 合并自愈条更清楚**: The merged strip now lists every Codex-managed MCP item with its own mute button and explains why a returned item came back, while the work-tab bloat guard (warning at 40 MiB, critical at 80 MiB) stays a separate per-item action, so the strip only batches what Doctor can really fix. / 合并自愈条现在逐项列出 Codex 托管的 MCP 及其静默按钮，并说明复发项为何回来；工作页体积守护（40 MiB 预警、80 MiB 严重告警）仍为独立的单项操作，合并条只批处理 Doctor 能真正修好的项。

#### Fixed
- **Atomic High-Privilege MCP Self-Heal / 高权限 MCP 原子自愈与字节级回滚**: Disabling a Codex global MCP, one item at a time or through **Self-Heal N items**, now writes atomically with a private backup, proves the rewrite before touching the file, and restores the exact previous bytes whenever `codex` does not confirm the result. Quoted or commented section headers and CRLF files are handled without disturbing neighbouring tables or comments, and the scan reads the `CODEX_HOME` Codex actually uses. / 禁用 Codex 全局 MCP（单条或「一键自愈 N 项」）现在原子写入并留私有备份，写入前先自证结果，`codex` 未确认时按原字节回滚；支持带引号或注释的节头与 CRLF 文件，不破坏相邻配置与注释，并读取 Codex 实际使用的 `CODEX_HOME`。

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
