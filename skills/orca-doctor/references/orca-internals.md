# Orca v1.4.292 底层契约与常见根因手册

本文档沉淀 Orca 本机运行态已实证（`static` / `local-runtime`）的内部机制，供排查从未见过的新故障时速查。

## 1. 三大本地 SQLite 只读架构（严禁直写）

1. **`~/Library/Application Support/Orca/profiles/local-default/profile-state.db`**
   - `profile_state_documents`：
     - `bots` + `botsNewerAgents`：保存全部 Bot 元数据（`id`、`name`、`agent`、`folder`、`folderWorkspaceId`、`chatSessionId`）。其中 `chatSessionId` 是唯一真主聊天 ID。
     - `workspaceSession`（以及切片表 `profile_state_document_parts` 中 `part_key='["unifiedTabs","folder:<id>"]'`）：记录每个工作区顶部标签列表。若存在非真 `chatSessionId` 但 `conversationName == "Home"` 的条目，即为**分叉 Home 标签**。
     - `settings`：全局设置（如 `workspaceCleanupPolicy`、`nativeChatIdleCompaction`）。
2. **`~/Library/Application Support/Orca/agent-session-domain.db`**
   - `agent_session_records`：保存 `conversationName`、`createdAt`、`updatedAt`、`lastTurn`、`forkedFrom`。
   - `journal_items`：按 `session_id` 与 `ordinal` 存储消息与 `tool-call`。`payload_json` 超过阈值会触发本地模型（尤其 `pi` + MLX 64K MTP 窗口）预填充拖慢甚至超时。
   - **`output_blob` 解压契约**：工具大输出会被压缩写入 `output_blob`，通常第 0 字节为版本标记 `0x01`，从第 1 字节起为 Zstandard 帧（魔数 `28 b5 2f fd`）。解压：`blob[1:]` 喂给 `zstd -d -c`。
3. **`~/Library/Application Support/Orca/orchestration.db`**
   - `bot_groups`：群聊定义（`name`、`folderWorkspaceId`、`members`、`threads`、`replyMode`）。群聊中多出的条目往往是 `threads` 里的空子话题，而非重复群聊。
   - `worker_dispatches` & `worker_terminal_resources`：派发任务与终端资源映射。

## 2. 外部终端的停止与核验（`ownership_state = 'external'`）

- 使用 `worker-start --terminal <handle>` 接入已有终端时，停止派发未必会关闭终端。即使返回 `processAction: none`，也不能据此判断进程已退出。
- Doctor 按派发 ID 和终端句柄核验本机归属。用户单独触发停止并收到明确回执后，Doctor 使用 `worker-show --full` 重新核对当前归属和退出状态。
- 如果已由宿主关闭、要求保留、回执缺失或状态无法核实，请保留终端并人工检查。仅在明确核验退出且仍归同一派发后，Doctor 才请求关闭对应终端。

## 3. 自动化运行模式与故障处理

- **选择任务的运行位置**
  - `runsIn: "chat"` 在 Bot 主聊天中执行任务并直接显示输出，适合结果简短的定期检查。
  - `runsIn: "new"` 与 `resultsTo: "chat"` 配合使用时，任务在独立会话中运行。主聊天通过可折叠的 `automation-result` 卡片展示结果和 Bot 的读取状态，多次更新可合并为 `N updates`。这种模式适合多轮检索或输出量较大的任务，可减少主聊天中的上下文占用。
- **处理停滞的运行记录**　如果 Orca 重启或任务异常中断，运行记录可能停留在 `dispatched` 状态。确认任务已停止后，可使用 `orca automations cancel-run <aid> --run <rid>` 取消对应运行。
- **本地单槽 `pi` 错峰**：多个 `agentId == "pi"` 定时任务必须错开分钟（如 `:05/:35`、`:10`），否则同时抢占本地 `127.0.0.1:11234` MLX 槽位引发排队超时。

## 4. 支线聊天与插件能力边界

- 当前 Orca（v1.4.292）`orca bot chats` 仅支持 `list`/`open`，Plugin Host API 仅支持 `terminal.close`，**无法通过 CLI 或插件静默批量关闭历史支线聊天**。防堆积应优先改为在自动化 Prompt 里复用固定 `--chat <sessionId>`。
- 对原生 Chat 会话（`orca_session_id:...`）禁止调用 `terminal.focus`，应调 `workspace.open` 打开对应 Bot 工作区。
- Codex 全局 `~/.codex/config.toml` 的 `[mcp_servers.<name>]` 会被 Codex Bot 静态名录展示，但 Codex 运行时实际遵从各自节下的 `enabled = false` 门禁（通过 `codex mcp list --json` 仅抽查 `(name, enabled)` 验真）。

## 5. 群成员「移出再加回」与 `frozenItems`（核验至 Orca v1.4.305）

- **移出成员会冻结它的工具记录**：群设置里移出一个成员时，Orca（`bot-groups` 的成员变更路径）会遍历该群所有消息，把属于这个成员会话的每个 turn 标记 `revoked: true`，并把该 turn 的 journal 条目整份写入 `bot_group_messages.record.turns[].frozenItems`。实测冻结体积约为该成员同一批 turn 的 `payload_json + output_blob` 的 1.4～1.9 倍。
- **打开群聊不裁剪 `frozenItems`**：首屏读取（`bots.groups.read` / `listBotGroupRoomMessages`，按房间取最新 40 条）和「加载更早」翻页都返回完整记录；只有增量回复唤醒路径（`sii`）会在超过 512 KB 时裁掉 `frozenItems`。经实查 Orca v1.4.305 源码（`packed-backend` 中 `Oci` / `adi`），远程连接单条回复上限为 `4,194,304` 字节（4.0 MiB / 4096 KB），超限即返回 `reply_too_large` / 手机端报错 `BridgeReplyUndeliverableError (reply-too-large)`。
- **只有首屏 40 条决定手机端能否打开**：首屏低于 3.0 MiB 时手机端打开安全；3.0–4.0 MiB 属偏高提醒；≥ 4.0 MiB 超限会直接打不开。冻结快照落在更老的消息里且超过 4.0 MiB 时，手机端照常能打开，只是往上翻到那一页可能报错；冻结快照总量本身不影响打开。
- **安全替代**：新建群组拉入同样的 Bot（每个成员都是新会话，旧群不会被改写）；删除整个群组会直接删消息，也不会产生冻结快照。已超限的群只要再产生足够多的普通消息，冻结快照就会被挤出首屏。
- **Doctor 的处理**：建议「移出再加回」之前先按房间预估移出后的首屏体积（低于 3072 KB 才建议），已超限或预估超限时改为建议新建群组；已有的冻结快照按「首屏 ≥4 MiB 故障 / 首屏 ≥3 MiB 或翻页 ≥4 MiB 可稍后」分级，并给出自动恢复所需的大致消息数。Orca 升级到更新版本后，首屏超限项降为提醒并提示复核。

## 6. Bot Items、子代理早死与默认模型/额度路由只读核查

1. **`~/Library/Application Support/Orca/bot-items.sqlite`（只读 `?mode=ro`）**
   - `items`：Bot 任务主表，进行中状态在库内实际存储为 `working`（同时兼容 `in_progress`）；被动/终态为 `waiting`、`needs_you`、`planned`、`done`、`canceled`。时间戳列（`created_at`、`updated_at`、`last_activity_at`）为 epoch 毫秒。
   - `item_links` / `active_item_links`：关联 `kind='dispatch'`（`ref='ctx_...'`）与 `kind='automation'`（`ref='<uuid>'`）。
   - `item_events`：状态流转与评论事件流，可用于核对最近实质进展和工作区路径线索。
2. **子代理早死与 OpenCode 报错落盘位置（只读）**
   - Orca 侧：`orchestration.db` 的 `dispatch_contexts` + `worker_dispatches`，以及 `agent-session-domain.db` 的 `agent_session_records`（`lastTurn.outcome = 'failure'`）与对应 `journal_items`（`kind = 'status'`，`body.failure.kind` 如 `usageLimitReached`、`startFailed`）。
   - OpenCode 侧：部分流式/额度错误（如 `AI_APICallError: OpenCode Go usage limit reached`）不会写入 `~/.local/share/opencode/opencode.db` 的 `message.data.error`，而是落盘在 `~/.local/share/opencode/log/*.log` 的 `level=ERROR` 行中，同时 `opencode.db` 中对应 `session` 呈现 `tokens_output = 0` 且极短存活时长。Doctor 通过尾部限定读取（最多 4 MiB）与 `opencode.db` 联合核验，避免扫描旧会话重启重放造成误报。
   - 去噪规则：同一 Item / Worktree 随后已有新健康 worker 接手或 Item 已 `done`/`canceled` 时不重复报活跃 `error`；仅挂载启用中周期自动化的追踪单不误报静默挂死；超过 72h 的历史陈旧 `working` 单据聚合为单条汇总提醒。
3. **默认模型与外部额度账本接口（零凭据触碰）**
   - 读取 `~/.config/opencode/opencode.jsonc` / `opencode.json` 时剥离 JSONC 注释并仅提取 `model`、`small_model`、`agent.*.model` 路由字符串，严禁访问任何凭据字段。
   - 将近 72h 实测致命故障（额度耗尽、鉴权失败、模型/路由错误，排除 HTTP 400 内容安全拒答）与当前默认配置、活跃 Bot 及已启用自动化交叉比对。
   - 支持通过环境变量 `ORCA_DOCTOR_QUOTA_LEDGER` 指向外部 JSON 额度账本（含 `bots[]` 中 `engine`/`model`/`enabled`/`remaining_pct`/`stop_threshold_pct`）；未设置或文件不存在时静默跳过。
