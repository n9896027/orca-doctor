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

## 2. 「手机端关不掉 Worker」根因：借壳终端（`ownership_state = 'external'`）

- 当任务通过 `orca terminal create` 先拉起 PTY 再由 `orca orchestration worker-start --terminal <handle>` 接入时，`worker_terminal_resources.ownership_state` 为 `'external'`。
- 在手机端或单纯调用 `orca orchestration worker-stop --dispatch <id>` 时，Orca 为避免误杀用户自建终端，会返回 `stop_unknown: The worker terminal is external; no terminal was closed.`，导致卡在流式重连（如 Codex `Reconnecting...`）的 PTY 进程与 UI 卡片继续转圈。
- **正确双步处置**：
  1. `orca orchestration worker-stop --environment local --dispatch <ctx_id> --json`（先加围栏）
  2. `orca terminal close --environment local --terminal <term_handle> --tab --json`（真正关闭 PTY 并注销 Tab）
  3. 再等待 2 秒核对 `ps` 中是否仍残留匹配同一 `ORCA_TERMINAL_HANDLE` 的子进程。

## 3. 自动化运行机制与常见坑

- **`runsIn: "chat"` vs `runsIn: "new"`**：
  - `runsIn: "chat"`：直接在 Bot 主聊天里跑并原地摊开展示，适合轻量化巡检（如已限长的单行采集）。
  - `runsIn: "new"` + `resultsTo: "chat"`：后台新建支线运行，主聊天渲染折叠卡片 `automation-result`（多次汇总为 `N updates`）并附「Bot 尚未读取此结果」，适合重搜索/多轮任务（如 `DSH` / `studio-cn`）以免撑爆主聊天。
- **僵尸 `dispatched` run**：若 Orca 重启或异常中断未回写结束状态，旧 run 会永远停在 `dispatched` 占着「工作中」列表，需使用 `orca automations cancel-run <aid> --run <rid>` 清理。
- **本地单槽 `pi` 错峰**：多个 `agentId == "pi"` 定时任务必须错开分钟（如 `:05/:35`、`:10`），否则同时抢占本地 `127.0.0.1:11234` MLX 槽位引发排队超时。

## 4. 支线聊天与插件能力边界

- 当前 Orca（v1.4.292）`orca bot chats` 仅支持 `list`/`open`，Plugin Host API 仅支持 `terminal.close`，**无法通过 CLI 或插件静默批量关闭历史支线聊天**。防堆积应优先改为在自动化 Prompt 里复用固定 `--chat <sessionId>`。
- 对原生 Chat 会话（`orca_session_id:...`）禁止调用 `terminal.focus`，应调 `workspace.open` 打开对应 Bot 工作区。
- Codex 全局 `~/.codex/config.toml` 的 `[mcp_servers.<name>]` 会被 Codex Bot 静态名录展示，但 Codex 运行时实际遵从各自节下的 `enabled = false` 门禁（通过 `codex mcp list --json` 仅抽查 `(name, enabled)` 验真）。

## 5. 群成员「移出再加回」与 `frozenItems`（核验至 Orca v1.4.305）

- **移出成员会冻结它的工具记录**：群设置里移出一个成员时，Orca（`bot-groups` 的成员变更路径）会遍历该群所有消息，把属于这个成员会话的每个 turn 标记 `revoked: true`，并把该 turn 的 journal 条目整份写入 `bot_group_messages.record.turns[].frozenItems`。实测冻结体积约为该成员同一批 turn 的 `payload_json + output_blob` 的 1.4～1.9 倍。
- **打开群聊不裁剪 `frozenItems`**：首屏读取（`bots.groups.read` / `listBotGroupRoomMessages`，按房间取最新 40 条）和「加载更早」翻页都返回完整记录；只有增量回复唤醒路径（`sii`）会在超过 512 KB 时裁掉 `frozenItems`。经实查 Orca v1.4.305 源码（`packed-backend` 中 `Oci` / `adi`），远程连接单条回复上限为 `4,194,304` 字节（4.0 MiB / 4096 KB），超限即返回 `reply_too_large` / 手机端报错 `BridgeReplyUndeliverableError (reply-too-large)`。
- **只有首屏 40 条决定手机端能否打开**：首屏低于 3.0 MB 时手机端打开安全；3.0–4.0 MB 属偏高提醒；≥ 4.0 MB 超限会直接打不开。冻结快照落在更老的消息里且超过 4.0 MB 时，手机端照常能打开，只是往上翻到那一页可能报错；冻结快照总量本身不影响打开。
- **安全替代**：新建群组拉入同样的 Bot（每个成员都是新会话，旧群不会被改写）；删除整个群组会直接删消息，也不会产生冻结快照。已超限的群只要再产生足够多的普通消息，冻结快照就会被挤出首屏。
- **Doctor 的处理**：建议「移出再加回」之前先按房间预估移出后的首屏体积（低于 3072 KB 才建议），已超限或预估超限时改为建议新建群组；已有的冻结快照按「首屏 ≥4 MB 故障 / 首屏 ≥3 MB 或翻页 ≥4 MB 可稍后」分级，并给出自动恢复所需的大致消息数。Orca 升级到更新版本后，首屏超限项降为提醒并提示复核。
