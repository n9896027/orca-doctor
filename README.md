# Doctor for Orca

Seven read-only checks for Orca with a **brush-calligraphy `SSS–C` machine-wide token rank**, **Auto-Slim 0-token disk hygiene**, **40/80 MiB work-tab bloat recovery**, and **zero-`.pyc` plugin integrity protection** — all without model calls during scans.

**7 项只读检查**全面护航 Orca：内置**游戏成就级毛笔书法 `SSS–C` 全机去重 Token 算力天梯**、**Auto-Slim 红绿分级 0-Token 磁盘缓存自愈**、**40/80 MiB 工作标签页物理体积止血**，以及 **Python 3.14 零 `.pyc` 插件完整性哈希保护**，巡检全程零模型调用。

[Install in Orca · 在 Orca 中安装](orca://plugins/n9896027.doctor?catalog=community) · [Plugin Store · 插件商店](https://orca.dev/plugins/n9896027/orca-doctor) · [English](#english) · [简体中文](#简体中文) · [Release notes · 更新记录](#release-highlights)

最新正式版 / Latest release: [v1.8.4](https://github.com/n9896027/orca-doctor/releases/tag/v1.8.4)

[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.8.4-60a5fa.svg)](https://orca.dev/plugins/n9896027/orca-doctor)
[![License: MIT](https://img.shields.io/badge/License-MIT-34d399.svg)](LICENSE)

```bash
orca plugin install n9896027/orca-doctor
```

## English

Open **Doctor** in the Orca sidebar. Switch skins (`◆ Obsidian` / `◆ Carbon Gold`) or languages (`EN` / `中`) in the top bar. It requires Orca **>=1.4.259** and Python 3. On macOS, [CleanNest](https://github.com/n9896027/CleanNest) optionally adds live thermal curves and unified memory breakdowns.

### What’s included in v1.8.0–v1.8.4

- **Brush-calligraphy `SSS–C` token rank & daily peak**: Deduplicated local accounting across Antigravity, Codex, Claude Code, Pi, OpenCode, and other Orca sessions with rolling 30-day monthly estimates, exact local-day peaks, and an offline SVG calligraphy emblem (`SSS` through `C`).
- **Auto-Slim 0-token disk hygiene**: Red/green allowlisted cleanup for idle build caches, Playwright N-1 caches, unreferenced Hugging Face blobs, and retired MLX KV caches — previewable, fail-closed on open file handles, and logged to a 100-entry JSONL ledger.
- **Work-tab 40/80 MiB bloat detection & clean-tab handoff**: Compares the Orca journal against the sampled Antigravity SQLite DB plus WAL (`40 MiB` warning / `80 MiB` critical), with one-click `HANDOFF.md` prompt copy and clean-tab launch.
- **Zero-`.pyc` plugin integrity protection**: Prevents Python 3.14 bytecode cache writes (`sys.dont_write_bytecode`, `-B`, `PYTHONDONTWRITEBYTECODE=1`) across worker, CLI, and precheck entrypoints so Orca’s plugin content hash never drifts.

### When a small journal hides a large conversation

**Work tabs · Warning at 40 MiB · Critical at 80 MiB**

A tab with a 2 MiB journal, a 36 MiB conversation database and a 6 MiB write-ahead log (WAL) measures **42 MiB**. Doctor compares the journal with the sampled database plus WAL and uses the larger value. The database check covers Antigravity SQLite conversations only. Home Chats and group sessions have separate limits.

Paste the handoff prompt into the original chat to save the task, constraints and progress in `HANDOFF.md`. When the launch settings are available, **Open Clean Tab** requests a new chat in the same workspace. Orca may open a terminal instead. Doctor leaves the original session open and sends no prompt.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshot-light.png">
  <img src="assets/screenshot-en.png" alt="Doctor sidebar with seven checks, bot activity and automation schedules">
</picture>

### Seven read-only checks

| Check | What to look for |
| --- | --- |
| Runtime | Unreachable services, rising renderer memory and stalled external terminals |
| Conversations | Large work tabs, Home Chat text and compressed tool output, group history and model changes |
| Automations | Repeated triggers, missing deadlines, overlapping schedules and failed or stalled runs |
| Plugins | Restart loops and recurring errors in plugin logs |
| Bot and group rules | Missing reply rules and replies recorded locally but absent from the room |
| MCP permissions | Shared high-privilege tools and gaps in bot isolation |
| System resources | Memory and disk pressure, orphaned helpers and paired server load |

The sidebar remembers dismissed alerts and recent bot consultations. Older short IDs carry over only when they identify one automation or dispatch. If a prefix matches several items, review each alert separately.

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

在 Orca 侧栏打开 **Doctor**，顶栏支持随时切换双材质皮肤（`◆ 黑曜` / `◆ 碳金`）与中英文（`EN` / `中`）。运行环境为 Orca **>=1.4.259** 和 Python 3。macOS 用户可选装 [CleanNest](https://github.com/n9896027/CleanNest)，查看更多温度曲线和统一内存明细。

### v1.8.0–v1.8.4 核心能力

- **游戏成就级毛笔书法 `SSS–C` 全机去重 Token 算力天梯**：离线聚合去重统计 Antigravity、Codex、Claude Code、Pi、OpenCode 与其他 Orca 会话，按近 30 天滚动折算月均消耗与单日高峰，在首屏中枢呈现 `SSS` 至 `C` 六档毛笔书法大印记与段位进度尺。
- **Auto-Slim 红绿分级 0-Token 磁盘缓存自动自愈**：基于严格白名单与进程句柄安全锁（fail-closed），预览并自动回收闲置构建缓存、Playwright N-1 缓存、无引用 Hugging Face 残块与退役 MLX KV 缓存，保留最近 100 条 JSONL 审计台账。
- **单工作页 `40/80 MiB` 物理体积检测与纯净页止血**：对比 Orca 日志与底层 Antigravity SQLite 数据库 + WAL 采样体积，40 MiB 预警、80 MiB 严重告警，支持一键复制 `HANDOFF.md` 交接提示词并按同配置新开纯净对话。
- **Python 3.14 零 `.pyc` 插件完整性哈希保护**：在 Worker、CLI 与定时巡检全链路启用 `sys.dont_write_bytecode = True`、`-B` 与 `PYTHONDONTWRITEBYTECODE=1`，杜绝 `__pycache__` 触发 Orca 插件完整性校验漂移。

### 日志只有几兆，为什么标签页仍然很大？

**工作标签页 · 40 MiB 预警 · 80 MiB 严重告警**

假设 Orca 日志占 2 MiB，底层会话数据库占 36 MiB，预写日志（WAL）占 6 MiB。Doctor 会将数据库和 WAL 的采样值相加，再与 Orca 日志比较，取较大值 **42 MiB**。底层文件检查仅覆盖 Antigravity 的 SQLite 会话。Bot 主聊天和群成员会话另有各自的阈值。

换页前，可将交接提示词粘贴到原对话中，让助手把目标、限制和进度写入 `HANDOFF.md`。启动配置齐全时，点击「按相同配置新建对话」，Orca 会尝试在原工作区打开新聊天。Orca 也可能打开终端。原对话会保留，提示词由你自行发送。

![Doctor 中文侧栏中的会话体积、Bot 活动和自动化排期](assets/screenshot-zh.png)

### 7 项只读检查

| 检查项 | 可以发现的问题 |
| --- | --- |
| 运行状态 | 服务无法连接、渲染进程内存持续增长、外部终端停滞 |
| 会话体积 | 工作标签页过大、主聊天文本或压缩工具输出堆积、群聊历史膨胀、模型配置变化 |
| 自动化 | 重复触发、缺少截止时间、定时任务冲突、运行失败或卡住 |
| 插件 | 反复重启、插件日志持续报错 |
| Bot 与群聊规则 | 缺少回复规则、本地已有记录但群里没有显示的回复 |
| MCP 权限 | 多个 Bot 共用高权限工具、隔离配置不当 |
| 系统资源 | 内存或磁盘空间不足、辅助进程残留、配对服务器负载过高 |

侧栏会记住已忽略的提醒和近期会诊记录。旧版短 ID 能唯一对应一条自动化或派发记录时，原有记录会自动沿用。若多个对象的前缀相同，提醒会保留，供你逐条核对。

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
### What's New in v1.8.4 (2026-12-23)

#### Changed
- **Brush-Calligraphy `SSS–C` Hero Hierarchy / 游戏成就级毛笔书法 `SSS–C` 算力主视觉**: Rebuilt the hero card into a three-tier visual hierarchy inside the 380px sidebar (compact tactical leverage/smoothness header, centerpiece offline SVG brush-calligraphy rank emblem with staggered `SS`/`SSS` strokes, dry-brush feibai texture, vermilion seal chop and sword-guard 6-grade scale, plus an engine-share evidence footer) tuned for Obsidian, Forged Carbon Gold, and Light themes. Glyph vectors are extracted offline from open-source Ma Shan Zheng (SIL OFL 1.1). / 重构 380px 侧栏首屏三层信息主次：顶栏压缩为紧凑双栏战术副表头，中枢突出离线矢量毛笔书法 `SSS–C` 大印记（错落连携挥毫、枯笔飞白、朱砂篆印角章与段位专属金属浮雕）+ 头衔战绩与紧凑六档剑格进度尺，底栏收敛为 6 引擎占比与幂律底注，全面适配黑曜、碳金与浅色模式。
- **Refreshed Anonymized Store Showcase (`assets/*.png`) / 脱敏商店高清图刷新**: Re-rendered `cover.png`, `screenshot-zh.png`, `screenshot-en.png`, and `screenshot-light.png` at `1600×1000` using strictly anonymized engineering fixtures with PNG metadata stripped. / 使用 100% 脱敏通用工程数据重绘 4 张 `1600×1000` 商店高清展示图并剥离所有 PNG 辅助元数据块。

#### Summary of v1.8.0–v1.8.4 Highlights
- **Machine-wide Deduplicated Token Rank / 全机去重 Token 算力天梯**: Six-engine deduplicated accounting with rolling 30-day monthly run rate, exact local-day peak, and six-grade `SSS–C` calligraphy achievement scale.
- **Auto-Slim 0-Token Disk Hygiene / Auto-Slim 红绿分级磁盘自动自愈**: Strict allowlist cleanup for idle build caches, Playwright N-1 caches, unreferenced Hugging Face blobs, and retired MLX KV caches with a 100-entry JSONL audit ledger.
- **Work-Tab Bloat & Clean-Tab Handoff / 工作页体积检测与纯净页止血**: Measures the larger of the Orca journal and sampled Antigravity DB + WAL (warning at 40 MiB, critical at 80 MiB), with one-click `HANDOFF.md` prompt copy and clean-tab launch. / 对比 Orca 日志与底层 Antigravity SQLite + WAL 采样体积（40 MiB 预警、80 MiB 严重告警），支持一键复制 `HANDOFF.md` 交接提示并新开纯净页。
- **Zero-`.pyc` Plugin Integrity Protection / Python 3.14 零 `.pyc` 完整性保护**: Enforces `sys.dont_write_bytecode = True`, `python3 -B`, and `PYTHONDONTWRITEBYTECODE=1` across worker, CLI, and precheck entrypoints to prevent plugin integrity hash drift.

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
