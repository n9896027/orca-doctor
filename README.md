# Doctor for Orca

**Zero-token 7-dimension clinical health diagnostics, allowlisted 1-click self-healing, and live telemetry for [Orca](https://www.onorca.dev).**  
**Orca 零 Token 常驻 7 维生态体检、白名单一键自愈与实时健康遥测面板。**

[![License: MIT](https://img.shields.io/badge/License-MIT-34d399.svg)](LICENSE)
[![Orca Plugin](https://img.shields.io/badge/Orca-Plugin%20v1.0.1-60a5fa.svg)](orca-plugin.json)
[![Language](https://img.shields.io/badge/UI-EN%20%2F%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-38bdf8.svg)](#bilingual-switch--中英双语切换)

![Doctor for Orca](assets/cover.png)

---

## English Overview

### Why Doctor for Orca?

When local AI workspaces, cron automations, and background MCP servers run around the clock, failures often happen silently—home chats bloat past context limits, `dispatched` automation runs stall, stale `external` worker terminals stay locked, or duplicate event triggers fire twice. Asking an LLM to inspect all SQLite databases on every check wastes tokens and fails completely when the runtime itself hangs.

**Doctor for Orca** monitors all 7 ecosystem dimensions locally in Python with **zero LLM tokens**, renders a compact dark clinical telemetry sidebar inside Orca, and fixes common faults atomically with one click.

![English Clinical Telemetry](assets/screenshot-en.png)

### 7 Diagnostic Dimensions & Allowlisted Self-Healing

| # | Dimension | What It Inspects (Read-Only) | Allowlisted 1-Click Fix |
| :-: | :-- | :-- | :-- |
| 1 | **Runtime & Daemons** | Orca process/graph readiness, auto-discovered `launchctl` AI daemons (`orca-watchdog`, `mlx-serve`, `ollama`, etc.), and stuck `external` worker terminals | `stop_external_worker` |
| 2 | **Bot Home Chats & Fork Tabs** | Context/byte growth across each bot's Home Chat and forked tabs | — (advisory threshold warning) |
| 3 | **Automation Triggers & Schedule** | Duplicate triggers, `--once` watches missing deadlines, `pi` minute collisions across a 60m clock dial, and hung `dispatched` runs | `dedupe_automation_triggers`, `add_once_deadline`, `stagger_pi_schedule`, `cancel_stuck_automation_run` |
| 4 | **Plugins & Error Logs** | Restart loops and filtered critical errors in Orca plugin logs | `disable_faulty_plugin` (never disables itself) |
| 5 | **Bot SOUL & Group Rules** | Group `replyMode` presence and `NO_REPLY` silence guard in group-member `SOUL.md` files | `append_soul_no_reply_rule` |
| 6 | **MCP Least-Privilege & Sandbox** | Symlink/sandbox isolation and high-privilege Codex global MCP entries (`enabled` flags only) | `tighten_codex_global_mcp` (creates `.bak` + verifies via `codex mcp list`) |
| 7 | **System Vitals & Orphans** | Thermal curve, unified memory spectrum, fan RPM, disk headroom, and orphan MCP processes via CleanNest (or native POSIX baseline fallback) | — |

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
- **Plugin Settings**: Configure `language` in Orca Plugin Settings (`Auto (Follow Orca)`, `English`, or `简体中文`).

### Read-Only & Security Model

- All Orca SQLite reads use immutable read-only mode (`?mode=ro`); worker state changes go exclusively through official `orca` CLI commands.
- Explicitly guards against accessing `.env*`, `.secrets`, `vault`/`secret` folders, private keys, and `MEMORY.md`, and redacts tokens/API keys from tool output previews.
- See [SECURITY.md](SECURITY.md) for full details.

### Installation

#### From Orca Plugin Marketplace
Search for **Doctor for Orca** inside Orca's **Plugins** tab (`onorca.dev/plugins`) and click **Review & Install**.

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

1. **零 Token 7 维自检**：不调用大模型、不直写 Orca SQLite（全链路 `?mode=ro` 只读探测），后台 30–600s 周期巡检 + 状态栏实时绿/黄/红灯与 5m 平均温度提示。
2. **一屏数据可视遥测**：
   - **30m 热力波形 & 统一内存光谱**（接入 [CleanNest](https://github.com/n9896027/CleanNest) 时展示真实温度曲线与本地模型/可用内存分布；未安装时自动切换 POSIX 原生系统基线指标并在面板内提供 `brew install --cask n9896027/tap/cleannest` 快捷安装卡）。
   - **Bot 主聊天上下文水位条**与**自动化 60 分钟错峰刻度条**（高亮 `pi` 定时任务撞车风险）。
3. **8 项白名单原子自愈**：重复触发器去重、一次性任务补 7 天 `--by` 截止期、自动错峰分钟数、清理僵尸 `dispatched` run、清理卡死 `external` 借壳终端、停用故障插件、补全群成员 `SOUL.md` `NO_REPLY` 条款、原子收紧高权限全局 MCP（写前 `.bak` 备份并用 `codex mcp list` 校验回滚）。
4. **站内深挖派单 & 双语一键切换**：顶栏 `EN / 中` 胶囊按钮随时切换中英文界面与底稿，也可一键创建专职 `orca-doctor` Bot 或向任意兜底统筹 Bot 发起只读会诊。
5. **内外双栖急救技能**：内置 [`skills/orca-doctor/SKILL.md`](skills/orca-doctor/SKILL.md)，当 Orca 卡死时可在 T3 Code / 外部终端直接运行 `orca_doctor_cli.py audit` 开胸定位。

### 测试验证

```bash
python3 -m unittest discover -s tests -v
orca plugin test .
orca plugin validate . --json
```
