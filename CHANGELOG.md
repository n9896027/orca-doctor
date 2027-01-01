# Changelog

## [2.0.1] - 2027-01-01

### Added
- **Smart Triage Action Hub inside Classic Obsidian & Light Skins / 经典双皮肤无痕融入 Smart Triage 智能分诊中枢**: Preserves the classic Obsidian and Light dual-skin visual language — full SSS–C brush-calligraphy token rank stage (`帝 / 王 / 公 / 侯 / 伯 / 子` seals, with warm gilded-gold styling for Light-mode SSS rank badges), Auto-Slim hygiene card, calm single-row 7-key matrix, Apple-style collapsible details, and a quiet single-line footer — while introducing a deduplicated Smart Triage action card split into at most three queues (**Auto-Heal**, **Delegate to AI Butler**, and **Needs You**) with compact action buttons, monochrome linear SVG icons, and reconciled cross-view counts. / 完整保留经典黑曜与浅色双皮肤视觉体系（全幅六档毛笔算力认证与 `帝 / 王 / 公 / 侯 / 伯 / 子` 朱印舞台、浅色 SSS 暖鎏金调色、Auto-Slim 三态卡、单行一体静默 7 维微键槽、Apple 折叠细节清单与极轻单行页脚），以原装左缘 2px 细线语法无痕融入 Smart Triage 智能处置中枢：同类合并去重并自动降噪，收拢为**一键智能修复**、**交给 AI 管家闭环处理**（自动整理诊断要点并追踪 `AI 处理中` 与直达会话）与**仅需你手动处理**（主视野零底层技术术语，1 行 1 群极简呈现），全链路采用单色线性 SVG 图标。
- **Allowlisted Batch Self-Heal Engine (`smart_heal_all` & `doctor.smartHeal`) / 批量白名单安全自愈引擎**: Adds a strictly allowlisted batch self-heal flow covering low-risk reversible fixes (canceling stuck runs, rerunning failed jobs, schedule calibration, verified group schedule migration, safe online optimization, and lossless Auto-Slim) with independent per-step fail-closed isolation and itemized receipts (succeeded / routed to AI Butler / failed reasons). Existing work-tab bloat thresholds remain unchanged (warning at 40 MiB, critical at 80 MiB). / 新增受严格白名单约束的组合自愈流（覆盖取消停滞运行、重跑失败自动化、调度校准、合规群定时迁移、安全在线优化与无损瘦身），每步独立只读复核与 fail-closed 隔离，输出清晰逐项回执条；工作页膨胀阈值继续保持 40 MiB 预警与 80 MiB 严重告警。
- **Zero-Network Anonymized Native `<dialog>` Feedback / 原地免登录脱敏意见反馈**: Adds a quiet footer entry that opens a native `<dialog closedby="any">` feedback modal styled with the classic dual-skin tokens (with Safari backdrop fallback and IME-safe handling), offering 4 categories, a 600-character plain-text limit, optional contact, and sanitized local Markdown + pre-filled GitHub Issue link generation. Attaches only version, language, theme, OS, and safe error code — never screenshots, chat prose, room names, file paths, or credentials, with zero new plugin permissions. / 页脚右侧新增安静的「意见反馈」轻入口，原地呼出沿用经典双皮肤 Token 的原生 `<dialog>` 脱敏反馈弹窗（4 选 1 分类 + 600 字纯文本 + 选填联系方式），仅附带 5 项脱敏元信息，自动清洗路径、凭据与内部 ID 并生成脱敏 Markdown 与预填 GitHub Issue 链接，零新增权限、零隐私外发。

### Fixed
- **Eliminated Swallowed `exit 1` Errors & Smart Group-Schedule Permission Handoff / 彻底根治 `exit 1` 吞错与群定时权限边界闭环**: Unified JSON stdout error unpacking across all `orca` CLI invocations regardless of exit code, so structured `error.code` and `error.message` payloads are always surfaced instead of opaque `exit 1`. Automatically adds `--results-to chat` when migrating scheduled automations previously targeting `thread`, and returns structured `delegationSuggested: true` + owner `targetBot` when Orca group-room permissions block direct editing, routing the task seamlessly into the AI Butler queue. / 统一改造全链路 `orca` CLI 错误解包器，无论退出码是否为 0 均优先解析 stdout JSON 的真实错误原因与错误码，彻底消灭空洞的 `exit 1`；迁移原为 `resultsTo=thread` 的定时任务时自动补齐兼容参数；遇群聊编辑权限边界拒绝时返回结构化 `delegationSuggested` 与责任 Bot 名，无缝转交 AI 管家闭环代迁。
- **Sidebar UX & Theme Synchronization Polish / 侧栏体验与主题同步精修**: Theme toggle now truthfully synchronizes Obsidian / Carbon / Light state without cross-theme label drift; group detail toggles flip cleanly between **View details** and **Hide details** (`查看细节` / `收起细节`); manual room-swap tips stay strictly scoped to oversized rooms rather than build-cache entries; and both 375px and 520px viewports stay free of horizontal overflow. / 顶栏主题按钮真实同步黑曜 / 碳金 / 浅色状态（绝不双端同显）；群聊详情按钮准确翻转「查看细节」与「收起细节」；换群提示严格限定于群聊项不误盖缓存清理项；375px 与 520px 视口均保持零横向溢出。

## [1.9.1] - 2027-01-01

### Added
- **Minimal Smart Group Bloat Card & One-Click Action Loop / 极简智能群聊膨胀卡与一键闭环**: Replaced nested multi-card group bloat walls with a single calm, plain-language smart card (~180–220px collapsed): one clear headline and subtitle, one summary row per oversized room (with its next step), and one context-adaptive primary button. Full technical evidence (Mobile first-screen projections, per-member ratios and true tool-output shares, schedule IDs, and per-room copy/dismiss controls) stays neatly folded under **View details** (`查看细节`). / 群聊膨胀告警重构为极简智能卡片（默认收起仅 ~180–220px）：移除主视野冗余红框与底层技术术语，仅保留一句清晰操作说明、每群 1 行自然摘要与 1 个场景自适应主按钮；完整首屏预估、逐成员体积/上限、真实工具占比、定时短 ID 与单群独立复制/忽略全部收进「查看细节」折叠抽屉。
- **Allowlisted Batch In-Group Schedule Migration (`move_group_automations`) / 白名单安全批量迁定时**: Extended the read-only cross-scan (ignoring schedules already moved to `--runs-in new`) with an allowlisted batch move action (`move_group_automations:<ids>`, alongside single `move_automation_runs_in:<id>`). Every target ID is verified against current `groupBloat` findings and strictly checked read-only before running `orca automations edit <id> --runs-in new` sequentially, failing closed on any error with zero SQLite writes and zero new plugin permissions. When any room has bound schedules, one click on **Move schedules & copy swap list** (`一键迁定时并复制换群名单`) moves all bound schedules, copies the concise member roster, and transitions the card to the ready-to-swap state (**Copy swap list** + **Hand off to Bot**). / 扩展白名单批量迁定时能力（严格二次核验启用态与群成员座位绑定，零新增权限、绝不写 SQLite、遇错立即 fail-closed 止损）。任意群含未迁定时时，主按钮「一键迁定时并复制换群名单」自动完成全量安全迁移 + 复制极简换群名单 + 刷新切换为「待换群」态（主按钮自动收敛为「复制换群名单」+「交给 Bot 跟进」）。

### Changed
- **Concise Swap Rosters & Consistent Decimal-MB Units / 极简换群名单与统一十进制 MB 单位**: Copyable swap rosters now emit clean, directly actionable member lists (zero schedule chatter for 0-schedule rooms). All group-card detail metrics format sizes and thresholds through one formatter (integer KB below 1000 KB, two-decimal MB above) and compute `blobPct` against actual session bytes without double-counting `output_blob`, keeping the 1500/3500/800/1800 KB triggers at zero drift. / 换群名单精简为一眼照着拉人的极简格式（0 定时群零废话）；详情视图全链路统一单套单位格式化器（不足 1000 KB 显示整数 KB，以上显示两位小数十进制 MB）并以真实总字节核算工具占比，保持 1500/3500/800/1800 KB 触发阈值零漂移。

## [1.9.0] - 2026-12-31

### Added
- **Worker Startup Early-Failure & OpenCode Stream Error Detection / 子代理启动早死与 OpenCode 流式报错检测**: Read-only audit now scans recent dispatches, agent sessions, and tail-bounded OpenCode logs/SQLite (`?mode=ro`) to catch startup crashes (`<=120s`, zero output) caused by quota exhaustion, authentication failures, or invalid model/provider routes. Automatically suppresses noise once a newer healthy worker takes over the same item or worktree, or once the item settles. / 只读体检新增近期子代理派单、会话与尾部限长 OpenCode 日志/数据库（`?mode=ro`）巡检，精准识别额度耗尽、鉴权失败或无效模型/Provider 路由导致的启动即报错退出（`<=120s` 且零产出）；同一任务或工作区已有新健康 worker 接手或任务结单后自动去噪。
- **Silent Stale `working` / `in_progress` Item Watchdog / 进行中任务静默挂死守护**: Inspects `bot-items.sqlite` (`?mode=ro`) to surface items still stuck in `working`/`in_progress` after an associated worker failed (past a 15-minute grace window) or went silent for over 2 hours with no active session, worktree, or enabled tracking automation. Legacy items silent over 72 hours are folded into a single summary warning to prevent alert fatigue, while `waiting`, `needs_you`, `planned`, `done`, and `canceled` items stay silent. / 只读巡检 `bot-items.sqlite`（`?mode=ro`），对关联 worker 已报错退出仍挂在 `working`/`in_progress`（超过 15 分钟宽限期）或超过 2 小时零活动且无活跃会话/工作区/周期自动化的任务给出清晰告警；超过 72 小时的历史陈旧单据聚合为单条汇总提醒，被动或终态单据完全静默。
- **Default Model & Optional Quota Ledger Route Health / 默认模型与可选额度账本路由健康核查**: Safely reads model routing strings from `~/.config/opencode/opencode.jsonc`/`opencode.json` (JSONC comments and UTF-8 BOM supported, credentials never read) plus active bot/automation routes, cross-checking them against observed 72-hour fatal provider errors and an optional external JSON ledger via `ORCA_DOCTOR_QUOTA_LEDGER` (or `--quota-ledger` in precheck). Flags routes still pointing to disabled or stop-threshold pools while staying completely silent (0 extra findings) when healthy. / 只读解析 `~/.config/opencode/opencode.jsonc`/`opencode.json` 中的模型路由字段（支持 JSONC 注释与 UTF-8 BOM，绝不触碰凭据）及活跃 Bot/启用自动化配置，结合近 72 小时实测致命报错与可选外部 JSON 额度账本（`ORCA_DOCTOR_QUOTA_LEDGER` / precheck `--quota-ledger`）交叉核验，命中已停用或触达急停线的额度池时精准告警，健康态零新增噪音。

### Fixed
- **Hardened Credential Redaction & Read-Only Guardrails / 脱敏正则与只读边界加固**: Extended `redact_text()` to scrub JSON-quoted `cookie` keys, `cookie=<value>`, multi-segment `Cookie:` headers, and `Authorization: Basic` / real Base64 Basic tokens without false-matching plain English phrases such as `Basic authentication failed`. Enforced per-check exception isolation in `run_audit()`, ancestor symlink checks, and a 2048 KB size cap for config and ledger reads. Existing work-tab bloat thresholds remain unchanged (warning at 40 MiB, critical at 80 MiB). / 扩展 `redact_text()` 覆盖 JSON 引号 `cookie` 键、`cookie=<value>`、多段 `Cookie:` 头与 `Authorization: Basic` / 真实 Base64 凭据脱敏，同时避免误伤 `Basic authentication failed` 等普通英文文本；主审计增加分项异常隔离、父目录符号链接校验与 2048 KB 配置文件读取上限。既有工作页体积告警阈值继续保持 40 MiB 预警与 80 MiB 严重告警。

## [1.8.6] - 2026-12-24

### Added
- **Permanent Mute for Codex-Managed High-Privilege MCPs / Codex 托管高权限 MCP 一键永久静默**: High-privilege Codex global MCP alerts now offer a **Mute forever** (`永久静默`) button on the merged self-heal strip. A muted server stays off the cards and out of the self-heal count across rescans, Orca restarts, and later `config.toml` rewrites, and it is restored from the existing muted-items (`N 已忽略 ↺`) control. / 高权限 Codex 全局 MCP 告警新增「永久静默」按钮：静默后在重扫、Orca 重启及 `config.toml` 再次被改写后都不再出卡片、不计入一键自愈数量，可通过既有「已忽略 ↺」入口随时恢复检测。
- **Revert Tracking After Codex Desktop Rebuilds / 桌面端重建后的反弹提示**: When a server that Doctor already disabled comes back because the Codex desktop app rebuilt its section, the card now says when it was disabled, why it returned, and that it can be disabled again or muted for good. / 当已禁用的服务被 Codex 桌面端重建而重新出现时，卡片会说明上次禁用时间、复发原因，以及可再次禁用或永久静默。

### Changed
- **Clearer Merged Self-Heal Strip / 合并自愈条更清楚**: The merged strip now lists every Codex-managed MCP item with its own mute button and explains why a returned item came back, while the work-tab bloat guard (warning at 40 MiB, critical at 80 MiB) stays a separate per-item action, so the strip only batches what Doctor can really fix. / 合并自愈条现在逐项列出 Codex 托管的 MCP 及其静默按钮，并说明复发项为何回来；工作页体积守护（40 MiB 预警、80 MiB 严重告警）仍为独立的单项操作，合并条只批处理 Doctor 能真正修好的项。

### Fixed
- **Atomic High-Privilege MCP Self-Heal / 高权限 MCP 原子自愈与字节级回滚**: Disabling a Codex global MCP, one item at a time or through **Self-Heal N items**, now writes atomically with a private backup, proves the rewrite before touching the file, and restores the exact previous bytes whenever `codex` does not confirm the result. Quoted or commented section headers and CRLF files are handled without disturbing neighbouring tables or comments, and the scan reads the `CODEX_HOME` Codex actually uses. / 禁用 Codex 全局 MCP（单条或「一键自愈 N 项」）现在原子写入并留私有备份，写入前先自证结果，`codex` 未确认时按原字节回滚；支持带引号或注释的节头与 CRLF 文件，不破坏相邻配置与注释，并读取 Codex 实际使用的 `CODEX_HOME`。

## [1.8.5] - 2026-12-23

### Added
- **Six-Tier Noble-Title Vermilion Seals (`帝 / 王 / 公 / 侯 / 伯 / 子`) / 六档毛笔算力认证专属爵位朱印**: Upgraded the offline SVG brush-calligraphy rank emblem (`SSS–C`) with six distinct pure-vector noble-title vermilion seal chops (`SSS` 帝 with restrained double frame, `SS` 王, `S` 公, `A` 侯, `B` 伯, `C` 子), zero `<text>` or external font dependencies, semantic `data-seal` attributes, and tuned light/dark cinnabar contrast. / 为 `SSS–C` 六档离线毛笔书法算力徽章配备六枚纯矢量专属爵位朱印（`SSS` 帝双框御印、`SS` 王、`S` 公、`A` 侯、`B` 伯、`C` 子），零 `<text>` 与外部字体依赖，明暗主题均保持清晰高对比。
- **4-Level Calm Matrix Noise Reduction / 顶部 7 维微键 4 级静默降噪**: Introduced a calm `advisory` state (`ok` / `advisory` / `warning` / `error`) so pure trend observations, incomplete scans, light build caches, and minor orphan counts stay visually quiet without glowing yellow frames, while real faults and actionable fixes remain highlighted. / 顶部 7 维微键新增 `advisory`（可稍后）静默观察态，纯趋势观察、扫描不完整与轻度缓存/孤儿不再亮黄框发黄光，实质故障与可立即修复项保持清晰警示。

### Changed
- **Auto-Slim 0-Token Disk Hygiene Card UX / Auto-Slim 磁盘自动瘦身卡片去黑话与双态优化**: Replaced internal color jargon with clear `Free / Slim / Review` (`可用 / 可瘦 / 待确认`) labels and descriptive tooltips. When lossless reclaimable space is above zero, the manual action button displays the exact size (`Slim now · 1.8G` / `立即无损瘦身 · 1.8G`); at `0G`, the button hides cleanly in favor of a calm status line (`All clear · Auto-slim active` / `无需手动 · 自动守护中`). / 将三格标签改为直白的 `可用 / 可瘦 / 待确认`（`Free / Slim / Review`）；有可瘦空间时按钮直接展示可回收容量，为 `0G` 时自动收起按钮并展示极简守护状态行。
- **Refreshed Bilingual Store Metadata, README & Showcase Assets (`assets/*.png`) / 双语文档与全脱敏商店图焕新**: Highlighted the SSS–C Token Rank Certification table and Auto-Slim 0-Token Disk Hygiene across `README.md` and `orca-plugin.json`, and re-rendered all four `1600×1000` anonymized showcase images with PNG metadata stripped. / 在 `README.md` 与商店页元信息首屏突出六档算力认证对照表与 Auto-Slim 0-Token 自动瘦身，并无头重渲 4 张 `1600×1000` 全脱敏高清商店图。

### Fixed
- **Work-Tab Clean-Tab Dismissal & Persistent Rotation / 工作页新建对话即收起与持久化防复弹**: Clicking **Open Clean Tab** on a bloated work-tab alert (warning at 40 MiB, critical at 80 MiB) now immediately dismisses the card and persists its rotated session state and byte size so rescans do not re-emit the alert unless the old tab grows significantly again or crosses into critical severity; launch failures keep the card with an explicit error hint. / 点击膨胀工作页（40 MiB 预警 / 80 MiB 严重告警）的「按相同配置新建对话」成功后立即收起卡片并持久化记录轮换状态与当时字节体积，防止刷新复弹；若旧页继续显著膨胀或升级为严重告警则重新预警，失败时保留卡片并显示失败原因。
- **4-Tier Reliable Clipboard Cascade & Non-Blocking Linux `xclip` / 4 级可靠一键复制与跨平台系统剪贴板兜底**: Added a verified clipboard cascade (host native API -> `navigator.clipboard` -> `copy`-event verified offscreen `textarea` -> `trusted-worker` `doctor.copyText` piping via `stdin` to `pbcopy` / `wl-copy` / `xclip` / `xsel` / `clip` without shell interpolation, plus an auto-select manual fallback box). Dedicated `spawn(..., { stdio: ['pipe', 'ignore', 'ignore'] })` eliminates Linux X11 `xclip` pipe-hang timeouts. / 新增 4 级一键复制链路并由后端无 shell 拼接经 `stdin` 写入系统剪贴板（沙箱帧优先 Worker 实码确认，彻底消除「剪贴板不可用」误报与 Linux `xclip` 管道挂起），终极兜底提供点击自动全选文本框。
- **Truthful MCP Incomplete-Scan Summary / 修正 MCP 扫描不全误导文案**: When `mcp_privilege_boundary` reports only incomplete verification entries and zero real boundary violations, its dimension summary now states `Partial MCP verification (no boundary violations)` / `部分 MCP 配置未完成核验（未检出越权）` instead of claiming boundary violations. / 仅存在未完成核验配置且零真实越权时，维度摘要不再误报「越权边界告警」。

## [1.8.4] - 2026-12-23

### Changed
- **Brush-Calligraphy `SSS–C` Hero Hierarchy / 游戏成就级毛笔书法 `SSS–C` 算力主视觉**: Rebuilt the hero card into a three-tier visual hierarchy inside the 380px sidebar (compact tactical leverage/smoothness header, centerpiece offline SVG brush-calligraphy rank emblem with staggered `SS`/`SSS` strokes, dry-brush feibai texture, vermilion seal chop and sword-guard 6-grade scale, plus an engine-share evidence footer) tuned for Obsidian, Forged Carbon Gold, and Light themes. Glyph vectors are extracted offline from open-source Ma Shan Zheng (SIL OFL 1.1). / 重构 380px 侧栏首屏三层信息主次：顶栏压缩为紧凑双栏战术副表头，中枢突出离线矢量毛笔书法 `SSS–C` 大印记（错落连携挥毫、枯笔飞白、朱砂篆印角章与段位专属金属浮雕）+ 头衔战绩与紧凑六档剑格进度尺，底栏收敛为 6 引擎占比与幂律底注，全面适配黑曜、碳金与浅色模式。
- **Refreshed Anonymized Store Showcase (`assets/*.png`) / 脱敏商店高清图刷新**: Re-rendered `cover.png`, `screenshot-zh.png`, `screenshot-en.png`, and `screenshot-light.png` at `1600×1000` using strictly anonymized engineering fixtures with PNG metadata stripped. / 使用 100% 脱敏通用工程数据重绘 4 张 `1600×1000` 商店高清展示图并剥离所有 PNG 辅助元数据块。

### Summary of v1.8.0–v1.8.4 Highlights
- **Machine-wide Deduplicated Token Rank / 全机去重 Token 算力天梯**: Six-engine deduplicated accounting with rolling 30-day monthly run rate, exact local-day peak, and six-grade `SSS–C` calligraphy achievement scale.
- **Auto-Slim 0-Token Disk Hygiene / Auto-Slim 红绿分级磁盘自动自愈**: Strict allowlist cleanup for idle build caches, Playwright N-1 caches, unreferenced Hugging Face blobs, and retired MLX KV caches with a 100-entry JSONL audit ledger.
- **Work-Tab Bloat & Clean-Tab Handoff / 工作页体积检测与纯净页止血**: Measures the larger of the Orca journal and sampled Antigravity DB + WAL (warning at 40 MiB, critical at 80 MiB), with one-click `HANDOFF.md` prompt copy and clean-tab launch. / 对比 Orca 日志与底层 Antigravity SQLite + WAL 采样体积（40 MiB 预警、80 MiB 严重告警），支持一键复制 `HANDOFF.md` 交接提示并新开纯净页。
- **Zero-`.pyc` Plugin Integrity Protection / Python 3.14 零 `.pyc` 完整性保护**: Enforces `sys.dont_write_bytecode = True`, `python3 -B`, and `PYTHONDONTWRITEBYTECODE=1` across worker, CLI, and precheck entrypoints to prevent plugin integrity hash drift.

## [1.8.3] - 2026-12-23

### Added
- **Daily peak and five-grade leverage scale / 单日高峰与五档算力标尺**: Token indexing now keeps local-calendar-day totals, reports the exact peak day, and classifies monthly leverage from S through D with bilingual labels.
- **Work-tab alert compatibility**: Existing large-work-tab thresholds remain a warning at 40 MiB and a critical alert at 80 MiB.
- **工作页告警兼容**: 既有工作页体积阈值继续保持 40 MiB 预警与 80 MiB 严重告警。

## [1.8.2] - 2026-12-23

### Added
- **Machine-wide token leverage telemetry / 全机 AI 算力杠杆**: Adds deduplicated six-engine token accounting, rolling 30-day monthly estimates, and bilingual tier bands with bounded incremental indexing.
- **Work-tab alert compatibility**: Existing large-work-tab thresholds remain a warning at 40 MiB and a critical alert at 80 MiB.
- **工作页告警兼容**: 既有工作页体积阈值继续保持 40 MiB 预警与 80 MiB 严重告警。


## [1.8.1] - 2026-12-23

### Added
- **Auto-Slim Disk Hygiene / 磁盘自动瘦身守护**: Adds a strict allowlist for idle build caches, Playwright N-1 caches, unreferenced Hugging Face blobs, and retired MLX KV caches. Cleanup is previewable, auditable in a 100-entry JSONL ledger, and never removes source, Git metadata, distribution output, or complete model directories. / 为闲置构建缓存、Playwright N-1 缓存、无引用 Hugging Face 残块与退役 MLX KV 缓存提供严格白名单。清理支持预览并写入最近 100 条 JSONL 台账，绝不删除源码、Git 元数据、发布产物或完整模型目录。
- **Six-hour precheck integration / 6 小时巡检接入**: Preserves the existing fleet-lint signal and mobile alert cooldown contract while fail-open applying green cache hygiene under an 8-second budget. / 保留现有 fleet-lint 信号和移动告警冷却协议，在 8 秒预算内以故障开放策略执行绿灯缓存清理。
- **Work-tab alert compatibility / 工作页告警兼容**: Existing large-work-tab thresholds remain a 40 MiB warning and an 80 MiB critical alert. / 既有工作页体积阈值继续保持 40 MiB 预警与 80 MiB 严重告警。

## [1.8.0] - 2026-12-17

### Added
- **Large work tabs / 工作页体积提醒**: Warns at 40 MiB and reports a critical alert at 80 MiB, using the larger of the Orca journal size and the sampled Antigravity conversation DB plus WAL size. Backend coverage is limited to this SQLite store. An incomplete scan shows a warning. / 取 Orca 日志体积与 Antigravity 会话 DB 加 WAL 采样体积中的较大值，40 MiB 预警、80 MiB 严重告警。底层文件检查覆盖该 SQLite 存储；扫描不完整时会提示。
- **Manual handoff / 手动交接**: Copy the HANDOFF.md prompt and open a clean chat in the same workspace when its launch settings are available. The button requests Chat mode without a prompt. Orca may fall back to a terminal. / 可复制 HANDOFF.md 交接提示，有可用启动配置时可在同工作区新开对话。请求以聊天模式启动，不自动提交提示词。Orca 可能回退到终端。
- **Home Chat audit fields / 主聊天审计字段**: Audit JSON reports the session ID, activity, size and scan status for external consumers. / 审计 JSON 提供主聊天的会话 ID、活动、体积和扫描状态，供外部工具使用。

## [1.7.0] - 2026-12-14

### Added
- **Idle Squash-Merged Worktree Reclaim (Read-Only)**: Detects clean, idle non-main Git child worktrees whose linked pull request is merged (including squash merges where `HEAD` is not a trunk ancestor), while fail-closed protecting attached PTYs, unverifiable terminals, active agents (`state`/`status`/`activity.status`), default branches, mismatched `headSha`/`headRefOid`, and branches ahead of their upstream. Generates copyable official commands (`orca worktree rm --worktree <selector> --delete-branch`, never `--force`) without deleting files or writing SQLite.
- **Exclusive Build-Cache Telemetry & CleanNest Guidance**: Scans idle child worktrees for build caches (`node_modules`, `.next`, `target`, `.venv`, etc.) using single-stat `os.scandir` with `(st_dev, st_ino)` deduplication and `st_nlink > 1` hard-link exclusion, bounded by a 50,000-entry / 2-second scan budget (`truncated` flag). Surfaces `<workspace>/<kind>` breakdowns in the bilingual sidebar panel (`Idle worktrees` / `闲置工作区`) and directs review/cleanup to CleanNest (`https://cleannest.si`) without deleting files.

## [1.6.0] - 2026-12-13

### Added
- **3-Layer Bot Configuration (`Agent × Model × Effort`)**: Bot Gauges show each bot's launch model, launch effort, and the home-session active model and effort, including drift when the live home session no longer matches the pinned launch model.
- **24h context token ledger**: Read-only rollup of per-turn `journal_items` `body.contextUsage.used` over the last 24 hours (reported, estimated, or turns-only when a provider returns zero token estimates), plus unassigned child-worktree workers grouped by provider. Counts are cumulative context-window reads, not billed tokens. Message text is never read into the ledger.
- **Generic 3-layer mismatch alerts**: Five fleet heuristics (retired models, frequent use of compute-heavy models, extreme effort, unpinned Grok/Codex/Claude models, and home-session model drift) highlight the offending layer and offer a copyable `orca bot set` command. Rules use agent, model, effort, and 24h turn counts only.
- **Bot Gauges sub-view**: `3-Layer & Tokens` and `Chat Size` in both Obsidian and Forged Carbon skins, in English and Simplified Chinese. Chat Size keeps the existing KB / zstd bars and the Show all toggle.

### Changed
- Optional provider pool watermarks show provider, plan, and usage percents only. Account emails, user ids, tokens, and account names are never stored or shown.

### Fixed
- Provider pool watermarks read nested session, weekly, and monthly `usedPercent` values, skip non-provider rate-limit keys, and count Antigravity accounts by list length only. A DeepSeek prepaid balance is shown as currency and total.
- Bot session attribution compares workspace ids after stripping a `folder:` prefix, so child sessions stay on the owning bot instead of the unassigned worker rollup.

## [1.5.0] - 2026-12-13

### Added
- **Lost Group Reply Inspector**: Read-only comparison of group-room turns whose `reply` is null or blank, and of finished `bot_group_reply_intents` with no matching `bot_group_posted_replies` row, against assistant text already stored in the member journal. The sidebar shows a safe summary (excerpt size and owning bot) plus copyable commands to print the text locally or open that bot chat. Audit results still omit message text.
- **Home Chat text vs zstd ranking**: Home Chat size now includes `output_blob`. The bot list splits plain journal text, zstd tool blobs, and uncompressed tool blobs, and a bloated Home Chat offers `orca bot new-chat` (the previous chat stays in history; the session database is not deleted).

### Changed
- **Fold overlapping disk cleanup on Orca v1.4.308+**: Generic worktree cleanup and stale-repo hiding stay in the allowlist, but on Orca v1.4.308+ they leave the one-click optimizer. Native Easier disk cleanup owns that work. Stuck external workers, stuck schedules, and orphan MCP sweeping stay.
- **Positioning**: Doctor for Orca is the companion SRE bay for Orca v1.4.308+ multi-bot fleets. The Obsidian and Forged Carbon Gold sidebar skins stay.

## [1.4.5] - 2026-12-12

### Changed
- **Refreshed Store & README Showcase Assets (`assets/*.png`)**: Replaced legacy `v1.1.1` screenshots (`cover.png`, `screenshot-en.png`, `screenshot-zh.png`, `screenshot-light.png`) and `orca-plugin.json` gallery captions with authentic `1600×1000` renders of the shipped Dual-Skin Precision HUD (`Obsidian Halo` ⇄ `Forged Carbon Gold`), showcasing human-vs-AI worktime leverage, the 7-dimension labeled micro-key inline inspector, the 4-period (`Morning / Noon / Evening / Night`) cron schedule view, and bilingual dark/light appearances.
- **Documentation Sync**: Updated `README.md` with material-skin toggle instructions (`◆ 黑曜` / `◆ 碳金`) and a consolidated `v1.4.4–v1.4.5` capability summary alongside the release highlights.

## [1.4.4] - 2026-12-12

### Added
- **Precision HUD Dual-Skin Interface (`Obsidian Halo` ⇄ `Forged Carbon Gold`)**: Re-engineered the `366px` sidebar UI into a borderless Precision HUD featuring a persistent `doctor.setSkin` theme switcher (`◆ 黑曜` / `◆ 碳金`). Obsidian aligns with CleanNest's obsidian halo & 3D pearl slider track; Forged Carbon features 2×2 twill carbon-fiber weave, brushed gunmetal bevels, platinum-champagne gradient numerals, 24/36-tick 18K gold machined scales, and a brushed gunmetal & 18K champagne-rimmed self-heal button. Deduplicated process memory readouts, unified stuck-automation + safe-cleanup actions into one primary CTA, collapsed healthy daemons to a single footer line, and merged Workspaces / Bot Gauges / Cron Schedule into a 3-in-1 segmented deck.
- **7-Dimension Labeled Micro-Keys & Inline Dimension Inspector**: Replaced ambiguous top-bar LED dashes with a 7-column labeled micro-key strip (`守护 / 聊天 / 调度 / 插件 / 守则 / 权限 / 散热` | `Core / Chat / Cron / Plug / SOUL / MCP / Mac`) that expands, switches, or dismisses an inline diagnostic inspector (`#dimInspector`) in place with direct one-click fix or card-locate actions.
- **4-Period Cron Schedule View & RFC 5545 iCal `RRULE` Support**: Extended `_parse_cron_schedule` to parse Orca's native `FREQ=DAILY/WEEKLY/HOURLY/MINUTELY` iCal rules alongside 5-field cron expressions, and organized the Cron tab into a lightweight 4-period busyness bar plus ascending Morning (`06–12`), Afternoon (`12–18`), Evening (`18–24`), Night (`00–06`), and 24h loop lists.
- **Human vs. AI Worktime & Parallel Ratio Telemetry**: Added read-only `_collect_orca_usage_stats` parsing numeric aggregates (`firstEventAt`, `totalAgentTimeMs`, `totalAgentsSpawned`, `totalPRsCreated`) from local `orca-stats.json` (never emitting `countedPRs` URLs) and surfaced the human-vs-agent ratio (`5.2d → 30.6d · 5.9×`) directly inside the hero dual-core pod.

### Fixed
- **Calibrate Mobile Group Snapshot Limit to Real 4 MiB (4096 KB) Payload Cap**: Verified against Orca `v1.4.305` IPC limits (`4,194,304` bytes / 4.0 MiB in `reply_too_large`). Raised `GROUP_FROZEN_MOBILE_LAST40_ERR_KB` from `1500 KB` to `4096 KB` (with a `3072 KB` pre-warning tier and `4096 KB` scroll-back threshold), eliminating false-positive critical errors on healthy 2–3 MiB groups.
- **Always Show Version Pill in Sidebar Header**: `#versionPill` was previously overwritten with polling seconds (`15s`) in `panel/doctor.js` and hidden below `378px` in `panel/doctor.css`, making it invisible in Orca's default `366px` sidebar. It now stays visible in a clean neutral badge beside the title (`Doctor v1.4.4`) while keeping poll interval info in its tooltip.
- **Stale Panel Reopen Guidance on Scan Timeout / Channel Close**: When the plugin is upgraded or restarted while an older panel instance remains open, clicking Scan now detects disconnected/timed-out IPC channels (28s guard) and explicitly instructs the user to click Orca's top-right `Doctor` toolbar button to close and reopen the panel.
- **Decluttered Sidebar UI & Triage Cards**: Removed the redundant verdict box at the top of the panel, aggregated stuck/broken automation runs into compact summary chips, shortened card hints/steps to eliminate duplicate text walls, and collapsed passed client-smoothness items into a single summary line with warning-first display.
- **Dismiss & Auto-Reopen for Non-Auto-Fixable Findings**: Added `doctor.dismissFinding` and `doctor.restoreDismissed` worker handlers with persistent storage (`doctor.dismissedFindings`). Users can mute non-auto-fixable cards, `trend-*` alerts, or `rerun_automation` alerts individually or via **Dismiss all**, while Doctor automatically resurfaces metric-backed findings if size regrows by >= 1.5x or when restored from the footer bar.
- **Ignore Cancelled Automation Runs & Align Warning Counts**: `_check_automation_health` now skips `cancelled`/`canceled` and Orca `"Cancelled before Orca saw it finish."` runs so cancelling a stuck run no longer immediately spawns a rerun warning (`auto-fail-<id>-<runNumber>`), excludes `rerun_automation` from blind batch "Fix all", shows exact per-dimension counts (`!2`) on the 7-pill strip, and auto-expands "Can wait" when no urgent/batch items remain.
- **Separate First-Screen Critical vs. Scroll-Back Frozen Snapshot Cards**: `_check_group_frozen_payload_bloat` now uses distinct `groupKey`s (`group-frozen-bloat` for first-screen errors vs. `group-frozen-page-bloat` for scroll-back warnings) with compact summaries and group-named self-heal steps, preventing low-urgency scroll-back warnings from mixing into critical first-screen action cards.

## [1.4.3] - 2026-12-12

### Fixed
- **No More "Remove and Re-add" That Breaks Mobile**: Removing a group member makes Orca freeze that member's turn records into the group's messages (`turns[].frozenItems`), and Orca (verified through v1.4.305) does not strip them when a room opens. Doctor used to advise "remove and re-add" for every bloated member, which could push the room's Mobile first screen over the limit and then raise a new snapshot error. Doctor now estimates, per room, how large the Mobile first screen gets after removal (journal size of the member's turns on that screen × 2), sums every flagged member in the same room, and only advises removal when the result stays under 1000 KB. Otherwise, or when the room already overflows, it says not to remove and to create a new group with the same bots (`groupKey: group-chat-bloat-freeze-risk`, `freezeCheck` on the finding).
- **Frozen Snapshot Severity Matches What Mobile Loads**: Only the first screen (newest 40 messages of a room) is an error. A heavy older "load earlier" page is a warning ("opens on Mobile, scrolling back may fail"). Total snapshot weight alone is a detail line. Titles now always agree with the meter, so a group under the limit is no longer shown as over the limit.

### Added
- **Self-Heal Estimate**: For an overflowing first screen, Doctor computes how many ordinary new messages push the snapshots off screen. Up to 30 messages, the first step is "keep chatting, Mobile recovers by itself"; otherwise it recommends a new group. Every snapshot card also says not to remove more members from that group.
- **Orca Version Gate**: The installed Orca version is recorded in the evidence. On an Orca newer than the last verified release (1.4.305), a first-screen overflow drops to a warning with a note to recheck on Mobile.
- `skills/orca-doctor/references/orca-internals.md` documents the removal → `frozenItems` mechanism for consults.

## [1.4.2] - 2026-12-10

### Removed
- **Strict Read-Only SQLite Compliance (#10)**: Removed all direct writes to Orca's private SQLite databases (`orchestration.db` and `profile-state.db`) as well as the `osascript` quit/relaunch helpers (`prune-group-frozen`, `tune-settings`, `doctor.pruneGroupFrozen`, `doctor.tuneSettings`, and the `tuneSettings` command) to comply with Orca community plugin directory policy.

### Changed
- **Read-Only `frozenItems` & Settings Audits with Guided Recovery**: `_check_group_frozen_payload_bloat` and the 6-item client performance settings check remain strictly read-only, surfacing the anonymized upstream issue draft, exact Orca Settings menu paths, a one-click checklist copy button, and safe desktop group replacement steps so users can adjust settings or recover Mobile loads inside Orca without out-of-band DB mutations.

## [1.4.1] - 2026-12-10

### Added
- **Detect Group `frozenItems` Overflow Blocking Orca Mobile**: `home_chat_bloat` now audits `orchestration.db` (`bot_group_messages.record.turns[].frozenItems`), flagging groups whose initial 40-message room payload exceeds Mobile WebView bridge delivery limits (`BridgeReplyUndeliverableError: reply-too-large`) and providing an anonymized upstream Orca issue draft.
- **One-Click Safe Offline Snapshot Trim (`doctor.pruneGroupFrozen` / `prune-group-frozen`)**: Adds an explicit confirmation action on the card (`⚡ Trim Snapshots & Restart Orca`) that creates a full `sqlite3.backup()` copy, gracefully quits Orca, verifies zero open handles, strips redundant archived `turns[].frozenItems` tool blobs while keeping 100% of chat text and replies intact, checks `PRAGMA integrity_check` & `foreign_key_check`, and relaunches Orca.

## [1.4.0] - 2026-12-10

### Changed
- **Triage-First Action Queue (lower decision load)**: The queue now opens with a single verdict line (for example, "1 thing needs you · Doctor can handle 1 · 1 can wait") and sorts every finding into three tiers: **Doctor can handle** (fixable findings plus pending safe optimizations, behind one **Fix all** button), **Needs you** (critical items Doctor cannot fix, expanded), and **Can wait** (collapsed into one line). Severity tags, per-card meters, and consult buttons move out of the default view.
- **One Card per Root Cause Across Groups**: Every bloated bot group session now shares one `group-chat-bloat` card with one compact row per bot (`bot · group`, `size / limit`, critical vs. can-wait dot) and a one-line `hint` on what to do; steps (one line per bot), evidence, issue drafts, and consult live behind a single **How to fix** / **Details** toggle.
- Findings gain an optional `hint` field (plain one-line next step) used by group bloat, swallowed replies, sustained Mac heat, and trend warnings. Expand/collapse state survives the 15-second live refresh.

## [1.3.0] - 2026-12-10

### Added
- **From Detect to Fix: One-Click Rerun for Failed Automations (`rerun_automation`)**: When an automation's latest run ended in `failed` / `dispatch_failed`, the finding now carries a **Run Again** button that calls the official `orca automations run --id <uuid> --json`, refusing malformed IDs and never starting a second run while one is still `queued` / `dispatching` / `running`.
- **Active Group Member Session Bloat Check (PR #6)**: `home_chat_bloat` audits every active `bot-group-member-*` session (excluding `formerSessionIds`) strictly read-only, with tool `output_blob` size breakdown and separate cloud / local `pi` thresholds.
- **Root-Cause Cards with Steps and Folded Evidence**: Findings now carry `summary`, `steps`, `groupKey`, and `metric`. The action queue merges findings that share a cause into one card (for example, all bloated members of the same group), shows a one-line summary with a size meter per member, lists ordered manual steps with **Copy steps**, and folds raw evidence by default.
- **Quick-Fix Bar**: Pending safe online optimizations (such as rotated logs and old DB backups) surface at the top of the action queue with a single **Fix now** button.
- **48h Trend Tracking and Early Warnings**: The worker records session DB (+WAL) and renderer memory at most every 30 minutes in plugin storage (14-day retention). After 6 hours of history it shows `Session DB 48h +N MiB` and raises warnings when the session DB grows ≥ 80 MiB/day or the renderer grows ≥ 500 MiB to ≥ 1500 MiB, keeping summary and dimension counts consistent.
- **Anonymized Orca Issue Draft for Swallowed Group Replies**: `group_reply_swallowed` findings include a ready-to-file issue draft (Orca and macOS versions, hit counts, timing deltas) with **no group names, bot names, or message text**, available via **Copy issue draft**.

## [1.2.2] - 2026-12-10

### Added
- **Read-Only Group Reply Swallowed Detection (`group_reply_swallowed`, PR #3)**: Extends `soul_and_group_hygiene` to inspect the last 6 hours of `orchestration.db` (`bot_group_messages`) and `agent-session-domain.db` (`journal_items`) strictly read-only, catching group turns where `reply=None` despite persisted journal prose with torn UUIDs while deduplicating repeated hits, redacting prose previews, and degrading gracefully when tables are absent.
- **Two-Stage Release Pipeline (`scripts/release-pipeline.sh` & `scripts/sync-release-metadata.sh`)**: Standardizes `orca-plugin.json` + `CHANGELOG.md` as the single source of truth to idempotently sync version constants and `README.md` highlights (`--check` / `--dry-run`), package allowlisted clean `.tar.gz` / `.zip` bundles with purity validation, `SHA256SUMS.txt` self-verification, and `RELEASE_NOTES.md`, and run a strictly read-only SHA-256 reconciliation against the locally installed `local.doctor` plugin directory.

### Fixed
- **Finding Consultation Deduplication & Dispatched Panel State (`doctor.consult`, PR #4)**: Prevents accidental multi-click session storms when dispatching deep consultations by enforcing an in-flight lock and a 30-minute persisted cooldown per finding, showing dispatched status with a direct chat-jump action (`doctor.openConsultChat`) in the sidebar panel, and requiring explicit confirmation for forced re-dispatch.

## [1.2.1] - 2026-12-08

### Fixed
- **Reliable Post-Tune Orca Relaunch (`_relaunch_orca`)**: `tune-settings --restart` now prioritizes official `orca open --json` (with automatic retry and `/Applications/Orca.app` + `pgrep` fallback on macOS) and truthfully reports `relaunched` / `relaunchMethod` status without assuming launch succeeded silently.
- **WAL Read-Only Fallback & Transient Error Guard**: `_open_sqlite_ro()` safely falls back to `mode=ro&immutable=1` when reading cleanly closed SQLite WAL databases missing `-shm`/`-wal` during Orca restart windows (strictly refusing `immutable=1` whenever a non-empty `-wal` exists), and `_check_home_chat_bloat()` degrades gracefully to a warning instead of crashing `run_audit` on transient `sqlite3.Error`.

## [1.2.0] - 2026-12-08

### Added
- **1-Click Performance Optimizer (`doctor.optimize` & `Doctor: 1-Click Safe Optimize`)**: Adds a dedicated smoothness score (0–100), compact UI/DB/tab pressure metrics (`unifiedTabs`, `agent-session-domain.db`, `ai-vault/session-search.sqlite`, `Main` / `Renderer` footprint), 5 zero-disruption online cleanup actions (archiving rotated logs & excess DB backups to Trash while keeping 2 newest, hiding clean stale Git repos inactive ≥14d via `orca repo hide`, releasing official `reclaimable` worker terminals, running previewed workspace cleanup, and sweeping `ps`-verified `ppid=1` orphans), plus the `optimize_all:safe` batch action and `optimize` CLI subcommand.
- **Offline Auto-Tune for 5 Client Settings with Precision Rollback (`doctor.tuneSettings` & `Doctor: Apply 5 Performance Settings & Restart Orca`)**: Reads the 6 high-impact Orca client settings from `profile-state.db` and safely updates the 5 persistent settings (`windowMaterial: "off"`, `windowBackgroundBlur: false`, `reduceVisualEffects: true`, `aiVaultSearch.historyDays: 30`, `nativeChatIdleStopMinutes: 10`, `experimentalAgentHibernation: true`, `agentHibernationIdleMs: 600000`, `showGitIgnoredFiles: false`, `prAutoRefresh: "off"`) using a fail-closed graceful `Orca` quit → `sqlite3.Connection.backup()` → single-row update with SHA-256 `content_hash` & `revision` bump → `wal_checkpoint(TRUNCATE)` & `integrity_check` → automatic relaunch. Includes inline confirmation and `--restore` rollback that restores only the `settings` document without rewinding other workspaces or chats.
- **Bilingual Dark/Light UI & Expanded Tests**: Adds the Performance Optimizer panel card with live client setting lights and confirmation toolbar in `en`/`zh` and dark/light themes, plus Python (`tests/test_orca_doctor_cli.py`) and TypeScript (`src/doctor.test.ts`) coverage.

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
