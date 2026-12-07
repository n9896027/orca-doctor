import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { OrcaWorkerApi } from 'orca/worker'
import type {
  DoctorConsultResponse,
  DoctorFixResponse,
  DoctorLang,
  DoctorProposeBotResponse,
  DoctorSnapshot,
} from './protocol'

const DEFAULT_REFRESH_SECONDS = 60
const MIN_REFRESH_SECONDS = 30
const MAX_REFRESH_SECONDS = 600
const STORAGE_NOTIFIED_ERRORS = 'doctor.notifiedErrorIds'
const STORAGE_BOT_PROPOSED_AT = 'doctor.proposeBotRequestedAt'
const STORAGE_LANGUAGE = 'doctor.language'

export interface DoctorDeps {
  runCli?: (
    args: string[],
    timeoutMs?: number,
    stdinText?: string,
  ) => Promise<{ stdout: string; stderr: string; exitCode: number }>
  cliScriptPath?: string
  now?: () => number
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

function resolveOrcaBin(): string {
  const appOrca = '/Applications/Orca.app/Contents/Resources/bin/orca'
  return existsSync(appOrca) ? appOrca : 'orca'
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

function parseRefreshMs(raw: unknown): number {
  const n = typeof raw === 'number' ? raw : Number(raw)
  if (!Number.isFinite(n)) return DEFAULT_REFRESH_SECONDS * 1000
  const clamped = Math.max(MIN_REFRESH_SECONDS, Math.min(MAX_REFRESH_SECONDS, Math.round(n)))
  return clamped * 1000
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
  const scriptPath = resolveCliScriptPath(deps.cliScriptPath)
  const emergencyCmd = `python3 "${scriptPath}" audit`

  let alive = true
  let latest: DoctorSnapshot | null = null
  let inFlightScan: Promise<DoctorSnapshot> | null = null
  let fixLock = false
  let timer: ReturnType<typeof setTimeout> | null = null
  let eventDebounce: ReturnType<typeof setTimeout> | null = null
  let panelLocaleHint: string | null = null

  async function readSettings() {
    try {
      const all = await orca.settings.get()
      return {
        language: typeof all?.language === 'string' ? all.language : 'auto',
        refreshMs: parseRefreshMs(all?.refreshSeconds),
        consultBot: typeof all?.consultBot === 'string' && all.consultBot.trim() ? all.consultBot.trim() : '',
        watchedLaunchAgents:
          typeof all?.watchedLaunchAgents === 'string' ? all.watchedLaunchAgents.trim() : '',
        notifications: all?.notifications !== false,
      }
    } catch {
      return {
        language: 'auto',
        refreshMs: DEFAULT_REFRESH_SECONDS * 1000,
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

  async function readProposedAt(): Promise<number | null> {
    try {
      const v = await orca.storage.get(STORAGE_BOT_PROPOSED_AT)
      return typeof v === 'number' ? v : null
    } catch {
      return null
    }
  }

  async function maybeNotifyErrors(snap: DoctorSnapshot, enabled: boolean, lang: DoctorLang): Promise<void> {
    if (!enabled) return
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
    if (fresh.length > 0) {
      try {
        await orca.host.call('notifications.show', {
          title: tr(
            lang,
            `Doctor for Orca：发现 ${fresh.length} 项故障级异常`,
            `Doctor for Orca: ${fresh.length} critical issue(s) detected`,
          ),
          body: fresh.map((f) => f.title).join('; '),
        })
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

  async function executeAudit(lang: DoctorLang, watchedLaunchAgents: string): Promise<DoctorSnapshot> {
    const args = ['python3', scriptPath, 'audit', '--lang', lang]
    if (watchedLaunchAgents) {
      args.push('--watch-agents', watchedLaunchAgents)
    }
    args.push('--json')
    const res = await runCli(args, 25000)
    if (!res.stdout.trim()) {
      throw new Error(redactError(res.stderr || `audit exited with ${res.exitCode}`))
    }
    const parsed = JSON.parse(res.stdout) as DoctorSnapshot
    const proposedAt = await readProposedAt()
    parsed.language = lang
    parsed.proposeBotRequestedAt = proposedAt
    parsed.cliCommand = emergencyCmd
    return parsed
  }

  async function performScan(): Promise<DoctorSnapshot> {
    if (inFlightScan) return inFlightScan
    inFlightScan = (async () => {
      try {
        const cfg = await readSettings()
        const lang = await resolveLang()
        const snap = await executeAudit(lang, cfg.watchedLaunchAgents)
        latest = snap
        await updateStatusBar(snap, lang)
        await maybeNotifyErrors(snap, cfg.notifications, lang)
        try {
          orca.panels.post('doctor.updated', { snapshot: snap })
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
    timer = setTimeout(async () => {
      if (!alive) return
      try {
        await performScan()
      } catch {
        // logged in performScan
      }
      void scheduleNext()
    }, cfg.refreshMs)
  }

  function triggerDebouncedScan(): void {
    if (!alive || eventDebounce) return
    eventDebounce = setTimeout(() => {
      eventDebounce = null
      if (!alive) return
      void performScan().catch(() => undefined)
    }, 2500)
  }

  orca.panels.handle('doctor.snapshot', async (input) => {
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

  orca.panels.handle('doctor.rescan', async () => performScan())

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

  orca.panels.handle('doctor.consult', async (input): Promise<DoctorConsultResponse> => {
    const lang = await resolveLang()
    const symptom = typeof input?.symptom === 'string' ? input.symptom.trim() : ''
    if (!symptom) {
      return {
        ok: false,
        targetBot: '',
        message: tr(lang, '请先输入一条需要会诊的异常症状描述', 'Please describe the issue to diagnose first'),
      }
    }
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
        message: tr(
          lang,
          '当前尚未创建任何 Orca Bot；请先在 Bots 栏新建一个 Bot，或在插件设置中指定默认会诊 Bot。',
          'No Orca Bot found. Create a bot in the Bots sidebar or set a fallback bot in plugin settings.',
        ),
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
            input?.findingId ? `- **Finding ID**: ${input.findingId}` : '',
            `- **Latest audit baseline**: ${summaryText}`,
            `- **Audit CLI**: \`python3 "${scriptPath}" audit --lang en --json\``,
          ]
            .filter(Boolean)
            .join('\n')
        : [
            '请协助按 `$orca-doctor` 协议做只读深度排障（先给出根因与修复方案，确认后再动手，绝不中断在途施工或触碰凭据）：',
            `- **用户报告症状**：${symptom}`,
            input?.findingId ? `- **关联异常 ID**：${input.findingId}` : '',
            `- **最新体检基线**：${summaryText}`,
            `- **一键核验命令**：\`python3 "${scriptPath}" audit --lang zh --json\``,
          ]
            .filter(Boolean)
            .join('\n')

    const orcaBin = resolveOrcaBin()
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
        tr(lang, `Doctor for Orca 深度会诊：${symptom.slice(0, 40)}`, `Doctor for Orca Diagnosis: ${symptom.slice(0, 40)}`),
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
        message: tr(lang, `派单给 ${targetBot} 失败：${cliErr}`, `Failed to dispatch to ${targetBot}: ${cliErr}`),
      }
    }
    return {
      ok: true,
      targetBot,
      message: tr(
        lang,
        `已向 ${targetBot} 新建支线发送深度会诊请求，可前往其聊天查看定位结果。`,
        `Dispatched a new diagnostic thread to ${targetBot}. Open its chat to inspect the analysis.`,
      ),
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
    const orcaBin = resolveOrcaBin()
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

  orca.commands.register('show', async () => {
    const lang = await resolveLang()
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

  setTimeout(() => {
    if (!alive) return
    void performScan()
      .catch(() => undefined)
      .finally(() => {
        void scheduleNext()
      })
  }, 150)
}

export default function activate(orca: OrcaWorkerApi): void {
  avvia(orca)
}

export function deactivate(): void {
  stopActiveWorker?.()
  stopActiveWorker = null
}
