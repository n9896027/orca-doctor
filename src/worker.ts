import { execFile, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { performance } from 'node:perf_hooks'
import { fileURLToPath } from 'node:url'
import { homedir } from 'node:os'
import type { OrcaWorkerApi } from 'orca/worker'
import type {
  DimensionStatus,
  DoctorConsultRecord,
  DoctorConsultResponse,
  DoctorCopyTextResponse,
  DoctorDismissedRecord,
  DoctorFinding,
  DoctorFixResponse,
  DoctorAutoSlimResponse,
  DoctorFleetNode,
  DoctorLang,
  DoctorOpenConsultChatResponse,
  DoctorOptimizeResponse,
  DoctorOptimizeStep,
  DoctorProposeBotResponse,
  DoctorSkin,
  DoctorSmartHealResponse,
  DoctorSmartHealStep,
  DoctorSnapshot,
  DoctorTestAlertResponse,
  DoctorTrendState,
  OverallStatus,
} from './protocol'

const DEFAULT_REFRESH_SECONDS = 60
const MIN_REFRESH_SECONDS = 30
const MAX_REFRESH_SECONDS = 600
const DEFAULT_FAST_REFRESH_SECONDS = 15
const MIN_FAST_REFRESH_SECONDS = 10
const MAX_FAST_REFRESH_SECONDS = 60
const FAST_LINGER_MS = 25_000
const SLEEP_WAKE_GRACE_MS = 45_000
const WALL_JUMP_MS = 15_000
const MAX_ALERTS_PER_HOUR = 6
const MAX_POST_BYTES = 200_000
const CONSULT_FINDING_COOLDOWN_MS = 30 * 60 * 1000
const CONSULT_SYMPTOM_COOLDOWN_MS = 60 * 1000
const MAX_CONSULT_RECORDS = 64
const STORAGE_NOTIFIED_ERRORS = 'doctor.notifiedErrorIds'
const STORAGE_BOT_PROPOSED_AT = 'doctor.proposeBotRequestedAt'
const STORAGE_CONSULT_RECORDS = 'doctor.consultRecords'
const STORAGE_LANGUAGE = 'doctor.language'
const STORAGE_TREND_SAMPLES = 'doctor.trendSamples'
const STORAGE_DISMISSED_FINDINGS = 'doctor.dismissedFindings'
const STORAGE_SKIN = 'doctor.skin'
const STORAGE_CODEX_MCP_HEALED = 'doctor.codexMcpHealedAt'
const DISMISS_REOPEN_GROWTH_RATIO = 1.5
export const ROTATED_REOPEN_DELTA_BYTES = 8 * 1024 * 1024
export const MAX_CLIPBOARD_TEXT_BYTES = 32 * 1024
export const HANDOFF_MD_PROMPTS: Record<DoctorLang, string> = {
  zh: '请暂停读取其他文件或加载图片。将任务目标、进展、约束、文件路径和下一步简要保存到当前工作区的 HANDOFF.md。请使用纯文本，省略长日志。保存后回复“已保存 HANDOFF.md”并暂停，便于在新对话中继续。',
  en: "Stop loading extra files or images. Summarize the current goal, completed work, key constraints/file paths, and next steps into HANDOFF.md in this workspace (concise plain text, no long logs), then reply 'Saved HANDOFF.md' and stop so I can continue in a clean tab.",
}
const TREND_SAMPLE_MIN_GAP_MS = 30 * 60 * 1000
const TREND_KEEP_MS = 14 * 24 * 60 * 60 * 1000
const TREND_MAX_SAMPLES = 800
const TREND_WINDOW_MS = 48 * 60 * 60 * 1000
const TREND_MIN_READY_MS = 6 * 60 * 60 * 1000
const TREND_SESSION_WARN_MB_PER_DAY = 80
const TREND_RENDERER_WARN_MB = 1500
const TREND_RENDERER_WARN_DELTA_MB = 500

export type DoctorTrendSample = {
  ts: number
  sessionMb: number
  rendererMb: number
}

function roundMb(n: number): number {
  return Math.round(n * 10) / 10
}

export function normalizeTrendSamples(raw: unknown): DoctorTrendSample[] {
  if (!Array.isArray(raw)) return []
  return raw
    .filter(
      (s): s is DoctorTrendSample =>
        !!s &&
        typeof s === 'object' &&
        Number.isFinite((s as any).ts) &&
        Number.isFinite((s as any).sessionMb) &&
        Number.isFinite((s as any).rendererMb),
    )
    .map((s) => ({ ts: s.ts, sessionMb: s.sessionMb, rendererMb: s.rendererMb }))
    .sort((a, b) => a.ts - b.ts)
}

/** Append at most one sample per 30 minutes and keep the last 14 days. */
export function appendTrendSample(
  samples: DoctorTrendSample[],
  sample: DoctorTrendSample,
): { samples: DoctorTrendSample[]; changed: boolean } {
  const kept = samples.filter((s) => sample.ts - s.ts <= TREND_KEEP_MS && s.ts <= sample.ts)
  const last = kept[kept.length - 1]
  const prunedChanged = kept.length !== samples.length
  if (last && sample.ts - last.ts < TREND_SAMPLE_MIN_GAP_MS) {
    return { samples: kept, changed: prunedChanged }
  }
  const next = [...kept, sample].slice(-TREND_MAX_SAMPLES)
  return { samples: next, changed: true }
}

/** Compare the newest reading with the oldest one inside the last 48 hours. */
export function computeTrend(samples: DoctorTrendSample[], nowMs: number): DoctorTrendState | null {
  if (!samples.length) return null
  const current = samples[samples.length - 1]
  const windowed = samples.filter((s) => nowMs - s.ts <= TREND_WINDOW_MS)
  const base = windowed[0] ?? current
  const spanMs = Math.max(0, current.ts - base.ts)
  const hours = spanMs / 3_600_000
  const sessionDelta = current.sessionMb - base.sessionMb
  return {
    ready: spanMs >= TREND_MIN_READY_MS,
    samples: windowed.length,
    hoursCollected: Math.round(hours * 10) / 10,
    windowHours: Math.round(hours),
    sessionNowMb: roundMb(current.sessionMb),
    sessionDeltaMb: roundMb(sessionDelta),
    sessionPerDayMb: hours > 0 ? roundMb((sessionDelta / hours) * 24) : 0,
    rendererNowMb: roundMb(current.rendererMb),
    rendererBaseMb: roundMb(base.rendererMb),
    rendererDeltaMb: roundMb(current.rendererMb - base.rendererMb),
  }
}

/** Turn a ready trend into early-warning findings and keep summary/dimension counts consistent. */
export function applyTrendFindings(snap: DoctorSnapshot, trend: DoctorTrendState | null, lang: DoctorLang): DoctorSnapshot {
  if (!trend || !trend.ready) return snap
  const extra: DoctorFinding[] = []
  if (trend.sessionPerDayMb >= TREND_SESSION_WARN_MB_PER_DAY) {
    extra.push({
      id: 'trend-session-db-growth',
      dimension: 'runtime_watchdog',
      severity: 'warning',
      title: tr(
        lang,
        `Orca 会话库增长过快（${trend.windowHours}h +${Math.round(trend.sessionDeltaMb)} MiB）`,
        `Orca session DB growing fast (+${Math.round(trend.sessionDeltaMb)} MiB in ${trend.windowHours}h)`,
      ),
      evidence: tr(
        lang,
        `会话库现为 ${Math.round(trend.sessionNowMb)} MiB，折合每天 +${Math.round(trend.sessionPerDayMb)} MiB（预警线 ${TREND_SESSION_WARN_MB_PER_DAY} MiB/天）。`,
        `Session DB is ${Math.round(trend.sessionNowMb)} MiB, about +${Math.round(trend.sessionPerDayMb)} MiB/day (warn at ${TREND_SESSION_WARN_MB_PER_DAY} MiB/day).`,
      ),
      fixable: false,
      fixAction: null,
      fixLabel: null,
      metric: { currentKb: Math.round(trend.sessionNowMb * 1024), limitKb: 0 },
      summary: tr(
        lang,
        `现 ${Math.round(trend.sessionNowMb)} MiB · 每天约 +${Math.round(trend.sessionPerDayMb)} MiB`,
        `${Math.round(trend.sessionNowMb)} MiB now · about +${Math.round(trend.sessionPerDayMb)} MiB/day`,
      ),
      hint: tr(
        lang,
        '方便时完整退出再重开一次 Orca；重活改用独立 worker',
        'Fully quit and reopen Orca when convenient; run heavy work in isolated workers',
      ),
      steps: [
        tr(
          lang,
          '增长主要来自 Agent 会话里的工具输出，Orca 目前没有官方清理接口',
          'Growth mostly comes from tool output inside agent sessions; Orca has no official cleanup API yet',
        ),
        tr(
          lang,
          '关掉长期不用的会话标签，高负载任务改用独立 worker 或 --chat new',
          'Close long-idle session tabs and route heavy work to isolated workers or --chat new',
        ),
        tr(
          lang,
          '方便时完整退出并重开一次 Orca，可整理写前日志（WAL）',
          'Fully quit and reopen Orca when convenient to checkpoint its write-ahead log (WAL)',
        ),
      ],
    })
  }
  if (trend.rendererNowMb >= TREND_RENDERER_WARN_MB && trend.rendererDeltaMb >= TREND_RENDERER_WARN_DELTA_MB) {
    extra.push({
      id: 'trend-renderer-growth',
      dimension: 'runtime_watchdog',
      severity: 'warning',
      title: tr(
        lang,
        `Orca 渲染进程内存上涨（${trend.windowHours}h +${Math.round(trend.rendererDeltaMb)} MiB）`,
        `Orca renderer memory rising (+${Math.round(trend.rendererDeltaMb)} MiB in ${trend.windowHours}h)`,
      ),
      evidence: tr(
        lang,
        `渲染进程从 ${Math.round(trend.rendererBaseMb)} MiB 涨到 ${Math.round(trend.rendererNowMb)} MiB。`,
        `Renderer grew from ${Math.round(trend.rendererBaseMb)} MiB to ${Math.round(trend.rendererNowMb)} MiB.`,
      ),
      fixable: false,
      fixAction: null,
      fixLabel: null,
      metric: { currentKb: Math.round(trend.rendererNowMb * 1024), limitKb: Math.round(TREND_RENDERER_WARN_MB * 1024) },
      summary: tr(
        lang,
        `${Math.round(trend.rendererBaseMb)} MiB → ${Math.round(trend.rendererNowMb)} MiB`,
        `${Math.round(trend.rendererBaseMb)} MiB → ${Math.round(trend.rendererNowMb)} MiB`,
      ),
      hint: tr(lang, '按 ⌘⇧R 强制刷新 Orca 界面即可回收', 'Press ⌘⇧R to force-reload the Orca UI and reclaim it'),
      steps: [
        tr(lang, '关掉不用的标签页和长会话', 'Close unused tabs and long sessions'),
        tr(
          lang,
          '按 ⌘⇧R 强制刷新 Orca 界面，可立即回收渲染进程内存',
          'Press ⌘⇧R to force-reload the Orca UI and reclaim renderer memory right away',
        ),
      ],
    })
  }
  const existingIds = new Set((snap.findings || []).map((f) => f.id))
  const fresh = extra.filter((f) => !existingIds.has(f.id))
  if (!fresh.length) return snap
  const dimensions = (snap.dimensions || []).map((d) =>
    d.id === 'runtime_watchdog' && d.status === 'ok' ? { ...d, status: 'warning' as const } : d,
  )
  const warningCount = snap.summary.warningCount + fresh.length
  const passedDimensions = dimensions.filter((d) => d.status === 'ok').length
  return {
    ...snap,
    status: snap.status === 'healthy' ? 'warning' : snap.status,
    summary: { ...snap.summary, warningCount, passedDimensions },
    dimensions,
    findings: [...(snap.findings || []), ...fresh],
  }
}

// Pre-upgrade scans carried the full identity in the action, even when the
// card's ID was shortened. Accept only the exact historical spelling.
function canonicalFinding(f: DoctorFinding): DoctorFinding {
  if (f.legacyId) return f
  const [action, target, run] = (f.fixAction ?? '').split(':')
  let id: string
  let legacyId: string
  if (action === 'stop_external_worker' && target && run) {
    id = `external-worker-stuck-${target}:${run}`
    legacyId = `external-worker-stuck-${target.slice(0, 12)}`
  } else if (target && /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(target)) {
    const short = target.slice(0, 8)
    if (action === 'cancel_stuck_automation_run' && run) {
      id = `auto-stuck-${target}-${run}`
      legacyId = `auto-stuck-${short}-${run.slice(0, 8)}`
    } else {
      const kind = action === 'dedupe_automation_triggers' ? 'dup-on'
        : action === 'add_once_deadline' ? 'once-no-by'
        : action === 'rerun_automation' ? 'fail' : null
      if (!kind) return f
      const prefix = `auto-${kind}-`
      const rest = f.id.slice(prefix.length)
      const suffix = rest.slice(rest.startsWith(target) ? target.length : short.length)
      if (suffix && (kind !== 'fail' || !/^-\d+$/.test(suffix))) return f
      id = prefix + target + suffix
      legacyId = prefix + short + suffix
    }
  } else return f
  return f.id === id || f.id === legacyId ? { ...f, id, legacyId } : f
}

const MIGRATED_FINDING = /^(?:auto-(?:fail|dup-on|once-no-by|stuck)|external-worker-stuck)-/
type FindingIndex = Map<string, string | null>

function findingIndex(findings: DoctorFinding[]): FindingIndex {
  const index: FindingIndex = new Map()
  const automationOwners = new Map<string, string | null>()
  for (const f of findings) {
    // Older producers lack the inventory flag. Check all visible automations,
    // even if their warning types or run numbers are different.
    if (f.id.startsWith('auto-') && f.legacyId) {
      const target = f.fixAction?.split(':')[1]
      if (target) {
        const prefix = target.slice(0, 8)
        const owner = automationOwners.get(prefix)
        automationOwners.set(prefix, owner === undefined || owner === target ? target : null)
      }
    }
    // A legacy card without its full action target cannot establish ownership.
    const unresolved = MIGRATED_FINDING.test(f.id) && !f.legacyId
    index.set(f.id, unresolved ? null : f.id)
  }
  for (const { id, legacyId, legacyIdAmbiguous, fixAction } of findings) {
    if (!legacyId || legacyId === id) continue
    const collision = index.has(legacyId) && index.get(legacyId) !== id
    const prefix = fixAction?.split(':')[1]?.slice(0, 8)
    const shared = id.startsWith('auto-') && prefix && automationOwners.get(prefix) === null
    index.set(legacyId, collision || shared || legacyIdAmbiguous ? null : id)
  }
  return index
}

// Keep ambiguous records inert even if only one of the colliding rows is
// visible on the next scan. Preserve timestamps, metrics and chat handles.
function migrateDismissals(records: Record<string, DoctorDismissedRecord>, index: FindingIndex) {
  let changed = false
  const next = { ...records }
  for (const [key, record] of Object.entries(records)) {
    const id = index.get(key)
    if (record.ambiguous || id === undefined || id === key) continue
    if (id === null) {
      next[key] = { ...record, ambiguous: true }
    } else {
      if (!next[id] || next[id].dismissedAt < record.dismissedAt) next[id] = record
      delete next[key]
    }
    changed = true
  }
  return { records: next, changed }
}

export function normalizeDismissedMap(raw: unknown): Record<string, DoctorDismissedRecord> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
  const out: Record<string, DoctorDismissedRecord> = {}
  for (const [key, val] of Object.entries(raw as Record<string, unknown>)) {
    const id = key.trim()
    if (!id || !val || typeof val !== 'object') continue
    const dismissedAt = Number((val as any).dismissedAt)
    if (!Number.isFinite(dismissedAt) || dismissedAt <= 0) continue
    const metricKbRaw = (val as any).metricKb
    const metricKb = typeof metricKbRaw === 'number' && Number.isFinite(metricKbRaw) && metricKbRaw > 0 ? metricKbRaw : null
    const metricBytesRaw = (val as any).metricBytes
    const metricBytes =
      typeof metricBytesRaw === 'number' && Number.isFinite(metricBytesRaw) && metricBytesRaw > 0
        ? Math.round(metricBytesRaw)
        : null
    const reasonRaw = (val as any).reason
    const reason = reasonRaw === 'rotated' || reasonRaw === 'dismissed' ? reasonRaw : undefined
    const muted = (val as DoctorDismissedRecord).muted === true
    const sessionIdRaw = (val as any).sessionId
    const sessionId =
      typeof sessionIdRaw === 'string' && sessionIdRaw.trim().length > 0 && sessionIdRaw.trim().length <= 160
        ? sessionIdRaw.trim()
        : null
    const entry: DoctorDismissedRecord = metricKb !== null ? { dismissedAt, metricKb } : { dismissedAt }
    if (metricBytes !== null) entry.metricBytes = metricBytes
    if (reason) entry.reason = reason
    if (sessionId) entry.sessionId = sessionId
    if (muted) entry.muted = true
    if ((val as DoctorDismissedRecord).ambiguous === true) entry.ambiguous = true
    out[id] = entry
  }
  return out
}

/** Allow dismissing manual warnings or per-item explicit actions (never batch auto-fixes). */
export function isDismissibleFinding(f: Pick<DoctorFinding, 'id' | 'fixable' | 'fixAction'>): boolean {
  const act = String(f.fixAction || '')
  if (isCodexManagedMcpFinding(f)) return true
  return Boolean(f.id && f.id !== 'work-tab-scan-incomplete' && (!f.fixable || act.startsWith('rerun_automation:') || act.startsWith('open_clean_tab:') || act.startsWith('stop_external_worker:') || act.startsWith('move_automation_runs_in:') || act.startsWith('move_group_automations:')))
}

const GROUP_AUTOMATION_UUID_RE = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/
const MAX_BATCH_GROUP_AUTOMATION_MOVES = 20
export const MAX_SMART_HEAL_ACTIONS = 40

/** Verify that a batch/single group-schedule move action only targets IDs observed in current groupBloat findings. */
export function isAllowedGroupAutomationMoveAction(
  action: string,
  findings: readonly DoctorFinding[] | undefined,
): boolean {
  if (!action || !Array.isArray(findings) || !findings.length) return false
  let target = ''
  if (action.startsWith('move_group_automations:')) {
    target = action.slice('move_group_automations:'.length)
  } else if (action.startsWith('move_automation_runs_in:')) {
    target = action.slice('move_automation_runs_in:'.length)
  } else {
    return false
  }
  if (!target || target !== target.trim()) return false
  const ids = action.startsWith('move_group_automations:') ? target.split(',') : [target]
  if (!ids.length || ids.length > MAX_BATCH_GROUP_AUTOMATION_MOVES) return false
  const seen = new Set<string>()
  const allowedIds = new Set<string>()
  for (const f of findings) {
    for (const a of f.groupBloat?.automations || []) {
      if (typeof a?.id === 'string' && GROUP_AUTOMATION_UUID_RE.test(a.id)) {
        allowedIds.add(a.id)
      }
    }
  }
  if (!allowedIds.size) return false
  for (const id of ids) {
    if (!GROUP_AUTOMATION_UUID_RE.test(id) || seen.has(id) || !allowedIds.has(id)) return false
    seen.add(id)
  }
  return true
}

export const SMART_HEAL_ALLOWED_PREFIXES = [
  'cancel_stuck_automation_run:',
  'rerun_automation:',
  'dedupe_automation_triggers:',
  'add_once_deadline:',
  'stagger_pi_schedule:',
  'disable_faulty_plugin:',
  'append_soul_no_reply_rule:',
  'tighten_codex_global_mcp:',
  'move_automation_runs_in:',
  'move_group_automations:',
] as const

const SMART_HEAL_OPTIMIZE_ACTIONS = new Set([
  'optimize_all:safe',
  'trim_rotated_logs:auto',
  'hide_stale_repos:auto',
  'release_settled_workers:auto',
  'sweep_orphan_mcps:auto',
])

/** Verify a batch smart-heal action is strictly allowlisted and backed by the current snapshot. */
export function isAllowedSmartHealAction(action: string, snap: DoctorSnapshot | null): boolean {
  if (!action || action !== action.trim() || /[\u0000-\u001f]/.test(action)) return false
  if (action.startsWith('open_clean_tab:') || action.startsWith('stop_external_worker:') || action === 'run_workspace_cleanup:auto') {
    return false
  }
  if (action === 'auto_slim:apply') return true
  if (SMART_HEAL_OPTIMIZE_ACTIONS.has(action)) {
    if (action === 'optimize_all:safe') {
      return Boolean(snap?.telemetry?.optimizer?.autoActions?.some((a) => a.action !== 'run_workspace_cleanup:auto'))
    }
    return Boolean(snap?.telemetry?.optimizer?.autoActions?.some((a) => a.action === action))
  }
  if (!SMART_HEAL_ALLOWED_PREFIXES.some((prefix) => action.startsWith(prefix))) return false
  const findings = snap?.findings ?? []
  if (action.startsWith('move_automation_runs_in:') || action.startsWith('move_group_automations:')) {
    return isAllowedGroupAutomationMoveAction(action, findings)
  }
  return findings.some((f) => f.fixable && f.fixAction === action)
}

export const CODEX_MCP_FIX_PREFIX = 'tighten_codex_global_mcp:'
const CODEX_MCP_FINDING_PREFIX = 'codex-mcp-open-'

/** Codex desktop owns these servers and rebuilds their sections, so only a permanent mute sticks. */
export function isCodexManagedMcpFinding(f: Pick<DoctorFinding, 'id' | 'fixAction'>): boolean {
  return typeof f.id === 'string' && /^codex-mcp-open-[A-Za-z0-9_-]+$/.test(f.id) &&
    typeof f.fixAction === 'string' && f.fixAction.startsWith(CODEX_MCP_FIX_PREFIX) &&
    f.id === `${CODEX_MCP_FINDING_PREFIX}${f.fixAction.slice(CODEX_MCP_FIX_PREFIX.length)}`
}
const CODEX_MCP_REVERTED_MARK = '[codex-mcp-reverted]'

export function normalizeCodexMcpHealed(raw: unknown): Record<string, number> {
  const out: Record<string, number> = {}
  if (!raw || typeof raw !== 'object') return out
  for (const [key, val] of Object.entries(raw as Record<string, unknown>)) {
    const action = key.trim()
    const ts = Number(val)
    const name = action.startsWith(CODEX_MCP_FIX_PREFIX) ? action.slice(CODEX_MCP_FIX_PREFIX.length) : ''
    if (/^[A-Za-z0-9_-]+$/.test(name) && Number.isFinite(ts) && ts > 0) out[CODEX_MCP_FIX_PREFIX + name] = ts
  }
  return out
}

/**
 * Codex desktop rebuilds its bundled MCP sections (dropping `enabled = false`) when it starts
 * after an upgrade. A disabled server that is back was undone externally, not left unfixed.
 */
export function annotateCodexMcpReverted(
  snap: DoctorSnapshot,
  healed: Record<string, number>,
  lang: DoctorLang,
  nowMs: number = Date.now(),
): DoctorSnapshot {
  const stamps = normalizeCodexMcpHealed(healed)
  if (!Array.isArray(snap.findings) || !Object.keys(stamps).length) return snap
  let changed = false
  const findings = snap.findings.map((f) => {
    if (!f || typeof f.id !== 'string' || !f.id.startsWith(CODEX_MCP_FINDING_PREFIX)) return f
    const action = typeof f.fixAction === 'string' ? f.fixAction : ''
    const healedAt = stamps[action]
    if (!healedAt || f.evidence?.includes(CODEX_MCP_REVERTED_MARK)) return f
    changed = true
    const when = new Date(healedAt).toISOString().slice(0, 16).replace('T', ' ')
    const note =
      lang === 'zh'
        ? `已于 ${when}(UTC) 自愈禁用，但之后被 Codex 桌面端重新启用：Codex 启动或升级时会重建内置 MCP 配置并去掉 enabled = false。可再次一键禁用；若需长期关闭，请在 Codex 设置的 MCP 列表中关闭该服务。`
        : `Disabled by Doctor at ${when} UTC and later re-enabled by Codex desktop, which rebuilds its bundled MCP sections (dropping enabled = false) on start or upgrade. Click again to disable, or turn the server off in Codex settings to keep it off.`
    return {
      ...f,
      evidence: `${f.evidence || ''} ${CODEX_MCP_REVERTED_MARK} ${note}`.trim(),
      hint: note,
    }
  })
  return changed ? { ...snap, findings } : snap
}

/** Hide dismissible or rotated findings until they worsen beyond reopen thresholds or escalate severity. */
export function applyDismissedFindings(
  snap: DoctorSnapshot,
  dismissed: Record<string, DoctorDismissedRecord>,
): DoctorSnapshot {
  const all = Array.isArray(snap.findings) ? snap.findings : []
  if (!all.length || !Object.keys(dismissed).length) {
    return { ...snap, dismissedCount: 0 }
  }

  const beforeByDim = new Map<string, number>()
  const sevAfterByDim = new Map<string, DimensionStatus>()
  const kept: DoctorFinding[] = []
  let dismissedCount = 0

  for (const f of all) {
    if (f.dimension) {
      beforeByDim.set(f.dimension, (beforeByDim.get(f.dimension) ?? 0) + 1)
    }
    const rec = isDismissibleFinding(f) && !dismissed[f.id]?.ambiguous ? dismissed[f.id] : undefined
    const curKb = typeof f.metric?.currentKb === 'number' && Number.isFinite(f.metric.currentKb) ? f.metric.currentKb : null
    const recKb = typeof rec?.metricKb === 'number' && Number.isFinite(rec.metricKb) ? rec.metricKb : null
    const curBytes = curKb !== null ? Math.round(curKb * 1024) : null
    const recBytes =
      typeof rec?.metricBytes === 'number' && Number.isFinite(rec.metricBytes) && rec.metricBytes > 0
        ? Math.round(rec.metricBytes)
        : recKb !== null && recKb > 0
          ? Math.round(recKb * 1024)
          : null
    const worsened =
      rec?.reason === 'rotated'
        ? curBytes !== null && recBytes !== null && recBytes > 0 && curBytes - recBytes >= ROTATED_REOPEN_DELTA_BYTES
        : curKb !== null && recKb !== null && recKb > 0 && curKb >= recKb * DISMISS_REOPEN_GROWTH_RATIO
    // The warning can cross the critical threshold with much less than 50% or 8 MiB growth.
    const escalated = f.id.startsWith('work-tab-bloat-') && f.severity === 'error' &&
      recBytes !== null && typeof f.metric?.limitKb === 'number' && recBytes < Math.round(f.metric.limitKb * 1024)
    if (rec && !worsened && !escalated) {
      dismissedCount += 1
      continue
    }
    kept.push(f)
    if (f.dimension) {
      const prev = sevAfterByDim.get(f.dimension)
      if (f.severity === 'error') {
        sevAfterByDim.set(f.dimension, 'error')
      } else if (prev !== 'error') {
        sevAfterByDim.set(f.dimension, 'warning')
      }
    }
  }

  if (dismissedCount === 0) {
    return { ...snap, dismissedCount: 0 }
  }

  let clearedBadDims = 0
  const dimensions = (snap.dimensions || []).map((d) => {
    if ((beforeByDim.get(d.id) ?? 0) === 0) return d
    const nextStatus: DimensionStatus = sevAfterByDim.get(d.id) ?? (d.homeChatScan === 'incomplete' ? 'warning' : 'ok')
    if (d.status !== 'ok' && nextStatus === 'ok') {
      clearedBadDims += 1
    }
    return d.status === nextStatus ? d : { ...d, status: nextStatus }
  })

  const errorCount = kept.filter((f) => f.severity === 'error').length
  const warningCount = kept.filter((f) => f.severity === 'warning').length
  const fixableCount = kept.filter((f) => f.fixable).length
  const passedDimensions = Math.min(
    snap.summary.totalDimensions,
    Math.max(0, snap.summary.passedDimensions + clearedBadDims),
  )
  const status: OverallStatus =
    errorCount > 0
      ? 'error'
      : warningCount > 0 || passedDimensions < snap.summary.totalDimensions
        ? 'warning'
        : 'healthy'

  return {
    ...snap,
    status,
    summary: {
      ...snap.summary,
      passedDimensions,
      errorCount,
      warningCount,
      fixableCount,
    },
    dimensions,
    findings: kept,
    dismissedCount,
  }
}

export interface DoctorDeps {
  runCli?: (
    args: string[],
    timeoutMs?: number,
    stdinText?: string,
  ) => Promise<{ stdout: string; stderr: string; exitCode: number }>
  runClipboardCli?: (
    args: string[],
    stdinText: string,
    timeoutMs?: number,
  ) => Promise<{ exitCode: number; error?: string }>
  cliScriptPath?: string
  orcaBin?: string
  pluginVersion?: string
  platform?: NodeJS.Platform
  now?: () => number
  monoNow?: () => number
}

export function clipboardCommandCandidates(
  platform: NodeJS.Platform = process.platform,
  env: NodeJS.ProcessEnv = process.env,
): string[][] {
  if (platform === 'darwin') {
    return existsSync('/usr/bin/pbcopy') ? [['/usr/bin/pbcopy'], ['pbcopy']] : [['pbcopy']]
  }
  if (platform === 'win32') {
    return [['clip']]
  }
  if (platform === 'linux') {
    const wayland = Boolean(env?.WAYLAND_DISPLAY)
    return wayland
      ? [
          ['wl-copy'],
          ['xclip', '-selection', 'clipboard'],
          ['xsel', '--clipboard', '--input'],
        ]
      : [
          ['xclip', '-selection', 'clipboard'],
          ['xsel', '--clipboard', '--input'],
          ['wl-copy'],
        ]
  }
  return []
}

export function validateClipboardInput(
  input: { text?: unknown; templateId?: unknown; lang?: unknown } | null | undefined,
  fallbackLang: DoctorLang,
): { ok: true; text: string; bytes: number } | { ok: false; message: string } {
  const lang: DoctorLang = input?.lang === 'en' ? 'en' : input?.lang === 'zh' ? 'zh' : fallbackLang
  const text =
    input?.templateId === 'handoff_md'
      ? HANDOFF_MD_PROMPTS[lang]
      : typeof input?.text === 'string'
        ? input.text
        : ''
  if (!text) {
    return {
      ok: false,
      message: tr(lang, '待复制内容为空', 'Clipboard text is empty'),
    }
  }
  if (text.includes('\u0000')) {
    return {
      ok: false,
      message: tr(lang, '待复制内容包含非法空字节', 'Clipboard text contains disallowed NUL byte'),
    }
  }
  const bytes = Buffer.byteLength(text, 'utf8')
  if (bytes > MAX_CLIPBOARD_TEXT_BYTES) {
    return {
      ok: false,
      message: tr(
        lang,
        `待复制内容超过 ${Math.round(MAX_CLIPBOARD_TEXT_BYTES / 1024)} KiB 上限`,
        `Clipboard text exceeds ${Math.round(MAX_CLIPBOARD_TEXT_BYTES / 1024)} KiB limit`,
      ),
    }
  }
  return { ok: true, text, bytes }
}

function tr(lang: DoctorLang, zh: string, en: string): string {
  return lang === 'en' ? en : zh
}

function normalizeLocale(raw: unknown): DoctorLang | null {
  if (typeof raw !== 'string') return null
  const clean = raw.trim().toLowerCase()
  if (!clean || clean === 'auto') return null
  return clean.startsWith('zh') ? 'zh' : 'en'
}

function normalizeSkin(raw: unknown): DoctorSkin {
  return raw === 'carbon' ? 'carbon' : 'obsidian'
}

function buildEnv(): NodeJS.ProcessEnv {
  const extra = [
    '/Applications/Orca.app/Contents/Resources/bin',
    '/opt/homebrew/bin',
    '/usr/local/bin',
    '/usr/bin',
    '/bin',
  ]
  const cur = process.env.PATH || ''
  const merged = [...extra, ...cur.split(':').filter(Boolean)]
  const dedup = [...new Set(merged)].join(':')
  const env: NodeJS.ProcessEnv = { ...process.env, PATH: dedup, PYTHONDONTWRITEBYTECODE: '1' }
  if (!/utf-?8/i.test(String(env.LC_CTYPE || env.LANG || ''))) {
    env.LANG = 'en_US.UTF-8'
    env.LC_CTYPE = 'UTF-8'
  }
  for (const key of [
    'ORCA_TERMINAL_HANDLE',
    'ORCA_PANE_KEY',
    'ORCA_AGENT_SESSION_ID',
    'ORCA_AGENT_SESSION_SPAWN_TOKEN',
    'ORCA_AGENT_SESSION_TOOL_TOKEN',
    'ORCA_BOT_TOOLS_TOKEN',
    'ORCA_MCP_TOKEN',
    'ORCA_STRUCTURED_SESSION',
    'CODEX_THREAD_ID',
  ]) {
    delete env[key]
  }
  return env
}

function resolveCliScriptPath(custom?: string): string {
  if (custom) return custom
  const here = path.dirname(fileURLToPath(import.meta.url))
  const candidates = [
    path.resolve(here, '..', 'skills', 'orca-doctor', 'scripts', 'orca_doctor_cli.py'),
    path.resolve(here, '..', '..', 'skills', 'orca-doctor', 'scripts', 'orca_doctor_cli.py'),
    path.resolve(here, '..', '..', '..', 'skills', 'orca-doctor', 'scripts', 'orca_doctor_cli.py'),
  ]
  for (const c of candidates) {
    if (existsSync(c)) return c
  }
  return candidates[0]
}

function readManifestVersion(custom?: string): string {
  if (custom) return custom
  for (const rel of ['../orca-plugin.json', '../../orca-plugin.json']) {
    try {
      const txt = readFileSync(new URL(rel, import.meta.url), 'utf8')
      const parsed = JSON.parse(txt) as { version?: unknown }
      if (typeof parsed.version === 'string' && parsed.version.trim()) {
        return parsed.version.trim()
      }
    } catch {
      // try next path
    }
  }
  return '2.0.1'
}

export function resolveOrcaBin(custom?: string): string {
  if (custom) return custom
  const plat = process.platform
  const p = plat === 'win32' ? path.win32 : path.posix
  const names = plat === 'win32' ? ['orca.exe'] : plat === 'linux' ? ['orca-ide', 'orca'] : ['orca']
  const candidates: string[] = []

  const resourcesPath = (process as any).resourcesPath
  if (typeof resourcesPath === 'string' && resourcesPath) {
    for (const n of names) candidates.push(p.join(resourcesPath, 'bin', n))
  }

  try {
    const entry = fileURLToPath(import.meta.url)
    const parts = entry.split(/[\\/]+/)
    const idx = parts.lastIndexOf('app.asar.unpacked')
    if (idx > 0) {
      const base = parts.slice(0, idx).join(p.sep) || p.sep
      for (const n of names) candidates.push(p.join(base, 'bin', n))
    }
  } catch {
    // ignore URL conversion errors
  }

  if (process.execPath) {
    if (plat === 'darwin') {
      const macos = p.dirname(process.execPath)
      if (p.basename(macos) === 'MacOS') {
        for (const n of names) candidates.push(p.join(p.dirname(macos), 'Resources', 'bin', n))
      }
    } else {
      for (const n of names) candidates.push(p.join(p.dirname(process.execPath), 'resources', 'bin', n))
    }
  }

  if (plat === 'darwin') {
    candidates.push('/Applications/Orca.app/Contents/Resources/bin/orca')
  }

  for (const c of candidates) {
    if (existsSync(c)) return c
  }
  return plat === 'linux' ? 'orca-ide' : plat === 'win32' ? 'orca.exe' : 'orca'
}

export function pluginKeyFromPath(file: string, pluginId = 'doctor'): string | null {
  const parts = file.split(/[\\/]+/)
  for (let i = parts.length - 2; i >= 1; i -= 1) {
    const segment = parts[i]!
    const next = parts[i + 1] ?? ''
    if (parts[i - 1] === 'plugins' && segment.endsWith(`.${pluginId}`) && /^([0-9a-f]{16,}|current)$/i.test(next)) {
      return segment
    }
  }
  return null
}

function unrefTimer<T extends ReturnType<typeof setTimeout>>(handle: T): T {
  ;(handle as any)?.unref?.()
  return handle
}

/**
 * Run a system clipboard utility without shell interpolation or stdout/stderr pipes.
 * Ignoring stdout/stderr and settling on `exit` prevents Linux X11 `xclip` (which forks
 * a background selection-owner child inheriting open fds) from hanging until timeout.
 */
export async function defaultRunClipboardCli(
  args: string[],
  stdinText: string,
  timeoutMs = 5000,
): Promise<{ exitCode: number; error?: string }> {
  const [cmd, ...rest] = args
  if (!cmd) return { exitCode: 1, error: 'empty clipboard command' }
  return new Promise((resolve) => {
    let settled = false
    let timer: ReturnType<typeof setTimeout> | null = null
    let child: ReturnType<typeof spawn> | null = null
    const finish = (result: { exitCode: number; error?: string }) => {
      if (settled) return
      settled = true
      if (timer) {
        clearTimeout(timer)
        timer = null
      }
      resolve(result)
    }

    try {
      child = spawn(cmd, rest, {
        env: buildEnv(),
        stdio: ['pipe', 'ignore', 'ignore'],
        windowsHide: true,
      })
    } catch (e: any) {
      finish({ exitCode: 1, error: e?.message || 'spawn failed' })
      return
    }

    timer = unrefTimer(
      setTimeout(() => {
        try {
          child?.kill('SIGKILL')
        } catch {
          // ignore kill error
        }
        finish({ exitCode: 1, error: `clipboard command timed out after ${timeoutMs}ms` })
      }, timeoutMs),
    )

    child.once('error', (err) => {
      finish({ exitCode: 1, error: err?.message || 'spawn error' })
    })

    child.once('exit', (code, signal) => {
      if (code === 0) {
        finish({ exitCode: 0 })
      } else {
        finish({
          exitCode: typeof code === 'number' ? code : 1,
          error: signal ? `killed by ${signal}` : `exit ${code ?? 1}`,
        })
      }
    })

    if (child.stdin) {
      child.stdin.on('error', () => {
        // Guard against EPIPE when a clipboard helper exits before draining stdin.
      })
      child.stdin.end(stdinText, 'utf8')
    } else {
      try {
        child.kill('SIGKILL')
      } catch {
        // ignore
      }
      finish({ exitCode: 1, error: 'stdin unavailable' })
    }
  })
}

async function defaultRunCli(
  args: string[],
  timeoutMs = 15000,
  stdinText?: string,
): Promise<{ stdout: string; stderr: string; exitCode: number }> {
  const [cmd, ...rest] = args
  return new Promise((resolve) => {
    const child = execFile(
      cmd,
      rest,
      {
        env: buildEnv(),
        timeout: timeoutMs,
        maxBuffer: 4 * 1024 * 1024,
      },
      (err, stdout, stderr) => {
        const out = String(stdout ?? '')
        const errText = String(stderr ?? err?.message ?? '')
        if (!err) {
          resolve({ stdout: out, stderr: errText, exitCode: 0 })
          return
        }
        resolve({
          stdout: out,
          stderr: errText || 'command failed',
          exitCode: typeof (err as any)?.code === 'number' ? (err as any).code : 1,
        })
      },
    )
    if (stdinText !== undefined) {
      child.stdin?.on('error', () => {})
      child.stdin?.end(stdinText, 'utf8')
    }
  })
}

function redactError(raw: string): string {
  return String(raw || '')
    .replace(/\b(sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9_]{8,}|Bearer\s+[A-Za-z0-9._+/=-]{8,})/gi, '<REDACTED>')
    .slice(0, 260)
}

function isSafeBotName(raw: string): boolean {
  const s = String(raw || '').trim()
  if (!s || s.length > 80 || s.startsWith('-')) return false
  return /^[A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff._-]{0,79}$/.test(s)
}

// Neither manual action carries verifiable metered-service approval. A retry
// changes the consultation cooldown only and cannot authorize a paid target.
function readHandoffPolicy(): Set<string> | null {
  try {
    const file = path.join(path.dirname(resolveCliScriptPath()), 'handoff-policy.json')
    const policy = JSON.parse(readFileSync(file, 'utf8'))
    const names = new Set<string>()
    for (const group of [policy.suspended, policy.metered]) {
      if (!Array.isArray(group) || !group.length) return null
      for (const name of group) {
        if (typeof name !== 'string' || !name.trim()) return null
        names.add(name.trim().toLowerCase())
      }
    }
    return names
  } catch {
    return null
  }
}

const restrictedHandoffNames = readHandoffPolicy()

function resolveHandoff(snap: DoctorSnapshot | null, configured: string, lang: DoctorLang) {
  const workers = snap?.vitals.workers
  const dedicated = workers?.doctorBotExists
  const candidate = dedicated ? workers.doctorBotName : configured || workers?.fallbackBotName
  const targetBot = typeof candidate === 'string' ? candidate.trim() : ''
  const key = targetBot.toLowerCase()
  const restrictedAlias = snap?.telemetry?.botChats?.some(({ name, folder }) => {
    const aliases = [name, folder].map((value) => String(value || '').trim().toLowerCase())
    return aliases.includes(key) && aliases.some((alias) => restrictedHandoffNames?.has(alias))
  })
  if (
    !restrictedHandoffNames ||
    !isSafeBotName(targetBot) ||
    restrictedHandoffNames.has(key) ||
    restrictedAlias ||
      (dedicated && key !== 'orca-doctor' && key !== 'doctor')
  ) {
    return {
      targetBot: '',
      blockedReason: tr(
        lang,
        '未发送请求。本地诊断仍可用。当前目标不可用或缺少按量计费授权，请在设置中指定可用的免费或包月 Bot，例如 orca-doctor。',
        'Nothing was sent. Local diagnostics remain available. The target is unavailable or lacks billing approval. Choose an available free or subscription bot such as orca-doctor in settings.',
      ),
    }
  }
  return { targetBot, blockedReason: '' }
}

function isSafeChatId(raw: string): boolean {
  const s = String(raw || '').trim()
  if (!s || s.length > 160 || s.startsWith('-')) return false
  return /^[A-Za-z0-9][A-Za-z0-9:._-]{2,159}$/.test(s)
}

// Render user and snapshot fields as single-line text. Keep the original IDs for routing.
function consultText(value: string): string {
  return value
    .replace(/[\u0000-\u001f\u007f-\u009f\u2028-\u202e\u2066-\u2069]+/g, ' ')
    .replace(/[!-,/:-@[-`{-~]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) + 0xfee0))
    .replace(/www\./gi, 'www．')
    .trim()
}

function makeConsultIdentity(
  symptom: string,
  rawFindingId?: unknown,
): { key: string; findingId: string | null; cooldownMs: number } {
  const cleanFindingId = typeof rawFindingId === 'string' && rawFindingId.trim() ? rawFindingId.trim() : null
  if (cleanFindingId) {
    return {
      key: `finding:${cleanFindingId}`,
      findingId: cleanFindingId,
      cooldownMs: CONSULT_FINDING_COOLDOWN_MS,
    }
  }
  const normalized = symptom.trim().replace(/\s+/g, ' ').toLowerCase()
  const hash = createHash('sha256').update(normalized).digest('hex').slice(0, 16)
  return {
    key: `symptom:${hash}`,
    findingId: null,
    cooldownMs: CONSULT_SYMPTOM_COOLDOWN_MS,
  }
}

function extractConsultChatId(stdout: string): string | null {
  const out = String(stdout || '').trim()
  if (!out.startsWith('{')) return null
  try {
    const parsed = JSON.parse(out) as any
    const candidates = [
      parsed?.chatId,
      parsed?.sessionId,
      parsed?.targetChatId,
      parsed?.chat?.id,
      parsed?.result?.chatId,
      parsed?.result?.sessionId,
      parsed?.result?.targetChatId,
      parsed?.result?.chat?.id,
      parsed?.result?.delivery?.chatId,
      parsed?.result?.delivery?.sessionId,
      parsed?.result?.message?.chatId,
      parsed?.data?.chatId,
      parsed?.data?.sessionId,
    ]
    for (const c of candidates) {
      if (typeof c === 'string' && isSafeChatId(c)) {
        return c.trim()
      }
    }
  } catch {
    // ignore non-JSON output
  }
  return null
}

function formatRelativeAgo(ageMs: number, lang: DoctorLang): string {
  const sec = Math.max(0, Math.floor(ageMs / 1000))
  if (sec < 60) return tr(lang, '刚刚', 'just now')
  const mins = Math.max(1, Math.round(sec / 60))
  return tr(lang, `${mins} 分钟前`, `${mins}m ago`)
}

function extractOrcaCliError(res: { stdout: string; stderr: string; exitCode: number }, lang: DoctorLang): string | null {
  const out = String(res.stdout || '').trim()
  const jsonStart = out.indexOf('{')
  const jsonEnd = out.lastIndexOf('}')
  if (jsonStart >= 0 && jsonEnd > jsonStart) {
    try {
      const parsed = JSON.parse(out.slice(jsonStart, jsonEnd + 1))
      if (parsed && parsed.ok === true && res.exitCode === 0) {
        return null
      }
      if (parsed && (parsed.ok === false || res.exitCode !== 0)) {
        const msg =
          parsed?.error?.message ||
          parsed?.error?.code ||
          (typeof parsed?.error === 'string' ? parsed.error : '') ||
          (typeof parsed?.message === 'string' ? parsed.message : '')
        if (msg) return redactError(msg)
        if (parsed.ok === false) {
          return redactError(tr(lang, 'Orca 拒绝了该请求', 'Orca rejected the request'))
        }
      }
    } catch {
      // fall through to exitCode check
    }
  }
  if (res.exitCode !== 0) {
    return redactError(res.stderr || res.stdout || `exit ${res.exitCode}`)
  }
  return null
}

function parseRefreshMs(raw: unknown, minSec = MIN_REFRESH_SECONDS, maxSec = MAX_REFRESH_SECONDS, defSec = DEFAULT_REFRESH_SECONDS): number {
  const n = typeof raw === 'number' ? raw : Number(raw)
  if (!Number.isFinite(n)) return defSec * 1000
  const clamped = Math.max(minSec, Math.min(maxSec, Math.round(n)))
  return clamped * 1000
}

function trimSnapshotForPost(snap: DoctorSnapshot): DoctorSnapshot {
  try {
    if (JSON.stringify(snap).length <= MAX_POST_BYTES) return snap
  } catch {
    return snap
  }
  return {
    ...snap,
    telemetry: snap.telemetry
      ? {
          ...snap.telemetry,
          botChats: (snap.telemetry.botChats || []).slice(0, 12),
          ...(Array.isArray(snap.telemetry.workTabs)
            ? { workTabs: snap.telemetry.workTabs.slice(0, 16) }
            : {}),
          ...(Array.isArray(snap.telemetry.groupChats)
            ? { groupChats: snap.telemetry.groupChats.slice(0, 12) }
            : {}),
        }
      : undefined,
    dimensions: (snap.dimensions || []).map((d) => ({
      ...d,
      details: (d.details || []).slice(0, 2),
    })),
  }
}

function statusBarPayload(snap: DoctorSnapshot, lang: DoctorLang) {
  const { errorCount, warningCount, passedDimensions, totalDimensions } = snap.summary
  if (snap.status === 'error') {
    return {
      id: 'health',
      icon: 'activity' as const,
      tone: 'danger' as const,
      text: tr(lang, `Doctor ${errorCount}故障`, `Doctor ${errorCount} err`),
      tooltip: tr(
        lang,
        `Doctor for Orca：${errorCount} 项故障、${warningCount} 项预警（${passedDimensions}/${totalDimensions} 通过），点击查看`,
        `Doctor for Orca: ${errorCount} error(s), ${warningCount} warning(s) (${passedDimensions}/${totalDimensions} passed)`,
      ),
    }
  }
  if (snap.status === 'warning') {
    const partial = warningCount === 0 && snap.dimensions.find((d) => d.homeChatScan === 'incomplete')
    if (partial) {
      return {
        id: 'health',
        icon: 'activity' as const,
        tone: 'warning' as const,
        text: tr(lang, 'Doctor 扫描不完整', 'Doctor incomplete'),
        tooltip: partial.summary,
      }
    }
    return {
      id: 'health',
      icon: 'activity' as const,
      tone: 'warning' as const,
      text: tr(lang, `Doctor ${warningCount}预警`, `Doctor ${warningCount} warn`),
      tooltip: tr(
        lang,
        `Doctor for Orca：${warningCount} 项预警（${passedDimensions}/${totalDimensions} 通过），点击查看`,
        `Doctor for Orca: ${warningCount} warning(s) (${passedDimensions}/${totalDimensions} passed)`,
      ),
    }
  }
  const t = snap.vitals.mac.temp5mAvgC ?? snap.vitals.mac.tempNowC
  const tempSuffix = typeof t === 'number' ? ` ${t}°C` : ''
  return {
    id: 'health',
    icon: 'activity' as const,
    tone: 'success' as const,
    text: tr(lang, `Doctor 正常${tempSuffix}`, `Doctor OK${tempSuffix}`),
    tooltip: tr(
      lang,
      `Doctor for Orca：${passedDimensions}/${totalDimensions} 维度全绿（最近体检 ${snap.generatedAtText}）`,
      `Doctor for Orca: ${passedDimensions}/${totalDimensions} passed (checked ${snap.generatedAtText})`,
    ),
  }
}

let stopActiveWorker: (() => void) | null = null

export function avvia(orca: OrcaWorkerApi, deps: DoctorDeps = {}): void {
  const runCli = deps.runCli ?? defaultRunCli
  const runClipboardCli =
    deps.runClipboardCli ??
    (deps.runCli
      ? async (args: string[], stdinText: string, timeoutMs = 5000) => {
          const res = await deps.runCli!(args, timeoutMs, stdinText)
          return { exitCode: res.exitCode, error: res.stderr || res.stdout }
        }
      : defaultRunClipboardCli)
  const now = deps.now ?? (() => Date.now())
  const monoNow = deps.monoNow ?? (() => Math.floor(performance.now()))
  const scriptPath = resolveCliScriptPath(deps.cliScriptPath)
  const orcaBin = resolveOrcaBin(deps.orcaBin)
  const pluginVersion = readManifestVersion(deps.pluginVersion)
  const hostPlatform = deps.platform ?? process.platform
  const emergencyCmd = `python3 -B "${scriptPath}" audit`

  let alive = true
  let rawLatest: DoctorSnapshot | null = null
  let latest: DoctorSnapshot | null = null
  let inFlightScan: Promise<DoctorSnapshot> | null = null
  let fixLock = false
  const inFlightConsultKeys = new Set<string>()
  let consultRecordsCache: Record<string, DoctorConsultRecord> | null = null
  let timer: ReturnType<typeof setTimeout> | null = null
  let eventDebounce: ReturnType<typeof setTimeout> | null = null
  let panelLocaleHint: string | null = null
  let lastPanelHeartbeatMono = -1
  let lastWallClock = now()
  let lastMonoClock = monoNow()
  let lastWakeMono = -SLEEP_WAKE_GRACE_MS
  const alertTimestamps: number[] = []
  const lastKnownOnlineFleet = new Map<string, { node: DoctorFleetNode; seenWallMs: number }>()

  function detectSleepWake(): boolean {
    const w = now()
    const m = monoNow()
    const dWall = w - lastWallClock
    const dMono = Math.max(0, m - lastMonoClock)
    lastWallClock = w
    lastMonoClock = m
    if (dWall - dMono > WALL_JUMP_MS || dWall < -WALL_JUMP_MS) {
      lastWakeMono = m
    }
    return m - lastWakeMono < SLEEP_WAKE_GRACE_MS
  }

  function isFastMode(): boolean {
    return lastPanelHeartbeatMono >= 0 && monoNow() - lastPanelHeartbeatMono <= FAST_LINGER_MS
  }

  async function readSettings() {
    try {
      const all = await orca.settings.get()
      return {
        language: typeof all?.language === 'string' ? all.language : 'auto',
        refreshMs: parseRefreshMs(all?.refreshSeconds, MIN_REFRESH_SECONDS, MAX_REFRESH_SECONDS, DEFAULT_REFRESH_SECONDS),
        fastRefreshMs: parseRefreshMs(
          all?.fastRefreshSeconds,
          MIN_FAST_REFRESH_SECONDS,
          MAX_FAST_REFRESH_SECONDS,
          DEFAULT_FAST_REFRESH_SECONDS,
        ),
        monitorPairedServers: all?.monitorPairedServers !== false,
        consultBot: typeof all?.consultBot === 'string' && all.consultBot.trim() ? all.consultBot.trim() : '',
        watchedLaunchAgents:
          typeof all?.watchedLaunchAgents === 'string' ? all.watchedLaunchAgents.trim() : '',
        notifications: all?.notifications !== false,
      }
    } catch {
      return {
        language: 'auto',
        refreshMs: DEFAULT_REFRESH_SECONDS * 1000,
        fastRefreshMs: DEFAULT_FAST_REFRESH_SECONDS * 1000,
        monitorPairedServers: true,
        consultBot: '',
        watchedLaunchAgents: '',
        notifications: true,
      }
    }
  }

  async function resolveLang(): Promise<DoctorLang> {
    try {
      const stored = await orca.storage.get(STORAGE_LANGUAGE)
      if (stored === 'zh' || stored === 'en') return stored
    } catch {
      // ignore storage errors
    }
    const cfg = await readSettings()
    const fromSetting = normalizeLocale(cfg.language)
    if (fromSetting) return fromSetting
    const fromPanel = normalizeLocale(panelLocaleHint)
    if (fromPanel) return fromPanel
    const fromEnv = normalizeLocale(process.env.LC_ALL || process.env.LANG)
    return fromEnv ?? 'en'
  }

  async function resolveSkin(): Promise<DoctorSkin> {
    try {
      return normalizeSkin(await orca.storage.get(STORAGE_SKIN))
    } catch {
      return 'obsidian'
    }
  }

  async function readProposedAt(): Promise<number | null> {
    try {
      const v = await orca.storage.get(STORAGE_BOT_PROPOSED_AT)
      return typeof v === 'number' ? v : null
    } catch {
      return null
    }
  }

  function recordCooldownMs(rec: DoctorConsultRecord): number {
    return rec.findingId ? CONSULT_FINDING_COOLDOWN_MS : CONSULT_SYMPTOM_COOLDOWN_MS
  }

  function normalizeStoredConsultRecords(raw: unknown): Record<string, DoctorConsultRecord> {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
    const out: Record<string, DoctorConsultRecord> = {}
    for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
      if (!v || typeof v !== 'object') continue
      const item = v as Record<string, unknown>
      const key = typeof item.key === 'string' && item.key.trim() ? item.key.trim() : k
      const targetBot = typeof item.targetBot === 'string' ? item.targetBot.trim() : ''
      const dispatchedAt = typeof item.dispatchedAt === 'number' && Number.isFinite(item.dispatchedAt) ? item.dispatchedAt : NaN
      if (!key || !targetBot || !Number.isFinite(dispatchedAt)) continue
      const findingId = typeof item.findingId === 'string' && item.findingId.trim()
        ? item.findingId.trim() : key.startsWith('finding:') ? key.slice(8) : null
      const chatId = typeof item.chatId === 'string' && isSafeChatId(item.chatId) ? item.chatId.trim() : null
      const subject = typeof item.subject === 'string' ? item.subject : ''
      out[key] = { key, findingId, targetBot, dispatchedAt, chatId, subject }
      if (item.ambiguous === true) out[key].ambiguous = true
    }
    return out
  }

  function pruneConsultRecords(
    source: Record<string, DoctorConsultRecord>,
    activeFindingIds?: FindingIndex,
  ): { records: Record<string, DoctorConsultRecord>; changed: boolean } {
    const ts = now()
    let changed = false
    const kept: DoctorConsultRecord[] = []
    for (const rec of Object.values(source)) {
      const age = ts - rec.dispatchedAt
      if (age < 0 || age >= recordCooldownMs(rec)) {
        changed = true
        continue
      }
      if (activeFindingIds && rec.findingId && !rec.ambiguous) {
        const id = activeFindingIds.get(rec.findingId)
        if (id === undefined) {
          changed = true
          continue
        }
        if (id === null || id !== rec.findingId || rec.key !== `finding:${id}`) {
          changed = true
          kept.push(id === null ? { ...rec, ambiguous: true } : { ...rec, findingId: id, key: `finding:${id}` })
          continue
        }
      }
      kept.push(rec)
    }
    kept.sort((a, b) => b.dispatchedAt - a.dispatchedAt)
    const next: Record<string, DoctorConsultRecord> = {}
    let count = 0
    for (const rec of kept) {
      // Newest wins when a previous upgrade wrote both key formats.
      if (next[rec.key]) continue
      next[rec.key] = rec
      if (++count >= MAX_CONSULT_RECORDS) break
    }
    if (!changed && Object.keys(next).length !== Object.keys(source).length) {
      changed = true
    }
    return { records: next, changed }
  }

  async function loadConsultRecords(activeFindingIds?: FindingIndex): Promise<Record<string, DoctorConsultRecord>> {
    if (consultRecordsCache === null) {
      try {
        const stored = await orca.storage.get(STORAGE_CONSULT_RECORDS)
        consultRecordsCache = normalizeStoredConsultRecords(stored)
      } catch {
        consultRecordsCache = {}
      }
    }
    const { records, changed } = pruneConsultRecords(consultRecordsCache, activeFindingIds)
    consultRecordsCache = records
    if (changed) {
      try {
        await orca.storage.set(STORAGE_CONSULT_RECORDS, records)
      } catch {
        // ignore storage errors
      }
    }
    return records
  }

  async function saveConsultRecord(record: DoctorConsultRecord): Promise<Record<string, DoctorConsultRecord>> {
    const cur = await loadConsultRecords()
    const merged: Record<string, DoctorConsultRecord> = { ...cur, [record.key]: record }
    const { records } = pruneConsultRecords(merged)
    consultRecordsCache = records
    try {
      await orca.storage.set(STORAGE_CONSULT_RECORDS, records)
    } catch {
      // ignore storage errors
    }
    return records
  }

  function toConsultedFindingsMap(records: Record<string, DoctorConsultRecord>): Record<string, DoctorConsultRecord> {
    const map: Record<string, DoctorConsultRecord> = {}
    for (const rec of Object.values(records)) {
      if (rec.findingId && !rec.ambiguous) {
        map[rec.findingId] = rec
      }
    }
    return map
  }

  async function tryFocusConsultChat(targetBot: string, chatId: string | null | undefined): Promise<boolean> {
    if (!chatId || !isSafeChatId(chatId) || !isSafeBotName(targetBot)) return false
    try {
      const res = await runCli(
        [orcaBin, 'bot', 'chats', 'open', chatId.trim(), '--bot', targetBot.trim(), '--focus', '--json'],
        8000,
      )
      return extractOrcaCliError(res, 'en') === null
    } catch {
      return false
    }
  }

  async function maybeNotifyErrors(snap: DoctorSnapshot, enabled: boolean, lang: DoctorLang): Promise<void> {
    if (!enabled) return
    if (detectSleepWake()) {
      orca.log('notifications suppressed during post-wake grace window')
      return
    }
    const errFindings = snap.findings.filter((f) => f.severity === 'error')
    if (!errFindings.length) {
      try {
        await orca.storage.set(STORAGE_NOTIFIED_ERRORS, [])
      } catch {
        // ignore storage errors
      }
      return
    }
    let seenIds: string[] = []
    try {
      const stored = await orca.storage.get(STORAGE_NOTIFIED_ERRORS)
      if (Array.isArray(stored)) {
        seenIds = stored.filter((x): x is string => typeof x === 'string')
      }
    } catch {
      seenIds = []
    }
    const currentIds = new Set(errFindings.map((f) => f.id))
    const notified = new Set(seenIds.filter((id) => currentIds.has(id)))
    const fresh = errFindings.filter((f) => !notified.has(f.id))
    const ts = now()
    while (alertTimestamps.length > 0 && ts - alertTimestamps[0]! > 3600_000) {
      alertTimestamps.shift()
    }
    if (fresh.length > 0 && alertTimestamps.length < MAX_ALERTS_PER_HOUR) {
      try {
        await orca.host.call('notifications.show', {
          title: tr(
            lang,
            `Doctor for Orca：发现 ${fresh.length} 项故障级异常`,
            `Doctor for Orca: ${fresh.length} critical issue(s) detected`,
          ),
          body: fresh.map((f) => f.title).join('; '),
        })
        alertTimestamps.push(ts)
        for (const f of fresh) notified.add(f.id)
      } catch (e: any) {
        orca.log(`notifications.show skipped: ${redactError(e?.message || e)}`)
      }
    }
    try {
      await orca.storage.set(
        STORAGE_NOTIFIED_ERRORS,
        [...notified],
      )
    } catch {
      // ignore
    }
  }

  async function updateStatusBar(snap: DoctorSnapshot, lang: DoctorLang): Promise<void> {
    try {
      await orca.host.call('statusBar.update', statusBarPayload(snap, lang))
    } catch (e: any) {
      orca.log(`statusBar.update failed: ${redactError(e?.message || e)}`)
    }
  }

  function mergeFleetCache(snap: DoctorSnapshot, lang: DoctorLang): DoctorSnapshot {
    const rawNodes = snap.telemetry?.fleetNodes
    if (!Array.isArray(rawNodes) || !rawNodes.length || !snap.telemetry) return snap
    const ts = now()
    const merged: DoctorFleetNode[] = rawNodes.map((n) => {
      if (n.status === 'online' || n.status === 'strained') {
        lastKnownOnlineFleet.set(n.id, { node: { ...n }, seenWallMs: ts })
        return n
      }
      const prev = lastKnownOnlineFleet.get(n.id)
      if (!prev) return n
      const ageSec = Math.max(1, Math.round((ts - prev.seenWallMs) / 1000))
      const ageLabel =
        ageSec < 60
          ? tr(lang, `${ageSec}秒前`, `${ageSec}s ago`)
          : tr(lang, `${Math.round(ageSec / 60)}分钟前`, `${Math.round(ageSec / 60)}m ago`)
      const prevMem =
        typeof prev.node.memoryUsagePercent === 'number'
          ? `RAM ${prev.node.memoryUsagePercent}%`
          : ''
      const prevCpu =
        typeof prev.node.cpuPercent === 'number' ? `CPU ${prev.node.cpuPercent}%` : ''
      const parts = [prevMem, prevCpu].filter(Boolean).join(' · ')
      const reading = parts
        ? tr(lang, `失联前读数(${ageLabel}): ${parts}`, `Last reading (${ageLabel}): ${parts}`)
        : tr(lang, `失联于 ${ageLabel}`, `Last seen ${ageLabel}`)
      return { ...n, lastReadingText: reading }
    })
    return {
      ...snap,
      telemetry: {
        ...snap.telemetry,
        fleetNodes: merged,
      },
    }
  }

  async function executeAudit(
    lang: DoctorLang,
    watchedLaunchAgents: string,
    monitorPairedServers: boolean,
    pollMode: 'fast' | 'slow',
    pollIntervalSeconds: number,
  ): Promise<DoctorSnapshot> {
    const args = ['python3', '-B', scriptPath, 'audit', '--lang', lang]
    if (watchedLaunchAgents) {
      args.push('--watch-agents', watchedLaunchAgents)
    }
    if (!monitorPairedServers) {
      args.push('--no-fleet')
    }
    args.push('--json')
    const res = await runCli(args, 25000)
    if (!res.stdout.trim()) {
      throw new Error(redactError(res.stderr || `audit exited with ${res.exitCode}`))
    }
    const parsed = JSON.parse(res.stdout) as DoctorSnapshot
    const proposedAt = await readProposedAt()
    const trend = await recordTrend(parsed)
    if (parsed.telemetry) {
      parsed.telemetry = { ...parsed.telemetry, trend }
    }
    const withTrend = applyTrendFindings(parsed, trend, lang)
    withTrend.findings = (withTrend.findings || []).map(canonicalFinding)
    const consultRecords = await loadConsultRecords(findingIndex(withTrend.findings))
    withTrend.language = lang
    withTrend.skin = await resolveSkin()
    withTrend.pluginVersion = pluginVersion
    withTrend.pollMode = pollMode
    withTrend.pollIntervalSeconds = pollIntervalSeconds
    withTrend.proposeBotRequestedAt = proposedAt
    withTrend.consultedFindings = toConsultedFindingsMap(consultRecords)
    withTrend.cliCommand = emergencyCmd
    return mergeFleetCache(withTrend, lang)
  }

  async function recordTrend(snap: DoctorSnapshot): Promise<DoctorTrendState | null> {
    const metrics = snap.telemetry?.optimizer?.metrics
    if (!metrics) return null
    const sessionMb = (Number(metrics.sessionDbMb) || 0) + (Number(metrics.sessionWalMb) || 0)
    const rendererMb = Number(snap.telemetry?.orcaProcess?.rendererMb ?? metrics.rendererMb) || 0
    if (sessionMb <= 0 && rendererMb <= 0) return null
    let stored: DoctorTrendSample[] = []
    try {
      stored = normalizeTrendSamples(await orca.storage.get(STORAGE_TREND_SAMPLES))
    } catch {
      stored = []
    }
    const ts = now()
    const { samples, changed } = appendTrendSample(stored, { ts, sessionMb, rendererMb })
    if (changed) {
      try {
        await orca.storage.set(STORAGE_TREND_SAMPLES, samples)
      } catch {
        // storage errors only cost trend history
      }
    }
    const current: DoctorTrendSample = { ts, sessionMb, rendererMb }
    const view = samples.length && samples[samples.length - 1].ts === ts ? samples : [...samples, current]
    return computeTrend(view, ts)
  }

  async function loadDismissedFindings(): Promise<Record<string, DoctorDismissedRecord>> {
    try {
      const stored = normalizeDismissedMap(await orca.storage.get(STORAGE_DISMISSED_FINDINGS))
      const { records, changed } = migrateDismissals(stored, findingIndex(rawLatest?.findings ?? []))
      if (changed) await saveDismissedFindings(records)
      return records
    } catch {
      return {}
    }
  }

  async function saveDismissedFindings(map: Record<string, DoctorDismissedRecord>): Promise<void> {
    try {
      await orca.storage.set(STORAGE_DISMISSED_FINDINGS, map)
    } catch {
      // ignore storage failure
    }
  }

  async function loadCodexMcpHealed(): Promise<Record<string, number>> {
    try {
      return normalizeCodexMcpHealed(await orca.storage.get(STORAGE_CODEX_MCP_HEALED))
    } catch {
      return {}
    }
  }

  async function markCodexMcpHealed(action: string): Promise<void> {
    try {
      const next = { ...(await loadCodexMcpHealed()), [action]: now() }
      await orca.storage.set(STORAGE_CODEX_MCP_HEALED, next)
    } catch {
      // ignore storage failure
    }
  }

  async function applyAndPublishRaw(
    rawSnap: DoctorSnapshot,
    lang: DoctorLang,
    dismissed?: Record<string, DoctorDismissedRecord>,
  ): Promise<DoctorSnapshot> {
    rawLatest = rawSnap
    const activeMap = dismissed ?? (await loadDismissedFindings())
    const viewSnap = applyDismissedFindings(annotateCodexMcpReverted(rawSnap, await loadCodexMcpHealed(), lang, now()), activeMap)
    latest = viewSnap
    await updateStatusBar(viewSnap, lang)
    try {
      orca.panels.post('doctor.updated', { snapshot: trimSnapshotForPost(viewSnap) })
    } catch {
      // no open panel
    }
    return viewSnap
  }

  async function performScan(): Promise<DoctorSnapshot> {
    if (inFlightScan) return inFlightScan
    inFlightScan = (async () => {
      try {
        const cfg = await readSettings()
        const lang = await resolveLang()
        const fast = isFastMode()
        const intervalSec = Math.round((fast ? cfg.fastRefreshMs : cfg.refreshMs) / 1000)
        const rawSnap = await executeAudit(
          lang,
          cfg.watchedLaunchAgents,
          cfg.monitorPairedServers,
          fast ? 'fast' : 'slow',
          intervalSec,
        )
        rawSnap.vitals.workers.handoff = resolveHandoff(rawSnap, cfg.consultBot, lang)
        rawLatest = rawSnap
        const snap = applyDismissedFindings(annotateCodexMcpReverted(rawSnap, await loadCodexMcpHealed(), lang, now()), await loadDismissedFindings())
        latest = snap
        await updateStatusBar(snap, lang)
        await maybeNotifyErrors(snap, cfg.notifications, lang)
        try {
          orca.panels.post('doctor.updated', { snapshot: trimSnapshotForPost(snap) })
        } catch {
          // no open panel
        }
        return snap
      } catch (e: any) {
        orca.log(`audit failed: ${redactError(e?.message || e)}`)
        throw e
      } finally {
        inFlightScan = null
      }
    })()
    return inFlightScan
  }

  async function scheduleNext(): Promise<void> {
    if (!alive) return
    if (timer) clearTimeout(timer)
    const cfg = await readSettings()
    if (!alive) return
    const delayMs = isFastMode() ? cfg.fastRefreshMs : cfg.refreshMs
    timer = unrefTimer(
      setTimeout(async () => {
        if (!alive) return
        try {
          await performScan()
        } catch {
          // logged in performScan
        }
        void scheduleNext()
      }, delayMs),
    )
  }

  function triggerDebouncedScan(): void {
    if (!alive || eventDebounce) return
    eventDebounce = unrefTimer(
      setTimeout(() => {
        eventDebounce = null
        if (!alive) return
        void performScan().catch(() => undefined)
      }, 2500),
    )
  }

  orca.panels.handle('doctor.snapshot', async (input) => {
    lastPanelHeartbeatMono = monoNow()
    const incomingLocale = typeof input?.locale === 'string' ? input.locale.trim() : ''
    if (incomingLocale && !panelLocaleHint) {
      panelLocaleHint = incomingLocale
      const desired = await resolveLang()
      if (latest && latest.language && latest.language !== desired) {
        return performScan()
      }
    }
    if (latest) return latest
    return performScan()
  })

  orca.panels.handle('doctor.rescan', async () => {
    lastPanelHeartbeatMono = monoNow()
    return performScan()
  })

  orca.panels.handle('doctor.heartbeat', async (input): Promise<{
    ok: boolean
    pollMode: 'fast' | 'slow'
    intervalSeconds: number
  }> => {
    const visible = input?.visible !== false
    const wasFast = isFastMode()
    if (visible) {
      lastPanelHeartbeatMono = monoNow()
    } else {
      lastPanelHeartbeatMono = -1
    }
    const cfg = await readSettings()
    const fast = isFastMode()
    const intervalSec = Math.round((fast ? cfg.fastRefreshMs : cfg.refreshMs) / 1000)
    if (fast && !wasFast) {
      void scheduleNext()
      const ageMs = latest ? Math.max(0, now() - latest.generatedAt) : Infinity
      if (ageMs >= cfg.fastRefreshMs) {
        void performScan().catch(() => undefined)
      }
    }
    return { ok: true, pollMode: fast ? 'fast' : 'slow', intervalSeconds: intervalSec }
  })

  orca.panels.handle('doctor.setLanguage', async (input): Promise<DoctorSnapshot> => {
    const nextLang: DoctorLang = input?.language === 'en' ? 'en' : 'zh'
    try {
      await orca.storage.set(STORAGE_LANGUAGE, nextLang)
    } catch {
      // ignore storage errors
    }
    if (inFlightScan) {
      try {
        await inFlightScan
      } catch {
        // ignore prior error
      }
    }
    return performScan()
  })

  orca.panels.handle('doctor.setSkin', async (input): Promise<{ skin: DoctorSkin }> => {
    const skin = normalizeSkin(input?.skin)
    try {
      await orca.storage.set(STORAGE_SKIN, skin)
    } catch {
      // ignore storage errors
    }
    if (rawLatest) {
      rawLatest = { ...rawLatest, skin }
    }
    if (latest) {
      latest = { ...latest, skin }
      try {
        orca.panels.post('doctor.updated', { snapshot: trimSnapshotForPost(latest) })
      } catch {
        // no open panel
      }
    }
    return { skin }
  })

  orca.panels.handle('doctor.fix', async (input): Promise<DoctorFixResponse> => {
    const lang = await resolveLang()
    const action = typeof input?.action === 'string' ? input.action.trim() : ''
    if (fixLock) {
      return {
        ok: false,
        action,
        message: tr(lang, '已有另一项修复正在进行中，请稍候完成', 'Another fix is already in progress'),
        snapshot: latest,
      }
    }
    const sourceFindings = rawLatest?.findings ?? latest?.findings ?? []
    const targetFinding = sourceFindings.find((f) => f.fixable && f.fixAction === action) ?? null
    const allowedDirect = Boolean(action && latest?.findings.some((f) => f.fixable && f.fixAction === action))
    const allowedGroupBatch = isAllowedGroupAutomationMoveAction(action, latest?.findings)
    if (!action || (!allowedDirect && !allowedGroupBatch)) {
      return {
        ok: false,
        action: '',
        message: tr(lang, '修复动作为空或已失效', 'Fix action is empty or no longer available'),
        snapshot: latest,
      }
    }
    fixLock = true
    try {
      const fixTimeoutMs = action.startsWith('move_group_automations:') ? 45000 : 20000
      const fixRes = await runCli(
        ['python3', '-B', scriptPath, 'fix', '--action', action, '--lang', lang, '--json'],
        fixTimeoutMs,
      )
      let parsed: {
        ok?: boolean
        action?: string
        message?: string
        reason?: string
        errorCode?: string
        failedId?: string
        delegationSuggested?: boolean
        targetBot?: string
        humanMessage?: string
      } = {}
      try {
        parsed = JSON.parse(fixRes.stdout || '{}')
      } catch {
        parsed = {
          ok: false,
          message: redactError(fixRes.stderr || tr(lang, '修复脚本输出非 JSON', 'Fix script output was not JSON')),
        }
      }
      const ok = Boolean(parsed.ok) && fixRes.exitCode === 0
      let message = String(
        parsed.message ||
          (ok ? tr(lang, '修复成功', 'Fix applied') : redactError(fixRes.stderr || tr(lang, '修复未通过', 'Fix failed'))),
      )
      if (ok && action.startsWith('open_clean_tab:') && targetFinding) {
        const existing = await loadDismissedFindings()
        const curKb =
          typeof targetFinding.metric?.currentKb === 'number' && Number.isFinite(targetFinding.metric.currentKb)
            ? targetFinding.metric.currentKb
            : null
        const sessionId = action.slice('open_clean_tab:'.length).trim()
        const nextRecord: DoctorDismissedRecord = {
          dismissedAt: now(),
          reason: 'rotated',
          ...(sessionId ? { sessionId } : {}),
          ...(curKb !== null ? { metricKb: curKb, metricBytes: Math.round(curKb * 1024) } : {}),
        }
        const nextMap: Record<string, DoctorDismissedRecord> = {
          ...existing,
          [targetFinding.id]: nextRecord,
        }
        await saveDismissedFindings(nextMap)
        if (rawLatest) {
          await applyAndPublishRaw(rawLatest, lang, nextMap)
        }
        message = tr(
          lang,
          '已按相同配置新建对话并收起该提醒。请在原页保存 HANDOFF.md 后再关闭旧页。',
          'Opened a clean matching tab and dismissed this alert. Save HANDOFF.md in the old tab before closing it.',
        )
      }
      let updatedSnap = latest
      try {
        updatedSnap = await performScan()
      } catch {
        // retain previous snapshot if follow-up scan fails
      }
      if (ok && action.startsWith(CODEX_MCP_FIX_PREFIX)) {
        await markCodexMcpHealed(action)
      }
      return {
        ok,
        action,
        message,
        ...(typeof parsed.reason === 'string' && parsed.reason ? { reason: redactError(parsed.reason) } : {}),
        ...(typeof parsed.errorCode === 'string' && parsed.errorCode ? { errorCode: redactError(parsed.errorCode).slice(0, 64) } : {}),
        ...(typeof parsed.failedId === 'string' && parsed.failedId.trim() ? { failedId: redactError(parsed.failedId).trim().slice(0, 80) } : {}),
        ...(parsed.delegationSuggested === true ? { delegationSuggested: true } : {}),
        ...(typeof parsed.targetBot === 'string' && parsed.targetBot ? { targetBot: redactError(parsed.targetBot).slice(0, 80) } : {}),
        ...(typeof parsed.humanMessage === 'string' && parsed.humanMessage ? { humanMessage: redactError(parsed.humanMessage) } : {}),
        snapshot: updatedSnap,
      }
    } finally {
      fixLock = false
    }
  })

  orca.panels.handle('doctor.smartHeal', async (input): Promise<DoctorSmartHealResponse> => {
    const lang = await resolveLang()
    if (fixLock) {
      return {
        ok: false,
        action: 'smart_heal_all:safe',
        totalCount: 0,
        succeededCount: 0,
        delegatedCount: 0,
        failedCount: 0,
        steps: [],
        message: tr(lang, '已有另一项修复或优化正在进行中，请稍候完成', 'Another fix or optimization is already in progress'),
        snapshot: latest,
      }
    }
    const snap = latest
    if (!snap) {
      return {
        ok: false,
        action: 'smart_heal_all:safe',
        totalCount: 0,
        succeededCount: 0,
        delegatedCount: 0,
        failedCount: 0,
        steps: [],
        message: tr(lang, '尚未完成体检快照，请先刷新', 'No audit snapshot available yet; rescan first'),
        snapshot: latest,
      }
    }

    const labelByAction = new Map<string, string>()
    for (const f of snap.findings || []) {
      if (f.fixable && f.fixAction) labelByAction.set(f.fixAction, f.summary || f.title)
      for (const a of f.groupBloat?.automations || []) {
        if (a?.id) {
          labelByAction.set(
            `move_automation_runs_in:${a.id}`,
            tr(lang, `迁走群内定时「${a.name}」`, `Move schedule "${a.name}"`),
          )
        }
      }
    }
    for (const opt of snap.telemetry?.optimizer?.autoActions || []) {
      if (opt?.action) labelByAction.set(opt.action, opt.title)
    }
    labelByAction.set('optimize_all:safe', tr(lang, '安全在线优化', 'Safe online optimization'))
    labelByAction.set('auto_slim:apply', tr(lang, '安全磁盘瘦身', 'Safe disk Auto-Slim'))

    const requested: string[] = []
    const seen = new Set<string>()
    const canonicalSmartHealKey = (clean: string): string => {
      if (clean.startsWith('move_group_automations:')) {
        const sortedIds = clean
          .slice('move_group_automations:'.length)
          .split(',')
          .sort()
          .join(',')
        return `move_group_automations:${sortedIds}`
      }
      return clean
    }
    const pushIfValid = (act: string): boolean => {
      const clean = String(act || '').trim()
      if (!clean) return true
      if (!isAllowedSmartHealAction(clean, snap)) return false
      const key = canonicalSmartHealKey(clean)
      if (seen.has(key)) return true
      if (requested.length >= MAX_SMART_HEAL_ACTIONS) return false
      seen.add(key)
      requested.push(clean)
      return true
    }

    if (Array.isArray(input?.actions) && input.actions.length > 0) {
      if (input.actions.length > MAX_SMART_HEAL_ACTIONS) {
        return {
          ok: false,
          action: 'smart_heal_all:safe',
          totalCount: 0,
          succeededCount: 0,
          delegatedCount: 0,
          failedCount: 1,
          steps: [],
          message: tr(
            lang,
            `单次一键智能修复最多允许 ${MAX_SMART_HEAL_ACTIONS} 项动作，当前请求包含 ${input.actions.length} 项，已拒绝执行`,
            `Smart heal allows at most ${MAX_SMART_HEAL_ACTIONS} actions per batch (received ${input.actions.length}); rejected`,
          ),
          snapshot: latest,
        }
      }
      for (const raw of input.actions) {
        if (!pushIfValid(raw)) {
          return {
            ok: false,
            action: 'smart_heal_all:safe',
            totalCount: 0,
            succeededCount: 0,
            delegatedCount: 0,
            failedCount: 1,
            steps: [],
            message: tr(lang, '包含未授权或已失效的自愈动作，已拒绝执行', 'Rejected unauthorized or stale smart-heal action'),
            snapshot: latest,
          }
        }
      }
    } else {
      const pushIfSpace = (act: string): void => {
        if (requested.length < MAX_SMART_HEAL_ACTIONS) pushIfValid(act)
      }
      for (const f of snap.findings || []) {
        if (f.fixable && f.fixAction) {
          pushIfSpace(f.fixAction)
        }
        if (f.groupBloat?.automations?.length) {
          for (const a of f.groupBloat.automations) {
            if (a?.id) pushIfSpace(`move_automation_runs_in:${a.id}`)
          }
        }
      }
      if (input?.includeOptimize !== false && snap.telemetry?.optimizer?.autoActions?.some((a) => a.action !== 'run_workspace_cleanup:auto')) {
        pushIfSpace('optimize_all:safe')
      }
      if (input?.includeAutoSlim === true) {
        pushIfSpace('auto_slim:apply')
      }
    }

    if (!requested.length) {
      return {
        ok: true,
        action: 'smart_heal_all:safe',
        totalCount: 0,
        succeededCount: 0,
        delegatedCount: 0,
        failedCount: 0,
        steps: [],
        message: tr(lang, '当前没有可自动处理的项目', 'No auto-healable items right now'),
        snapshot: latest,
      }
    }

    fixLock = true
    const steps: DoctorSmartHealStep[] = []
    let succeededCount = 0
    let delegatedCount = 0
    let failedCount = 0
    let totalReclaimedMb = 0
    try {
      for (const act of requested) {
        const label = labelByAction.get(act) || act
        const timeoutMs = act === 'optimize_all:safe' || act === 'auto_slim:apply' || act.startsWith('move_group_automations:') ? 35000 : 20000
        const cliArgs =
          act === 'auto_slim:apply'
            ? ['python3', '-B', scriptPath, 'auto-slim', '--apply', '--time-budget-sec', '25', '--json']
            : ['python3', '-B', scriptPath, 'fix', '--action', act, '--lang', lang, '--json']
        const res = await runCli(cliArgs, timeoutMs)
        let parsed: Record<string, any> = {}
        try {
          parsed = JSON.parse(res.stdout || '{}')
        } catch {
          parsed = {
            ok: false,
            message: redactError(res.stderr || res.stdout || `exit ${res.exitCode}`),
          }
        }
        const ok = Boolean(parsed.ok) && res.exitCode === 0
        const delegated = !ok && parsed.delegationSuggested === true
        const reclaimedMb =
          typeof parsed.totalReclaimedMb === 'number'
            ? parsed.totalReclaimedMb
            : typeof parsed.reclaimedMb === 'number'
              ? parsed.reclaimedMb
              : 0
        if (Number.isFinite(reclaimedMb) && reclaimedMb > 0) totalReclaimedMb += reclaimedMb
        if (ok && act.startsWith(CODEX_MCP_FIX_PREFIX)) {
          await markCodexMcpHealed(act)
        }
        const status: DoctorSmartHealStep['status'] = ok ? 'succeeded' : delegated ? 'delegated' : 'failed'
        if (status === 'succeeded') succeededCount += 1
        else if (status === 'delegated') delegatedCount += 1
        else failedCount += 1
        steps.push({
          action: act,
          label,
          status,
          message: String(
            parsed.humanMessage ||
              parsed.message ||
              (ok ? tr(lang, '处理完成', 'Done') : redactError(res.stderr || `exit ${res.exitCode}`)),
          ),
          ...(typeof parsed.reason === 'string' && parsed.reason ? { reason: redactError(parsed.reason) } : {}),
          ...(typeof parsed.errorCode === 'string' && parsed.errorCode ? { errorCode: redactError(parsed.errorCode).slice(0, 64) } : {}),
          ...(delegated ? { delegationSuggested: true } : {}),
          ...(typeof parsed.targetBot === 'string' && parsed.targetBot ? { targetBot: redactError(parsed.targetBot).slice(0, 80) } : {}),
          ...(reclaimedMb > 0 ? { reclaimedMb: Math.round(reclaimedMb * 100) / 100 } : {}),
        })
      }
      let updatedSnap = latest
      try {
        updatedSnap = await performScan()
      } catch {
        // retain previous snapshot if follow-up scan fails
      }
      const partsZh: string[] = []
      const partsEn: string[] = []
      if (succeededCount > 0) {
        partsZh.push(`成功 ${succeededCount} 项`)
        partsEn.push(`${succeededCount} succeeded`)
      }
      if (delegatedCount > 0) {
        partsZh.push(`转交 AI 管家 ${delegatedCount} 项`)
        partsEn.push(`${delegatedCount} for AI Butler`)
      }
      if (failedCount > 0) {
        partsZh.push(`失败 ${failedCount} 项`)
        partsEn.push(`${failedCount} failed`)
      }
      const roundedMb = Math.round(totalReclaimedMb * 100) / 100
      const message = tr(
        lang,
        `一键智能修复完成：${partsZh.join(' · ')}${roundedMb >= 0.1 ? `（释放 ${roundedMb.toFixed(1)} MiB）` : ''}`,
        `Smart heal finished: ${partsEn.join(' · ')}${roundedMb >= 0.1 ? ` (${roundedMb.toFixed(1)} MiB freed)` : ''}`,
      )
      return {
        ok: failedCount === 0,
        action: 'smart_heal_all:safe',
        totalCount: steps.length,
        succeededCount,
        delegatedCount,
        failedCount,
        totalReclaimedMb: roundedMb,
        steps,
        message,
        snapshot: updatedSnap,
      }
    } finally {
      fixLock = false
    }
  })

  orca.panels.handle('doctor.copyText', async (input): Promise<DoctorCopyTextResponse> => {
    const lang = await resolveLang()
    const validated = validateClipboardInput(input, lang)
    if (!validated.ok) {
      return { ok: false, message: validated.message }
    }
    const candidates = clipboardCommandCandidates(hostPlatform, process.env)
    if (!candidates.length) {
      return {
        ok: false,
        message: tr(lang, '当前平台不支持系统剪贴板命令', 'System clipboard utility is not supported on this platform'),
      }
    }
    let lastErr = ''
    for (const cmd of candidates) {
      try {
        const res = await runClipboardCli(cmd, validated.text, 5000)
        if (res.exitCode === 0) {
          return {
            ok: true,
            method: cmd[0],
            bytes: validated.bytes,
            message: tr(lang, '已复制到系统剪贴板 ✓', 'Copied to system clipboard ✓'),
          }
        }
        lastErr = redactError(res.error || `exit ${res.exitCode}`)
      } catch (e: any) {
        lastErr = redactError(e?.message || e)
      }
    }
    return {
      ok: false,
      message: tr(
        lang,
        `系统剪贴板写入失败${lastErr ? `：${lastErr}` : ''}`,
        `Failed to write to system clipboard${lastErr ? `: ${lastErr}` : ''}`,
      ),
    }
  })

  orca.panels.handle('doctor.autoSlim', async (input): Promise<DoctorAutoSlimResponse> => {
    const lang = await resolveLang()
    const action = input?.action || ''
    const configuredPath = process.env.ORCA_DOCTOR_AUTO_SLIM_CONFIG?.trim()
    const home = process.env.ORCA_DOCTOR_HOME?.trim() || homedir()
    const cfgPath = configuredPath || path.join(home, '.local', 'state', 'orca-doctor', 'auto-slim-config.json')
    if (input?.dryRun) {
      try {
        const requestedBudget = typeof input.timeBudgetSec === 'number' && Number.isFinite(input.timeBudgetSec) ? Math.max(1, Math.min(9, input.timeBudgetSec)) : 9
        const preview = await runCli(['python3', '-B', scriptPath, 'auto-slim', '--dry-run', '--time-budget-sec', String(requestedBudget), '--json'], 12000)
        let parsed: Record<string, unknown> = {}
        try { parsed = JSON.parse(preview.stdout || '{}') as Record<string, unknown> } catch { parsed = {} }
        const ok = preview.exitCode === 0 && parsed.ok === true
        return { ok, action: 'dry-run', message: ok ? '' : redactError(preview.stderr || tr(lang, '磁盘预览失败', 'Disk preview failed')), snapshot: latest, autoSlim: parsed }
      } catch (error) {
        return { ok: false, action: 'dry-run', message: redactError(String(error)), snapshot: latest }
      }
    }
    if (action === 'enable' || action === 'disable') {
      try {
        mkdirSync(path.dirname(cfgPath), { recursive: true })
        const tmpPath = `${cfgPath}.${process.pid}.tmp`
        writeFileSync(tmpPath, JSON.stringify({ enabled: action === 'enable' }, null, 2) + '\n', 'utf8')
        renameSync(tmpPath, cfgPath)
        const updated = await performScan()
        return { ok: true, action, message: action === 'enable' ? tr(lang, '已启用磁盘自动瘦身', 'Auto-Slim enabled') : tr(lang, '已暂停磁盘自动瘦身', 'Auto-Slim paused'), snapshot: updated }
      } catch (error) {
        return { ok: false, action, message: redactError(String(error)), snapshot: latest }
      }
    }
    if (action !== 'apply') return { ok: false, action: String(action || ''), message: tr(lang, '瘦身动作无效', 'Invalid Auto-Slim action'), snapshot: latest }
    if (fixLock) return { ok: false, action, message: tr(lang, '已有操作正在进行中', 'Another operation is in progress'), snapshot: latest }
    fixLock = true
    try {
      const res = await runCli(['python3', '-B', scriptPath, 'auto-slim', '--apply', '--time-budget-sec', '25', '--json'], 35000)
      let parsed: { ok?: boolean; message?: string } = {}
      try { parsed = JSON.parse(res.stdout || '{}') } catch { parsed = {} }
      const updated = await performScan()
      const ok = res.exitCode === 0 && parsed.ok === true
      const message = ok
        ? String(parsed.message || tr(lang, '瘦身完成', 'Auto-Slim complete'))
        : redactError(res.stderr || tr(lang, '瘦身失败', 'Auto-Slim failed'))
      const skipped = Boolean((parsed as { skipped?: boolean }).skipped)
      const skipReason = skipped ? String(parsed.message || '') : undefined
      return { ok, action, message, snapshot: updated, skipped, skipReason }
    } finally { fixLock = false }
  })

  async function executeOptimize(actionInput?: string): Promise<DoctorOptimizeResponse> {
    const lang = await resolveLang()
    const action = actionInput === undefined ? 'optimize_all:safe' : actionInput
    if (action !== 'optimize_all:safe' && (
      typeof action !== 'string' ||
      !/^(trim_rotated_logs|hide_stale_repos|release_settled_workers|sweep_orphan_mcps):auto$/.test(action) ||
      !latest?.telemetry?.optimizer?.autoActions.some((item) => item.action === action)
    )) {
      return { ok: false, action: '', message: tr(lang, '优化动作已失效', 'Optimization unavailable'), snapshot: latest }
    }
    if (fixLock) {
      return {
        ok: false,
        action,
        message: tr(lang, '已有另一项优化或修复正在进行中，请稍候完成', 'Another fix or optimization is already in progress'),
        snapshot: latest,
      }
    }
    fixLock = true
    try {
      const optRes = await runCli(
        ['python3', '-B', scriptPath, 'fix', '--action', action, '--lang', lang, '--json'],
        35000,
      )
      let parsed: {
        ok?: boolean
        action?: string
        message?: string
        steps?: DoctorOptimizeStep[]
        totalReclaimedMb?: number
        appliedCount?: number
      } = {}
      try {
        parsed = JSON.parse(optRes.stdout || '{}')
      } catch {
        parsed = {
          ok: false,
          message: redactError(optRes.stderr || tr(lang, '优化脚本输出非 JSON', 'Optimizer output was not JSON')),
        }
      }
      const ok = Boolean(parsed.ok) && optRes.exitCode === 0
      const message = String(
        parsed.message ||
          (ok ? tr(lang, '一键安全优化完成并已复检', 'Safe optimization complete and re-verified') : redactError(optRes.stderr || tr(lang, '优化未完成', 'Optimization failed'))),
      )
      let updatedSnap = latest
      try {
        updatedSnap = await performScan()
      } catch {
        // retain previous snapshot if follow-up scan fails
      }
      return {
        ok,
        action,
        message,
        steps: Array.isArray(parsed.steps) ? parsed.steps : undefined,
        totalReclaimedMb: typeof parsed.totalReclaimedMb === 'number' ? parsed.totalReclaimedMb : undefined,
        appliedCount: typeof parsed.appliedCount === 'number' ? parsed.appliedCount : undefined,
        snapshot: updatedSnap,
      }
    } finally {
      fixLock = false
    }
  }

  orca.panels.handle('doctor.optimize', async (input) => executeOptimize(input?.action))

  orca.panels.handle('doctor.dismissFinding', async (input) => {
    const rawIds = [
      ...(Array.isArray(input?.ids) ? input.ids : []),
      ...(typeof input?.id === 'string' ? [input.id] : []),
    ]
    const ids = Array.from(new Set(rawIds.map((x) => (typeof x === 'string' ? x.trim() : '')).filter(Boolean)))
    if (!ids.length) {
      return { ok: false, dismissedCount: latest?.dismissedCount ?? 0, snapshot: latest }
    }
    const existing = await loadDismissedFindings()
    const nextMap: Record<string, DoctorDismissedRecord> = { ...existing }
    const ts = now()
    const sourceFindings = rawLatest?.findings ?? latest?.findings ?? []
    const index = findingIndex(sourceFindings)
    let matched = false
    for (const key of ids) {
      const id = index.get(key)
      if (!id) continue
      const f = sourceFindings.find((item) => item.id === id)
      if (!f || !isDismissibleFinding(f)) continue
      const curKb =
        typeof f?.metric?.currentKb === 'number' && Number.isFinite(f.metric.currentKb) ? f.metric.currentKb : null
      matched = true
      nextMap[id] =
        curKb !== null
          ? { dismissedAt: ts, metricKb: curKb, metricBytes: Math.round(curKb * 1024), reason: 'dismissed' }
          : isCodexManagedMcpFinding(f)
            ? { dismissedAt: ts, muted: true }
            : { dismissedAt: ts }
    }
    if (!matched) {
      return { ok: false, dismissedCount: latest?.dismissedCount ?? 0, snapshot: latest }
    }
    await saveDismissedFindings(nextMap)
    if (rawLatest) {
      const lang = rawLatest.language ?? (await resolveLang())
      const snap = await applyAndPublishRaw(rawLatest, lang, nextMap)
      return { ok: true, dismissedCount: snap.dismissedCount ?? 0, snapshot: snap }
    }
    const snap = await performScan()
    return { ok: true, dismissedCount: snap.dismissedCount ?? 0, snapshot: snap }
  })

  orca.panels.handle('doctor.restoreDismissed', async () => {
    await saveDismissedFindings({})
    if (rawLatest) {
      const lang = rawLatest.language ?? (await resolveLang())
      const snap = await applyAndPublishRaw(rawLatest, lang, {})
      return { ok: true, dismissedCount: 0, snapshot: snap }
    }
    const snap = await performScan()
    return { ok: true, dismissedCount: snap.dismissedCount ?? 0, snapshot: snap }
  })

  orca.panels.handle('doctor.consult', async (input): Promise<DoctorConsultResponse> => {
    const symptom = typeof input?.symptom === 'string' ? input.symptom.trim() : ''
    const force = input?.force === true
    if (!symptom) {
      const lang = await resolveLang()
      return {
        ok: false,
        targetBot: '',
        findingId: null,
        message: tr(lang, '请先输入一条需要会诊的异常症状描述', 'Please describe the issue to diagnose first'),
        snapshot: latest,
      }
    }

    let requested = typeof input?.findingId === 'string' ? input.findingId.trim() : ''
    if (MIGRATED_FINDING.test(requested)) {
      const scan = rawLatest ?? (await performScan().catch(() => null))
      const id = findingIndex(scan?.findings ?? []).get(requested)
      if (!id) {
        return { ok: false, targetBot: '', findingId: null, snapshot: latest,
          message: tr(await resolveLang(), '无法唯一识别该提醒，请重新扫描。', 'Finding absent or ambiguous. Rescan first.') }
      }
      requested = id
    } else {
      requested = requested.slice(0, 120)
    }
    const identity = makeConsultIdentity(symptom, requested)
    if (inFlightConsultKeys.has(identity.key)) {
      const lang = await resolveLang()
      return {
        ok: false,
        targetBot: '',
        alreadyDispatched: true,
        findingId: identity.findingId,
        message: tr(
          lang,
          '该异常的深度会诊正在发送中，请勿重复点击。',
          'A diagnostic dispatch for this issue is already in flight.',
        ),
        snapshot: latest,
      }
    }

    inFlightConsultKeys.add(identity.key)
    try {
      const lang = await resolveLang()
      const snap = latest ?? (await performScan().catch(() => null))
      const cfg = await readSettings()
      const { targetBot, blockedReason } = resolveHandoff(snap, cfg.consultBot, lang)
      if (!targetBot) {
        return { ok: false, targetBot, findingId: identity.findingId, message: blockedReason, snapshot: latest }
      }

      if (!force) {
        const records = await loadConsultRecords()
        const existing = records[identity.key]
        if (existing && !existing.ambiguous) {
          const ageMs = now() - existing.dispatchedAt
          if (ageMs >= 0 && ageMs < identity.cooldownMs) {
            const focused = await tryFocusConsultChat(existing.targetBot, existing.chatId)
            const ago = formatRelativeAgo(ageMs, lang)
            const nextSnap = latest
              ? { ...latest, consultedFindings: toConsultedFindingsMap(records) }
              : latest
            if (nextSnap) latest = nextSnap
            if (rawLatest) {
              rawLatest = { ...rawLatest, consultedFindings: toConsultedFindingsMap(records) }
            }
            return {
              ok: true,
              alreadyDispatched: true,
              targetBot: existing.targetBot,
              findingId: existing.findingId ?? identity.findingId,
              dispatchedAt: existing.dispatchedAt,
              chatId: existing.chatId ?? null,
              message: focused
                ? tr(
                    lang,
                    `该异常已于 ${ago} 发送给 ${existing.targetBot}，已切回原会诊会话（未重复新建）。`,
                    `Already dispatched to ${existing.targetBot} (${ago}); focused the existing diagnostic chat.`,
                  )
                : tr(
                    lang,
                    `该异常已于 ${ago} 发送给 ${existing.targetBot}，无需重复新建会诊会话。`,
                    `Already dispatched to ${existing.targetBot} (${ago}); skipped creating a duplicate thread.`,
                  ),
              snapshot: latest,
            }
          }
        }
      }

      const safeSymptom = consultText(symptom)
      const summaryText = snap
        ? `status=${snap.status}, passed=${snap.summary.passedDimensions}/${snap.summary.totalDimensions}, ` +
          `findings=${snap.findings.map((f) => `[${f.severity}] ${consultText(f.title)}`).join('; ') || 'none'}, ` +
          `tempNow=${snap.vitals.mac.tempNowC ?? 'N/A'}C, avg5m=${snap.vitals.mac.temp5mAvgC ?? 'N/A'}C`
        : 'snapshot unavailable'

      const body =
        lang === 'en'
          ? [
              'Please run a read-only deep diagnosis using `$orca-doctor` (report root cause & lowest-risk fix options first; ask for confirmation before modifying non-allowlisted state, and never interrupt active worktrees):',
              `- **Reported symptom**: ${safeSymptom}`,
              identity.findingId ? `- **Finding ID**: ${consultText(identity.findingId)}` : '',
              `- **Latest audit baseline**: ${summaryText}`,
              `- **Audit CLI**: \`python3 "${scriptPath}" audit --lang en --json\``,
            ]
              .filter(Boolean)
              .join('\n')
          : [
              '请协助按 `$orca-doctor` 协议做只读深度排障（先给出根因与修复方案，确认后再动手，绝不中断进行中的任务或触碰凭据）：',
              `- **用户报告症状**：${safeSymptom}`,
              identity.findingId ? `- **关联异常 ID**：${consultText(identity.findingId)}` : '',
              `- **最新体检基线**：${summaryText}`,
              `- **一键核验命令**：\`python3 "${scriptPath}" audit --lang zh --json\``,
            ]
              .filter(Boolean)
              .join('\n')

      const subject = tr(
        lang,
        `Doctor for Orca 深度会诊：${safeSymptom.slice(0, 40)}`,
        `Doctor for Orca Diagnosis: ${safeSymptom.slice(0, 40)}`,
      )
      const sendRes = await runCli(
        [
          orcaBin,
          'orchestration',
          'send',
          '--from',
          'doctor',
          '--to',
          `bot:${targetBot}`,
          '--chat',
          'new',
          '--type',
          'handoff',
          '--subject',
          subject,
          '--body-file',
          '-',
          '--json',
        ],
        15000,
        body,
      )
      const cliErr = extractOrcaCliError(sendRes, lang)
      if (cliErr) {
        return {
          ok: false,
          targetBot,
          findingId: identity.findingId,
          message: tr(lang, `发送给 ${targetBot} 失败：${cliErr}`, `Failed to dispatch to ${targetBot}: ${cliErr}`),
          snapshot: latest,
        }
      }

      const dispatchedAt = now()
      const chatId = extractConsultChatId(sendRes.stdout)
      const records = await saveConsultRecord({
        key: identity.key,
        findingId: identity.findingId,
        targetBot,
        dispatchedAt,
        chatId,
        subject,
      })
      if (rawLatest) {
        rawLatest = { ...rawLatest, consultedFindings: toConsultedFindingsMap(records) }
      }
      if (latest) {
        latest = { ...latest, consultedFindings: toConsultedFindingsMap(records) }
        try {
          orca.panels.post('doctor.updated', { snapshot: trimSnapshotForPost(latest) })
        } catch {
          // no open panel
        }
      }
      return {
        ok: true,
        alreadyDispatched: false,
        targetBot,
        findingId: identity.findingId,
        dispatchedAt,
        chatId,
        message: tr(
          lang,
          `已向 ${targetBot} 新建支线发送深度会诊请求，可前往其聊天查看定位结果。`,
          `Dispatched a new diagnostic thread to ${targetBot}. Open its chat to inspect the analysis.`,
        ),
        snapshot: latest,
      }
    } finally {
      inFlightConsultKeys.delete(identity.key)
    }
  })

  orca.panels.handle('doctor.openConsultChat', async (input): Promise<DoctorOpenConsultChatResponse> => {
    const lang = await resolveLang()
    const targetBot = typeof input?.targetBot === 'string' ? input.targetBot.trim() : ''
    const chatId = typeof input?.chatId === 'string' ? input.chatId.trim() : ''
    if (!isSafeBotName(targetBot) || !isSafeChatId(chatId)) {
      return {
        ok: false,
        targetBot,
        chatId,
        message: tr(lang, '会诊会话参数不合法，无法打开。', 'Invalid consultation chat parameters.'),
      }
    }
    const res = await runCli(
      [orcaBin, 'bot', 'chats', 'open', chatId, '--bot', targetBot, '--focus', '--json'],
      8000,
    )
    const cliErr = extractOrcaCliError(res, lang)
    if (cliErr) {
      return {
        ok: false,
        targetBot,
        chatId,
        message: tr(
          lang,
          `无法打开 ${targetBot} 的原会诊会话（可能已关闭）：${cliErr}`,
          `Could not open ${targetBot}'s diagnostic chat (it may be closed): ${cliErr}`,
        ),
      }
    }
    return {
      ok: true,
      targetBot,
      chatId,
      message: tr(lang, `已切换到 ${targetBot} 的深度会诊会话。`, `Focused ${targetBot}'s diagnostic chat.`),
    }
  })

  orca.panels.handle('doctor.proposeBot', async (): Promise<DoctorProposeBotResponse> => {
    const lang = await resolveLang()
    const snap = latest ?? (await performScan().catch(() => null))
    if (snap?.vitals.workers.doctorBotExists && snap.vitals.workers.doctorBotName) {
      return {
        ok: false,
        alreadyRequested: true,
        requestedAt: now(),
        message: tr(
          lang,
          `站内已存在 ${snap.vitals.workers.doctorBotName}，无需重复创建。`,
          `${snap.vitals.workers.doctorBotName} already exists in Orca.`,
        ),
      }
    }
    const cfg = await readSettings()
    const { targetBot: coordinatorBot, blockedReason } = resolveHandoff(snap, cfg.consultBot, lang)
    if (!coordinatorBot) {
      return { ok: false, requestedAt: now(), message: blockedReason }
    }
    const prevAt = await readProposedAt()
    if (prevAt && now() - prevAt < 60 * 60 * 1000) {
      return {
        ok: true,
        alreadyRequested: true,
        requestedAt: prevAt,
        message: tr(
          lang,
          `1 小时内已向「${coordinatorBot}」发送过创建提案，请前往其主聊天点击 Create bot 卡片确认。`,
          `Already sent a creation proposal to "${coordinatorBot}" within the past hour; confirm the Create bot card in its Home Chat.`,
        ),
      }
    }
    const ts = now()
    const body =
      lang === 'en'
        ? [
            'The user requested creating a dedicated diagnostics bot `orca-doctor` from the Doctor for Orca sidebar panel.',
            'Please run the following command now to present a Create bot confirmation card in your Home Chat:',
            '`orca bot create --offer --name orca-doctor --agent antigravity --purpose "Dedicated read-only Orca diagnostics & allowlisted self-healing bot using $orca-doctor" --watches "Orca runtime, bot Home Chats, automations, plugin error logs, SOUL & MCP hygiene" --does "Run orca_doctor_cli.py audit/inspect-chat read-only and apply allowlisted fixes only after user confirmation" --reports "Lead with root cause, file/log evidence, and lowest-risk fix options"`',
          ].join('\n')
        : [
            '用户在 Doctor for Orca 插件面板请求创建专职站内排障 Bot `orca-doctor`。',
            '请立即调用以下命令向用户生成一张 Create bot 确认卡：',
            '`orca bot create --offer --name orca-doctor --agent antigravity --purpose "Orca 生态常驻排障与只读诊断 Bot，加载 orca-doctor Skill 定位异常并经用户确认后执行白名单修复" --watches "Orca runtime、各 Bot 主聊天、自动化运行历史、插件日志与全局 MCP 边界" --does "严格只读运行 orca_doctor_cli.py audit/inspect-chat 定位根因；仅按用户确认执行白名单修复" --reports "在本对话以结论先行输出根因、证据行号与风险最低修复选项"`',
          ].join('\n')

    const sendRes = await runCli(
      [
        orcaBin,
        'orchestration',
        'send',
        '--from',
        'doctor',
        '--to',
        `bot:${coordinatorBot}`,
        '--type',
        'handoff',
        '--subject',
        tr(
          lang,
          '请向用户发起创建站内 orca-doctor Bot 提案',
          'Please propose creating an in-app orca-doctor Bot',
        ),
        '--body-file',
        '-',
        '--json',
      ],
      15000,
      body,
    )
    const cliErr = extractOrcaCliError(sendRes, lang)
    if (cliErr) {
      return {
        ok: false,
        requestedAt: ts,
        message: tr(
          lang,
          `向「${coordinatorBot}」发送创建提案请求失败：${cliErr}`,
          `Failed to send bot proposal to "${coordinatorBot}": ${cliErr}`,
        ),
      }
    }
    try {
      await orca.storage.set(STORAGE_BOT_PROPOSED_AT, ts)
    } catch {
      // ignore storage error
    }
    if (rawLatest) {
      rawLatest = { ...rawLatest, proposeBotRequestedAt: ts }
    }
    if (latest) {
      latest = { ...latest, proposeBotRequestedAt: ts }
      try {
        orca.panels.post('doctor.updated', { snapshot: latest })
      } catch {
        // ignore
      }
    }
    return {
      ok: true,
      requestedAt: ts,
      message: tr(
        lang,
        `已通知「${coordinatorBot}」生成 Create bot 卡片，请在其主聊天中点击确认创建。`,
        `Notified "${coordinatorBot}" to show a Create bot card in its Home Chat.`,
      ),
    }
  })

  async function sendTestAlert(): Promise<DoctorTestAlertResponse> {
    const lang = await resolveLang()
    const title = tr(lang, 'Doctor for Orca · 测试通知', 'Doctor for Orca · Test Alert')
    const body = tr(
      lang,
      '系统桌面通知通道正常。如果未弹出横幅，请检查系统专注模式或 Orca 通知权限。',
      'Desktop notification channel responded. If no banner appears, check Focus or OS notification settings.',
    )
    try {
      const res: any = await orca.host.call('notifications.show', { title, body })
      const delivered = res?.delivered !== false
      orca.log(`testAlert delivered=${delivered}`)
      return {
        ok: true,
        delivered,
        message: delivered
          ? tr(lang, '已向系统投递测试通知（详情见插件日志）。', 'Test notification handed to OS (recorded in plugin log).')
          : tr(lang, '通知调用已完成，但系统未确认送达横幅。', 'Notification called, though delivery confirmation was false.'),
      }
    } catch (e: any) {
      const msg = redactError(e?.message || e)
      orca.log(`testAlert failed: ${msg}`)
      return {
        ok: false,
        delivered: false,
        message: tr(lang, `发送测试通知失败：${msg}`, `Failed to send test alert: ${msg}`),
      }
    }
  }

  async function openOwnPanel(): Promise<boolean> {
    try {
      let ownFile = ''
      try {
        ownFile = fileURLToPath(import.meta.url)
      } catch {
        ownFile = ''
      }
      const pathKey = ownFile ? pluginKeyFromPath(ownFile, 'doctor') : null
      const listRes = await runCli([orcaBin, 'plugin', 'list', '--json'], 8000)
      if (listRes.exitCode === 0 && listRes.stdout.trim()) {
        const parsed = JSON.parse(listRes.stdout)
        const entries: any[] = Array.isArray(parsed?.result?.plugins) ? parsed.result.plugins : []
        const usable = entries.filter(
          (p) =>
            typeof p?.pluginKey === 'string' &&
            p.pluginKey.endsWith('.doctor') &&
            (p.status === 'running' || p.status === 'idle') &&
            (!Array.isArray(p.panels) || p.panels.length > 0),
        )
        const target =
          (pathKey && usable.find((c) => c.pluginKey === pathKey)) ||
          (usable.length === 1 ? usable[0] : usable.find((c) => c.isDev || c.pluginKey === 'local.doctor') || usable[0])
        const key = target?.pluginKey || pathKey
        if (key) {
          const openRes = await runCli([orcaBin, 'plugin', 'open', key, '--panel', 'doctor', '--json'], 8000)
          const errMsg = extractOrcaCliError(openRes, 'en')
          if (!errMsg) return true
        }
      }
    } catch {
      // fall through to sidebar toggle fallback
    }
    return false
  }

  orca.panels.handle('doctor.testAlert', async () => sendTestAlert())

  orca.commands.register('show', async () => {
    const lang = await resolveLang()
    const opened = await openOwnPanel()
    if (opened) {
      return tr(lang, '已在右侧边栏打开 Doctor for Orca 面板。', 'Opened Doctor for Orca panel in right sidebar.')
    }
    try {
      await orca.host.call('commands.run', { action: 'sidebar.right.toggle' })
      return tr(lang, 'Doctor for Orca 体检面板位于右侧边栏。', 'Doctor for Orca telemetry panel toggled in right sidebar.')
    } catch (e: any) {
      return tr(
        lang,
        `无法打开右侧边栏：${redactError(e?.message || e)}`,
        `Failed to toggle right sidebar: ${redactError(e?.message || e)}`,
      )
    }
  })

  orca.commands.register('scan', async () => {
    const snap = await performScan()
    const lang = snap.language ?? (await resolveLang())
    return tr(
      lang,
      `Doctor for Orca：${snap.status}（${snap.summary.passedDimensions}/${snap.summary.totalDimensions} 通过，故障 ${snap.summary.errorCount} / 预警 ${snap.summary.warningCount}）`,
      `Doctor for Orca: ${snap.status} (${snap.summary.passedDimensions}/${snap.summary.totalDimensions} passed, ${snap.summary.errorCount} error / ${snap.summary.warningCount} warn)`,
    )
  })

  orca.commands.register('optimize', async () => {
    const res = await executeOptimize('optimize_all:safe')
    return res.message
  })

  orca.commands.register('testAlert', async () => {
    const res = await sendTestAlert()
    return res.message
  })

  orca.events.on('agent.status.changed', () => triggerDebouncedScan())
  orca.events.on('workspace.changed', () => triggerDebouncedScan())
  orca.settings.onDidChange?.((newSettings: any) => {
    const nextSettingLang = normalizeLocale(newSettings?.language)
    if (nextSettingLang) {
      void orca.storage.set(STORAGE_LANGUAGE, nextSettingLang).catch(() => undefined)
    } else if (newSettings?.language === 'auto') {
      void orca.storage.delete?.(STORAGE_LANGUAGE).catch(() => undefined)
    }
    void performScan().catch(() => undefined)
    void scheduleNext()
  })

  stopActiveWorker = () => {
    alive = false
    if (timer) clearTimeout(timer)
    if (eventDebounce) clearTimeout(eventDebounce)
    timer = null
    eventDebounce = null
  }

  unrefTimer(
    setTimeout(() => {
      if (!alive) return
      void performScan()
        .catch(() => undefined)
        .finally(() => {
          void scheduleNext()
        })
    }, 150),
  )
}

export default function activate(orca: OrcaWorkerApi): void {
  avvia(orca)
}

export function deactivate(): void {
  stopActiveWorker?.()
  stopActiveWorker = null
}
