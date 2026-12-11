import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { performance } from 'node:perf_hooks'
import { fileURLToPath } from 'node:url'
import type { OrcaWorkerApi } from 'orca/worker'
import type {
  DimensionStatus,
  DoctorConsultRecord,
  DoctorConsultResponse,
  DoctorDismissedRecord,
  DoctorFinding,
  DoctorFixResponse,
  DoctorFleetNode,
  DoctorLang,
  DoctorOpenConsultChatResponse,
  DoctorOptimizeResponse,
  DoctorOptimizeStep,
  DoctorProposeBotResponse,
  DoctorSkin,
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
const DISMISS_REOPEN_GROWTH_RATIO = 1.5
const TREND_SAMPLE_MIN_GAP_MS = 30 * 60 * 1000
const TREND_KEEP_MS = 14 * 24 * 60 * 60 * 1000
const TREND_MAX_SAMPLES = 800
const TREND_WINDOW_MS = 48 * 60 * 60 * 1000
const TREND_MIN_READY_MS = 6 * 60 * 60 * 1000
const TREND_SESSION_WARN_MB_PER_DAY = 80
const TREND_RENDERER_WARN_MB = 1500
const TREND_RENDERER_WARN_DELTA_MB = 500

export interface DoctorTrendSample {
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
        `Orca 会话库增长过快（${trend.windowHours}h +${Math.round(trend.sessionDeltaMb)} MB）`,
        `Orca session DB growing fast (+${Math.round(trend.sessionDeltaMb)} MB in ${trend.windowHours}h)`,
      ),
      evidence: tr(
        lang,
        `会话库现为 ${Math.round(trend.sessionNowMb)} MB，折合每天 +${Math.round(trend.sessionPerDayMb)} MB（预警线 ${TREND_SESSION_WARN_MB_PER_DAY} MB/天）。`,
        `Session DB is ${Math.round(trend.sessionNowMb)} MB, about +${Math.round(trend.sessionPerDayMb)} MB/day (warn at ${TREND_SESSION_WARN_MB_PER_DAY} MB/day).`,
      ),
      fixable: false,
      fixAction: null,
      fixLabel: null,
      metric: { currentKb: Math.round(trend.sessionNowMb * 1024), limitKb: 0 },
      summary: tr(
        lang,
        `现 ${Math.round(trend.sessionNowMb)} MB · 每天约 +${Math.round(trend.sessionPerDayMb)} MB`,
        `${Math.round(trend.sessionNowMb)} MB now · about +${Math.round(trend.sessionPerDayMb)} MB/day`,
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
          '关掉长期不用的会话标签，重施工任务改用独立 worker 或 --chat new',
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
        `Orca 渲染进程内存上涨（${trend.windowHours}h +${Math.round(trend.rendererDeltaMb)} MB）`,
        `Orca renderer memory rising (+${Math.round(trend.rendererDeltaMb)} MB in ${trend.windowHours}h)`,
      ),
      evidence: tr(
        lang,
        `渲染进程从 ${Math.round(trend.rendererBaseMb)} MB 涨到 ${Math.round(trend.rendererNowMb)} MB。`,
        `Renderer grew from ${Math.round(trend.rendererBaseMb)} MB to ${Math.round(trend.rendererNowMb)} MB.`,
      ),
      fixable: false,
      fixAction: null,
      fixLabel: null,
      metric: { currentKb: Math.round(trend.rendererNowMb * 1024), limitKb: Math.round(TREND_RENDERER_WARN_MB * 1024) },
      summary: tr(
        lang,
        `${Math.round(trend.rendererBaseMb)} MB → ${Math.round(trend.rendererNowMb)} MB`,
        `${Math.round(trend.rendererBaseMb)} MB → ${Math.round(trend.rendererNowMb)} MB`,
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
    out[id] = metricKb !== null ? { dismissedAt, metricKb } : { dismissedAt }
  }
  return out
}

/** Allow dismissing manual warnings or per-run automation rerun alerts (not batch auto-fixes). */
export function isDismissibleFinding(f: Pick<DoctorFinding, 'id' | 'fixable' | 'fixAction'>): boolean {
  return Boolean(f.id && (!f.fixable || String(f.fixAction || '').startsWith('rerun_automation:')))
}

/** Hide dismissible findings muted by the user unless their metric worsens >= 50%. */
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
    const rec = isDismissibleFinding(f) ? dismissed[f.id] : undefined
    const curKb = typeof f.metric?.currentKb === 'number' && Number.isFinite(f.metric.currentKb) ? f.metric.currentKb : null
    const recKb = typeof rec?.metricKb === 'number' && Number.isFinite(rec.metricKb) ? rec.metricKb : null
    const worsened = curKb !== null && recKb !== null && recKb > 0 && curKb >= recKb * DISMISS_REOPEN_GROWTH_RATIO
    if (rec && !worsened) {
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
    const nextStatus: DimensionStatus = sevAfterByDim.get(d.id) ?? 'ok'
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
  cliScriptPath?: string
  orcaBin?: string
  pluginVersion?: string
  now?: () => number
  monoNow?: () => number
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
  const env: NodeJS.ProcessEnv = { ...process.env, PATH: dedup }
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
  return '1.4.5'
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

function isSafeChatId(raw: string): boolean {
  const s = String(raw || '').trim()
  if (!s || s.length > 160 || s.startsWith('-')) return false
  return /^[A-Za-z0-9][A-Za-z0-9:._-]{2,159}$/.test(s)
}

function makeConsultIdentity(
  symptom: string,
  rawFindingId?: unknown,
): { key: string; findingId: string | null; cooldownMs: number } {
  const cleanFindingId = typeof rawFindingId === 'string' && rawFindingId.trim() ? rawFindingId.trim().slice(0, 120) : null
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
  if (out.startsWith('{')) {
    try {
      const parsed = JSON.parse(out)
      if (parsed && parsed.ok === true && res.exitCode === 0) {
        return null
      }
      if (parsed && parsed.ok === false) {
        return redactError(
          parsed?.error?.message ||
            parsed?.error?.code ||
            tr(lang, 'Orca 拒绝了该请求', 'Orca rejected the request'),
        )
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
  const now = deps.now ?? (() => Date.now())
  const monoNow = deps.monoNow ?? (() => Math.floor(performance.now()))
  const scriptPath = resolveCliScriptPath(deps.cliScriptPath)
  const orcaBin = resolveOrcaBin(deps.orcaBin)
  const pluginVersion = readManifestVersion(deps.pluginVersion)
  const emergencyCmd = `python3 "${scriptPath}" audit`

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
      const findingId = typeof item.findingId === 'string' && item.findingId.trim() ? item.findingId.trim() : null
      const chatId = typeof item.chatId === 'string' && isSafeChatId(item.chatId) ? item.chatId.trim() : null
      const subject = typeof item.subject === 'string' ? item.subject : ''
      out[key] = { key, findingId, targetBot, dispatchedAt, chatId, subject }
    }
    return out
  }

  function pruneConsultRecords(
    source: Record<string, DoctorConsultRecord>,
    activeFindingIds?: Set<string>,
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
      if (activeFindingIds && rec.findingId && !activeFindingIds.has(rec.findingId)) {
        changed = true
        continue
      }
      kept.push(rec)
    }
    kept.sort((a, b) => b.dispatchedAt - a.dispatchedAt)
    if (kept.length > MAX_CONSULT_RECORDS) {
      kept.length = MAX_CONSULT_RECORDS
      changed = true
    }
    const next: Record<string, DoctorConsultRecord> = {}
    for (const rec of kept) {
      next[rec.key] = rec
    }
    if (!changed && Object.keys(next).length !== Object.keys(source).length) {
      changed = true
    }
    return { records: next, changed }
  }

  async function loadConsultRecords(activeFindingIds?: Set<string>): Promise<Record<string, DoctorConsultRecord>> {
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
      if (rec.findingId) {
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
    const fresh = errFindings.filter((f) => !seenIds.includes(f.id))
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
      } catch (e: any) {
        orca.log(`notifications.show skipped: ${redactError(e?.message || e)}`)
      }
    }
    try {
      await orca.storage.set(
        STORAGE_NOTIFIED_ERRORS,
        errFindings.map((f) => f.id),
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
    const args = ['python3', scriptPath, 'audit', '--lang', lang]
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
    const activeFindingIds = new Set(
      Array.isArray(withTrend.findings)
        ? withTrend.findings
            .map((f) => (typeof f?.id === 'string' ? f.id.trim() : ''))
            .filter(Boolean)
        : [],
    )
    const consultRecords = await loadConsultRecords(activeFindingIds)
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
      return normalizeDismissedMap(await orca.storage.get(STORAGE_DISMISSED_FINDINGS))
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

  async function applyAndPublishRaw(
    rawSnap: DoctorSnapshot,
    lang: DoctorLang,
    dismissed?: Record<string, DoctorDismissedRecord>,
  ): Promise<DoctorSnapshot> {
    rawLatest = rawSnap
    const activeMap = dismissed ?? (await loadDismissedFindings())
    const viewSnap = applyDismissedFindings(rawSnap, activeMap)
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
        rawLatest = rawSnap
        const snap = applyDismissedFindings(rawSnap, await loadDismissedFindings())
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

  orca.panels.handle('doctor.heartbeat', async (input) => {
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
    if (!action) {
      return {
        ok: false,
        action: '',
        message: tr(lang, '修复动作参数为空', 'Fix action parameter is empty'),
        snapshot: latest,
      }
    }
    if (fixLock) {
      return {
        ok: false,
        action,
        message: tr(lang, '已有另一项修复正在进行中，请稍候完成', 'Another fix is already in progress'),
        snapshot: latest,
      }
    }
    fixLock = true
    try {
      const fixRes = await runCli(
        ['python3', scriptPath, 'fix', '--action', action, '--lang', lang, '--json'],
        20000,
      )
      let parsed: { ok?: boolean; action?: string; message?: string } = {}
      try {
        parsed = JSON.parse(fixRes.stdout || '{}')
      } catch {
        parsed = {
          ok: false,
          message: redactError(fixRes.stderr || tr(lang, '修复脚本输出非 JSON', 'Fix script output was not JSON')),
        }
      }
      const ok = Boolean(parsed.ok) && fixRes.exitCode === 0
      const message = String(
        parsed.message ||
          (ok ? tr(lang, '修复成功', 'Fix applied') : redactError(fixRes.stderr || tr(lang, '修复未通过', 'Fix failed'))),
      )
      let updatedSnap = latest
      try {
        updatedSnap = await performScan()
      } catch {
        // retain previous snapshot if follow-up scan fails
      }
      return { ok, action, message, snapshot: updatedSnap }
    } finally {
      fixLock = false
    }
  })

  async function executeOptimize(actionInput?: string): Promise<DoctorOptimizeResponse> {
    const lang = await resolveLang()
    const action = typeof actionInput === 'string' && actionInput.trim() ? actionInput.trim() : 'optimize_all:safe'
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
        ['python3', scriptPath, 'fix', '--action', action, '--lang', lang, '--json'],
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
    for (const id of ids) {
      const f = sourceFindings.find((item) => item.id === id)
      if (!f || !isDismissibleFinding(f)) continue
      const curKb =
        typeof f?.metric?.currentKb === 'number' && Number.isFinite(f.metric.currentKb) ? f.metric.currentKb : null
      nextMap[id] = curKb !== null ? { dismissedAt: ts, metricKb: curKb } : { dismissedAt: ts }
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

    const identity = makeConsultIdentity(symptom, input?.findingId)
    if (inFlightConsultKeys.has(identity.key)) {
      const lang = await resolveLang()
      return {
        ok: false,
        targetBot: '',
        alreadyDispatched: true,
        findingId: identity.findingId,
        message: tr(
          lang,
          '该异常的深度会诊正在派单中，请勿重复点击。',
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
      const targetBot =
        snap?.vitals.workers.doctorBotExists && snap.vitals.workers.doctorBotName
          ? snap.vitals.workers.doctorBotName
          : cfg.consultBot || snap?.vitals.workers.fallbackBotName || ''

      if (!targetBot) {
        return {
          ok: false,
          targetBot: '',
          findingId: identity.findingId,
          message: tr(
            lang,
            '当前尚未创建任何 Orca Bot；请先在 Bots 栏新建一个 Bot，或在插件设置中指定默认会诊 Bot。',
            'No Orca Bot found. Create a bot in the Bots sidebar or set a fallback bot in plugin settings.',
          ),
          snapshot: latest,
        }
      }

      if (!force) {
        const records = await loadConsultRecords()
        const existing = records[identity.key]
        if (existing) {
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
                    `该异常已于 ${ago} 派单给 ${existing.targetBot}，已切回原会诊会话（未重复新建）。`,
                    `Already dispatched to ${existing.targetBot} (${ago}); focused the existing diagnostic chat.`,
                  )
                : tr(
                    lang,
                    `该异常已于 ${ago} 派单给 ${existing.targetBot}，无需重复新建会诊会话。`,
                    `Already dispatched to ${existing.targetBot} (${ago}); skipped creating a duplicate thread.`,
                  ),
              snapshot: latest,
            }
          }
        }
      }

      const summaryText = snap
        ? `status=${snap.status}, passed=${snap.summary.passedDimensions}/${snap.summary.totalDimensions}, ` +
          `findings=${snap.findings.map((f) => `[${f.severity}] ${f.title}`).join('; ') || 'none'}, ` +
          `tempNow=${snap.vitals.mac.tempNowC ?? 'N/A'}C, avg5m=${snap.vitals.mac.temp5mAvgC ?? 'N/A'}C`
        : 'snapshot unavailable'

      const body =
        lang === 'en'
          ? [
              'Please run a read-only deep diagnosis using `$orca-doctor` (report root cause & lowest-risk fix options first; ask for confirmation before modifying non-allowlisted state, and never interrupt active worktrees):',
              `- **Reported symptom**: ${symptom}`,
              identity.findingId ? `- **Finding ID**: ${identity.findingId}` : '',
              `- **Latest audit baseline**: ${summaryText}`,
              `- **Audit CLI**: \`python3 "${scriptPath}" audit --lang en --json\``,
            ]
              .filter(Boolean)
              .join('\n')
          : [
              '请协助按 `$orca-doctor` 协议做只读深度排障（先给出根因与修复方案，确认后再动手，绝不中断在途施工或触碰凭据）：',
              `- **用户报告症状**：${symptom}`,
              identity.findingId ? `- **关联异常 ID**：${identity.findingId}` : '',
              `- **最新体检基线**：${summaryText}`,
              `- **一键核验命令**：\`python3 "${scriptPath}" audit --lang zh --json\``,
            ]
              .filter(Boolean)
              .join('\n')

      const subject = tr(
        lang,
        `Doctor for Orca 深度会诊：${symptom.slice(0, 40)}`,
        `Doctor for Orca Diagnosis: ${symptom.slice(0, 40)}`,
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
          message: tr(lang, `派单给 ${targetBot} 失败：${cliErr}`, `Failed to dispatch to ${targetBot}: ${cliErr}`),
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
    const coordinatorBot = cfg.consultBot || snap?.vitals.workers.fallbackBotName || ''
    if (!coordinatorBot) {
      return {
        ok: false,
        requestedAt: now(),
        message: tr(
          lang,
          '当前尚无可用的现有 Bot 代为发起创建卡片，请在左侧 Bots 栏点击 + 号直接新建 `orca-doctor`。',
          'No existing Orca Bot found to propose through. Create `orca-doctor` directly from the Bots sidebar (+).',
        ),
      }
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
            '主人在 Doctor for Orca 插件面板请求创建专职站内排障 Bot `orca-doctor`。',
            '请立即调用以下命令向主人生成一张 Create bot 确认卡：',
            '`orca bot create --offer --name orca-doctor --agent antigravity --purpose "Orca 生态常驻排障与只读诊断 Bot，加载 orca-doctor Skill 定位异常并经主人确认后执行白名单修复" --watches "Orca runtime、各 Bot 主聊天、自动化运行历史、插件日志与全局 MCP 边界" --does "严格只读运行 orca_doctor_cli.py audit/inspect-chat 定位根因；仅按主人确认执行白名单修复" --reports "在本对话以结论先行输出根因、证据行号与风险最低修复选项"`',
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
          '请向主人发起创建站内 orca-doctor Bot 提案',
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
