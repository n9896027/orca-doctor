import { readFileSync } from 'node:fs'
import { createContext, runInContext } from 'node:vm'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, assert, mockHost, mountWorker, test, type TestWorker } from 'orca/testing'
import type { DoctorSnapshot } from './protocol'
import {
  annotateCodexMcpReverted,
  applyDismissedFindings,
  appendTrendSample,
  avvia,
  clipboardCommandCandidates,
  computeTrend,
  deactivate,
  defaultRunClipboardCli,
  HANDOFF_MD_PROMPTS,
  isAllowedGroupAutomationMoveAction,
  isAllowedSmartHealAction,
  isDismissibleFinding,
  MAX_CLIPBOARD_TEXT_BYTES,
  MAX_SMART_HEAL_ACTIONS,
  normalizeCodexMcpHealed,
  normalizeDismissedMap,
  ROTATED_REOPEN_DELTA_BYTES,
} from './worker'

let activeWorker: TestWorker | null = null

afterEach(async () => {
  if (activeWorker) {
    await activeWorker.deactivate()
    activeWorker = null
  }
})

function makeSnapshot(overrides: Partial<DoctorSnapshot> = {}): DoctorSnapshot {
  return {
    schemaVersion: 1,
    language: 'zh',
    generatedAt: 1796651000000,
    generatedAtText: '2026-12-07 21:55:00',
    status: 'healthy',
    summary: {
      passedDimensions: 7,
      totalDimensions: 7,
      errorCount: 0,
      warningCount: 0,
      fixableCount: 0,
    },
    vitals: {
      runtime: {
        appRunning: true,
        runtimeReachable: true,
        graphReady: true,
        pid: 17586,
        daemons: [
          { label: 'com.example.orca-watchdog', pid: 401, status: 0, ok: true },
          { label: 'com.example.local-helper', pid: 402, status: 0, ok: true },
        ],
      },
      workers: {
        botCount: 12,
        activeWorktreeCount: 3,
        doctorBotExists: false,
        doctorBotName: null,
        fallbackBotName: 'coordinator',
      },
      mac: {
        available: true,
        cleannestInstalled: true,
        tempNowC: 44.2,
        temp5mAvgC: 46.5,
        temp5mMinC: 43.0,
        temp5mMaxC: 52.1,
        thermalState: 'nominal',
        fanRpm: 0,
        cpuPercent: 18.0,
        memoryPressure: 'normal',
        localModelGb: 33.1,
        freeReclaimableGb: 61.2,
        diskFreeGb: 302.1,
        orphanMcpCount: 0,
      },
    },
    findings: [],
    dimensions: [
      { id: 'runtime_watchdog', title: 'Runtime 与常驻看门狗', status: 'ok', summary: 'Orca ready', details: [] },
    ],
    ...overrides,
  }
}

function makeHost(settings: Record<string, unknown> = {}) {
  return mockHost({
    results: {
      'statusBar.update': { ok: true },
      'notifications.show': { delivered: true },
      'commands.run': { ran: true },
    },
    settings: {
      language: 'zh',
      refreshSeconds: 60,
      fastRefreshSeconds: 15,
      monitorPairedServers: true,
      consultBot: 'coordinator',
      notifications: true,
      ...settings,
    },
    storage: {},
  })
}

test('healthy scan updates status bar with success tone and temperature', async () => {
  const host = makeHost()
  const snap = makeSnapshot()
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async () => ({ stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }),
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const res = await activeWorker.request('doctor.snapshot')
  assert.equal(res.status, 'healthy')
  const sbCalls = host.callsOf('statusBar.update') as Array<{ tone: string; text: string }>
  assert.ok(sbCalls.length >= 1)
  assert.equal(sbCalls.at(-1)!.tone, 'success')
  assert.ok(sbCalls.at(-1)!.text.includes('46.5°C'))
  assert.equal(host.callsOf('notifications.show').length, 0)
})

test('error findings emit danger statusBar tone and deduplicate notifications across rescans', async () => {
  const host = makeHost()
  const errSnap = makeSnapshot({
    status: 'error',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 1, warningCount: 0, fixableCount: 0 },
    findings: [
      {
        id: 'chat-bloat-bot',
        dimension: 'home_chat_bloat',
        severity: 'error',
        title: 'bot-alpha 主聊天严重膨胀 (1700 KB)',
        evidence: 'items=1254',
        fixable: false,
        fixAction: null,
        fixLabel: null,
      },
    ],
  })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async () => ({ stdout: JSON.stringify(errSnap), stderr: '', exitCode: 2 }),
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')
  assert.equal(host.callsOf('notifications.show').length, 1)
  const sb = (host.callsOf('statusBar.update') as Array<{ tone: string; text: string }>).at(-1)!
  assert.equal(sb.tone, 'danger')
  assert.ok(sb.text.includes('1故障'))

  // 同一错误二次扫描不重复骚扰
  await activeWorker.request('doctor.rescan')
  assert.equal(host.callsOf('notifications.show').length, 1)
})

test('doctor.fix executes allowlisted fix, triggers rescan, handles failure truthfully, and prevents reentrancy', async () => {
  const host = makeHost()
  let fixed = false
  let releaseSlowFix!: () => void

  const warnSnap = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 2, fixableCount: 2 },
    findings: [
      {
        id: 'auto-dup-failing',
        dimension: 'automation_health',
        severity: 'warning',
        title: 'Duplicate trigger',
        evidence: 'fixture',
        fixable: true,
        fixAction: 'dedupe_automation_triggers:fail_case',
        fixLabel: 'Dedupe',
      },
      {
        id: 'auto-dup',
        dimension: 'automation_health',
        severity: 'warning',
        title: '重复触发器',
        evidence: 'github.pr_opened x2',
        fixable: true,
        fixAction: 'dedupe_automation_triggers:auto_1',
        fixLabel: '去重触发器',
      },
    ],
  })
  const cleanSnap = makeSnapshot()

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(fixed ? cleanSnap : warnSnap), stderr: '', exitCode: fixed ? 0 : 1 }
            }
            if (args.includes('fix')) {
              const idx = args.indexOf('--action')
              const act = args[idx + 1]
              if (act === 'dedupe_automation_triggers:fail_case') {
                return { stdout: JSON.stringify({ ok: false, action: act, message: 'CLI refused edit' }), stderr: '', exitCode: 1 }
              }
              await new Promise<void>((resolve) => {
                releaseSlowFix = resolve
              })
              fixed = true
              return { stdout: JSON.stringify({ ok: true, action: act, message: '已去重 (2 -> 1)' }), stderr: '', exitCode: 0 }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')

  // 1. 失败用例不伪装成功
  const failRes = await activeWorker.request('doctor.fix', { action: 'dedupe_automation_triggers:fail_case' })
  assert.equal(failRes.ok, false)
  assert.equal(failRes.message, 'CLI refused edit')

  // 2. 并发锁拒绝第二次同步修复
  const p1 = activeWorker.request('doctor.fix', { action: 'dedupe_automation_triggers:auto_1' })
  const p2 = activeWorker.request('doctor.fix', { action: 'dedupe_automation_triggers:other' })
  const r2 = await p2
  assert.equal(r2.ok, false)
  assert.ok(r2.message.includes('进行中'))

  releaseSlowFix()
  const r1 = await p1
  assert.equal(r1.ok, true)
  assert.equal(r1.snapshot?.status, 'healthy')
  assert.ok(activeWorker.posts.some((p) => p.event === 'doctor.updated'))
})

for (const route of ['configured', 'automatic', 'dedicated']) {
  for (const name of ['metered-builder', 'DSH', 'Forge', 'lead-coordinator']) {
    test(`manual handoff admission for ${route} route with ${name}`, async () => {
      const dedicated = route === 'dedicated'
      const host = makeHost({ consultBot: route === 'automatic' ? '' : name })
      const snap = makeSnapshot()
      snap.vitals.workers = {
        ...snap.vitals.workers,
        fallbackBotName: route === 'configured' ? 'fleet-local' : name,
        doctorBotExists: dedicated,
        doctorBotName: dedicated ? 'orca-doctor' : null,
      }
      const sent: string[] = []
      activeWorker = await mountWorker({
        default: (orca) => avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) return { stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }
            assert.ok(args.includes('handoff'))
            sent.push(args[args.indexOf('--to') + 1])
            return { stdout: '{"ok":true}', stderr: '', exitCode: 0 }
          },
        }),
        deactivate,
      }, { host })
      const preview = await activeWorker.request('doctor.snapshot')
      const consult = await activeWorker.request('doctor.consult', { symptom: 'Check status', force: true })
      const proposal = await activeWorker.request('doctor.proposeBot')
      const expected = dedicated ? 'orca-doctor' : name === 'lead-coordinator' ? name : ''
      assert.equal(preview.vitals.workers.handoff?.targetBot, expected)
      assert.equal(consult.targetBot, expected)
      assert.equal(consult.ok, Boolean(expected))
      assert.equal(proposal.ok, expected === 'lead-coordinator')
      assert.deepEqual(sent, dedicated ? ['bot:orca-doctor'] : expected ? ['bot:lead-coordinator', 'bot:lead-coordinator'] : [])
      if (dedicated) assert.equal(proposal.alreadyRequested, true)
      if (!expected) {
        assert.equal(consult.message, preview.vitals.workers.handoff?.blockedReason)
        assert.equal(proposal.message, consult.message)
        assert.match(consult.message, /本地诊断.*免费或包月.*orca-doctor/)
        assert.deepEqual(consult.snapshot?.dimensions, snap.dimensions)
        assert.equal(host.data().storage['doctor.consultRecords'], undefined)
        assert.equal(host.data().storage['doctor.proposeBotRequestedAt'], undefined)
      }
    })
  }
}

test('doctor.consult routes to fallback bot when doctor bot absent and to orca-doctor when present; proposeBot deduplicates', async () => {
  const host = makeHost()
  let hasDoctorBot = false
  const cliCalls: Array<{ args: string[]; stdinText?: string }> = []

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          now: () => 1796651000000,
          runCli: async (args, _timeoutMs, stdinText) => {
            cliCalls.push({ args, stdinText })
            if (args.includes('audit')) {
              return {
                stdout: JSON.stringify(
                  makeSnapshot({
                    vitals: {
                      ...makeSnapshot().vitals,
                      workers: {
                        botCount: hasDoctorBot ? 13 : 12,
                        activeWorktreeCount: 2,
                        doctorBotExists: hasDoctorBot,
                        doctorBotName: hasDoctorBot ? 'orca-doctor' : null,
                      },
                    },
                  }),
                ),
                stderr: '',
                exitCode: 0,
              }
            }
            return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')
  const c1 = await activeWorker.request('doctor.consult', { symptom: 'W3 无响应' })
  assert.equal(c1.ok, true)
  assert.equal(c1.targetBot, 'coordinator')

  const consultCall = cliCalls.find((c) => c.args.includes('orchestration') && c.args.includes('--chat'))!
  assert.ok(consultCall)
  assert.equal(consultCall.args[consultCall.args.indexOf('--from') + 1], 'doctor')
  assert.equal(consultCall.args[consultCall.args.indexOf('--type') + 1], 'handoff')
  assert.equal(consultCall.args[consultCall.args.indexOf('--chat') + 1], 'new')
  assert.equal(consultCall.args[consultCall.args.indexOf('--body-file') + 1], '-')
  assert.ok(!consultCall.args.includes('question'))
  assert.ok((consultCall.stdinText || '').includes('W3 无响应'))

  const p1 = await activeWorker.request('doctor.proposeBot')
  assert.equal(p1.ok, true)
  assert.ok(host.data().storage['doctor.proposeBotRequestedAt'])

  const proposeCall = cliCalls.find((c) => c.args.includes('bot:coordinator') && !c.args.includes('--chat'))!
  assert.ok(proposeCall)
  assert.equal(proposeCall.args[proposeCall.args.indexOf('--from') + 1], 'doctor')
  assert.equal(proposeCall.args[proposeCall.args.indexOf('--type') + 1], 'handoff')
  assert.equal(proposeCall.args[proposeCall.args.indexOf('--body-file') + 1], '-')
  assert.ok((proposeCall.stdinText || '').includes('orca bot create --offer --name orca-doctor --agent antigravity --purpose'))

  // 1小时内重复申请不二次发邮件
  const sendCountBefore = cliCalls.filter((c) => c.args.includes('orchestration')).length
  const p2 = await activeWorker.request('doctor.proposeBot')
  assert.equal(p2.alreadyRequested, true)
  const sendCountAfter = cliCalls.filter((c) => c.args.includes('orchestration')).length
  assert.equal(sendCountBefore, sendCountAfter)

  // 创建后再会诊应指向 orca-doctor
  hasDoctorBot = true
  await activeWorker.request('doctor.rescan')
  const c2 = await activeWorker.request('doctor.consult', { symptom: '测试新路由' })
  assert.equal(c2.targetBot, 'orca-doctor')
})

test('doctor.setLanguage switches locale cleanly and empty consultBot falls back dynamically', async () => {
  const host = makeHost({ language: 'auto', consultBot: '' })
  const cliCalls: string[][] = []
  let hasAnyBot = true

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            cliCalls.push(args)
            if (args.includes('audit')) {
              const langIdx = args.indexOf('--lang')
              const lang = langIdx >= 0 && args[langIdx + 1] === 'en' ? 'en' : 'zh'
              return {
                stdout: JSON.stringify(
                  makeSnapshot({
                    language: lang,
                    vitals: {
                      ...makeSnapshot().vitals,
                      workers: {
                        botCount: hasAnyBot ? 2 : 0,
                        activeWorktreeCount: 0,
                        doctorBotExists: false,
                        doctorBotName: null,
                        fallbackBotName: hasAnyBot ? 'alpha-bot' : null,
                      },
                    },
                  }),
                ),
                stderr: '',
                exitCode: 0,
              }
            }
            return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  // Initial panel locale hint 'zh-CN' -> 'zh', then user switches to 'en'
  const initSnap = await activeWorker.request('doctor.snapshot', { locale: 'zh-CN' })
  assert.equal(initSnap.language, 'zh')

  const enSnap = await activeWorker.request('doctor.setLanguage', { language: 'en' })
  assert.equal(enSnap.language, 'en')
  assert.ok(cliCalls.some((a) => a.includes('--lang') && a[a.indexOf('--lang') + 1] === 'en'))
  const sb = (host.callsOf('statusBar.update') as Array<{ tone: string; text: string }>).at(-1)!
  assert.equal(sb.text, 'Doctor OK 46.5°C')

  // Empty consultBot setting routes to dynamic fallbackBotName
  const cFallback = await activeWorker.request('doctor.consult', { symptom: 'Check stalled worker' })
  assert.equal(cFallback.ok, true)
  assert.equal(cFallback.targetBot, 'alpha-bot')

  // Missing fallbackBotName fails gracefully instead of targeting hardcoded name
  hasAnyBot = false
  await activeWorker.request('doctor.rescan')
  const cNone = await activeWorker.request('doctor.consult', { symptom: 'Check stalled worker' })
  assert.equal(cNone.ok, false)
  assert.equal(cNone.targetBot, '')
})

test('doctor.proposeBot surfaces ok:false JSON errors without recording proposed timestamp', async () => {
  const host = makeHost()
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          now: () => 1796652000000,
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(makeSnapshot()), stderr: '', exitCode: 0 }
            }
            return {
              stdout: JSON.stringify({
                ok: false,
                error: { code: 'no_active_sender_terminal', message: 'simulated failure' },
              }),
              stderr: '',
              exitCode: 0,
            }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')
  const res = await activeWorker.request('doctor.proposeBot')
  assert.equal(res.ok, false)
  assert.ok(res.message.includes('simulated failure'))
  assert.equal(host.data().storage['doctor.proposeBotRequestedAt'], undefined)
})

test('doctor.heartbeat toggles fast polling, doctor.testAlert sends notification, show opens panel, and offline fleet keeps last reading', async () => {
  const host = makeHost({ language: 'en' })
  let monoMs = 10_000
  let wallMs = 1796653000000
  let remoteOnline = true
  const cliCalls: string[][] = []

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          orcaBin: '/tmp/fake_orca',
          pluginVersion: '1.1.1',
          now: () => wallMs,
          monoNow: () => monoMs,
          runCli: async (args) => {
            cliCalls.push(args)
            if (args.includes('plugin') && args.includes('list')) {
              return {
                stdout: JSON.stringify({
                  ok: true,
                  result: {
                    plugins: [{ pluginKey: 'n9896027.doctor', status: 'running', panels: [{ id: 'doctor' }] }],
                  },
                }),
                stderr: '',
                exitCode: 0,
              }
            }
            if (args.includes('plugin') && args.includes('open')) {
              return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
            }
            if (args.includes('audit')) {
              return {
                stdout: JSON.stringify(
                  makeSnapshot({
                    language: 'en',
                    telemetry: {
                      macHistory: [],
                      memoryBuckets: [],
                      botChats: [],
                      automations: {
                        enabledCount: 0,
                        cronCount: 0,
                        eventCount: 0,
                        onceCount: 0,
                        cronJobs: [],
                        collidingMinutes: [],
                      },
                      fleetNodes: [
                        {
                          id: 'local',
                          name: 'Mac Studio',
                          isLocal: true,
                          status: 'online',
                          cpuPercent: 18,
                          memoryUsagePercent: 42,
                          usedMemoryGb: 26.8,
                          totalMemoryGb: 64,
                          activeWorktrees: 2,
                          orcaAppMb: 900,
                        },
                        remoteOnline
                          ? {
                              id: 'env-build',
                              name: 'Build Box',
                              isLocal: false,
                              status: 'online',
                              cpuPercent: 34,
                              memoryUsagePercent: 68,
                              usedMemoryGb: 10.9,
                              totalMemoryGb: 16,
                              activeWorktrees: 1,
                              orcaAppMb: 420,
                            }
                          : {
                              id: 'env-build',
                              name: 'Build Box',
                              isLocal: false,
                              status: 'offline',
                              cpuPercent: null,
                              memoryUsagePercent: null,
                              usedMemoryGb: null,
                              totalMemoryGb: null,
                              activeWorktrees: 0,
                              orcaAppMb: null,
                              note: 'timeout',
                            },
                      ],
                    },
                  }),
                ),
                stderr: '',
                exitCode: 0,
              }
            }
            return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const snap1 = await activeWorker.request('doctor.snapshot')
  assert.equal(snap1.pluginVersion, '1.1.1')
  assert.equal(snap1.pollMode, 'fast')
  assert.equal(snap1.pollIntervalSeconds, 15)

  // Drop heartbeat -> slow mode (60s), restore heartbeat -> fast mode (15s)
  const hbOff = await activeWorker.request('doctor.heartbeat', { visible: false })
  assert.equal(hbOff.pollMode, 'slow')
  assert.equal(hbOff.intervalSeconds, 60)
  const hbOn = await activeWorker.request('doctor.heartbeat', { visible: true })
  assert.equal(hbOn.pollMode, 'fast')
  assert.equal(hbOn.intervalSeconds, 15)

  // Offline fleet node preserves previous reading from cache
  remoteOnline = false
  wallMs += 45_000
  monoMs += 45_000
  const snap2 = await activeWorker.request('doctor.rescan')
  const offNode = snap2.telemetry?.fleetNodes?.find((n) => n.id === 'env-build')!
  assert.equal(offNode.status, 'offline')
  assert.ok((offNode.lastReadingText || '').includes('RAM 68%'))

  // Test Alert triggers OS notification
  const alertRes = await activeWorker.request('doctor.testAlert')
  assert.equal(alertRes.ok, true)
  assert.equal(alertRes.delivered, true)
  assert.equal(host.callsOf('notifications.show').length, 1)

  // show command opens panel via `orca plugin open n9896027.doctor --panel doctor`
  const showMsg = await activeWorker.command('show')
  assert.ok(String(showMsg).includes('Doctor for Orca'))
  assert.ok(
    cliCalls.some(
      (c) => c.includes('plugin') && c.includes('open') && c.includes('n9896027.doctor') && c.includes('--panel'),
    ),
  )
})

test('doctor.optimize and optimize command execute optimize_all:safe, return steps, and respect fixLock', async () => {
  const host = makeHost({ language: 'zh' })
  let optimized = false
  let releaseSlowOpt!: () => void

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) {
              return {
                stdout: JSON.stringify(
                  makeSnapshot({
                    telemetry: {
                      macHistory: [],
                      memoryBuckets: [],
                      botChats: [],
                      automations: {
                        enabledCount: 0,
                        cronCount: 0,
                        eventCount: 0,
                        onceCount: 0,
                        cronJobs: [],
                        collidingMinutes: [],
                      },
                      optimizer: {
                        score: optimized ? 82 : 45,
                        level: optimized ? 'smooth' : 'strained',
                        summary: optimized ? '已精简' : '可优化 1 项',
                        actionableCount: optimized ? 0 : 1,
                        totalReclaimMb: optimized ? 0 : 12.5,
                        warnSettingsCount: 1,
                        metrics: {
                          totalTabs: 12,
                          agentTabs: 8,
                          busiestTabWorkspace: 'core',
                          busiestTabCount: 5,
                          sessionDbMb: 40,
                          sessionWalMb: 4,
                          aiVaultDbMb: 10,
                          mainMb: 320,
                          rendererMb: 410,
                          idleRepoCount: 0,
                          rotatedLogMb: optimized ? 0 : 12.5,
                          releasableWorkerCount: 0,
                        },
                        autoActions: [],
                        settingChecks: [],
                      },
                    },
                  }),
                ),
                stderr: '',
                exitCode: 0,
              }
            }
            if (args.includes('fix')) {
              const idx = args.indexOf('--action')
              const act = args[idx + 1]
              if (act === 'optimize_all:safe' && !optimized) {
                await new Promise<void>((resolve) => {
                  releaseSlowOpt = resolve
                })
                optimized = true
                return {
                  stdout: JSON.stringify({
                    ok: true,
                    action: act,
                    appliedCount: 1,
                    totalReclaimedMb: 12.5,
                    steps: [{ action: 'trim_rotated_logs:auto', ok: true, message: '已归档', reclaimedMb: 12.5 }],
                    message: '已完成 1/1 项在线安全优化（累计释放 12.5 MiB）',
                  }),
                  stderr: '',
                  exitCode: 0,
                }
              }
              return {
                stdout: JSON.stringify({
                  ok: true,
                  action: act,
                  appliedCount: 0,
                  totalReclaimedMb: 0,
                  steps: [],
                  message: '当前所有可在线优化项目均已处于精简状态',
                }),
                stderr: '',
                exitCode: 0,
              }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')

  // Concurrent doctor.fix must be rejected cleanly while doctor.optimize holds fixLock
  const optPromise = activeWorker.request('doctor.optimize', {})
  const concurrentFix = await activeWorker.request('doctor.fix', { action: 'dedupe_automation_triggers:auto_1' })
  assert.equal(concurrentFix.ok, false)
  assert.ok(concurrentFix.message.includes('进行中'))

  releaseSlowOpt()
  const optRes = await optPromise
  assert.equal(optRes.ok, true)
  assert.equal(optRes.action, 'optimize_all:safe')
  assert.equal(optRes.appliedCount, 1)
  assert.equal(optRes.totalReclaimedMb, 12.5)
  assert.equal(optRes.steps?.length, 1)
  assert.equal(optRes.snapshot?.telemetry?.optimizer?.score, 82)
  assert.ok(activeWorker.posts.some((p) => p.event === 'doctor.updated'))

  // Global optimize command invokes the same safe path
  const cmdMsg = await activeWorker.command('optimize')
  assert.ok(String(cmdMsg).includes('精简'))
})

test('doctor.consult deduplicates in-flight & cooldown finding dispatches, persists across rescans, releases on disappearance/expiry, and supports force re-dispatch', async () => {
  const host = makeHost()
  let wallMs = 1796654000000
  let showFindings = true
  let sendSeq = 0
  let releaseFirstSend!: () => void
  const cliCalls: Array<{ args: string[]; stdinText?: string }> = []

  const findingA = {
    id: 'group-reply-swallowed-bot-3',
    dimension: 'soul_and_group_hygiene',
    severity: 'warning' as const,
    title: '群聊「核心群」bot-3 近 6h 有 2 条回复疑被吞',
    evidence: '近 6h 命中 2 次',
    fixable: false,
    fixAction: null,
    fixLabel: null,
  }
  const findingB = {
    id: 'group-reply-swallowed-bot',
    dimension: 'soul_and_group_hygiene',
    severity: 'warning' as const,
    title: '群聊「核心群」bot 近 6h 有 1 条回复疑被吞',
    evidence: '近 6h 命中 1 次',
    fixable: false,
    fixAction: null,
    fixLabel: null,
  }

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          orcaBin: '/tmp/fake_orca',
          now: () => wallMs,
          runCli: async (args, _timeoutMs, stdinText) => {
            cliCalls.push({ args, stdinText })
            if (args.includes('audit')) {
              return {
                stdout: JSON.stringify(
                  makeSnapshot({
                    status: showFindings ? 'warning' : 'healthy',
                    summary: {
                      passedDimensions: showFindings ? 6 : 7,
                      totalDimensions: 7,
                      errorCount: 0,
                      warningCount: showFindings ? 2 : 0,
                      fixableCount: 0,
                    },
                    vitals: {
                      ...makeSnapshot().vitals,
                      workers: {
                        botCount: 5,
                        activeWorktreeCount: 1,
                        doctorBotExists: true,
                        doctorBotName: 'orca-doctor',
                      },
                    },
                    findings: showFindings ? [findingA, findingB] : [],
                  }),
                ),
                stderr: '',
                exitCode: showFindings ? 1 : 0,
              }
            }
            if (args.includes('orchestration') && args.includes('send')) {
              sendSeq += 1
              const curSeq = sendSeq
              if (curSeq === 1) {
                await new Promise<void>((resolve) => {
                  releaseFirstSend = resolve
                })
              }
              return {
                stdout: JSON.stringify({
                  ok: true,
                  result: { chatId: `chat:orca_session_id:consult_${curSeq}` },
                }),
                stderr: '',
                exitCode: 0,
              }
            }
            if (args.includes('bot') && args.includes('chats') && args.includes('open')) {
              return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
            }
            return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')

  // 1. Concurrent click on same findingId is blocked by in-flight lock, while a different findingId proceeds
  const pFirst = activeWorker.request('doctor.consult', {
    symptom: '请定位 bot-3 吞回复',
    findingId: findingA.id,
  })
  const rConcurrentDup = await activeWorker.request('doctor.consult', {
    symptom: '请定位 bot-3 吞回复',
    findingId: findingA.id,
  })
  assert.equal(rConcurrentDup.ok, false)
  assert.equal(rConcurrentDup.alreadyDispatched, true)

  const rOtherFinding = await activeWorker.request('doctor.consult', {
    symptom: '请定位 bot 吞回复',
    findingId: findingB.id,
  })
  assert.equal(rOtherFinding.ok, true)
  assert.equal(rOtherFinding.alreadyDispatched, false)

  releaseFirstSend()
  const rFirst = await pFirst
  assert.equal(rFirst.ok, true)
  assert.equal(rFirst.alreadyDispatched, false)
  assert.equal(rFirst.targetBot, 'orca-doctor')
  assert.equal(rFirst.chatId, 'chat:orca_session_id:consult_1')
  assert.equal(rFirst.snapshot?.consultedFindings?.[findingA.id]?.chatId, 'chat:orca_session_id:consult_1')
  assert.ok(host.data().storage['doctor.consultRecords'])
  assert.equal(cliCalls.filter((c) => c.args.includes('orchestration') && c.args.includes('send')).length, 2)

  // 2. Repeated click within 30m cooldown skips send and focuses existing chat
  wallMs += 3 * 60 * 1000
  const rCooldown = await activeWorker.request('doctor.consult', {
    symptom: '请定位 bot-3 吞回复',
    findingId: findingA.id,
  })
  assert.equal(rCooldown.ok, true)
  assert.equal(rCooldown.alreadyDispatched, true)
  assert.equal(rCooldown.chatId, 'chat:orca_session_id:consult_1')
  assert.equal(cliCalls.filter((c) => c.args.includes('orchestration') && c.args.includes('send')).length, 2)
  assert.ok(
    cliCalls.some(
      (c) =>
        c.args.includes('bot') &&
        c.args.includes('chats') &&
        c.args.includes('open') &&
        c.args.includes('chat:orca_session_id:consult_1') &&
        c.args.includes('--focus'),
    ),
  )

  // 3. Rescan preserves consultedFindings while finding remains active
  const rescanActive = await activeWorker.request('doctor.rescan')
  assert.equal(rescanActive.consultedFindings?.[findingA.id]?.targetBot, 'orca-doctor')
  assert.equal(rescanActive.consultedFindings?.[findingB.id]?.targetBot, 'orca-doctor')

  // 4. Explicit force: true re-dispatches and updates record
  wallMs += 60 * 1000
  const rForced = await activeWorker.request('doctor.consult', {
    symptom: '请定位 bot-3 吞回复',
    findingId: findingA.id,
    force: true,
  })
  assert.equal(rForced.ok, true)
  assert.equal(rForced.alreadyDispatched, false)
  assert.equal(rForced.chatId, 'chat:orca_session_id:consult_3')
  assert.equal(cliCalls.filter((c) => c.args.includes('orchestration') && c.args.includes('send')).length, 3)

  // 5. When finding disappears on rescan, its record is pruned so a future recurrence is not blocked
  showFindings = false
  const rescanClean = await activeWorker.request('doctor.rescan')
  assert.deepEqual(rescanClean.consultedFindings, {})

  showFindings = true
  wallMs += 10 * 1000
  await activeWorker.request('doctor.rescan')
  const rRecurred = await activeWorker.request('doctor.consult', {
    symptom: '请定位 bot-3 吞回复',
    findingId: findingA.id,
  })
  assert.equal(rRecurred.ok, true)
  assert.equal(rRecurred.alreadyDispatched, false)
  assert.equal(cliCalls.filter((c) => c.args.includes('orchestration') && c.args.includes('send')).length, 4)

  // 6. Expiry after 30m cooldown allows re-dispatch without force
  wallMs += 31 * 60 * 1000
  const rescanExpired = await activeWorker.request('doctor.rescan')
  assert.deepEqual(rescanExpired.consultedFindings, {})
  const rAfterExpiry = await activeWorker.request('doctor.consult', {
    symptom: '请定位 bot-3 吞回复',
    findingId: findingA.id,
  })
  assert.equal(rAfterExpiry.ok, true)
  assert.equal(rAfterExpiry.alreadyDispatched, false)
  assert.equal(cliCalls.filter((c) => c.args.includes('orchestration') && c.args.includes('send')).length, 5)
})

test('doctor.consult skips recording failed sends, deduplicates free-text symptoms briefly, and doctor.openConsultChat validates inputs', async () => {
  const host = makeHost()
  let wallMs = 1796659000000
  let failSend = true
  const cliCalls: string[][] = []

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          orcaBin: '/tmp/fake_orca',
          now: () => wallMs,
          runCli: async (args) => {
            cliCalls.push(args)
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(makeSnapshot()), stderr: '', exitCode: 0 }
            }
            if (args.includes('orchestration') && args.includes('send')) {
              if (failSend) {
                return {
                  stdout: JSON.stringify({ ok: false, error: { code: 'dispatch_err', message: 'transient error' } }),
                  stderr: '',
                  exitCode: 1,
                }
              }
              return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
            }
            return { stdout: JSON.stringify({ ok: true }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')

  // 1. Failed send must NOT record dirty state; immediate retry succeeds
  const failed = await activeWorker.request('doctor.consult', { symptom: 'Bot 卡顿', findingId: 'finding-x' })
  assert.equal(failed.ok, false)
  assert.equal(host.data().storage['doctor.consultRecords'], undefined)

  failSend = false
  const retried = await activeWorker.request('doctor.consult', { symptom: 'Bot 卡顿', findingId: 'finding-x' })
  assert.equal(retried.ok, true)
  assert.equal(retried.alreadyDispatched, false)

  // 2. Free-text symptom deduplicates within 60s (case/whitespace normalized) and allows after 65s
  const s1 = await activeWorker.request('doctor.consult', { symptom: '  Worker   stalled ' })
  assert.equal(s1.ok, true)
  assert.equal(s1.alreadyDispatched, false)

  const sendsBefore = cliCalls.filter((c) => c.includes('orchestration') && c.includes('send')).length
  const s2 = await activeWorker.request('doctor.consult', { symptom: 'worker stalled' })
  assert.equal(s2.ok, true)
  assert.equal(s2.alreadyDispatched, true)
  assert.equal(cliCalls.filter((c) => c.includes('orchestration') && c.includes('send')).length, sendsBefore)

  wallMs += 65 * 1000
  const s3 = await activeWorker.request('doctor.consult', { symptom: 'worker stalled' })
  assert.equal(s3.ok, true)
  assert.equal(s3.alreadyDispatched, false)
  assert.equal(cliCalls.filter((c) => c.includes('orchestration') && c.includes('send')).length, sendsBefore + 1)

  // 3. doctor.openConsultChat rejects option-injection / unsafe params and opens valid chats
  const callsBeforeOpen = cliCalls.length
  const badChat = await activeWorker.request('doctor.openConsultChat', { targetBot: 'coordinator', chatId: '--help' })
  assert.equal(badChat.ok, false)
  const badBot = await activeWorker.request('doctor.openConsultChat', { targetBot: '../evil', chatId: 'chat:orca_session_id:1234' })
  assert.equal(badBot.ok, false)
  assert.equal(cliCalls.length, callsBeforeOpen)

  const goodOpen = await activeWorker.request('doctor.openConsultChat', {
    targetBot: 'coordinator',
    chatId: 'chat:orca_session_id:1234',
  })
  assert.equal(goodOpen.ok, true)
  assert.ok(
    cliCalls.some(
      (c) =>
        c.includes('bot') &&
        c.includes('chats') &&
        c.includes('open') &&
        c.includes('chat:orca_session_id:1234') &&
        c.includes('--bot') &&
        c.includes('coordinator') &&
        c.includes('--focus'),
    ),
  )
})

test('group-chat-bloat findings preserve telemetry.groupChats and deduplicate consultations by stable findingId', async () => {
  const host = makeHost()
  const cliCalls: string[][] = []
  const groupFinding = {
    id: 'group-chat-bloat-grp00001-alpha-bot',
    dimension: 'home_chat_bloat',
    severity: 'error' as const,
    title: '群聊「测试群」成员会话膨胀 · 严重 1 席',
    evidence: 'session=bot-group-member-demo0001, items=3200, bytes=4300800 (阈值 3.50 MB), 请移出再加回刷新',
    fixable: false,
    fixAction: null,
    fixLabel: null,
    groupKey: 'group-chat-bloat-freeze-risk:group-chat-bloat-grp00001',
    groupBloat: {
      groupName: '测试群',
      scope: 'group',
      threadName: null,
      flaggedCount: 1,
      totalMembers: 5,
      errorCount: 1,
      warningCount: 0,
      firstKb: 187,
      projectedKb: 10650,
      members: [{
        botName: 'alpha-bot', agent: 'antigravity', sessionId: 'bot-group-member-demo0001',
        status: 'error', kb: 4200.0, items: 3200, blobKb: 1100.0, blobPct: 21, warnKb: 1500, errKb: 3500,
      }],
      automations: [],
    },
    copyCommands: [{ id: 'group-chat-bloat-grp00001:swap-list', label: '复制换群清单', text: '群「测试群」换群清单' }],
  }
  const snap = makeSnapshot({
    status: 'error',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 1, warningCount: 0, fixableCount: 0 },
    findings: [groupFinding],
    telemetry: {
      macHistory: [],
      memoryBuckets: [],
      botChats: [],
      groupChats: [
        {
          groupId: 'grp00001-demo',
          groupName: '测试群',
          botId: 'bot-1',
          botName: 'alpha-bot',
          agent: 'antigravity',
          sessionId: 'bot-group-member-demo0001',
          scope: 'group',
          threadName: null,
          items: 3200,
          kb: 4200.0,
          blobKb: 1100.0,
          warnKb: 1500,
          errKb: 3500,
          status: 'error',
        },
      ],
      automations: {
        enabledCount: 0,
        cronCount: 0,
        eventCount: 0,
        onceCount: 0,
        cronJobs: [],
        collidingMinutes: [],
      },
    },
  })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          orcaBin: '/tmp/fake_orca',
          runCli: async (args) => {
            cliCalls.push(args)
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(snap), stderr: '', exitCode: 2 }
            }
            return { stdout: JSON.stringify({ ok: true, result: { chatId: 'chat:group-bloat-1' } }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const res = await activeWorker.request('doctor.snapshot')
  assert.equal(res.summary.totalDimensions, 7)
  assert.equal(res.telemetry?.groupChats?.length, 1)
  assert.equal(res.telemetry?.groupChats?.[0]?.kb, 4200.0)
  // v1.9.1: the aggregated per-room groupBloat payload survives the worker pipeline untouched
  assert.equal(res.findings?.[0]?.groupBloat?.members?.[0]?.botName, 'alpha-bot')
  assert.equal(res.findings?.[0]?.groupBloat?.members?.[0]?.blobPct, 21)
  assert.equal(res.findings?.[0]?.copyCommands?.[0]?.label, '复制换群清单')

  const c1 = await activeWorker.request('doctor.consult', {
    symptom: groupFinding.title,
    findingId: groupFinding.id,
  })
  assert.equal(c1.ok, true)
  assert.equal(c1.alreadyDispatched, false)

  const sendsBefore = cliCalls.filter((c) => c.includes('orchestration') && c.includes('send')).length
  const c2 = await activeWorker.request('doctor.consult', {
    symptom: groupFinding.title,
    findingId: groupFinding.id,
  })
  assert.equal(c2.ok, true)
  assert.equal(c2.alreadyDispatched, true)
  assert.equal(cliCalls.filter((c) => c.includes('orchestration') && c.includes('send')).length, sendsBefore)
})

test('panel renders minimal smart group bloat card in default view and keeps full diagnostics inside details drawer', () => {
  const errUnsafeFinding = {
    id: 'group-chat-bloat-grp00001',
    dimension: 'home_chat_bloat',
    severity: 'error' as const,
    title: '群聊「测试群」成员会话膨胀 · 严重 1 席',
    evidence: '群聊「测试群」：alpha-bot（pi）严重 4.20 MB / 3200 条，工具占 70%。',
    fixable: true,
    fixAction: 'move_automation_runs_in:05a2b06d-5981-4d24-87e5-331ed2c950a4',
    fixLabel: '迁走群内定时',
    groupKey: 'group-chat-bloat-freeze-risk:group-chat-bloat-grp00001',
    groupTitle: 'Bot 群聊会话过大（别移出，会撑爆手机端）',
    summary: '测试群 · 严重 1 席',
    hint: '别移出单个 Bot：移出会冻结工具快照撑爆手机端首屏。',
    steps: ['群聊「测试群」：别移出超标成员（严重 1 席）'],
    metric: { currentKb: 4200, limitKb: 3500 },
    freezeCheck: { state: 'unsafe' as const, firstKb: 187, projectedKb: 10650 },
    groupBloat: {
      groupName: '测试群',
      scope: 'group' as const,
      threadName: null,
      flaggedCount: 1,
      totalMembers: 3,
      memberNames: ['alpha-bot', 'helper-a', 'helper-b'],
      errorCount: 1,
      warningCount: 0,
      firstKb: 187,
      projectedKb: 10650,
      members: [{
        botName: 'alpha-bot', agent: 'pi', sessionId: 'bot-group-member-demo0001',
        status: 'error' as const, kb: 4200, items: 3200, blobKb: 2900, blobPct: 70, warnKb: 800, errKb: 1800,
      }],
      automations: [{ id: '05a2b06d-5981-4d24-87e5-331ed2c950a4', shortId: '05a2b06d', name: '每日 09:05 早报' }],
    },
    copyCommands: [{ id: 'group-chat-bloat-grp00001:swap-list', label: '复制换群名单', text: '【测试群】新建群拉 3 人：alpha-bot、helper-a、helper-b' }],
  }
  const warnUnsafeFinding = {
    ...errUnsafeFinding,
    id: 'group-chat-bloat-grp00002',
    severity: 'warning' as const,
    title: '群聊「高频群」成员会话膨胀 · 偏高 2 席',
    summary: '高频群 · 偏高 2 席',
    groupKey: 'group-chat-bloat-freeze-risk:group-chat-bloat-grp00002',
    fixable: false,
    fixAction: null,
    fixLabel: null,
    metric: { currentKb: 1770, limitKb: 1500 },
    freezeCheck: { state: 'unsafe' as const, firstKb: 88, projectedKb: 6270 },
    groupBloat: {
      groupName: '高频群',
      scope: 'group' as const,
      threadName: null,
      flaggedCount: 2,
      totalMembers: 4,
      memberNames: ['delta-pi', 'gamma-bot', 'helper-c', 'helper-d'],
      errorCount: 0,
      warningCount: 2,
      firstKb: 88,
      projectedKb: 6270,
      members: [
        {
          botName: 'gamma-bot', agent: 'grok', sessionId: 'bot-group-member-demo0002',
          status: 'warning' as const, kb: 1768.4, items: 1157, blobKb: 1250.9, blobPct: 71, warnKb: 1500, errKb: 3500,
        },
        {
          botName: 'delta-pi', agent: 'pi', sessionId: 'bot-group-member-demo0003',
          status: 'warning' as const, kb: 1103.5, items: 697, blobKb: 303.6, blobPct: 28, warnKb: 800, errKb: 1800,
        },
      ],
      automations: [],
    },
    copyCommands: [{ id: 'group-chat-bloat-grp00002:swap-list', label: '复制换群名单', text: '【高频群】新建群拉 4 人：delta-pi、gamma-bot、helper-c、helper-d' }],
  }
  const snap = { ...makeSnapshot(), findings: [errUnsafeFinding, warnUnsafeFinding] }
  const { ctx, els } = renderDoctorPanel('zh-CN', snap as unknown as Record<string, unknown>)
  runInContext(`snapshot = ${JSON.stringify(snap)}; renderFindings(snapshot)`, ctx)
  const html = els.findingsBody.innerHTML
  const [surfaceHtml, drawerHtml] = html.split('<details class="gb-details-drawer"')
  assert.ok(surfaceHtml && drawerHtml)
  const surfaceText = surfaceHtml.replace(/<[^>]+>/g, ' ')
  // Default visible surface stays clean & plain-language: zero engineer jargon in main view
  assert.ok(surfaceText.includes('2 个群聊快撑爆手机端'))
  assert.ok(surfaceText.includes('别单独移出成员（会卡死手机端），建新群替换即可'))
  assert.ok(surfaceText.includes('需先迁 1 个定时，再换新群'))
  assert.ok(surfaceText.includes('2 席偏高，可直接换新群'))
  assert.ok(surfaceText.includes('全部忽略'))
  assert.ok(!surfaceText.includes('187 KB'))
  assert.ok(!surfaceText.includes('10.65 MB'))
  assert.ok(!surfaceText.includes('05a2b06d'))
  assert.ok(!surfaceText.includes('工具 70%'))
  assert.ok(!surfaceText.includes('grok'))
  assert.ok(!surfaceText.includes('antigravity'))
  // State A adaptive primary + lightweight secondary + details trigger (unified member-list wording)
  assert.ok(surfaceHtml.includes('一键迁定时并复制拉人名单'))
  assert.ok(surfaceHtml.includes('data-gb-move-copy="move_automation_runs_in:05a2b06d-5981-4d24-87e5-331ed2c950a4"'))
  assert.ok(surfaceHtml.includes('复制拉人名单'))
  assert.ok(surfaceHtml.includes('查看细节'))
  // Full technical evidence stays preserved inside collapsed details drawer
  assert.ok(drawerHtml.includes('4.20 / 1.80 MB'))
  assert.ok(drawerHtml.includes('工具 70%'))
  assert.ok(drawerHtml.includes('1.77 / 1.50 MB'))
  assert.ok(drawerHtml.includes('工具 71%'))
  assert.ok(drawerHtml.includes('1.10 MB / 800 KB'))
  assert.ok(drawerHtml.includes('工具 28%'))
  assert.ok(drawerHtml.includes('187 KB'))
  assert.ok(drawerHtml.includes('10.65 MB'))
  assert.ok(drawerHtml.includes('超上限 2.6×'))
  assert.ok(drawerHtml.includes('每日 09:05 早报'))
  assert.ok(drawerHtml.includes('05a2b06d'))
  assert.ok(drawerHtml.includes('0 群内定时'))
  assert.ok(drawerHtml.includes('复制拉人名单'))
  assert.ok(drawerHtml.includes('data-dismiss-ids="group-chat-bloat-grp00001"'))
  assert.ok(drawerHtml.includes('data-dismiss-ids="group-chat-bloat-grp00002"'))
  // Decimal-MB units only: no mixed MiB presentation
  assert.ok(!html.includes('4.1 MiB'))
  assert.ok(!html.includes('3.4 MiB'))
})

test('panel group bloat card switches cleanly between State A (multi-schedule batch) and State B (zero-schedule) and completes move-and-copy flow', async () => {
  const zeroOnly = {
    id: 'group-chat-bloat-zero0001',
    dimension: 'home_chat_bloat',
    severity: 'warning' as const,
    title: 'Group "Zero Room" member sessions too large · 1 high',
    evidence: 'Group "Zero Room": quiet-bot (grok) high 1.80 MB / 500 items, tools 44%.',
    fixable: false,
    fixAction: null,
    fixLabel: null,
    groupKey: 'group-chat-bloat-freeze-risk:group-chat-bloat-zero0001',
    groupTitle: 'Bot group sessions too large',
    summary: 'Zero Room · 1 high',
    hint: 'Do not remove a single bot.',
    steps: ['Create a new group'],
    metric: { currentKb: 1800, limitKb: 1500 },
    freezeCheck: { state: 'unsafe' as const, firstKb: 95, projectedKb: 5120 },
    groupBloat: {
      groupName: 'Zero Room',
      scope: 'group' as const,
      threadName: null,
      flaggedCount: 1,
      totalMembers: 3,
      memberNames: ['alpha', 'beta', 'quiet-bot'],
      errorCount: 0,
      warningCount: 1,
      firstKb: 95,
      projectedKb: 5120,
      members: [{
        botName: 'quiet-bot', agent: 'grok', sessionId: 'bot-group-member-zero0001',
        status: 'warning' as const, kb: 1800, items: 500, blobKb: 792, blobPct: 44, warnKb: 1500, errKb: 3500,
      }],
      automations: [],
    },
    copyCommands: [{ id: 'group-chat-bloat-zero0001:swap-list', label: 'Copy swap list', text: '[Zero Room] New group (3 bots): alpha, beta, quiet-bot' }],
  }
  // State B (0 schedules): primary is Copy member list, secondary is Hand off to Bot, zero schedule chatter
  const snapZero = { ...makeSnapshot(), findings: [zeroOnly] }
  const { ctx: ctxZ, els: elsZ } = renderDoctorPanel('en-US', snapZero as unknown as Record<string, unknown>)
  runInContext(`snapshot = ${JSON.stringify(snapZero)}; renderFindings(snapshot)`, ctxZ)
  const htmlZ = elsZ.findingsBody.innerHTML
  assert.ok(htmlZ.includes('data-gb-state="ready-to-swap"'))
  assert.ok(htmlZ.includes('Copy member list'))
  assert.ok(htmlZ.includes('Hand off to Bot'))
  assert.ok(!htmlZ.includes('Move schedules &amp; copy member list'))
  assert.ok(htmlZ.includes('[Zero Room] New group (3 bots): alpha, beta, quiet-bot'))

  // State A (>=2 schedules): primary uses batch move_group_automations action and transitions to State B on success
  const multiSched = {
    ...zeroOnly,
    id: 'group-chat-bloat-multi001',
    severity: 'error' as const,
    groupKey: 'group-chat-bloat-freeze-risk:group-chat-bloat-multi001',
    groupBloat: {
      ...zeroOnly.groupBloat,
      groupName: 'Busy Room',
      errorCount: 1,
      warningCount: 0,
      automations: [
        { id: '77cc31f0-aaaa-4d24-87e5-331ed2c950a4', shortId: '77cc31f0', name: 'Watch One' },
        { id: '99dd52e1-bbbb-4d24-87e5-331ed2c950a4', shortId: '99dd52e1', name: 'Watch Two' },
      ],
    },
  }
  const snapMulti = { ...makeSnapshot(), findings: [multiSched] }
  const snapAfterMove = {
    ...makeSnapshot(),
    findings: [{ ...multiSched, groupBloat: { ...multiSched.groupBloat, automations: [] } }],
  }
  const reqCalls: Array<{ method: string; input: unknown }> = []
  const copiedTexts: string[] = []
  let failNextFix = true
  const { ctx: ctxM, els: elsM } = renderDoctorPanel('zh-CN', snapMulti as unknown as Record<string, unknown>)
  ;(ctxM as Record<string, any>).orca.plugin = {
    on() {},
    request: async (method: string, input?: unknown) => {
      reqCalls.push({ method, input })
      if (method === 'doctor.fix') {
        if (failNextFix) {
          return { ok: false, action: (input as { action?: string })?.action, message: '迁移失败：网络超时', snapshot: snapMulti }
        }
        return { ok: true, action: (input as { action?: string })?.action, message: '已安全迁走 2 个群内定时', snapshot: snapAfterMove }
      }
      if (method === 'doctor.copyText') {
        copiedTexts.push(String((input as { text?: string })?.text || ''))
        return { ok: true }
      }
      return snapMulti
    },
  }
  runInContext(`snapshot = ${JSON.stringify(snapMulti)}; renderFindings(snapshot)`, ctxM)
  const htmlM = elsM.findingsBody.innerHTML
  assert.ok(htmlM.includes('data-gb-state="move-first"'))
  assert.ok(htmlM.includes('需先迁 2 个定时，再换新群'))
  assert.ok(htmlM.includes('data-gb-move-copy="move_group_automations:77cc31f0-aaaa-4d24-87e5-331ed2c950a4,99dd52e1-bbbb-4d24-87e5-331ed2c950a4"'))

  // Failure path: must NOT copy or claim success
  const cleanText = '【Busy Room】新建群拉 3 人：alpha、beta、quiet-bot'
  await runInContext(
    `doGroupBloatSmartMoveAndCopy('move_group_automations:77cc31f0-aaaa-4d24-87e5-331ed2c950a4,99dd52e1-bbbb-4d24-87e5-331ed2c950a4', ${JSON.stringify(cleanText)}, 2, 'group-chat-bloat-freeze-deck', null)`,
    ctxM,
  )
  assert.equal(copiedTexts.length, 0)
  assert.ok(elsM.findingsBody.innerHTML.includes('data-gb-state="move-first"'))
  assert.ok(elsM.findingsBody.innerHTML.includes('迁移失败：网络超时'))

  // Success path: moves schedules, copies clean roster, transitions card to State B
  failNextFix = false
  await runInContext(
    `doGroupBloatSmartMoveAndCopy('move_group_automations:77cc31f0-aaaa-4d24-87e5-331ed2c950a4,99dd52e1-bbbb-4d24-87e5-331ed2c950a4', ${JSON.stringify(cleanText)}, 2, 'group-chat-bloat-freeze-deck', null)`,
    ctxM,
  )
  assert.equal(reqCalls.filter((c) => c.method === 'doctor.fix').length, 2)
  assert.equal(copiedTexts[0], cleanText)
  assert.ok(elsM.findingsBody.innerHTML.includes('data-gb-state="ready-to-swap"'))
  assert.ok(elsM.findingsBody.innerHTML.includes('已安全迁走 2 个定时，拉人名单已复制'))
  assert.ok(elsM.findingsBody.innerHTML.includes('交给 Bot 跟进'))
})

test('worker allows batch move_group_automations strictly for IDs observed in current groupBloat findings', async () => {
  const a1 = '77cc31f0-aaaa-4d24-87e5-331ed2c950a4'
  const a2 = '99dd52e1-bbbb-4d24-87e5-331ed2c950a4'
  const rogue = 'ffffffff-cccc-4d24-87e5-331ed2c950a4'
  const findings = [{
    id: 'group-chat-bloat-grp00001',
    dimension: 'home_chat_bloat',
    severity: 'error' as const,
    title: '群聊「测试群」成员会话膨胀 · 严重 1 席',
    evidence: 'test',
    fixable: false,
    fixAction: null,
    fixLabel: null,
    groupBloat: {
      groupName: '测试群',
      scope: 'group' as const,
      threadName: null,
      flaggedCount: 1,
      totalMembers: 2,
      memberNames: ['alpha', 'beta'],
      errorCount: 1,
      warningCount: 0,
      members: [],
      automations: [
        { id: a1, shortId: '77cc31f0', name: 'Job 1' },
        { id: a2, shortId: '99dd52e1', name: 'Job 2' },
      ],
    },
  }]
  assert.equal(isAllowedGroupAutomationMoveAction(`move_group_automations:${a1},${a2}`, findings), true)
  assert.equal(isAllowedGroupAutomationMoveAction(`move_automation_runs_in:${a1}`, findings), true)
  assert.equal(isAllowedGroupAutomationMoveAction(`move_group_automations:${a1},${rogue}`, findings), false)
  assert.equal(isAllowedGroupAutomationMoveAction(`move_group_automations:${a1},${a1}`, findings), false)
  assert.equal(isAllowedGroupAutomationMoveAction('move_group_automations:not-a-uuid', findings), false)

  const host = makeHost()
  const cliCalls: string[][] = []
  const snap = makeSnapshot({ status: 'error', findings })
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          orcaBin: '/tmp/fake_orca',
          runCli: async (args) => {
            cliCalls.push(args)
            if (args.includes('audit')) return { stdout: JSON.stringify(snap), stderr: '', exitCode: 2 }
            return { stdout: JSON.stringify({ ok: true, action: `move_group_automations:${a1},${a2}`, message: 'Moved 2' }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )
  await activeWorker.request('doctor.snapshot')
  const blocked = await activeWorker.request('doctor.fix', { action: `move_group_automations:${a1},${rogue}` })
  assert.equal(blocked.ok, false)
  assert.equal(cliCalls.filter((c) => c.includes('fix')).length, 0)

  const okRes = await activeWorker.request('doctor.fix', { action: `move_group_automations:${a1},${a2}` })
  assert.equal(okRes.ok, true)
  assert.equal(cliCalls.filter((c) => c.includes('fix')).length, 1)
})

test('trend sampling throttles to 30 minutes, prunes old samples, and reports readiness after 6 hours', () => {
  const h = 3_600_000
  let samples = appendTrendSample([], { ts: 0, sessionMb: 200, rendererMb: 400 }).samples
  const throttled = appendTrendSample(samples, { ts: 10 * 60_000, sessionMb: 201, rendererMb: 401 })
  assert.equal(throttled.samples.length, 1)
  samples = appendTrendSample(samples, { ts: 2 * h, sessionMb: 220, rendererMb: 500 }).samples
  assert.equal(samples.length, 2)

  const early = computeTrend(samples, 2 * h)!
  assert.equal(early.ready, false)
  assert.equal(early.hoursCollected, 2)

  samples = appendTrendSample(samples, { ts: 24 * h, sessionMb: 425, rendererMb: 1806 }).samples
  const day = computeTrend(samples, 24 * h)!
  assert.equal(day.ready, true)
  assert.equal(day.windowHours, 24)
  assert.equal(day.sessionDeltaMb, 225)
  assert.equal(day.sessionPerDayMb, 225)
  assert.equal(day.rendererDeltaMb, 1406)

  const pruned = appendTrendSample(samples, { ts: 16 * 24 * h, sessionMb: 430, rendererMb: 600 }).samples
  assert.equal(pruned.length, 1)
})

test('trend early warnings are injected after 24h growth and keep summary counts consistent', async () => {
  const host = makeHost({ language: 'zh' })
  const h = 3_600_000
  let wallMs = 1796700000000
  let sessionDbMb = 220
  let rendererMb = 400

  const snapFor = () =>
    makeSnapshot({
      telemetry: {
        macHistory: [],
        memoryBuckets: [],
        botChats: [],
        automations: { enabledCount: 0, cronCount: 0, eventCount: 0, onceCount: 0, cronJobs: [], collidingMinutes: [] },
        orcaProcess: { mainMb: 600, rendererMb, otherMb: 500, totalMb: 600 + rendererMb + 500, cpuPct: 3 },
        optimizer: {
          score: 70,
          level: 'moderate',
          summary: '',
          actionableCount: 0,
          totalReclaimMb: 0,
          warnSettingsCount: 0,
          metrics: {
            totalTabs: 10,
            agentTabs: 8,
            busiestTabWorkspace: null,
            busiestTabCount: 0,
            sessionDbMb,
            sessionWalMb: 10,
            aiVaultDbMb: 40,
            mainMb: 600,
            rendererMb,
            idleRepoCount: 0,
            rotatedLogMb: 0,
            releasableWorkerCount: 0,
          },
          autoActions: [],
          settingChecks: [],
        },
      },
    })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          now: () => wallMs,
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(snapFor()), stderr: '', exitCode: 0 }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    {
      host,
      events: ['agent.status.changed', 'workspace.changed'],
      commands: ['show', 'scan', 'optimize', 'testAlert'],
    },
  )

  const first = await activeWorker.request('doctor.snapshot')
  assert.equal(first.telemetry?.trend?.ready, false)
  assert.equal(first.status, 'healthy')
  assert.ok(!first.findings.some((f) => f.id.startsWith('trend-')))

  wallMs += 24 * h
  sessionDbMb = 445
  rendererMb = 1806
  const second = await activeWorker.request('doctor.rescan')
  assert.equal(second.telemetry?.trend?.ready, true)
  assert.equal(second.telemetry?.trend?.sessionDeltaMb, 225)
  const ids = second.findings.map((f) => f.id)
  assert.ok(ids.includes('trend-session-db-growth'))
  assert.ok(ids.includes('trend-renderer-growth'))
  assert.equal(second.status, 'warning')
  assert.equal(second.summary.warningCount, 2)
  const sessionFinding = second.findings.find((f) => f.id === 'trend-session-db-growth')!
  assert.ok((sessionFinding.steps || []).length >= 2)
  assert.ok(sessionFinding.title.includes('+225 MiB'))
  const stored = host.data().storage['doctor.trendSamples'] as unknown[]
  assert.equal(stored.length, 2)
})

test('doctor.dismissFinding hides non-fixable findings, updates status bar, auto-reopens at 1.5x growth, and doctor.restoreDismissed restores them', async () => {
  const host = makeHost({ language: 'zh' })
  let currentKb = 1000
  const buildSnap = () =>
    makeSnapshot({
      status: 'warning',
      summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 1, fixableCount: 0 },
      dimensions: [
        { id: 'daemon_health', title: '守护进程', status: 'ok', summary: '正常', details: [] },
        { id: 'chat_health', title: '聊天', status: 'warning', summary: '偏高', details: [] },
        { id: 'automation_health', title: '调度', status: 'ok', summary: '正常', details: [] },
        { id: 'plugin_health', title: '插件', status: 'ok', summary: '正常', details: [] },
        { id: 'policy_health', title: '守则', status: 'ok', summary: '正常', details: [] },
        { id: 'permission_health', title: '权限', status: 'ok', summary: '正常', details: [] },
        { id: 'runtime_health', title: '散热', status: 'ok', summary: '正常', details: [] },
      ],
      findings: [
        {
          id: 'chat-bloat-bot',
          dimension: 'chat_health',
          severity: 'warning',
          title: 'Bot 主聊天体积偏高',
          evidence: `current=${currentKb}KB`,
          fixable: false,
          fixAction: null,
          fixLabel: null,
          metric: { currentKb, limitKb: 900 },
        },
      ],
    })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(buildSnap()), stderr: '', exitCode: 1 }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const initial = await activeWorker.request('doctor.snapshot')
  assert.equal(initial.status, 'warning')
  assert.equal(initial.findings.length, 1)

  const dismissed = await activeWorker.request('doctor.dismissFinding', { ids: ['chat-bloat-bot'] })
  assert.equal(dismissed.ok, true)
  assert.equal(dismissed.dismissedCount, 1)
  assert.equal(dismissed.snapshot?.status, 'healthy')
  assert.equal(dismissed.snapshot?.findings.length, 0)
  assert.equal(dismissed.snapshot?.summary.warningCount, 0)
  assert.equal(dismissed.snapshot?.summary.passedDimensions, 7)
  const sbClean = (host.callsOf('statusBar.update') as Array<{ tone: string; text: string }>).at(-1)!
  assert.equal(sbClean.tone, 'success')

  // Below 1.5x growth (1400 < 1500): stays dismissed on rescan
  currentKb = 1400
  const stillHidden = await activeWorker.request('doctor.rescan')
  assert.equal(stillHidden.findings.length, 0)
  assert.equal(stillHidden.dismissedCount, 1)

  // Reaches >= 1.5x growth (1500 >= 1000 * 1.5): automatically reopens
  currentKb = 1500
  const reopened = await activeWorker.request('doctor.rescan')
  assert.equal(reopened.findings.length, 1)
  assert.equal(reopened.dismissedCount, 0)
  assert.equal(reopened.status, 'warning')

  // Dismiss again and verify doctor.restoreDismissed brings it back
  await activeWorker.request('doctor.dismissFinding', { ids: ['chat-bloat-bot'] })
  const restored = await activeWorker.request('doctor.restoreDismissed')
  assert.equal(restored.ok, true)
  assert.equal(restored.dismissedCount, 0)
  assert.equal(restored.snapshot?.findings.length, 1)
  assert.equal(restored.snapshot?.status, 'warning')
})

test('doctor.dismissFinding supports trend warnings and rerun_automation findings while guarding batch fixes', async () => {
  const host = makeHost({ language: 'zh' })
  const snap = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 4, totalDimensions: 7, errorCount: 0, warningCount: 3, fixableCount: 2 },
    dimensions: [
      { id: 'runtime_watchdog', title: '守护', status: 'warning', summary: '会话库增长', details: [] },
      { id: 'home_chat_bloat', title: '聊天', status: 'ok', summary: '正常', details: [] },
      { id: 'automation_health', title: '调度', status: 'warning', summary: '失败与卡死', details: [] },
      { id: 'plugin_health', title: '插件', status: 'ok', summary: '正常', details: [] },
      { id: 'soul_and_group_hygiene', title: '守则', status: 'ok', summary: '正常', details: [] },
      { id: 'mcp_privilege_boundary', title: '权限', status: 'ok', summary: '正常', details: [] },
      { id: 'mac_vitals_and_orphans', title: '散热', status: 'ok', summary: '正常', details: [] },
    ],
    findings: [
      {
        id: 'trend-session-db-growth',
        dimension: 'runtime_watchdog',
        severity: 'warning',
        title: 'Orca 会话库增长过快',
        evidence: 'session=715 MiB',
        fixable: false,
        fixAction: null,
        fixLabel: null,
        metric: { currentKb: 715 * 1024, limitKb: 0 },
      },
      {
        id: 'auto-fail-11111111-5',
        dimension: 'automation_health',
        severity: 'warning',
        title: '自动化失败',
        evidence: 'exit 1',
        fixable: true,
        fixAction: 'rerun_automation:11111111-2222-4333-8444-555555555555',
        fixLabel: '重新运行',
      },
      {
        id: 'auto-stuck-22222222-run1',
        dimension: 'automation_health',
        severity: 'warning',
        title: '自动化悬空卡死',
        evidence: 'stuck',
        fixable: true,
        fixAction: 'cancel_stuck_automation_run:22222222-2222-4333-8444-555555555555:run-1',
        fixLabel: '取消停滞的运行',
      },
    ],
  })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(snap), stderr: '', exitCode: 1 }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  await activeWorker.request('doctor.snapshot')
  const res = await activeWorker.request('doctor.dismissFinding', {
    ids: ['trend-session-db-growth', 'auto-fail-11111111-5', 'auto-stuck-22222222-run1'],
  })
  assert.equal(res.ok, true)
  assert.equal(res.dismissedCount, 2)
  assert.deepEqual(
    res.snapshot?.findings.map((f) => f.id),
    ['auto-stuck-22222222-run1'],
  )
})

test('doctor.setSkin persists obsidian/carbon skin in storage and reflects in subsequent snapshots', async () => {
  const host = makeHost({ language: 'zh' })
  const snap = makeSnapshot()
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const initial = await activeWorker.request('doctor.snapshot')
  assert.equal(initial.skin, 'obsidian')

  const switched = await activeWorker.request('doctor.setSkin', { skin: 'carbon' })
  assert.equal(switched.skin, 'carbon')
  assert.equal(host.data().storage['doctor.skin'], 'carbon')

  const cached = await activeWorker.request('doctor.snapshot')
  assert.equal(cached.skin, 'carbon')

  const rescanned = await activeWorker.request('doctor.rescan')
  assert.equal(rescanned.skin, 'carbon')
})

test('audit snapshot keeps 3-layer token ledger fields', async () => {
  const host = makeHost()
  const snap = makeSnapshot({
    telemetry: {
      macHistory: [],
      memoryBuckets: [],
      botChats: [
        {
          name: 'coord-bot',
          agent: 'antigravity',
          items: 2,
          kb: 4,
          warnKb: 450,
          errKb: 900,
          status: 'ok',
          forkCount: 0,
          botId: 'coord-bot-id',
          launchModel: 'gemini-pro-orchestrator-neon',
          modelLabel: 'Orchestrator (Neon)',
          launchEffort: 'medium',
          activeModel: 'gemini-pro-orchestrator-neon',
          activeEffort: 'medium',
          turns24h: 4,
          contextTokens24h: 1200,
          peakContextTokens24h: 800,
          tokenReportKind: 'reported',
          mismatches: [],
        },
      ],
      automations: {
        enabledCount: 0,
        cronCount: 0,
        eventCount: 0,
        onceCount: 0,
        cronJobs: [],
        collidingMinutes: [],
      },
      tokenLedgerSummary: {
        windowHours: 24,
        totalBotTurns24h: 4,
        totalBotContextTokens24h: 1200,
        totalWorkerTurns24h: 1,
        totalWorkerContextTokens24h: 40,
        mismatchBotCount: 0,
        mismatchTotalCount: 0,
      },
      unassignedWorkers24h: [
        { provider: 'opencode', sessions24h: 1, turns24h: 1, contextTokens24h: 40, tokenReportKind: 'estimated' },
      ],
      providerPools: [{ provider: 'grok', planType: 'pro', weeklyUsedPct: 1.9, accountCount: 1, status: 'ok' }],
    },
  })
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async () => ({ stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }),
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )
  const res = await activeWorker.request('doctor.snapshot')
  assert.equal(res.telemetry?.botChats[0].modelLabel, 'Orchestrator (Neon)')
  assert.equal(res.telemetry?.botChats[0].tokenReportKind, 'reported')
  assert.equal(res.telemetry?.tokenLedgerSummary?.windowHours, 24)
  assert.equal(res.telemetry?.unassignedWorkers24h?.[0].provider, 'opencode')
  assert.equal(res.telemetry?.providerPools?.[0].provider, 'grok')
  assert.equal((res.telemetry?.providerPools?.[0] as { email?: string }).email, undefined)
})

function renderDoctorPanel(language: string, snap: Record<string, unknown>) {
  const panelPath = resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.js')
  const source = readFileSync(panelPath, 'utf8')
  const els: Record<string, HTMLElement> = {}
  const rootClasses = new Set<string>()
  const sandbox = {
    orca: {},
    els,
    document: {
      documentElement: {
        classList: {
          contains: (name: string) => rootClasses.has(name),
          toggle: (name: string, force?: boolean) => {
            const on = force === undefined ? !rootClasses.has(name) : Boolean(force)
            if (on) rootClasses.add(name)
            else rootClasses.delete(name)
            return on
          },
          add: (name: string) => { rootClasses.add(name) },
          remove: (name: string) => { rootClasses.delete(name) },
        },
        dataset: {},
        lang: '',
      },
      querySelectorAll: () => [],
      addEventListener() {},
      removeEventListener() {},
      visibilityState: 'visible',
    },
    navigator: { language },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    console,
    setInterval: () => 0,
    clearInterval() {},
    setTimeout() {},
    clearTimeout() {},
    HTMLDetailsElement: class HTMLDetailsElement {},
  }
  ;(sandbox as { globalThis?: unknown }).globalThis = sandbox
  const ctx = createContext(sandbox)
  const fixture = resolve(dirname(panelPath), '../tests/panel_dom.cjs')
  runInContext(readFileSync(fixture, 'utf8'), ctx, { filename: fixture })
  runInContext(source, ctx, { filename: panelPath })
  runInContext(`renderBotChatsChart(${JSON.stringify(snap)})`, ctx)
  return { els, ctx }
}

test('panel retains diagnostics and blocks both consultation forms and proposals before the bridge', async () => {
  const snap = makeSnapshot()
  const message = 'Local diagnostics only. Choose a subscription bot.'
  snap.vitals.workers.handoff = { targetBot: '', blockedReason: message }
  const { ctx, els } = renderDoctorPanel('en-US', { ...snap })
  const calls: string[] = []
  ctx.orca.plugin = { request: async (name: string) => { calls.push(name) } }
  runInContext(`snapshot = ${JSON.stringify(snap)}; renderConsultSection(snapshot); renderFindings(snapshot)`, ctx)
  const localReport = els.findingsBody.innerHTML
  await runInContext("doConsult('Check')", ctx)
  await runInContext("doConsult('Check', 'sample', {force: true})", ctx)
  await runInContext('doProposeBot()', ctx)
  assert.deepEqual(calls, [])
  assert.equal(els.feedbackBanner.textContent, message)
  assert.equal(els.botRouteNotice.textContent, message)
  assert.equal(els.proposeBotBtn.hidden, true)
  assert.equal(els.findingsBody.innerHTML, localReport)
  runInContext("snapshot.vitals.workers.handoff = { targetBot: 'lead-coordinator', blockedReason: '' }; renderConsultSection(snapshot)", ctx)
  assert.equal(els.botRouteNotice.hidden, true)
  assert.equal(els.proposeBotBtn.hidden, false)
  assert.ok(els.botStateMeta.textContent?.includes('lead-coordinator'))
})

test('panel preserves literal text and attribute boundaries for findings, banners and chart labels', () => {
  const label = 'A "quoted" <sample> & B'
  const snap = {
    ...makeSnapshot(),
    findings: [{ id: 'item', severity: 'error', title: label, evidence: label, copyCommands: [{ text: label }] }],
    telemetry: { automations: { cronCount: 1, cronJobs: [{ name: label, rrule: 'daily', minutes: [15] }] } },
  }
  const { ctx, els } = renderDoctorPanel('en-US', snap)
  runInContext(`snapshot = ${JSON.stringify(snap)}; renderFindings(snapshot); renderAutomationRuler(snapshot)`, ctx)
  runInContext(`showBanner('ok', ${JSON.stringify(label)}, ${JSON.stringify(label)})`, ctx)
  assert.equal(els.feedbackBanner.textContent, label + label)
  assert.ok(els.feedbackBanner.innerHTML.includes('<code class="banner-code">'))
  assert.ok(els.findingsBody.innerHTML.includes('data-copy-cmd="A &quot;quoted&quot; &lt;sample&gt; &amp; B"'))
  assert.ok(els.autoRulerWrap.textContent?.includes(label))
  assert.equal(runInContext("formatCronMoment({ hourly: true, hourSpec: 'hourly', minutes: [5] })", ctx), 'hourly :05')
  assert.equal(runInContext("formatCronMoment({ hourly: true, hourSpec: '2', minutes: [15] })", ctx), '2h :15')
  for (const el of [els.feedbackBanner, els.findingsBody, els.autoRulerWrap]) {
    assert.ok(el.innerHTML.includes('&lt;sample&gt;'))
    assert.ok(!el.innerHTML.includes('<sample>'))
  }
  runInContext("showBanner('ok', '')", ctx)
  assert.equal(els.feedbackBanner.innerHTML, '')
})

test('panel renders six-grade scale and localized daily peak beside monthly tokens', () => {
  const scale = ['SSS', 'SS', 'S', 'A', 'B', 'C'] as const
  const cases = [
    {
      monthlyTokens: 35_000_000_000, grade: 'SSS',
      zhVal: '350.0 亿/月', enVal: '35.0B/mo',
      zhTitle: 'SSS: ≥300亿/月', enTitle: 'SSS: ≥30B/mo',
      tier: { zh: 'SSS级 全时无人舰队 · 全球 Top <0.01%', en: 'SSS-Tier 24/7 Unattended Fleet · Global Top <0.01%' },
    },
    {
      monthlyTokens: 15_700_000_000, grade: 'SS',
      zhVal: '157.0 亿/月', enVal: '15.7B/mo',
      zhTitle: 'SS: 80–300亿/月', enTitle: 'SS: 8B–30B/mo',
      tier: { zh: 'SS级 自治舰队 · 全球 Top 0.01%–0.1%', en: 'SS-Tier Autonomous Fleet · Global Top 0.01%–0.1%' },
    },
    {
      monthlyTokens: 3_000_000_000, grade: 'S',
      zhVal: '30.0 亿/月', enVal: '3.0B/mo',
      zhTitle: 'S: 15–80亿/月', enTitle: 'S: 1.5B–8B/mo',
      tier: { zh: 'S级 多路并行编排 · 全球 Top 0.1%–1%', en: 'S-Tier Parallel Orchestrator · Global Top 0.1%–1%' },
    },
    {
      monthlyTokens: 600_000_000, grade: 'A',
      zhVal: '6.0 亿/月', enVal: '600.0M/mo',
      zhTitle: 'A: 3–15亿/月', enTitle: 'A: 300M–1.5B/mo',
      tier: { zh: 'A级 重度开发单兵 · 全球 Top 1%–5%', en: 'A-Tier Heavy Agentic Builder · Global Top 1%–5%' },
    },
    {
      monthlyTokens: 100_000_000, grade: 'B',
      zhVal: '1.0 亿/月', enVal: '100.0M/mo',
      zhTitle: 'B: 0.5–3亿/月', enTitle: 'B: 50M–300M/mo',
      tier: { zh: 'B级 日常编码主力 · 全球 Top 5%–25%', en: 'B-Tier Daily Coding Mainstay · Global Top 5%–25%' },
    },
    {
      monthlyTokens: 10_000_000, grade: 'C',
      zhVal: '1000.0 万/月', enVal: '10.0M/mo',
      zhTitle: 'C: &lt;0.5亿/月', enTitle: 'C: &lt;50M/mo',
      tier: { zh: 'C级 轻度对话辅助 · 全球常规 75%', en: 'C-Tier Light Chat & Assist · Global Mainstream 75%' },
    },
  ]
  for (const item of cases) {
    const snap = {
      ...makeSnapshot(),
      telemetry: {
        machineTokenUsage: {
          status: 'ok', partial: false, totalTokens: 1_000_000_000, outputTokens: 1,
          monthlyTokens: item.monthlyTokens, monthlyYi: item.monthlyTokens / 1e8, monthlyBillions: item.monthlyTokens / 1e9,
          peakDailyTokens: 125_000_000, peakDailyYi: 1.25, peakDailyBillions: 0.125,
          peakDailyDate: '2026-12-22', grade: item.grade, gradeScale: [...scale],
          tier: item.tier,
          activeSpanDays: 30, engines: [], note: { zh: 'note', en: 'note' },
        },
      },
    }
    const zhPanel = renderDoctorPanel('zh-CN', snap)
    runInContext(`snapshot = ${JSON.stringify(snap)}; renderMachineTokenUsage(snapshot)`, zhPanel.ctx)
    assert.ok(zhPanel.els.machineTokenMain.textContent?.includes(item.zhVal))
    assert.ok(zhPanel.els.machineTokenMain.textContent?.includes('高峰 1.3 亿/天'))
    assert.ok(zhPanel.els.machineTokenMain.innerHTML.includes('title="Peak date 2026-12-22"'))
    assert.equal(zhPanel.els.machineTokenBadgeStage.dataset.grade, item.grade)
    assert.ok(zhPanel.els.machineTokenBadgeStage.innerHTML.includes('class="rank-brush-svg"'))
    assert.equal(zhPanel.els.machineTokenBadgeStage.getAttribute('aria-label'), `${item.grade} · ${item.tier.zh}`)
    assert.equal(zhPanel.els.machineTokenTier.getAttribute('aria-label'), item.tier.zh)
    const zhExpectedTitle = item.tier.zh.split(' · ')[0].replace(new RegExp(`^${item.grade}级\\s*`), '')
    const zhExpectedPct = item.tier.zh.split(' · ')[1]
    assert.ok(zhPanel.els.machineTokenTier.innerHTML.includes(`<span class="rank-title">${zhExpectedTitle}</span>`))
    assert.ok(zhPanel.els.machineTokenTier.innerHTML.includes(`<span class="rank-pct">${zhExpectedPct.replaceAll('<', '&lt;')}</span>`))
    assert.ok(!zhPanel.els.machineTokenTier.textContent?.includes(`${item.grade}级`))
    assert.equal(zhPanel.els.machineTokenGradeScale.textContent, 'SSSSSSABC')
    assert.ok(zhPanel.els.machineTokenGradeScale.innerHTML.includes(`class="machine-token-grade is-active" title="${item.zhTitle}">${item.grade}</span>`))

    const enPanel = renderDoctorPanel('en-US', snap)
    runInContext(`snapshot = ${JSON.stringify(snap)}; renderMachineTokenUsage(snapshot)`, enPanel.ctx)
    assert.ok(enPanel.els.machineTokenMain.textContent?.includes(item.enVal))
    assert.equal(enPanel.els.machineTokenBadgeStage.dataset.grade, item.grade)
    assert.equal(enPanel.els.machineTokenBadgeStage.getAttribute('aria-label'), `${item.grade} · ${item.tier.en}`)
    assert.equal(enPanel.els.machineTokenTier.getAttribute('aria-label'), item.tier.en)
    const enExpectedTitle = item.tier.en.split(' · ')[0].replace(new RegExp(`^${item.grade}-Tier\\s*`), '')
    assert.ok(enPanel.els.machineTokenTier.innerHTML.includes(`<span class="rank-title">${enExpectedTitle.replaceAll('&', '&amp;')}</span>`))
    assert.ok(!enPanel.els.machineTokenTier.textContent?.includes(`${item.grade}-Tier`))
    assert.ok(enPanel.els.machineTokenGradeScale.innerHTML.includes(`class="machine-token-grade is-active" title="${item.enTitle}">${item.grade}</span>`))
  }
})

test('panel switches 3-layer tokens and chat size in both languages without pii', () => {
  const probeEmail = 'person' + '@' + 'example.com'
  const prose = 'PRIVATE_PROSE_SENTINEL_DO_NOT_RENDER'
  const bots = [
    {
      name: 'hot-bot',
      agent: 'antigravity',
      items: 4,
      kb: 12.5,
      payloadKb: 1,
      zstdKb: 8,
      textBlobKb: 1,
      warnKb: 450,
      errKb: 900,
      status: 'ok',
      forkCount: 0,
      botId: 'hot-bot-id',
      launchModel: 'gemini-pro-orchestrator-argon',
      modelLabel: 'Orchestrator (Argon)',
      launchEffort: 'high',
      activeModel: 'gemini-pro-orchestrator-argon',
      activeEffort: 'high',
      turns24h: 42,
      contextTokens24h: 1_840_000,
      peakContextTokens24h: 90_000,
      tokenReportKind: 'reported',
      journalText: prose,
      mismatches: [
        {
          id: 'deprecated_argon',
          severity: 'warning',
          layer: 'model',
          reason: 'Argon is retired; pin Neon instead',
          suggestedCommand: "orca bot set --bot 'hot-bot' --model gemini-pro-orchestrator-neon",
        },
      ],
    },
    {
      name: 'local-scout',
      agent: 'grok',
      items: 0,
      kb: 0,
      warnKb: 450,
      errKb: 900,
      status: 'ok',
      forkCount: 0,
      turns24h: 0,
      contextTokens24h: 0,
      tokenReportKind: 'idle',
      mismatches: [{ id: 'unlocked_model', severity: 'warning', layer: 'model', suggestedCommand: "orca bot set --bot 'local-scout' --model <pinned-model>" }],
    },
    {
      name: 'turns-bot',
      agent: 'opencode',
      items: 2,
      kb: 3,
      warnKb: 450,
      errKb: 900,
      status: 'ok',
      forkCount: 0,
      turns24h: 14,
      contextTokens24h: 0,
      tokenReportKind: 'turns_only',
      mismatches: [],
    },
    {
      name: 'quiet-bot',
      agent: 'kimi',
      items: 1,
      kb: 2,
      warnKb: 450,
      errKb: 900,
      status: 'ok',
      forkCount: 0,
      turns24h: 3,
      contextTokens24h: 9_000_000,
      tokenReportKind: 'reported',
      mismatches: [],
    },
    { name: 'filler-a', agent: 'kimi', items: 1, kb: 1, warnKb: 450, errKb: 900, status: 'ok', forkCount: 0, turns24h: 1, contextTokens24h: 0, tokenReportKind: 'reported', mismatches: [] },
    { name: 'filler-b', agent: 'kimi', items: 1, kb: 1, warnKb: 450, errKb: 900, status: 'ok', forkCount: 0, turns24h: 1, contextTokens24h: 0, tokenReportKind: 'reported', mismatches: [] },
    { name: 'filler-c', agent: 'kimi', items: 1, kb: 1, warnKb: 450, errKb: 900, status: 'ok', forkCount: 0, turns24h: 1, contextTokens24h: 0, tokenReportKind: 'reported', mismatches: [] },
  ]
  const snap = {
    vitals: { workers: { activeWorktreeCount: 2, botCount: bots.length } },
    telemetry: {
      botChats: bots,
      tokenLedgerSummary: {
        windowHours: 24,
        totalBotTurns24h: 62,
        totalBotContextTokens24h: 1_840_000,
        totalWorkerTurns24h: 4,
        totalWorkerContextTokens24h: 80_000,
        mismatchBotCount: 2,
        mismatchTotalCount: 2,
      },
      unassignedWorkers24h: [{ provider: 'pi', sessions24h: 1, turns24h: 4, contextTokens24h: 80_000, tokenReportKind: 'estimated' }],
      providerPools: [
        { provider: 'grok', planType: 'pro', weeklyUsedPct: 1.9, accountCount: 1, status: 'ok', email: probeEmail },
        { provider: probeEmail, weeklyUsedPct: 100 },
        { provider: 'deepseek', status: 'ok', balanceText: 'CNY 12.5', sessionUsedPct: null, weeklyUsedPct: null, monthlyUsedPct: null },
        { provider: 'ghost', status: 'unavailable', sessionUsedPct: null, weeklyUsedPct: null, monthlyUsedPct: null, accountCount: 0 },
      ],
    },
  }

  const en = renderDoctorPanel('en-US', snap)
  const layersHtml = en.els.botChatsList.innerHTML
  assert.equal(en.els.botViewLayersBtn.textContent, '3-Layer & Tokens')
  assert.equal(en.els.botViewSizeBtn.textContent, 'Chat Size')
  assert.equal(en.els.botViewLayersBtn.getAttribute('aria-selected'), 'true')
  assert.ok(en.els.botLedgerSummary.title.includes('24h cumulative per-turn context'))
  assert.ok(en.els.botLedgerSummary.innerHTML.includes('0 mismatches') === false)
  assert.ok(en.els.botLedgerSummary.innerHTML.includes('2 mismatches'))
  assert.ok(en.els.botPoolRow.innerHTML.includes('Grok 1.9%/w'))
  assert.ok(en.els.botPoolRow.innerHTML.includes('DeepSeek CNY 12.5'))
  assert.ok(!en.els.botPoolRow.innerHTML.includes('ghost'))
  assert.ok(en.els.botUnassignedFoot.textContent.includes('4 turns'))
  assert.ok(layersHtml.indexOf('data-bot-name="hot-bot"') < layersHtml.indexOf('data-bot-name="quiet-bot"'))
  assert.ok(layersHtml.includes('is-mismatch'))
  assert.ok(layersHtml.includes('badge-mismatch'))
  assert.ok(layersHtml.includes('42 turns · 1.84M tok'))
  assert.ok(layersHtml.includes('14 turns · tok N/A'))
  assert.ok(layersHtml.includes('0 turns · Idle'))
  assert.ok(layersHtml.includes('Argon is retired; pin Neon instead'))
  assert.ok(layersHtml.includes('Copy Fix'))
  assert.ok(layersHtml.includes("orca bot set --bot 'hot-bot' --model gemini-pro-orchestrator-neon"))
  assert.equal((layersHtml.match(/data-bot-name="/g) || []).length, 6)
  assert.ok(en.els.toggleAllBotsBtn.textContent.includes('Show all 7'))
  assert.ok(!layersHtml.includes(probeEmail))
  assert.ok(!layersHtml.includes(prose))
  assert.ok(!en.els.botPoolRow.innerHTML.includes(probeEmail))

  runInContext(`setBotSubview('size'); renderBotChatsChart(${JSON.stringify(snap)})`, en.ctx)
  const sizeHtml = en.els.botChatsList.innerHTML
  assert.equal(en.els.botViewSizeBtn.getAttribute('aria-selected'), 'true')
  assert.ok(sizeHtml.includes('bot-track'))
  assert.ok(sizeHtml.includes('12.5 KB'))
  assert.ok(!sizeHtml.includes('layer-badge'))
  assert.ok(!sizeHtml.includes('badge-mismatch'))
  assert.ok(!sizeHtml.includes(probeEmail))

  const zh = renderDoctorPanel('zh-CN', snap)
  assert.equal(zh.els.botViewLayersBtn.textContent, '三层 & Token')
  assert.equal(zh.els.botViewSizeBtn.textContent, '会话体积')
  assert.ok(zh.els.botChatsList.innerHTML.includes('复制调优命令'))
  assert.ok(zh.els.botChatsList.innerHTML.includes('Argon 已退出，建议改钉 Neon'))
  assert.ok(zh.els.botChatsList.innerHTML.includes('42 轮 · 1.84M tok'))
  assert.ok(zh.els.botLedgerSummary.innerHTML.includes('2 错配'))
  assert.ok(zh.els.botLedgerSummary.title.includes('累计每轮上下文'))
  assert.ok(zh.els.botUnassignedFoot.textContent.includes('独立子工作区 Workers'))
  assert.ok(!zh.els.botChatsList.innerHTML.includes(probeEmail))
  assert.ok(!zh.els.botChatsList.innerHTML.includes(prose))

  const css = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.css'), 'utf8')
  assert.ok(css.includes('html[data-skin="obsidian"]'))
  assert.ok(css.includes('html[data-skin="carbon"]'))
  assert.ok(css.includes('.bot-row.is-mismatch'))
  assert.ok(css.includes('var(--warn)'))
  assert.ok(css.includes('var(--err)'))
  assert.ok(css.includes('var(--ok)'))
})

function cssBlock(source: string, selector: string): string {
  const start = source.indexOf(`${selector} {`)
  if (start < 0) return ''
  const open = source.indexOf('{', start)
  const close = source.indexOf('}', open)
  return close > open ? source.slice(open + 1, close) : ''
}

test('layer layout keeps full bot names and shows model drift without pii', () => {
  const css = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.css'), 'utf8')
  assert.ok(cssBlock(css, '.bot-ident').includes('flex: 1'))
  assert.ok(cssBlock(css, '.bot-metric').includes('flex: none'))
  assert.ok(!css.includes('.bot-row.is-layer .bot-name'))
  assert.ok(!css.includes('max-width: 46%'))
  const badgeWidth = Number((cssBlock(css, '.layer-badge').match(/max-width:\s*(\d+)px/) || [])[1])
  assert.ok(badgeWidth >= 160)
  const driftWidth = Number((cssBlock(css, '.layer-badge.is-drift-badge').match(/max-width:\s*(\d+)px/) || [])[1])
  assert.ok(driftWidth >= 240)

  const probeEmail = 'person' + '@' + 'example.com'
  const snap = {
    vitals: { workers: { activeWorktreeCount: 1, botCount: 1 } },
    telemetry: {
      botChats: [
        {
          name: 'review-guard',
          agent: 'claude',
          items: 2,
          kb: 4,
          warnKb: 450,
          errKb: 900,
          status: 'ok',
          forkCount: 0,
          launchModel: 'gemini-pro-orchestrator',
          modelLabel: 'Orchestrator (Carbon)',
          launchEffort: 'high',
          activeModel: 'deepseek-v4.1-flash',
          activeEffort: 'max',
          turns24h: 4,
          contextTokens24h: 1200,
          tokenReportKind: 'reported',
          journalText: probeEmail,
          mismatches: [
            {
              id: 'home_model_drift',
              severity: 'warning',
              layer: 'drift',
              suggestedCommand: "orca bot set --bot 'review-guard' --model gemini-pro-orchestrator",
            },
            {
              id: 'extreme_effort_overkill',
              severity: 'warning',
              layer: 'effort',
              suggestedCommand: "orca bot set --bot 'review-guard' --effort medium",
            },
          ],
        },
      ],
      tokenLedgerSummary: {
        windowHours: 24,
        totalBotTurns24h: 4,
        totalBotContextTokens24h: 1200,
        totalWorkerTurns24h: 0,
        totalWorkerContextTokens24h: 0,
        mismatchBotCount: 1,
        mismatchTotalCount: 2,
      },
    },
  }
  const en = renderDoctorPanel('en-US', snap)
  const html = en.els.botChatsList.innerHTML
  assert.ok(html.includes('review-guard'))
  assert.ok(html.includes('Orchestrator (Carbon)'))
  assert.ok(html.includes('deepseek-v4.1-flash'))
  assert.ok(html.includes('Orchestrator (Carbon) -&gt; deepseek-v4.1-flash'))
  assert.ok(html.includes('is-drift-badge'))
  assert.ok(html.includes('high -&gt; max'))
  assert.ok(!html.includes(probeEmail))
  assert.ok(!html.includes('/Users/'))
})

test('open_clean_tab work-tab bloat finding stays out of batch heal, supports dismiss/reopen, and renders dual buttons', async () => {
  const host = makeHost({ language: 'zh' })
  const executedActions: string[] = []
  let currentKb = 50 * 1024
  const buildSnap = () =>
    makeSnapshot({
      status: 'warning',
      summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 1, fixableCount: 1 },
      dimensions: [
        { id: 'runtime_watchdog', title: '守护', status: 'ok', summary: '正常', details: [] },
        { id: 'home_chat_bloat', title: '聊天', status: 'warning', summary: '工作页体积偏高', details: [] },
        { id: 'automation_health', title: '调度', status: 'ok', summary: '正常', details: [] },
        { id: 'plugin_health', title: '插件', status: 'ok', summary: '正常', details: [] },
        { id: 'soul_and_group_hygiene', title: '守则', status: 'ok', summary: '正常', details: [] },
        { id: 'mcp_privilege_boundary', title: '权限', status: 'ok', summary: '正常', details: [] },
        { id: 'mac_vitals_and_orphans', title: '散热', status: 'ok', summary: '正常', details: [] },
      ],
      findings: [
        {
          id: 'work-tab-bloat-abc12345',
          dimension: 'home_chat_bloat',
          severity: 'warning',
          title: 'Demo Tab 上下文与媒体库体积偏高 (50.0 MiB)',
          hint: '先复制交接词在原页保存 HANDOFF.md，再点按钮按相同配置新建对话并关闭旧页',
          evidence: 'session=abc12345, effective=50.0 MiB',
          fixable: true,
          fixAction: 'open_clean_tab:abc12345-6789-0000-1111-222233334444',
          fixLabel: '按相同配置新建对话',
          copyCommands: [
            {
              id: 'copy-handoff-md',
              label: '复制交接提示 (HANDOFF.md)',
              text: 'Save HANDOFF.md',
            },
          ],
          metric: { currentKb, limitKb: 40960 },
        },
      ],
    })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(buildSnap()), stderr: '', exitCode: 1 }
            }
            if (args.includes('fix')) {
              const idx = args.indexOf('--action')
              if (idx >= 0 && args[idx + 1]) executedActions.push(args[idx + 1]!)
              return { stdout: JSON.stringify({ ok: true, action: args[idx + 1], message: 'ok' }), stderr: '', exitCode: 0 }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const snap = await activeWorker.request('doctor.snapshot')
  const zh = renderDoctorPanel('zh-CN', { ...snap })
  runInContext(`renderFindings(${JSON.stringify(snap)})`, zh.ctx)
  assert.equal(zh.els.findingsBody.innerHTML.includes('一键自愈'), false)
  assert.ok(zh.els.findingsBody.innerHTML.includes('tri-quick-actions'))
  assert.ok(zh.els.findingsBody.innerHTML.includes('按相同配置新建对话'))
  assert.ok(zh.els.findingsBody.innerHTML.includes('复制交接提示 (HANDOFF.md)'))

  const staleAction = await activeWorker.request('doctor.fix', { action: 'open_clean_tab:closed-session' })
  assert.equal(staleAction.ok, false)
  assert.equal(executedActions.length, 0)

  const dismissed = await activeWorker.request('doctor.dismissFinding', { ids: ['work-tab-bloat-abc12345'] })
  assert.equal(dismissed.dismissedCount, 1)
  assert.equal(dismissed.snapshot?.findings.length, 0)

  currentKb = 75 * 1024
  const reopened = await activeWorker.request('doctor.rescan')
  assert.equal(reopened.dismissedCount, 0)
  assert.equal(reopened.findings.length, 1)
  assert.equal(executedActions.length, 0)
})

test('explicit work-tab actions cannot cross the optimizer or whitespace aliases', async () => {
  const actions: string[] = []
  activeWorker = await mountWorker({
    default: (orca) => avvia(orca, {
      cliScriptPath: '/tmp/fixture.py',
      runCli: async (args) => {
        if (args.includes('audit')) return { stdout: JSON.stringify(makeSnapshot()), stderr: '', exitCode: 0 }
        if (args.includes('fix')) actions.push(args[args.indexOf('--action') + 1]!)
        return { stdout: '{"ok":true}', stderr: '', exitCode: 0 }
      },
    }),
    deactivate,
  }, { host: makeHost(), events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] })
  await activeWorker.request('doctor.snapshot')
  const bypass = await activeWorker.request('doctor.optimize', { action: 'open_clean_tab:closed-session' })
  const alias = await activeWorker.request('doctor.fix', { action: 'open_clean_tab :closed-session' })
  assert.equal(bypass.ok, false)
  assert.equal(alias.ok, false)
  assert.equal(actions.length, 0)
})

test('dismissals cannot hide incomplete scans or escalation from 79 to 80 MiB', () => {
  const id = 'work-tab-bloat-fixture'
  const warning = { id: 'work-tab-scan-incomplete', dimension: 'home_chat_bloat', title: 'Incomplete',
    evidence: '', severity: 'warning' as const, fixable: false, fixAction: null, fixLabel: null }
  const critical = { ...warning, id, severity: 'error' as const, fixable: true,
    fixAction: 'open_clean_tab:fixture', metric: { currentKb: 81920, limitKb: 81920 } }
  const snap = makeSnapshot({ status: 'error', findings: [critical, warning] })
  const view = applyDismissedFindings(snap, {
    [id]: { dismissedAt: 1, metricKb: 79 * 1024 },
    [warning.id]: { dismissedAt: 1 },
  })
  assert.equal(view.findings.length, 2)
  assert.equal(view.status, 'error')
})

test('work-tab handoff escapes markup and keeps the two actions distinct on a critical card', () => {
  const untrusted = '"><img src=x onerror="fixture">'
  const card = { id: 'work-tab-bloat-fixture', dimension: 'home_chat_bloat', severity: 'error' as const,
    title: untrusted, evidence: untrusted, fixable: true, fixLabel: 'Open Clean Tab',
    fixAction: 'open_clean_tab:fixture', copyCommands: [{ id: 'copy-handoff-md', label: 'Copy', text: untrusted }] }
  const snap = makeSnapshot({ findings: [card] })
  const panel = renderDoctorPanel('en-US', { ...snap })
  runInContext(`renderFindings(${JSON.stringify(snap)})`, panel.ctx)
  const html = panel.els.findingsBody.innerHTML
  assert.equal(html.includes('<img'), false)
  assert.ok(html.includes('&quot;&gt;&lt;img'))
  assert.equal(html.split('data-fix="open_clean_tab:fixture"').length, 2)
  assert.equal(html.split('data-copy-cmd=').length, 2)
})

test('external terminals and old cleanup previews are never batched', () => {
  const card = { id: 'external-worker-stuck-test', dimension: 'runtime_watchdog', severity: 'warning' as const,
    title: 'External', evidence: 'fixture', fixable: true, fixLabel: 'Verify',
    fixAction: 'stop_external_worker:ctx_aaaa:term_aaaa' }
  const base = makeSnapshot({ findings: [card] })
  const snap = { ...base, telemetry: { ...base.telemetry, optimizer: {
    autoActions: [{ action: 'run_workspace_cleanup:auto', title: 'Stale preview' }],
    manualActions: [{ message: 'Skipped <preview>' }],
  } } }
  const panel = renderDoctorPanel('en-US', { ...base })
  const state = JSON.stringify(snap)
  assert.equal(runInContext(`triageFindings(${state}).autoItems.length`, panel.ctx), 0)
  runInContext(`renderFindings(${state}); renderOptimizerSettings(${state})`, panel.ctx)
  assert.ok(panel.els.findingsBody.innerHTML.includes('data-fix="stop_external_worker:ctx_aaaa:term_aaaa"'))
  assert.ok(panel.els.optimizerSettingsList.innerHTML.includes('Skipped &lt;preview&gt;'))
})

test('consultation fields cannot add Markdown or lines to subject and body', async () => {
  const raw = '[more](https://example.invalid)\r\n# next\u2028`code`<img>\u202e'
  const item = { id: 'id' + raw, dimension: 'runtime_watchdog', severity: 'warning' as const,
    title: 'Finding' + raw, evidence: '', fixable: false, fixAction: null, fixLabel: null }
  let body = ''
  let subject = ''
  activeWorker = await mountWorker({
    default: (orca) => avvia(orca, {
      cliScriptPath: '/tmp/fixture.py',
      runCli: async (args, _timeout, stdinText) => {
        if (args.includes('audit')) return { stdout: JSON.stringify(makeSnapshot({ findings: [item] })), stderr: '', exitCode: 0 }
        if (args.includes('send')) {
          body = stdinText ?? ''
          subject = args[args.indexOf('--subject') + 1]!
        }
        return { stdout: '{"ok":true}', stderr: '', exitCode: 0 }
      },
    }),
    deactivate,
  }, { host: makeHost(), events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] })
  await activeWorker.request('doctor.snapshot')
  const request = { symptom: 'Symptom' + raw, findingId: item.id }
  assert.equal((await activeWorker.request('doctor.consult', request)).ok, true)
  assert.ok(subject.includes('Symptom') && body.includes('Finding') && body.includes('Symptom'))
  assert.equal(body.split('\n').length, 5)
  assert.equal(subject.includes('\n'), false)
  for (const value of [subject, body]) {
    assert.equal(/\]\(|https:|<img>|`code`|[\r\u2028\u202e]/.test(value), false)
  }
  assert.equal((await activeWorker.request('doctor.consult', request)).alreadyDispatched, true)
})

test('dismissing the only bloat warning still shows the incomplete scan in the panel', () => {
  const snap = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 1, fixableCount: 0 },
    dimensions: [{ id: 'home_chat_bloat', title: 'Chats', status: 'warning', details: [],
      homeChatScan: 'incomplete', homeChatScanReason: 'missing_live_work', summary: 'Missing <live_work>' }],
    findings: [{ id: 'chat-bloat-test', dimension: 'home_chat_bloat', title: 'Large',
      evidence: '', severity: 'warning', fixable: false, fixAction: null, fixLabel: null }],
  })
  const view = applyDismissedFindings(snap, { 'chat-bloat-test': { dismissedAt: 1 } })
  assert.equal(view.status, 'warning')
  assert.equal(view.summary.passedDimensions, 6)
  assert.equal(view.dimensions[0].status, 'warning')
  assert.equal(view.dimensions[0].homeChatScanReason, 'missing_live_work')
  const panel = renderDoctorPanel('en-US', { ...view })
  runInContext(`renderFindings(${JSON.stringify(view)})`, panel.ctx)
  assert.ok(panel.els.findingsBody.innerHTML.includes('Missing &lt;live_work&gt;'))
  assert.ok(!panel.els.findingsBody.innerHTML.includes('nominal-ribbon'))
})

const auditTime = 1796654000000
const autoId = '11111111-2222-4333-8444-555555555555'
const shortFail = 'auto-fail-11111111-5'
const fullFail = `auto-fail-${autoId}-5`
const failCard = {
  id: fullFail, legacyId: shortFail, dimension: 'automation_health', title: 'Failed',
  severity: 'warning' as const, evidence: '', fixable: true, fixLabel: 'Retry', fixAction: `rerun_automation:${autoId}`,
}

function previousConsult(id: string, age = 1000) {
  return { key: `finding:${id}`, findingId: id, dispatchedAt: auditTime - age, targetBot: 'coordinator',
    subject: 'Original', chatId: 'chat:fixture' }
}

async function mountLedger(findings: DoctorSnapshot['findings'], storage: Parameters<typeof mockHost>[0] = {}) {
  const host = mockHost({ results: { 'statusBar.update': { ok: true } }, ...storage })
  let sends = 0
  activeWorker = await mountWorker({
    default: (orca) => avvia(orca, {
      cliScriptPath: '/tmp/fixture.py', orcaBin: '/tmp/fake_orca', now: () => auditTime,
      runCli: async (args) => {
        if (args.includes('audit')) return { stdout: JSON.stringify(makeSnapshot({ findings })), stderr: '', exitCode: 1 }
        if (args.includes('send')) sends++
        return { stdout: '{"ok":true}', stderr: '', exitCode: 0 }
      },
    }),
    deactivate,
  }, { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] })
  const snap = await activeWorker.request('doctor.snapshot')
  return { host, worker: activeWorker, snap, sends: () => sends }
}

test('legacy dismissals and consultations migrate once before pruning and retain their metadata', async () => {
  const old = previousConsult(shortFail)
  const older = previousConsult(fullFail, 2000)
  const dismissal = { dismissedAt: auditTime - 1000, metricKb: 345 }
  const { host, worker, snap, sends } = await mountLedger([failCard], { storage: {
    'doctor.dismissedFindings': { [shortFail]: dismissal },
    'doctor.consultRecords': { [older.key]: older, [old.key]: old },
  } })
  assert.equal(snap.dismissedCount, 1)
  assert.deepEqual(host.data().storage['doctor.dismissedFindings'], { [fullFail]: dismissal })
  const expected = { [`finding:${fullFail}`]: previousConsult(fullFail) }
  assert.deepEqual(host.data().storage['doctor.consultRecords'], expected)
  for (const findingId of [shortFail, fullFail]) {
    const reply = await worker.request('doctor.consult', { findingId, symptom: 'Failed' })
    assert.equal(reply.findingId, fullFail)
    assert.equal(reply.alreadyDispatched, true)
    assert.equal(reply.chatId, old.chatId)
  }
  const fresh = await worker.request('doctor.rescan')
  assert.equal(fresh.consultedFindings?.[fullFail]?.subject, 'Original')
  assert.deepEqual(host.data().storage['doctor.consultRecords'], expected)
  assert.equal(sends(), 0)
})

test('full records work with a short-ID snapshot and new requests persist canonical keys', async () => {
  const { host, worker, snap, sends } = await mountLedger([{ ...failCard, id: shortFail, legacyId: undefined }], {
    storage: { 'doctor.dismissedFindings': { [fullFail]: { dismissedAt: 1 } },
      'doctor.consultRecords': { [`finding:${fullFail}`]: previousConsult(fullFail) } },
  })
  assert.equal(snap.dismissedCount, 1)
  const restored = await worker.request('doctor.restoreDismissed')
  assert.equal(restored.snapshot?.findings[0].id, fullFail)
  assert.equal((await worker.request('doctor.consult', { findingId: shortFail, symptom: 'Failed' })).alreadyDispatched, true)
  assert.equal(sends(), 0)
  assert.equal((await worker.request('doctor.dismissFinding', { id: shortFail })).dismissedCount, 1)
  assert.deepEqual(host.data().storage['doctor.dismissedFindings'], { [fullFail]: { dismissedAt: auditTime } })
  assert.equal((await worker.request('doctor.consult', { findingId: shortFail, symptom: 'Failed', force: true })).ok, true)
  assert.equal(sends(), 1)
  assert.deepEqual(Object.keys(host.data().storage['doctor.consultRecords'] as object), [`finding:${fullFail}`])
})

test('ambiguous aliases cannot hide cards, route even forced consultations or revive after a collision', async () => {
  const otherId = autoId.slice(0, -1) + '6'
  const other = { ...failCard, id: `auto-fail-${otherId}-5`, fixAction: `rerun_automation:${otherId}` }
  const rows = [failCard, other]
  const { worker, snap, sends } = await mountLedger(rows, { storage: {
    'doctor.dismissedFindings': { [shortFail]: { dismissedAt: 1 } },
    'doctor.consultRecords': { [`finding:${shortFail}`]: previousConsult(shortFail) },
  } })
  assert.equal(snap.findings.length, 2)
  assert.deepEqual(snap.consultedFindings, {})
  assert.equal((await worker.request('doctor.dismissFinding', { id: shortFail })).ok, false)
  assert.equal((await worker.request('doctor.consult', { findingId: shortFail, symptom: 'Failed', force: true })).ok, false)
  assert.equal(sends(), 0)
  const exact = await worker.request('doctor.dismissFinding', { id: fullFail })
  assert.deepEqual(exact.snapshot?.findings.map((f) => f.id), [other.id])
  rows.shift()
  const next = await worker.request('doctor.rescan')
  assert.equal(next.dismissedCount, 0)
  assert.deepEqual(next.consultedFindings, {})
})

test('an inventory collision suppresses legacy aliases even with just one visible warning', async () => {
  const { worker, snap } = await mountLedger([{ ...failCard, legacyIdAmbiguous: true }], { storage: {
    'doctor.dismissedFindings': { [shortFail]: { dismissedAt: 1 } },
  } })
  assert.equal(snap.dismissedCount, 0)
  assert.equal((await worker.request('doctor.consult', { findingId: shortFail, symptom: 'Fail' })).ok, false)
  assert.equal((await worker.request('doctor.consult', { findingId: 'auto-fail-11111111-6', symptom: 'Fail' })).ok, false)
})

test('dispatch aliases share the in-flight lock and keep long terminal handles intact', async () => {
  const did = 'ctx_' + 'a'.repeat(64)
  const terminal = 'term_' + 'b'.repeat(80)
  const id = `external-worker-stuck-${did}:${terminal}`
  const legacyId = `external-worker-stuck-${did.slice(0, 12)}`
  const { worker, host, sends } = await mountLedger([{ ...failCard, id: legacyId, legacyId: undefined,
    fixAction: `stop_external_worker:${did}:${terminal}` }])
  const results = await Promise.all([legacyId, id].map((findingId) =>
    worker.request('doctor.consult', { findingId, symptom: 'Stuck' })))
  assert.equal(sends(), 1)
  assert.equal(results.filter((r) => r.alreadyDispatched).length, 1)
  assert.deepEqual(Object.keys(host.data().storage['doctor.consultRecords'] as object), [`finding:${id}`])
  assert.equal((await worker.request('doctor.dismissFinding', { id: legacyId })).dismissedCount, 1)
  assert.deepEqual(Object.keys(host.data().storage['doctor.dismissedFindings'] as object), [id])
})

test('a legacy prefix without a full action target cannot authorize a dismissal or consultation', async () => {
  const { worker, snap, sends } = await mountLedger([{ ...failCard, id: shortFail, legacyId: undefined,
    fixAction: null, fixable: false }], { storage: { 'doctor.dismissedFindings': { [shortFail]: { dismissedAt: 1 } } } })
  assert.equal(snap.dismissedCount, 0)
  assert.equal((await worker.request('doctor.dismissFinding', { id: shortFail })).ok, false)
  assert.equal((await worker.request('doctor.consult', { findingId: shortFail, symptom: 'Failed' })).ok, false)
  assert.equal(sends(), 0)
})

test('stuck runs, duplicate triggers and one-shot watches retain distinct consultation keys', async () => {
  const pairs = [
    ['auto-stuck', 'cancel_stuck_automation_run', '-run_1234', '-run_123456789', ':run_123456789'],
    ['auto-dup-on', 'dedupe_automation_triggers', '', '', ''],
    ['auto-once-no-by', 'add_once_deadline', '', '', ''],
  ].map(([kind, action, shortEnd, fullEnd, arg]) => ({
    id: `${kind}-${autoId}${fullEnd}`, old: `${kind}-11111111${shortEnd}`, action: `${action}:${autoId}${arg}`,
  }))
  const { worker, snap, sends } = await mountLedger(pairs.map((p) => ({
    ...failCard, id: p.old, legacyId: undefined, fixAction: p.action,
  })), { storage: { 'doctor.consultRecords': Object.fromEntries(pairs.map(({ old }) => [
    `finding:${old}`, { targetBot: 'coordinator', subject: old, dispatchedAt: auditTime - 100 },
  ])) } })
  for (const { id, old } of pairs) {
    assert.equal(snap.consultedFindings?.[id]?.subject, old)
    assert.equal((await worker.request('doctor.consult', { findingId: old, symptom: 'Help' })).alreadyDispatched, true)
  }
  assert.equal(sends(), 0)
})

test('old snapshots detect shared automation prefixes across different run numbers', async () => {
  const otherId = autoId.slice(0, -1) + '6'
  const { worker, snap } = await mountLedger([
    { ...failCard, id: shortFail, legacyId: undefined },
    { ...failCard, id: 'auto-fail-11111111-9', legacyId: undefined, fixAction: `rerun_automation:${otherId}` },
  ], { storage: { 'doctor.dismissedFindings': { [shortFail]: { dismissedAt: 1 } } } })
  assert.equal(snap.dismissedCount, 0)
  assert.equal((await worker.request('doctor.dismissFinding', { id: shortFail })).ok, false)
  assert.equal((await worker.request('doctor.dismissFinding', { id: fullFail })).dismissedCount, 1)
})

test('a partial scan without findings names the problem in the status bar', async () => {
  const host = makeHost({ language: 'en' })
  const reason = 'Scan incomplete. Missing journal_items.live_work.'
  const snap = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 0, fixableCount: 0 },
    dimensions: [{ id: 'home_chat_bloat', title: 'Chats', status: 'warning', details: [],
      homeChatScan: 'incomplete', homeChatScanReason: 'missing_live_work', summary: reason }],
  })
  activeWorker = await mountWorker({
    default: (orca) => avvia(orca, {
      cliScriptPath: '/tmp/fixture.py', orcaBin: '/tmp/fake_orca',
      runCli: async () => ({ stdout: JSON.stringify(snap), stderr: '', exitCode: 1 }),
    }),
    deactivate,
  }, { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] })
  await activeWorker.request('doctor.snapshot')
  const calls = host.callsOf('statusBar.update') as Array<{ tone: string; text: string; tooltip: string }>
  const bar = calls.at(-1)!
  assert.equal(bar.tone, 'warning')
  assert.equal(bar.text, 'Doctor incomplete')
  assert.equal(bar.tooltip, reason)
})

test('open_clean_tab persists rotated state, immediately dismisses card across rescans, reopens on >=8 MiB growth or escalation, and restores cleanly', async () => {
  const host = makeHost({ language: 'zh' })
  const sid = 'sid-work-tab-demo-0001'
  const fid = 'work-tab-bloat-demo0001'
  const action = `open_clean_tab:${sid}`
  let currentKb = Math.round(87.3 * 1024)
  let severity: 'error' | 'warning' = 'error'
  let limitKb = 80 * 1024
  let shouldFailLaunch = true

  const buildSnap = () =>
    makeSnapshot({
      status: severity,
      summary: {
        passedDimensions: 6,
        totalDimensions: 7,
        errorCount: severity === 'error' ? 1 : 0,
        warningCount: severity === 'warning' ? 1 : 0,
        fixableCount: 1,
      },
      dimensions: [
        { id: 'runtime_watchdog', title: '守护', status: 'ok', summary: '正常', details: [] },
        { id: 'home_chat_bloat', title: '聊天', status: severity, summary: '工作页膨胀', details: [] },
        { id: 'automation_health', title: '调度', status: 'ok', summary: '正常', details: [] },
        { id: 'plugin_health', title: '插件', status: 'ok', summary: '正常', details: [] },
        { id: 'soul_and_group_hygiene', title: '守则', status: 'ok', summary: '正常', details: [] },
        { id: 'mcp_privilege_boundary', title: '权限', status: 'ok', summary: '正常', details: [] },
        { id: 'mac_vitals_and_orphans', title: '散热', status: 'ok', summary: '正常', details: [] },
      ],
      findings: [
        {
          id: fid,
          dimension: 'home_chat_bloat',
          severity,
          title: `demo 支线 #${sid.slice(0, 8)} 上下文与媒体库严重膨胀 (${(currentKb / 1024).toFixed(1)} MiB)`,
          evidence: `session=${sid.slice(0, 8)}`,
          fixable: true,
          fixAction: action,
          fixLabel: '按相同配置新建对话',
          copyCommands: [{ id: 'copy-handoff-md', label: '复制交接提示 (HANDOFF.md)', text: HANDOFF_MD_PROMPTS.zh }],
          metric: { currentKb, limitKb },
        },
      ],
    })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          now: () => auditTime,
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(buildSnap()), stderr: '', exitCode: 1 }
            }
            if (args.includes('fix')) {
              if (shouldFailLaunch) {
                return {
                  stdout: JSON.stringify({ ok: false, action, message: '按相同配置新建对话失败: runtime offline' }),
                  stderr: '',
                  exitCode: 1,
                }
              }
              return {
                stdout: JSON.stringify({ ok: true, action, message: 'launched' }),
                stderr: '',
                exitCode: 0,
              }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const initial = await activeWorker.request('doctor.snapshot')
  assert.equal(initial.findings.length, 1)

  // 1. Launch failure keeps card and does not persist dismissal/rotation
  const failed = await activeWorker.request('doctor.fix', { action })
  assert.equal(failed.ok, false)
  assert.match(failed.message, /runtime offline/)
  assert.equal(failed.snapshot?.findings.length, 1)
  assert.equal(host.data().storage['doctor.dismissedFindings'], undefined)

  // 2. Launch success persists rotated metadata and immediately dismisses card
  shouldFailLaunch = false
  const succeeded = await activeWorker.request('doctor.fix', { action })
  assert.equal(succeeded.ok, true)
  assert.match(succeeded.message, /已按相同配置新建对话并收起该提醒/)
  assert.equal(succeeded.snapshot?.findings.length, 0)
  assert.equal(succeeded.snapshot?.dismissedCount, 1)
  assert.equal(succeeded.snapshot?.status, 'healthy')

  const stored = host.data().storage['doctor.dismissedFindings'] as Record<string, any>
  assert.equal(stored[fid].reason, 'rotated')
  assert.equal(stored[fid].sessionId, sid)
  assert.equal(stored[fid].dismissedAt, auditTime)
  assert.equal(stored[fid].metricKb, currentKb)
  assert.equal(stored[fid].metricBytes, Math.round(currentKb * 1024))

  // 3. Subsequent rescan with same or modest growth (< 8 MiB) keeps card suppressed
  const sameSizeRescan = await activeWorker.request('doctor.rescan')
  assert.equal(sameSizeRescan.findings.length, 0)
  assert.equal(sameSizeRescan.dismissedCount, 1)

  currentKb += Math.floor((ROTATED_REOPEN_DELTA_BYTES - 1024 * 1024) / 1024)
  const smallGrowthRescan = await activeWorker.request('doctor.rescan')
  assert.equal(smallGrowthRescan.findings.length, 0)
  assert.equal(smallGrowthRescan.dismissedCount, 1)

  // 4. Significant growth (>= 8 MiB over recorded bytes) reopens the alert
  currentKb = Math.round(87.3 * 1024) + Math.ceil(ROTATED_REOPEN_DELTA_BYTES / 1024)
  const reopenedRescan = await activeWorker.request('doctor.rescan')
  assert.equal(reopenedRescan.findings.length, 1)
  assert.equal(reopenedRescan.dismissedCount, 0)
  assert.equal(reopenedRescan.status, 'error')

  // 5. Rotating a warning-level tab (76 MiB) still reopens immediately when crossing 80 MiB error threshold
  await activeWorker.request('doctor.restoreDismissed')
  severity = 'warning'
  currentKb = 76 * 1024
  limitKb = 40 * 1024
  const warnSnap = await activeWorker.request('doctor.rescan')
  assert.equal(warnSnap.findings.length, 1)
  const warnRotated = await activeWorker.request('doctor.fix', { action })
  assert.equal(warnRotated.ok, true)
  assert.equal(warnRotated.snapshot?.findings.length, 0)

  severity = 'error'
  currentKb = 80 * 1024
  limitKb = 80 * 1024
  const escalated = await activeWorker.request('doctor.rescan')
  assert.equal(escalated.findings.length, 1)
  assert.equal(escalated.status, 'error')

  // 6. Consistency with manual dismiss & doctor.restoreDismissed
  const manualDismiss = await activeWorker.request('doctor.dismissFinding', { ids: [fid] })
  assert.equal(manualDismiss.ok, true)
  assert.equal(manualDismiss.dismissedCount, 1)
  const restored = await activeWorker.request('doctor.restoreDismissed')
  assert.equal(restored.ok, true)
  assert.equal(restored.dismissedCount, 0)
  assert.equal(restored.snapshot?.findings.length, 1)
})

test('panel doFix immediately removes work-tab bloat card on open_clean_tab success and keeps card with failure reason on error', async () => {
  const action = 'open_clean_tab:sid-panel-demo-1'
  const card = {
    id: 'work-tab-bloat-paneldemo1',
    dimension: 'home_chat_bloat',
    severity: 'error' as const,
    title: 'demo 支线 #sid-pane 上下文与媒体库严重膨胀 (87.3 MiB)',
    hint: '请先在原对话保存交接说明，再打开新对话并核对配置。',
    evidence: 'session=sid-pane, effective=87.3 MiB',
    fixable: true,
    fixAction: action,
    fixLabel: '按相同配置新建对话',
    copyCommands: [{ id: 'copy-handoff-md', label: '复制交接提示 (HANDOFF.md)', text: HANDOFF_MD_PROMPTS.zh }],
    metric: { currentKb: 89395, limitKb: 81920 },
  }
  const snap = makeSnapshot({
    status: 'error',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 1, warningCount: 0, fixableCount: 1 },
    findings: [card],
  })

  const { ctx, els } = renderDoctorPanel('zh-CN', { ...snap })
  let reply: Record<string, unknown> = { ok: false, action, message: '未找到目标工作区' }
  ctx.orca.plugin = {
    request: async (name: string) => {
      if (name === 'doctor.fix') return reply
      return {}
    },
  }

  runInContext(`snapshot = ${JSON.stringify(snap)}; renderFindings(snapshot)`, ctx)
  assert.ok(els.findingsBody.innerHTML.includes('按相同配置新建对话'))

  // Failure retains card and surfaces explicit failure hint on card + error banner
  await runInContext(`doFix(${JSON.stringify(action)})`, ctx)
  assert.ok(els.findingsBody.innerHTML.includes(action))
  assert.ok(els.findingsBody.innerHTML.includes('finding-fail-hint'))
  assert.ok(els.findingsBody.innerHTML.includes('未找到目标工作区'))
  assert.equal(els.feedbackBanner.dataset.tone, 'err')
  assert.ok(els.feedbackBanner.textContent?.includes('未找到目标工作区'))

  // Success removes card immediately even if snapshot is omitted by mock transport
  reply = { ok: true, action, message: '已按相同配置新建对话并收起该提醒。', snapshot: null }
  await runInContext(`doFix(${JSON.stringify(action)})`, ctx)
  assert.equal(els.findingsBody.innerHTML.includes(action), false)
  assert.equal(els.feedbackBanner.dataset.tone, 'ok')
  assert.ok(els.feedbackBanner.textContent?.includes('已按相同配置新建对话并收起该提醒'))
})

test('doctor.copyText writes via stdin without shell interpolation across platforms, supports handoff_md template, and rejects invalid payloads', async () => {
  assert.deepEqual(clipboardCommandCandidates('win32', {}), [['clip']])
  assert.deepEqual(clipboardCommandCandidates('linux', { WAYLAND_DISPLAY: 'wayland-0' }), [
    ['wl-copy'],
    ['xclip', '-selection', 'clipboard'],
    ['xsel', '--clipboard', '--input'],
  ])
  assert.deepEqual(clipboardCommandCandidates('linux', {}), [
    ['xclip', '-selection', 'clipboard'],
    ['xsel', '--clipboard', '--input'],
    ['wl-copy'],
  ])
  const macCmds = clipboardCommandCandidates('darwin', {})
  assert.ok(macCmds.length >= 1 && macCmds[0]![0]!.endsWith('pbcopy'))

  const calls: Array<{ args: string[]; stdinText?: string }> = []
  let failAllClipboard = false
  const host = makeHost({ language: 'zh' })
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          platform: 'linux',
          runCli: async (args, _timeoutMs, stdinText) => {
            calls.push({ args, stdinText })
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(makeSnapshot()), stderr: '', exitCode: 0 }
            }
            if (failAllClipboard) {
              return { stdout: '', stderr: 'not found', exitCode: 127 }
            }
            // Simulate first Linux tool (xclip) missing and second (xsel) succeeding
            if (args[0] === 'xclip') {
              return { stdout: '', stderr: 'ENOENT', exitCode: 127 }
            }
            return { stdout: '', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  // 1. Special characters & shell metacharacters are piped strictly via stdin, never argv/shell
  const hostile = "handoff $(touch /tmp/pwn) `id`; rm -rf / | 'single' \"double\"\n中文交接提示 🚀"
  const specialRes = await activeWorker.request('doctor.copyText', { text: hostile })
  assert.equal(specialRes.ok, true)
  assert.equal(specialRes.method, 'xsel')
  const xselCall = calls.find((c) => c.args[0] === 'xsel')!
  assert.ok(xselCall)
  assert.equal(xselCall.stdinText, hostile)
  assert.equal(xselCall.args.some((a) => a.includes('touch') || a.includes('rm') || a === '-c'), false)

  // 2. Fixed bilingual handoff_md template
  const tplZh = await activeWorker.request('doctor.copyText', { templateId: 'handoff_md', lang: 'zh' })
  assert.equal(tplZh.ok, true)
  assert.equal(calls.at(-1)?.stdinText, HANDOFF_MD_PROMPTS.zh)
  const tplEn = await activeWorker.request('doctor.copyText', { templateId: 'handoff_md', lang: 'en' })
  assert.equal(tplEn.ok, true)
  assert.equal(calls.at(-1)?.stdinText, HANDOFF_MD_PROMPTS.en)

  // 3. Boundary checks: empty, NUL byte, oversized (>32 KiB) rejected before spawning any process; exact 32 KiB accepted
  const beforeInvalid = calls.length
  assert.equal((await activeWorker.request('doctor.copyText', { text: '' })).ok, false)
  assert.equal((await activeWorker.request('doctor.copyText', { text: 'abc\u0000def' })).ok, false)
  assert.equal((await activeWorker.request('doctor.copyText', { text: 'a'.repeat(MAX_CLIPBOARD_TEXT_BYTES + 1) })).ok, false)
  assert.equal(calls.length, beforeInvalid)

  const exactLimit = await activeWorker.request('doctor.copyText', { text: 'a'.repeat(MAX_CLIPBOARD_TEXT_BYTES) })
  assert.equal(exactLimit.ok, true)
  assert.equal(exactLimit.bytes, MAX_CLIPBOARD_TEXT_BYTES)

  // 4. All OS tools unavailable fails cleanly
  failAllClipboard = true
  const failedCopy = await activeWorker.request('doctor.copyText', { text: 'hello' })
  assert.equal(failedCopy.ok, false)
})

test('panel clipboard cascade covers host native API, browser clipboard, execCommand textarea, worker fallback, and manual auto-select box', async () => {
  const snap = makeSnapshot()
  const { ctx, els } = renderDoctorPanel('zh-CN', { ...snap })
  const promptText = HANDOFF_MD_PROMPTS.zh

  // Level 1: Host native clipboard API
  let hostCopied = ''
  ctx.orca.clipboard = { writeText: async (v: string) => { hostCopied = v } }
  const btn1 = runInContext("document.createElement('button')", ctx)
  btn1.textContent = '复制交接提示'
  ctx.__btn1 = btn1
  const ok1 = await runInContext(`copyQuiet(${JSON.stringify(promptText)}, t().handoffCopied, { triggerBtn: __btn1, copyId: 'copy-handoff-md' })`, ctx)
  assert.equal(ok1, true)
  assert.equal(hostCopied, promptText)
  assert.equal(btn1.textContent, '已复制 ✓')
  assert.ok(els.feedbackBanner.textContent?.includes('已复制交接提示 ✓'))
  assert.equal(els.feedbackBanner.innerHTML.includes('banner-manual-copy'), false)

  // Level 2: navigator.clipboard.writeText
  delete ctx.orca.clipboard
  let navCopied = ''
  ctx.navigator.clipboard = { writeText: async (v: string) => { navCopied = v } }
  const ok2 = await runInContext(`copyQuiet(${JSON.stringify(promptText)}, t().handoffCopied)`, ctx)
  assert.equal(ok2, true)
  assert.equal(navCopied, promptText)

  // Level 3: navigator.clipboard blocked -> offscreen textarea + document.execCommand('copy') firing copy event
  ctx.navigator.clipboard = { writeText: async () => { throw new Error('NotAllowedError') } }
  let execCount = 0
  let copyEventText = ''
  let copyEventPrevented = false
  ctx.document.execCommand = (cmd: string) => {
    if (cmd === 'copy') {
      execCount += 1
      ctx.document.dispatchEvent({
        type: 'copy',
        clipboardData: {
          setData: (_mime: string, val: string) => { copyEventText = val },
        },
        preventDefault: () => { copyEventPrevented = true },
      })
      return true
    }
    return false
  }
  const ok3 = await runInContext(`copyQuiet(${JSON.stringify(promptText)}, t().handoffCopied)`, ctx)
  assert.equal(ok3, true)
  assert.equal(execCount, 1)
  assert.equal(copyEventText, promptText)
  assert.equal(copyEventPrevented, true)
  assert.equal(ctx.document.body.children.length, 0)

  // Level 4: Browser sandbox blocks both navigator.clipboard and execCommand -> trusted-worker doctor.copyText succeeds
  ctx.document.execCommand = () => false
  let workerCopied = ''
  ctx.orca.plugin = {
    request: async (name: string, payload: { text?: string }) => {
      if (name === 'doctor.copyText') {
        workerCopied = payload?.text || ''
        return { ok: true, method: '/usr/bin/pbcopy', message: '已复制到系统剪贴板 ✓' }
      }
      return {}
    },
  }
  const btn4 = runInContext("document.createElement('button')", ctx)
  btn4.textContent = '复制交接提示'
  ctx.__btn4 = btn4
  const ok4 = await runInContext(`copyQuiet(${JSON.stringify(promptText)}, t().handoffCopied, { triggerBtn: __btn4, copyId: 'copy-handoff-md' })`, ctx)
  assert.equal(ok4, true)
  assert.equal(workerCopied, promptText)
  assert.equal(btn4.textContent, '已复制 ✓')
  assert.equal(els.feedbackBanner.textContent?.includes('剪贴板不可用'), false)
  assert.ok(els.feedbackBanner.textContent?.includes('已复制交接提示 ✓'))

  // Level 5: Both frontend and backend unavailable -> manual auto-select textarea fallback
  ctx.orca.plugin = {
    request: async (name: string) => (name === 'doctor.copyText' ? { ok: false, message: 'unavailable' } : {}),
  }
  const ok5 = await runInContext(`copyQuiet(${JSON.stringify(promptText)}, t().handoffCopied)`, ctx)
  assert.equal(ok5, false)
  assert.ok(els.feedbackBanner.textContent?.includes('剪贴板不可用'))
  assert.ok(els.feedbackBanner.innerHTML.includes('<textarea class="banner-manual-copy" readonly=""'))
  const textarea = (els.feedbackBanner as any).children.find((n: any) => n.tag === 'textarea')
  assert.ok(textarea)
  assert.equal(textarea.value, promptText)
  textarea.dispatchEvent({ type: 'click' })
  assert.equal(textarea.focused, true)
  assert.equal(textarea.selected, true)
  assert.deepEqual(Array.from(textarea.selectedRange), [0, promptText.length])
})

test('panel clipboard rejects silent execCommand false-positives, prefers worker in sandboxed frames, and passes handoff_md template', async () => {
  const snap = makeSnapshot()
  const { ctx } = renderDoctorPanel('zh-CN', { ...snap })
  const promptText = HANDOFF_MD_PROMPTS.zh
  ctx.navigator.clipboard = { writeText: async () => { throw new Error('NotAllowedError') } }

  // 1. Non-sandboxed frame: execCommand returns true WITHOUT firing 'copy' event -> must NOT swallow error; falls through to worker
  let silentExecCalls = 0
  ctx.document.execCommand = (cmd: string) => {
    if (cmd === 'copy') {
      silentExecCalls += 1
      return true
    }
    return false
  }
  const workerReqs: Array<Record<string, unknown>> = []
  ctx.orca.plugin = {
    request: async (name: string, payload: Record<string, unknown>) => {
      if (name === 'doctor.copyText') {
        workerReqs.push(payload)
        return { ok: true, method: '/usr/bin/pbcopy', message: 'ok' }
      }
      return {}
    },
  }
  const res1 = await runInContext(`writeClipboardReliable(${JSON.stringify(promptText)}, { templateId: 'handoff_md' })`, ctx)
  assert.equal(silentExecCalls, 1)
  assert.equal(res1.ok, true)
  assert.equal(res1.method, 'worker')
  assert.equal(workerReqs.at(-1)?.templateId, 'handoff_md')
  assert.equal(workerReqs.at(-1)?.lang, 'zh')

  // 2. Empty text with templateId='handoff_md' is permitted and routed to worker template generation
  const resTplOnly = await runInContext(`writeClipboardReliable('', { templateId: 'handoff_md' })`, ctx)
  assert.equal(resTplOnly.ok, true)
  assert.equal(resTplOnly.method, 'worker')
  assert.equal(workerReqs.at(-1)?.templateId, 'handoff_md')
  assert.equal('text' in (workerReqs.at(-1) || {}), false)

  // 3. Sandboxed opaque-origin frame (origin === 'null'): prefers worker BEFORE execCommand
  ctx.origin = 'null'
  let sandboxExecCalls = 0
  ctx.document.execCommand = (cmd: string) => {
    if (cmd === 'copy') {
      sandboxExecCalls += 1
      ctx.document.dispatchEvent({ type: 'copy', clipboardData: { setData() {} }, preventDefault() {} })
      return true
    }
    return false
  }
  let workerOk = true
  ctx.orca.plugin = {
    request: async (name: string, payload: Record<string, unknown>) => {
      if (name === 'doctor.copyText') {
        workerReqs.push(payload)
        return { ok: workerOk, message: workerOk ? 'ok' : 'no desktop clipboard' }
      }
      return {}
    },
  }
  const sandboxWorkerWin = await runInContext(`writeClipboardReliable(${JSON.stringify(promptText)}, { templateId: 'handoff_md' })`, ctx)
  assert.equal(sandboxWorkerWin.ok, true)
  assert.equal(sandboxWorkerWin.method, 'worker')
  assert.equal(sandboxExecCalls, 0)

  // 4. Sandboxed frame when worker fails (e.g. headless remote server) falls back to verified execCommand
  workerOk = false
  const sandboxFallbackExec = await runInContext(`writeClipboardReliable(${JSON.stringify(promptText)})`, ctx)
  assert.equal(sandboxFallbackExec.ok, true)
  assert.equal(sandboxFallbackExec.method, 'execCommand')
  assert.equal(sandboxExecCalls, 1)
})

test('defaultRunClipboardCli settles immediately when parent exits even if detached child holds stdio open', async () => {
  const { mkdtempSync, readFileSync: readFile, rmSync } = await import('node:fs')
  const { tmpdir } = await import('node:os')
  const { join } = await import('node:path')
  const dir = mkdtempSync(join(tmpdir(), 'orca-doc-clip-'))
  const outFile = join(dir, 'captured.txt')
  const pidFile = join(dir, 'holder.pid')
  // Simulate xclip: drain stdin, spawn a detached child inheriting fds 1 & 2 for 4s, then exit(0) immediately.
  const helperScript = `
    const fs = require('node:fs');
    const { spawn } = require('node:child_process');
    let buf = '';
    process.stdin.setEncoding('utf8');
    process.stdin.on('data', (c) => { buf += c; });
    process.stdin.on('end', () => {
      fs.writeFileSync(${JSON.stringify(outFile)}, buf, 'utf8');
      const holder = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 4000)'], {
        detached: true,
        stdio: ['ignore', 1, 2],
      });
      fs.writeFileSync(${JSON.stringify(pidFile)}, String(holder.pid || ''), 'utf8');
      holder.unref();
      process.exit(0);
    });
  `
  const payload = 'xclip-stdin-test 中文 $(not-executed)'
  const start = Date.now()
  try {
    const res = await defaultRunClipboardCli([process.execPath, '-e', helperScript], payload, 2500)
    const elapsed = Date.now() - start
    assert.equal(res.exitCode, 0)
    assert.ok(elapsed < 1500, `expected immediate exit (<1500ms), got ${elapsed}ms`)
    assert.equal(readFile(outFile, 'utf8'), payload)
  } finally {
    try {
      const pid = Number(readFile(pidFile, 'utf8').trim())
      if (Number.isInteger(pid) && pid > 0) process.kill(pid, 'SIGKILL')
    } catch {
      // child already exited
    }
    rmSync(dir, { recursive: true, force: true })
  }
})

test('rotating one work-tab finding isolates sibling sessions and local fallback syncs dimensions including incomplete scans', async () => {
  const host = makeHost({ language: 'zh' })
  const sidA = 'sid-work-alpha-0001'
  const sidB = 'sid-work-beta-0002'
  const fidA = 'work-tab-bloat-alpha001'
  const fidB = 'work-tab-bloat-beta002'
  const actA = `open_clean_tab:${sidA}`
  const actB = `open_clean_tab:${sidB}`

  const buildDualSnap = () =>
    makeSnapshot({
      status: 'error',
      summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 1, warningCount: 1, fixableCount: 2 },
      dimensions: [
        { id: 'runtime_watchdog', title: '守护', status: 'ok', summary: '正常', details: [] },
        { id: 'home_chat_bloat', title: '聊天', status: 'error', summary: '2 个工作页膨胀', details: [] },
        { id: 'automation_health', title: '调度', status: 'ok', summary: '正常', details: [] },
        { id: 'plugin_health', title: '插件', status: 'ok', summary: '正常', details: [] },
        { id: 'soul_and_group_hygiene', title: '守则', status: 'ok', summary: '正常', details: [] },
        { id: 'mcp_privilege_boundary', title: '权限', status: 'ok', summary: '正常', details: [] },
        { id: 'mac_vitals_and_orphans', title: '散热', status: 'ok', summary: '正常', details: [] },
      ],
      findings: [
        {
          id: fidA,
          dimension: 'home_chat_bloat',
          severity: 'error',
          title: 'alpha 支线严重膨胀 (87.3 MiB)',
          evidence: 'session=sid-work',
          fixable: true,
          fixAction: actA,
          fixLabel: '按相同配置新建对话',
          metric: { currentKb: Math.round(87.3 * 1024), limitKb: 80 * 1024 },
        },
        {
          id: fidB,
          dimension: 'home_chat_bloat',
          severity: 'warning',
          title: 'beta 支线体积偏高 (52.0 MiB)',
          evidence: 'session=sid-beta',
          fixable: true,
          fixAction: actB,
          fixLabel: '按相同配置新建对话',
          metric: { currentKb: 52 * 1024, limitKb: 40 * 1024 },
        },
      ],
    })

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          now: () => auditTime,
          runCli: async (args) => {
            if (args.includes('audit')) return { stdout: JSON.stringify(buildDualSnap()), stderr: '', exitCode: 1 }
            if (args.includes('fix')) return { stdout: JSON.stringify({ ok: true, action: actA, message: 'ok' }), stderr: '', exitCode: 0 }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )

  const initial = await activeWorker.request('doctor.snapshot')
  assert.equal(initial.findings.length, 2)

  // Rotating sidA suppresses only fidA; sibling fidB stays active and dimension downgrades to warning
  const rotatedA = await activeWorker.request('doctor.fix', { action: actA })
  assert.equal(rotatedA.ok, true)
  assert.equal(rotatedA.snapshot?.dismissedCount, 1)
  assert.deepEqual(rotatedA.snapshot?.findings.map((f) => f.id), [fidB])
  assert.equal(rotatedA.snapshot?.status, 'warning')
  assert.equal(rotatedA.snapshot?.summary.errorCount, 0)
  assert.equal(rotatedA.snapshot?.summary.warningCount, 1)
  const chatDim = rotatedA.snapshot?.dimensions.find((d) => d.id === 'home_chat_bloat')
  assert.equal(chatDim?.status, 'warning')

  // Local panel fallback syncs dimensions & respects homeChatScan === 'incomplete'
  const { ctx } = renderDoctorPanel('zh-CN', { ...initial })
  const completeSingle = makeSnapshot({
    status: 'error',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 1, warningCount: 0, fixableCount: 1 },
    dimensions: [
      { id: 'home_chat_bloat', title: '聊天', status: 'error', summary: '膨胀', details: [] },
    ],
    findings: [initial.findings[0]!],
  })
  const afterComplete = runInContext(`removeFindingByActionLocally(${JSON.stringify(completeSingle)}, ${JSON.stringify(actA)})`, ctx)
  assert.equal(afterComplete.status, 'healthy')
  assert.equal(afterComplete.summary.passedDimensions, 7)
  assert.equal(afterComplete.dimensions[0].status, 'ok')

  const incompleteSingle = {
    ...completeSingle,
    dimensions: [
      { id: 'home_chat_bloat', title: '聊天', status: 'error', homeChatScan: 'incomplete', summary: '扫描不完整', details: [] },
    ],
  }
  const afterIncomplete = runInContext(`removeFindingByActionLocally(${JSON.stringify(incompleteSingle)}, ${JSON.stringify(actA)})`, ctx)
  assert.equal(afterIncomplete.status, 'warning')
  assert.equal(afterIncomplete.summary.passedDimensions, 6)
  assert.equal(afterIncomplete.dimensions[0].status, 'warning')
})

test('panel Auto-Slim card removes jargon, hides button when 0G with dual idle copy, and shows size on button when reclaimable', () => {
  const baseSnap = makeSnapshot()

  // Chinese checks
  const zh = renderDoctorPanel('zh-CN', { ...baseSnap })
  // 1. 0G + enabled -> button hidden, active idle copy shown, jargon removed
  runInContext(`renderAutoSlim(${JSON.stringify(baseSnap)}, { enabled: true, diskFreeGiB: 184.2, reclaimableBytes: 0, warningCount: 0 })`, zh.ctx)
  const zhZeroStats = zh.els.autoSlimStats.innerHTML
  assert.ok(zhZeroStats.includes('>可用<'))
  assert.ok(zhZeroStats.includes('>可瘦<'))
  assert.ok(zhZeroStats.includes('>待确认<'))
  assert.equal(zhZeroStats.includes('绿灯'), false)
  assert.equal(zhZeroStats.includes('黄灯'), false)
  assert.ok(zhZeroStats.includes('无损可清理缓存'))
  assert.ok(zhZeroStats.includes('需人工确认预警'))
  assert.equal(zh.els.autoSlimApply.hidden, true)
  assert.equal(zh.els.autoSlimIdleStatus.hidden, false)
  assert.equal(zh.els.autoSlimIdleStatus.textContent, '无需手动 · 自动守护中')

  // 2. 0G + paused -> button hidden, paused idle copy shown
  runInContext(`renderAutoSlim(${JSON.stringify(baseSnap)}, { enabled: false, diskFreeGiB: 184.2, reclaimableBytes: 0, warningCount: 1 })`, zh.ctx)
  assert.equal(zh.els.autoSlimApply.hidden, true)
  assert.equal(zh.els.autoSlimIdleStatus.hidden, false)
  assert.equal(zh.els.autoSlimIdleStatus.textContent, '当前无可无损清理项')

  // 3. Reclaimable 1.8 GiB -> button visible with formatted size, idle status hidden
  const bytes18G = Math.round(1.8 * 1073741824)
  runInContext(`renderAutoSlim(${JSON.stringify(baseSnap)}, { enabled: true, diskFreeGiB: 184.2, reclaimableBytes: ${bytes18G}, warningCount: 0 })`, zh.ctx)
  assert.equal(zh.els.autoSlimApply.hidden, false)
  assert.equal(zh.els.autoSlimApply.textContent, '立即无损瘦身 · 1.8G')
  assert.equal(zh.els.autoSlimIdleStatus.hidden, true)

  // 4. Reclaimable 420 MiB (< 1 GiB) -> compact MiB size on button
  const bytes420M = 420 * 1048576
  runInContext(`renderAutoSlim(${JSON.stringify(baseSnap)}, { enabled: true, diskFreeGiB: 184.2, reclaimableBytes: ${bytes420M}, warningCount: 0 })`, zh.ctx)
  assert.equal(zh.els.autoSlimApply.hidden, false)
  assert.equal(zh.els.autoSlimApply.textContent, '立即无损瘦身 · 420M')

  // English checks
  const en = renderDoctorPanel('en-US', { ...baseSnap })
  runInContext(`renderAutoSlim(${JSON.stringify(baseSnap)}, { enabled: true, diskFreeGiB: 96.5, reclaimableBytes: 0, warningCount: 0 })`, en.ctx)
  const enStats = en.els.autoSlimStats.innerHTML
  assert.ok(enStats.includes('>Free<'))
  assert.ok(enStats.includes('>Slim<'))
  assert.ok(enStats.includes('>Review<'))
  assert.equal(enStats.includes('>Green<'), false)
  assert.equal(enStats.includes('>Warn<'), false)
  assert.ok(enStats.includes('Lossless reclaimable cache'))
  assert.ok(enStats.includes('Items needing review'))
  assert.equal(en.els.autoSlimApply.hidden, true)
  assert.equal(en.els.autoSlimIdleStatus.hidden, false)
  assert.equal(en.els.autoSlimIdleStatus.textContent, 'All clear · Auto-slim active')

  runInContext(`renderAutoSlim(${JSON.stringify(baseSnap)}, { enabled: false, diskFreeGiB: 96.5, reclaimableBytes: 0, warningCount: 0 })`, en.ctx)
  assert.equal(en.els.autoSlimApply.hidden, true)
  assert.equal(en.els.autoSlimIdleStatus.textContent, 'Nothing to slim right now')

  runInContext(`renderAutoSlim(${JSON.stringify(baseSnap)}, { enabled: true, diskFreeGiB: 96.5, reclaimableBytes: ${bytes18G}, warningCount: 0 })`, en.ctx)
  assert.equal(en.els.autoSlimApply.hidden, false)
  assert.equal(en.els.autoSlimApply.textContent, 'Slim now · 1.8G')
  assert.equal(en.els.autoSlimIdleStatus.hidden, true)

  // CSS contract for hidden button + equal-height idle status in paired Bento
  const css = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.css'), 'utf8')
  assert.ok(css.includes('#autoSlimApply[hidden]'))
  assert.ok(css.includes('.autoslim-idle-status[hidden]'))
  assert.ok(css.includes('.maintenance-bento-grid[data-paired="true"] .autoslim-idle-status'))
})

test('panel renders six unique offline noble-title SVG seal chops (帝/王/公/侯/伯/子) without text elements', () => {
  const expectedSeals: Array<[string, string]> = [
    ['SSS', '帝'],
    ['SS', '王'],
    ['S', '公'],
    ['A', '侯'],
    ['B', '伯'],
    ['C', '子'],
  ]
  const seenPaths = new Set<string>()
  const baseSnap = makeSnapshot()
  const { ctx } = renderDoctorPanel('zh-CN', { ...baseSnap })

  for (const [grade, expectedChar] of expectedSeals) {
    const svg = runInContext(`buildRankBrushSvg(${JSON.stringify(grade)})`, ctx)
    const html = String(svg?.outerHTML || '')
    assert.ok(html.includes('class="rank-brush-svg"'))
    assert.equal(html.includes('<text'), false, `${grade} seal must not use <text>`)
    assert.ok(html.includes(`data-seal="${expectedChar}"`), `${grade} must carry data-seal="${expectedChar}"`)
    const pathMatch = html.match(/class="rank-seal-glyph"[^>]*\sd="([^"]+)"/)
    assert.ok(pathMatch && pathMatch[1].length > 10, `${grade} must emit a non-empty SVG seal path`)
    assert.equal(seenPaths.has(pathMatch[1]), false, `${grade} seal path must be distinct from other grades`)
    seenPaths.add(pathMatch[1])
    assert.equal(html.includes('class="rank-seal-inner-frame"'), grade === 'SSS')
  }
  assert.equal(seenPaths.size, 6)
})

test('panel matrix classifies advisory items calmly without warning glow while keeping real warnings and errors highlighted', () => {
  const advisorySnap = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 3, totalDimensions: 7, errorCount: 0, warningCount: 5, fixableCount: 0 },
    vitals: {
      ...makeSnapshot().vitals,
      mac: {
        ...makeSnapshot().vitals.mac,
        tempNowC: 50.9,
        thermalState: 'nominal',
        memoryPressure: 'normal',
        diskFreeGb: 152.4,
        orphanMcpCount: 1,
      },
    },
    telemetry: {
      macHistory: [],
      memoryBuckets: [],
      botChats: [],
      automations: { enabledCount: 0, cronCount: 0, eventCount: 0, onceCount: 0, cronJobs: [], collidingMinutes: [] },
      worktreeHygiene: {
        readOnly: true,
        deletesFiles: false,
        writesSqlite: false,
        squashReclaimable: [],
        exclusiveBuildCache: {
          totalExclusiveBytes: Math.round(840.4 * 1024 * 1024),
          totalExclusiveMb: 840.4,
          items: [],
          truncated: false,
          deletesFiles: false,
          cleanNest: { site: 'https://cleannest.si', deletesFiles: false, guidance: '' },
        },
      },
    },
    dimensions: [
      { id: 'runtime_watchdog', title: '守护', status: 'warning', summary: 'Orca ready', details: [] },
      { id: 'home_chat_bloat', title: '聊天', status: 'warning', homeChatScan: 'incomplete', summary: '扫描不完整', details: [] },
      { id: 'automation_health', title: '调度', status: 'ok', summary: '正常', details: [] },
      { id: 'plugin_health', title: '插件', status: 'ok', summary: '正常', details: [] },
      { id: 'soul_and_group_hygiene', title: '守则', status: 'ok', summary: '正常', details: [] },
      { id: 'mcp_privilege_boundary', title: '权限', status: 'warning', summary: '部分 MCP 配置未完成核验（未检出越权）', details: [] },
      { id: 'mac_vitals_and_orphans', title: '散热', status: 'warning', summary: '50.9°C · 1 孤儿', details: [] },
    ],
    findings: [
      {
        id: 'trend-session-db-growth',
        dimension: 'runtime_watchdog',
        severity: 'warning',
        title: 'Orca 会话库增长过快',
        evidence: '48h +377 MiB',
        fixable: false,
        fixAction: null,
        fixLabel: null,
      },
      {
        id: 'mcp-scan-incomplete-demo',
        dimension: 'mcp_privilege_boundary',
        severity: 'warning',
        title: '无法核验 MCP 配置',
        evidence: 'protected',
        fixable: false,
        fixAction: null,
        fixLabel: null,
      },
      {
        id: 'mac-orphan-mcp',
        dimension: 'mac_vitals_and_orphans',
        severity: 'warning',
        title: '发现 1 个孤儿 Agent/MCP 进程',
        evidence: '1 orphan',
        fixable: false,
        fixAction: null,
        fixLabel: null,
      },
      {
        id: 'idle-worktree-exclusive-cache',
        dimension: 'mac_vitals_and_orphans',
        severity: 'warning',
        title: '闲置工作区独占构建缓存约 840.4 MiB',
        evidence: 'cache',
        fixable: false,
        fixAction: null,
        fixLabel: null,
      },
    ],
  })

  const zh = renderDoctorPanel('zh-CN', { ...advisorySnap })
  runInContext(`snapshot = ${JSON.stringify(advisorySnap)}; renderHeaderAndMatrix(snapshot)`, zh.ctx)
  const stripHtml = zh.els.matrixStrip.innerHTML
  for (const dimId of ['runtime_watchdog', 'home_chat_bloat', 'mcp_privilege_boundary', 'mac_vitals_and_orphans']) {
    assert.ok(
      stripHtml.includes(`class="matrix-cell is-advisory" data-jump-dim="${dimId}" data-cell-state="advisory"`),
      `${dimId} should render as calm is-advisory`,
    )
  }
  assert.equal(stripHtml.includes('matrix-cell is-warning'), false)
  assert.ok(stripHtml.includes('可稍后'))

  // Opening inspector on an advisory dimension shows calm '可稍后' / 'Advisory' pill
  runInContext(`activeInspectorDim = 'runtime_watchdog'; renderDimInspector(snapshot)`, zh.ctx)
  assert.ok(zh.els.dimInspector.innerHTML.includes('class="dim-insp-pill is-advisory">可稍后<'))
  const en = renderDoctorPanel('en-US', { ...advisorySnap })
  runInContext(`snapshot = ${JSON.stringify(advisorySnap)}; activeInspectorDim = 'mcp_privilege_boundary'; renderHeaderAndMatrix(snapshot)`, en.ctx)
  assert.ok(en.els.dimInspector.innerHTML.includes('class="dim-insp-pill is-advisory">Advisory<'))

  // Actionable warnings & real faults stay warning/error
  const hotSnap = makeSnapshot({
    status: 'error',
    vitals: {
      ...makeSnapshot().vitals,
      mac: { ...makeSnapshot().vitals.mac, orphanMcpCount: 6 },
    },
    dimensions: [
      { id: 'runtime_watchdog', title: '守护', status: 'warning', summary: '守护停止', details: [] },
      { id: 'home_chat_bloat', title: '聊天', status: 'error', summary: '工作页严重膨胀', details: [] },
      { id: 'automation_health', title: '调度', status: 'warning', summary: '自动化失败', details: [] },
      { id: 'mcp_privilege_boundary', title: '权限', status: 'warning', summary: '检出 1 项 MCP 越权边界告警', details: [] },
      { id: 'mac_vitals_and_orphans', title: '散热', status: 'warning', summary: '持续过热', details: [] },
    ],
    findings: [
      { id: 'daemon-stopped-watchdog', dimension: 'runtime_watchdog', severity: 'warning', title: '守护已退出', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      { id: 'work-tab-bloat-err1', dimension: 'home_chat_bloat', severity: 'error', title: '工作页严重膨胀', evidence: '', fixable: true, fixAction: 'open_clean_tab:sid-1', fixLabel: '新建对话' },
      { id: 'auto-fail-1', dimension: 'automation_health', severity: 'warning', title: '失败', evidence: '', fixable: true, fixAction: 'rerun_automation:1', fixLabel: '重跑' },
      { id: 'codex-mcp-open-gflow', dimension: 'mcp_privilege_boundary', severity: 'warning', title: '高权限 MCP', evidence: '', fixable: true, fixAction: 'tighten_codex_global_mcp:gflow', fixLabel: '禁用' },
      { id: 'mac-thermal-sustained', dimension: 'mac_vitals_and_orphans', severity: 'warning', title: '持续过热', evidence: '', fixable: false, fixAction: null, fixLabel: null },
    ],
  })
  runInContext(`activeInspectorDim = ''; snapshot = ${JSON.stringify(hotSnap)}; renderHeaderAndMatrix(snapshot)`, zh.ctx)
  const hotHtml = zh.els.matrixStrip.innerHTML
  assert.ok(hotHtml.includes('class="matrix-cell is-warning" data-jump-dim="runtime_watchdog" data-cell-state="warning"'))
  assert.ok(hotHtml.includes('class="matrix-cell is-error" data-jump-dim="home_chat_bloat" data-cell-state="error"'))
  assert.ok(hotHtml.includes('class="matrix-cell is-warning" data-jump-dim="automation_health" data-cell-state="warning"'))
  assert.ok(hotHtml.includes('class="matrix-cell is-warning" data-jump-dim="mcp_privilege_boundary" data-cell-state="warning"'))
  assert.ok(hotHtml.includes('class="matrix-cell is-warning" data-jump-dim="mac_vitals_and_orphans" data-cell-state="warning"'))

  // CSS contract: advisory is calm, warning dot has no glow halo
  const css = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.css'), 'utf8')
  assert.ok(css.includes('.matrix-cell.is-advisory'))
  assert.ok(cssBlock(css, '.matrix-cell.is-warning .matrix-dot').includes('box-shadow: none'))
  assert.equal(cssBlock(css, '.matrix-cell.is-warning .matrix-dot').includes('0 0 5px'), false)
})

// Codex global high-privilege MCP: merged "一键自愈 N 项" queue, single fix and Codex-desktop revert.

const codexMcpCard = (name: string, extra: Record<string, unknown> = {}) => ({
  id: `codex-mcp-open-${name}`,
  dimension: 'mcp_privilege_boundary',
  severity: 'warning' as const,
  title: `Codex 全局高权限 MCP「${name}」未禁用`,
  evidence: `config.toml [mcp_servers.${name}] enabled=None，会被 Codex Bot 继承。`,
  fixable: true,
  fixAction: `tighten_codex_global_mcp:${name}`,
  fixLabel: '禁用高权限 MCP',
  ...extra,
})

test('panel merged queue batches every high-privilege Codex MCP and keeps the restore control beside ignored items', () => {
  const base = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 2, fixableCount: 2 },
    findings: [codexMcpCard('node_repl'), codexMcpCard('gflow')],
  })
  const snap = { ...base, dismissedCount: 1 }
  const panel = renderDoctorPanel('zh-CN', { ...snap })
  const state = JSON.stringify(snap)
  const tri = JSON.parse(String(runInContext(`JSON.stringify(triageFindings(${state}).autoItems)`, panel.ctx)))
  assert.deepEqual(tri.map((x: { kind: string; action: string }) => [x.kind, x.action]), [
    ['fix', 'tighten_codex_global_mcp:node_repl'],
    ['fix', 'tighten_codex_global_mcp:gflow'],
  ])
  runInContext(`snapshot = ${state}; renderHeaderAndMatrix(snapshot); renderFindings(snapshot)`, panel.ctx)
  const html = panel.els.findingsBody.innerHTML + panel.els.batchOptimizeBar.innerHTML
  assert.ok(html.includes('一键自愈 2 项'))
  assert.ok(html.includes('1 已忽略') || html.includes('1 项已忽略'))
  assert.equal(html.split('data-fix-all').length > 1, true)
  assert.equal(html.split('data-restore-dismissed').length > 1, true)
  assert.equal(html.includes('data-fix="tighten_codex_global_mcp:node_repl"'), false)
})

test('Codex desktop revert note is attached once, only to previously healed servers, and shown unfolded', () => {
  const reverted = annotateCodexMcpReverted(
    makeSnapshot({ findings: [codexMcpCard('node_repl'), codexMcpCard('gflow')] }),
    { 'tighten_codex_global_mcp:node_repl': Date.UTC(2026, 11, 23, 7, 37), bogus: 5, 'tighten_codex_global_mcp:bad name': 5 },
    'zh',
  )
  const [nodeRepl, gflow] = reverted.findings
  assert.ok(String(nodeRepl.hint).includes('2026-12-23 07:37'))
  assert.ok(String(nodeRepl.hint).includes('Codex 桌面端重新启用'))
  assert.ok(String(nodeRepl.evidence).includes('[codex-mcp-reverted]'))
  assert.equal(gflow.hint, undefined)
  assert.equal(gflow.evidence, 'config.toml [mcp_servers.gflow] enabled=None，会被 Codex Bot 继承。')
  assert.deepEqual(annotateCodexMcpReverted(reverted, { 'tighten_codex_global_mcp:node_repl': 1 }, 'zh'), reverted)
  assert.ok(
    String(annotateCodexMcpReverted(makeSnapshot({ findings: [codexMcpCard('node_repl')] }), { 'tighten_codex_global_mcp:node_repl': 1 }, 'en').findings[0].hint)
      .includes('re-enabled by Codex desktop'),
  )
  assert.deepEqual(normalizeCodexMcpHealed(null), {})
  assert.deepEqual(normalizeCodexMcpHealed({ 'tighten_codex_global_mcp:gflow': '7', other: 1, 'x:y': 2 }), { 'tighten_codex_global_mcp:gflow': 7 })

  const snap = makeSnapshot({ findings: [nodeRepl, gflow] })
  const panel = renderDoctorPanel('zh-CN', { ...snap })
  runInContext(`snapshot = ${JSON.stringify(snap)}; renderFindings(snapshot)`, panel.ctx)
  const html = panel.els.batchOptimizeBar.innerHTML
  assert.ok(html.includes('class="heal-note"'))
  assert.ok(html.includes('Codex 桌面端重新启用'))
  assert.ok(html.includes('data-fix-all'))
  const plainSnap = makeSnapshot({ findings: [codexMcpCard('node_repl')] })
  const plain = renderDoctorPanel('zh-CN', { ...plainSnap })
  runInContext(`renderFindings(${JSON.stringify(plainSnap)})`, plain.ctx)
  assert.equal(plain.els.batchOptimizeBar.innerHTML.includes('heal-note'), false)
})

test('merged queue heals each Codex MCP in turn, records the heal, and a rebuilt section comes back explained', async () => {
  const host = makeHost()
  const disabled = new Set<string>()
  let rebuilt = false
  const warnSnap = (names: string[]) =>
    makeSnapshot({
      status: names.length ? 'warning' : 'healthy',
      findings: names.map((n) => codexMcpCard(n)),
      dimensions: names.length
        ? [{ id: 'mcp_privilege_boundary', title: 'MCP 权限边界', status: 'warning' as const, summary: '检出告警', details: [] }]
        : [],
    })
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) {
              const open = ['node_repl', 'gflow'].filter((n) => !disabled.has(n) || (rebuilt && n === 'node_repl'))
              return { stdout: JSON.stringify(warnSnap(open)), stderr: '', exitCode: 0 }
            }
            const action = args[args.indexOf('--action') + 1]
            if (action.endsWith(':gflow')) {
              return { stdout: JSON.stringify({ ok: false, action, message: 'codex 校验失败已从备份回滚' }), stderr: '', exitCode: 0 }
            }
            disabled.add(action.split(':')[1])
            return { stdout: JSON.stringify({ ok: true, action, message: '已禁用' }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )
  await activeWorker.request('doctor.snapshot')

  // Same loop panel doFixAll() runs for "一键自愈 2 项" while an ignored item exists.
  const queue = ['tighten_codex_global_mcp:node_repl', 'tighten_codex_global_mcp:gflow']
  const results = []
  for (const action of queue) results.push(await activeWorker.request('doctor.fix', { action }))
  assert.deepEqual(results.map((r) => r.ok), [true, false])
  assert.deepEqual(results[0].snapshot?.findings.map((f) => f.id), ['codex-mcp-open-gflow'])
  assert.deepEqual(results[1].snapshot?.findings.map((f) => f.id), ['codex-mcp-open-gflow'])
  assert.deepEqual(Object.keys(host.data().storage['doctor.codexMcpHealedAt'] as object), ['tighten_codex_global_mcp:node_repl'])

  // Codex desktop rebuilds node_repl on its next start: the card returns with the reason, still fixable.
  rebuilt = true
  const rescan = await activeWorker.request('doctor.rescan')
  const back = rescan.findings?.find((f) => f.id === 'codex-mcp-open-node_repl')
  assert.ok(back)
  assert.ok(String(back.hint).includes('Codex 桌面端重新启用'))
  assert.equal(back.fixable, true)
  assert.ok(activeWorker.posts.some((p) => p.event === 'doctor.updated' && JSON.stringify(p.payload).includes('Codex 桌面端重新启用')))
})

test('permanent mute survives Codex desktop rebuilds and remounts, leaves the heal queue alone, and is reversible', async () => {
  const host = makeHost()
  let healed = false
  const snapWith = (names: string[], extra: Partial<DoctorSnapshot> = {}) =>
    makeSnapshot({
      status: 'warning',
      summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: names.length + 1, fixableCount: names.length + 1 },
      findings: [
        ...names.map((n) => codexMcpCard(n)),
        { id: 'auto-fail-1', dimension: 'automation_health', severity: 'warning', title: 'Failed run', evidence: '', fixable: true, fixAction: 'rerun_automation:11111111-2222-4333-8444-555555555555', fixLabel: '重跑' },
      ],
      dimensions: [
        { id: 'runtime_watchdog', title: 'Runtime', status: 'ok', summary: 'ok', details: [] },
        { id: 'mcp_privilege_boundary', title: 'MCP', status: names.length ? ('warning' as const) : ('ok' as const), summary: '', details: [] },
        { id: 'automation_health', title: 'Automation', status: 'warning' as const, summary: '', details: [] },
      ],
      ...extra,
    })
  const mount = () =>
    mountWorker(
      {
        default: (orca) =>
          avvia(orca, {
            cliScriptPath: '/tmp/fake_doctor_cli.py',
            runCli: async (args) => {
              if (args.includes('audit')) return { stdout: JSON.stringify(snapWith(['node_repl'])), stderr: '', exitCode: 0 }
              healed = true
              return { stdout: JSON.stringify({ ok: true, action: 'rerun_automation:x', message: 'ok' }), stderr: '', exitCode: 0 }
            },
          }),
        deactivate,
      },
      { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
    )
  activeWorker = await mount()
  await activeWorker.request('doctor.snapshot')

  const muted = await activeWorker.request('doctor.dismissFinding', { ids: ['codex-mcp-open-node_repl'] })
  assert.equal(muted.ok, true)
  assert.equal(muted.dismissedCount, 1)
  assert.deepEqual(muted.snapshot.findings.map((f: { id: string }) => f.id), ['auto-fail-1'])
  assert.equal(muted.snapshot.dimensions.find((d: { id: string }) => d.id === 'mcp_privilege_boundary').status, 'ok')
  assert.equal(muted.snapshot.summary.fixableCount, 1)
  assert.deepEqual(host.data().storage['doctor.dismissedFindings'], { 'codex-mcp-open-node_repl': { dismissedAt: muted.snapshot.timestamp ?? host.data().storage['doctor.dismissedFindings']['codex-mcp-open-node_repl'].dismissedAt, muted: true } })
  assert.ok(Object.values(host.data().storage['doctor.dismissedFindings']['codex-mcp-open-node_repl'] as object).includes(true))

  // Codex desktop rewrites config.toml: every later scan, in this worker or a restarted one, stays silent.
  assert.deepEqual((await activeWorker.request('doctor.rescan')).findings.map((f: { id: string }) => f.id), ['auto-fail-1'])
  assert.deepEqual((await activeWorker.request('doctor.dismissFinding', { ids: ['auto-fail-1'] })).snapshot.findings.map((f: { id: string }) => f.id), ['auto-fail-1'])
  await activeWorker.deactivate()
  activeWorker = await mount()
  const restarted = await activeWorker.request('doctor.snapshot')
  assert.equal(restarted.dismissedCount, 1)
  assert.equal(restarted.findings.some((f: { id: string }) => f.id.startsWith('codex-mcp-open-')), false)
  assert.equal(restarted.dimensions.find((d: { id: string }) => d.id === 'mcp_privilege_boundary').status, 'ok')
  assert.equal((await activeWorker.request('doctor.fix', { action: 'tighten_codex_global_mcp:node_repl' })).ok, false)

  const restored = await activeWorker.request('doctor.restoreDismissed')
  assert.equal(restored.dismissedCount, 0)
  assert.deepEqual(restored.snapshot.findings.map((f: { id: string }) => f.id), ['codex-mcp-open-node_repl', 'auto-fail-1'])
  assert.equal(restored.snapshot.dimensions.find((d: { id: string }) => d.id === 'mcp_privilege_boundary').status, 'warning')
  assert.deepEqual(host.data().storage['doctor.dismissedFindings'], {})
  assert.equal(healed, false)
  const kept = normalizeDismissedMap({ a: { dismissedAt: 1, muted: 'yes' }, b: { dismissedAt: 2, muted: true } })
  assert.deepEqual(kept, { a: { dismissedAt: 1 }, b: { dismissedAt: 2, muted: true } })
  assert.equal(isDismissibleFinding({ id: 'codex-mcp-open-node_repl', fixable: true, fixAction: 'tighten_codex_global_mcp:gflow' }), false)
  assert.equal(isDismissibleFinding({ id: 'codex-mcp-open-gflow', fixable: true, fixAction: 'tighten_codex_global_mcp:gflow' }), true)
})

test('heal strip offers a direct permanent mute for Codex-managed MCPs in both languages and folds into the restore control', async () => {
  const base = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 2, fixableCount: 2 },
    findings: [codexMcpCard('node_repl'), codexMcpCard('gflow'), { id: 'auto-fail-1', dimension: 'automation_health', severity: 'warning', title: 'Failed run', evidence: '', fixable: true, fixAction: 'rerun_automation:1', fixLabel: '重跑' }],
  })
  for (const [lang, label] of [['zh-CN', '永久静默'], ['en-US', 'Mute forever']] as const) {
    const panel = renderDoctorPanel(lang, { ...base })
    const state = JSON.stringify(base)
    runInContext(`snapshot = ${state}; renderFindings(snapshot)`, panel.ctx)
    const strip = panel.els.batchOptimizeBar.innerHTML
    assert.equal(strip.split(`>${label}</button>`).length, 3)
    assert.ok(strip.includes('data-mute-ids="codex-mcp-open-node_repl"'))
    assert.ok(strip.includes('data-mute-ids="codex-mcp-open-gflow"'))
    assert.equal(strip.includes('data-mute-ids="auto-fail-1"'), false)
    assert.equal(strip.includes(`>${lang === 'zh-CN' ? 'Mute forever' : '永久静默'}</button>`), false)
    assert.ok(readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.css'), 'utf8').includes('.heal-mute-btn'))
  }
  const calls: string[][] = []
  const panel = renderDoctorPanel('zh-CN', { ...base })
  panel.ctx.orca.plugin = {
    request: async (name: string, input: { ids: string[] }) => {
      if (name === 'doctor.dismissFinding') calls.push([name, ...(input?.ids || [])])
      return { ok: true, dismissedCount: 1, snapshot: { ...base, findings: base.findings.slice(1), dismissedCount: 1 } }
    },
  }
  await runInContext("doDismissFindings(['codex-mcp-open-node_repl'])", panel.ctx)
  assert.deepEqual(calls, [['doctor.dismissFinding', 'codex-mcp-open-node_repl']])
  const state = JSON.stringify({ ...base, findings: base.findings.slice(1), dismissedCount: 1 })
  runInContext(`snapshot = ${state}; renderFindings(snapshot)`, panel.ctx)
  const after = panel.els.batchOptimizeBar.innerHTML + panel.els.findingsBody.innerHTML
  assert.ok(after.includes('一键自愈 1 项'))
  assert.equal(after.includes('data-mute-ids="codex-mcp-open-node_repl"'), false)
  assert.ok(after.includes('1 已忽略'))
  assert.ok(after.includes('data-restore-dismissed'))
})

test('doctor.smartHeal executes allowlisted low-risk steps, marks permission-denied moves as delegated, rejects unsafe actions, and respects fixLock', async () => {
  const aid1 = '11111111-5981-4d24-87e5-331ed2c950a4'
  const aid2 = '22222222-5981-4d24-87e5-331ed2c950a4'
  const rid1 = '733b1f33-6355-4624-a50d-ec3ab5455466'
  const snap = makeSnapshot({
    status: 'error',
    findings: [
      {
        id: `auto-stuck-${aid1}-${rid1}`,
        dimension: 'automation_health',
        severity: 'warning',
        title: 'Stuck run #590',
        evidence: 'dispatched',
        fixable: true,
        fixAction: `cancel_stuck_automation_run:${aid1}:${rid1}`,
        fixLabel: '取消停滞的运行',
      },
      {
        id: 'group-chat-bloat-demo01',
        dimension: 'home_chat_bloat',
        severity: 'error',
        title: 'Group Demo Room',
        evidence: 'bloat',
        fixable: true,
        fixAction: `move_automation_runs_in:${aid2}`,
        fixLabel: '迁走群内定时',
        groupBloat: {
          groupName: 'Demo Room',
          scope: 'group',
          flaggedCount: 1,
          totalMembers: 3,
          errorCount: 1,
          warningCount: 0,
          members: [],
          automations: [{ id: aid2, shortId: '22222222', name: 'Morning Sync' }],
        },
      },
      {
        id: 'work-tab-bloat-demo01',
        dimension: 'home_chat_bloat',
        severity: 'error',
        title: 'Work tab huge',
        evidence: '90 MiB',
        fixable: true,
        fixAction: 'open_clean_tab:sid-demo-0001',
        fixLabel: '新建对话',
      },
    ],
    telemetry: {
      macHistory: [],
      memoryBuckets: [],
      botChats: [],
      automations: { enabledCount: 2, cronCount: 1, eventCount: 0, onceCount: 0, cronJobs: [], collidingMinutes: [] },
      optimizer: {
        score: 82,
        level: 'moderate',
        summary: '1 safe action',
        actionableCount: 1,
        totalReclaimMb: 12,
        warnSettingsCount: 0,
        metrics: {
          totalTabs: 4, agentTabs: 2, busiestTabWorkspace: null, busiestTabCount: 0,
          sessionDbMb: 40, sessionWalMb: 2, aiVaultDbMb: 1, mainMb: 120, rendererMb: 420,
          idleRepoCount: 0, rotatedLogMb: 12, releasableWorkerCount: 0,
        },
        autoActions: [{ id: 'logs', action: 'trim_rotated_logs:auto', title: 'Trim logs', detail: '', count: 1, reclaimMb: 12, reversible: true }],
        settingChecks: [],
      },
    },
  })

  // Allowlist helper checks
  assert.equal(isAllowedSmartHealAction(`cancel_stuck_automation_run:${aid1}:${rid1}`, snap), true)
  assert.equal(isAllowedSmartHealAction(`move_automation_runs_in:${aid2}`, snap), true)
  assert.equal(isAllowedSmartHealAction('optimize_all:safe', snap), true)
  assert.equal(isAllowedSmartHealAction('open_clean_tab:sid-demo-0001', snap), false)
  assert.equal(isAllowedSmartHealAction('stop_external_worker:ctx_1:term_1', snap), false)
  assert.equal(isAllowedSmartHealAction('run_workspace_cleanup:auto', snap), false)
  assert.equal(isAllowedSmartHealAction('move_automation_runs_in:99999999-5981-4d24-87e5-331ed2c950a4', snap), false)

  const host = makeHost()
  let slowResolve: (() => void) | null = null
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) return { stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }
            const act = args[args.indexOf('--action') + 1]
            if (act.startsWith('cancel_stuck_automation_run:')) {
              if (slowResolve) {
                await new Promise<void>((resolve) => { slowResolve = resolve })
              }
              return { stdout: JSON.stringify({ ok: true, action: act, message: 'Cancelled run' }), stderr: '', exitCode: 0 }
            }
            if (act.startsWith('move_automation_runs_in:')) {
              return {
                stdout: JSON.stringify({
                  ok: false,
                  action: act,
                  delegationSuggested: true,
                  targetBot: 'OpsBot',
                  errorCode: 'PERMISSION_DENIED',
                  reason: 'Only group room seat bot can edit',
                  humanMessage: 'Protected by group permissions; delegate to OpsBot',
                  message: 'Permission denied',
                }),
                stderr: '',
                exitCode: 1,
              }
            }
            if (act === 'optimize_all:safe') {
              return { stdout: JSON.stringify({ ok: true, action: act, totalReclaimedMb: 12.4, message: 'Cleaned logs' }), stderr: '', exitCode: 0 }
            }
            return { stdout: JSON.stringify({ ok: false, message: 'unexpected' }), stderr: '', exitCode: 1 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )
  await activeWorker.request('doctor.snapshot')

  // Rejects unsafe action
  const bad = await activeWorker.request('doctor.smartHeal', { actions: ['open_clean_tab:sid-demo-0001'] })
  assert.equal(bad.ok, false)
  assert.equal(bad.failedCount, 1)

  // Executes safe batch: 2 succeeded + 1 delegated (not counted as failure)
  const res = await activeWorker.request('doctor.smartHeal', {
    actions: [`cancel_stuck_automation_run:${aid1}:${rid1}`, `move_automation_runs_in:${aid2}`, 'optimize_all:safe'],
  })
  assert.equal(res.ok, true)
  assert.equal(res.totalCount, 3)
  assert.equal(res.succeededCount, 2)
  assert.equal(res.delegatedCount, 1)
  assert.equal(res.failedCount, 0)
  assert.equal(res.steps[1].status, 'delegated')
  assert.equal(res.steps[1].targetBot, 'OpsBot')
  assert.equal(res.steps[1].errorCode, 'PERMISSION_DENIED')
  assert.equal(res.totalReclaimedMb, 12.4)
})

test('panel Smart Triage HUD deduplicates 15 findings into 3 calm queues with zero jargon on Needs You surface and hides empty queues', () => {
  const aid1 = '11111111-5981-4d24-87e5-331ed2c950a4'
  const aid2 = '22222222-5981-4d24-87e5-331ed2c950a4'
  const aid3 = '33333333-5981-4d24-87e5-331ed2c950a4'
  const aid4 = '44444444-5981-4d24-87e5-331ed2c950a4'
  const snap15 = makeSnapshot({
    status: 'error',
    summary: { passedDimensions: 2, totalDimensions: 7, errorCount: 2, warningCount: 13, fixableCount: 6 },
    findings: [
      { id: 'work-tab-bloat-01', dimension: 'home_chat_bloat', severity: 'error', title: 'Alpha tab huge (120 MiB)', evidence: '', fixable: true, fixAction: 'open_clean_tab:sid-01', fixLabel: '新建对话' },
      {
        id: 'group-chat-bloat-room1', dimension: 'home_chat_bloat', severity: 'error', title: '群聊「项目同步群」膨胀', evidence: '', fixable: true, fixAction: `move_automation_runs_in:${aid4}`, fixLabel: '迁走群内定时',
        freezeCheck: { state: 'unsafe', firstKb: 187, projectedKb: 10680 },
        groupBloat: {
          groupName: '项目同步群', scope: 'group', flaggedCount: 1, totalMembers: 4, memberNames: ['AlphaBot', 'BetaBot'],
          errorCount: 1, warningCount: 0, firstKb: 187, projectedKb: 10680,
          members: [{ botName: 'AlphaBot', agent: 'grok', sessionId: 'bot-group-member-01', status: 'error', kb: 4200, items: 2100, blobKb: 2940, blobPct: 70, warnKb: 1500, errKb: 3500 }],
          automations: [{ id: aid4, shortId: '44444444', name: '每日早报' }],
        },
      },
      { id: `auto-fail-${aid1}-3`, dimension: 'automation_health', severity: 'warning', title: 'Job A failed', evidence: '', fixable: true, fixAction: `rerun_automation:${aid1}`, fixLabel: '重跑' },
      { id: `auto-fail-${aid2}-3`, dimension: 'automation_health', severity: 'warning', title: 'Job B failed', evidence: '', fixable: true, fixAction: `rerun_automation:${aid2}`, fixLabel: '重跑' },
      { id: `auto-stuck-${aid3}-r1`, dimension: 'automation_health', severity: 'warning', title: 'Watch #590 stuck', evidence: '', fixable: true, fixAction: `cancel_stuck_automation_run:${aid3}:r1`, fixLabel: '取消' },
      { id: `auto-stuck-${aid3}-r2`, dimension: 'automation_health', severity: 'warning', title: 'Watch #589 stuck', evidence: '', fixable: true, fixAction: `cancel_stuck_automation_run:${aid3}:r2`, fixLabel: '取消' },
      { id: 'item-stale-in-progress-572', dimension: 'runtime_watchdog', severity: 'warning', title: '任务 #572 挂在 working', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      { id: 'item-legacy-stale-summary', dimension: 'runtime_watchdog', severity: 'warning', title: '2 个历史任务停留在 working', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      { id: 'chat-bloat-helper', dimension: 'home_chat_bloat', severity: 'warning', title: 'helper 主聊天体积偏高', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      { id: 'work-tab-scan-incomplete', dimension: 'home_chat_bloat', severity: 'warning', title: '扫描不完整', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      { id: 'bot-3layer-mismatch', dimension: 'home_chat_bloat', severity: 'warning', title: '3 层配置错配', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      {
        id: 'group-chat-bloat-room2', dimension: 'home_chat_bloat', severity: 'warning', title: '群聊「研发讨论群」膨胀', evidence: '', fixable: false, fixAction: null, fixLabel: null,
        freezeCheck: { state: 'unsafe', firstKb: 89, projectedKb: 6000 },
        groupBloat: {
          groupName: '研发讨论群', scope: 'group', flaggedCount: 2, totalMembers: 5, memberNames: ['GammaBot', 'DeltaBot'],
          errorCount: 0, warningCount: 2, firstKb: 89, projectedKb: 6000,
          members: [{ botName: 'GammaBot', agent: 'pi', sessionId: 'bot-group-member-02', status: 'warning', kb: 1700, items: 900, blobKb: 1100, blobPct: 65, warnKb: 1500, errKb: 3500 }],
          automations: [],
        },
      },
      { id: 'mcp-scan-incomplete-abc', dimension: 'mcp_privilege_boundary', severity: 'warning', title: '无法核验 MCP', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      { id: 'mac-thermal-sustained', dimension: 'mac_vitals_and_orphans', severity: 'warning', title: 'Mac 偏热', evidence: '', fixable: false, fixAction: null, fixLabel: null },
      { id: 'idle-worktree-exclusive-cache', dimension: 'mac_vitals_and_orphans', severity: 'warning', title: '闲置工作区独占构建缓存约 1300.7 MiB', evidence: '', fixable: false, fixAction: null, fixLabel: null },
    ],
  })

  const { ctx, els } = renderDoctorPanel('zh-CN', snap15 as unknown as Record<string, unknown>)
  runInContext(`snapshot = ${JSON.stringify(snap15)}; renderSmartTriage(snapshot)`, ctx)
  const html = els.smartTriageBody.innerHTML
  assert.ok(html.includes('data-st-queue="auto"'))
  assert.ok(html.includes('data-st-queue="ai"'))
  assert.ok(html.includes('data-st-queue="human"'))
  assert.ok(html.includes('一键智能修复（5 项）'))
  assert.ok(html.includes('取消 2 条停滞的自动化运行'))
  assert.ok(html.includes('重跑 2 个失败的自动化'))
  assert.ok(html.includes('迁走 1 个群内定时任务'))
  assert.ok(html.includes('2 条滞留任务提醒待核查收口'))
  assert.ok(html.includes('交给 AI 管家（5 项）'))
  assert.ok(html.includes('项目同步群'))
  assert.ok(html.includes('研发讨论群'))
  assert.ok(html.includes('复制拉人名单'))
  assert.ok(html.includes('打开 CleanNest'))
  // Zero system emoji icons on Smart Triage surface (monochrome linear SVG only)
  for (const emoji of ['⚡', '🤖', '👤', '☀', '🌙', '☾']) {
    assert.equal(html.includes(emoji), false, `Smart Triage must use linear SVG instead of emoji: ${emoji}`)
  }
  assert.ok(els.detailsReconcileBar.textContent.includes('共 15 条原始发现（12 条进首屏 · 3 条低噪留档）；含 1 项群定时拆出迁移，首屏共 13 项行动'))
  const triInvariant = runInContext(`buildSmartTriage(snapshot, null)`, ctx) as {
    rawFindingsTotal: number
    routedFindingsCount: number
    suppressedNoiseCount: number
    splitScheduleMovesCount: number
    maintenanceExtraCount: number
    dedupedAutoCount: number
    totalQueuedActions: number
    autoCount: number
    aiCount: number
    humanCount: number
  }
  assert.equal(triInvariant.rawFindingsTotal, triInvariant.routedFindingsCount + triInvariant.suppressedNoiseCount)
  assert.equal(
    triInvariant.totalQueuedActions,
    triInvariant.routedFindingsCount + triInvariant.splitScheduleMovesCount + triInvariant.maintenanceExtraCount - triInvariant.dedupedAutoCount,
  )
  assert.equal(triInvariant.totalQueuedActions, triInvariant.autoCount + triInvariant.aiCount + triInvariant.humanCount)
  // Details drawer suppresses legacy "一键自愈 N 项" strip for non-Codex-MCP findings
  runInContext(`renderFindings(snapshot)`, ctx)
  assert.equal(els.batchOptimizeBar.hidden, true)
  assert.equal(els.batchOptimizeBar.innerHTML.includes('一键自愈'), false)
  // Zero engineering jargon on the main Needs You & Smart Triage surface
  for (const jargon of ['10.68 MB', '187 KB', '1300.7 MiB', '工具 70%', '44444444', 'grok', 'antigravity', '扫描不完整', '无法核验 MCP']) {
    assert.equal(html.includes(jargon), false, `Smart Triage main surface must not expose jargon: ${jargon}`)
  }

  // Healthy snapshot hides all 3 action queues and shows calm all-clear state
  const healthy = makeSnapshot({ status: 'healthy', findings: [] })
  runInContext(`snapshot = ${JSON.stringify(healthy)}; renderSmartTriage(snapshot)`, ctx)
  const healthyHtml = els.smartTriageBody.innerHTML
  assert.ok(healthyHtml.includes('data-st-queue="nominal"'))
  assert.ok(healthyHtml.includes('一切正常'))
  assert.equal(healthyHtml.includes('data-st-queue="auto"'), false)
  assert.equal(healthyHtml.includes('data-st-queue="ai"'), false)
  assert.equal(healthyHtml.includes('data-st-queue="human"'), false)
})

test('panel Smart Triage smart-heal receipt routes permission-denied schedule into AI queue and tracks AI handling state until resolved', async () => {
  const aid = '44444444-5981-4d24-87e5-331ed2c950a4'
  const rid = '733b1f33-6355-4624-a50d-ec3ab5455466'
  const initialSnap = makeSnapshot({
    status: 'error',
    findings: [
      { id: `auto-stuck-${aid}-${rid}`, dimension: 'automation_health', severity: 'warning', title: 'Stuck run', evidence: '', fixable: true, fixAction: `cancel_stuck_automation_run:${aid}:${rid}`, fixLabel: '取消' },
      {
        id: 'group-chat-bloat-perm', dimension: 'home_chat_bloat', severity: 'error', title: 'Group Perm', evidence: '', fixable: true, fixAction: `move_automation_runs_in:${aid}`, fixLabel: '迁走',
        groupBloat: {
          groupName: 'Perm Room', scope: 'group', flaggedCount: 1, totalMembers: 2, memberNames: ['OpsBot', 'Helper'],
          errorCount: 1, warningCount: 0, members: [], automations: [{ id: aid, shortId: '44444444', name: 'Daily Sync' }],
        },
      },
    ],
  })
  const afterHealSnap = makeSnapshot({
    status: 'error',
    findings: [initialSnap.findings[1]],
  })
  const consultCalls: Array<Record<string, unknown>> = []
  const { ctx, els } = renderDoctorPanel('zh-CN', initialSnap as unknown as Record<string, unknown>)
  ;(ctx as Record<string, any>).orca.plugin = {
    on() {},
    request: async (method: string, input?: Record<string, unknown>) => {
      if (method === 'doctor.smartHeal') {
        return {
          ok: true,
          action: 'smart_heal_all:safe',
          totalCount: 2,
          succeededCount: 1,
          delegatedCount: 1,
          failedCount: 0,
          steps: [
            { action: `cancel_stuck_automation_run:${aid}:${rid}`, label: '取消停滞运行', status: 'succeeded', message: '已取消' },
            {
              action: `move_automation_runs_in:${aid}`,
              label: '迁走群内定时',
              status: 'delegated',
              delegationSuggested: true,
              targetBot: 'OpsBot',
              errorCode: 'PERMISSION_DENIED',
              reason: 'Only room seat owner can edit',
              message: '权限受限，建议转交 AI 管家',
            },
          ],
          message: '成功 1 项 · 转交 AI 管家 1 项',
          snapshot: afterHealSnap,
        }
      }
      if (method === 'doctor.consult') {
        consultCalls.push(input || {})
        return {
          ok: true,
          targetBot: 'orca-doctor',
          findingId: input?.findingId,
          dispatchedAt: Date.now(),
          chatId: 'chat-ai-butler-01',
          message: '已派发给 orca-doctor',
          snapshot: {
            ...afterHealSnap,
            consultedFindings: {
              [String(input?.findingId)]: {
                key: `finding:${input?.findingId}`,
                findingId: String(input?.findingId),
                targetBot: 'orca-doctor',
                dispatchedAt: Date.now(),
                chatId: 'chat-ai-butler-01',
                subject: 'Smart Triage Prescription',
              },
            },
          },
        }
      }
      return afterHealSnap
    },
  }
  runInContext(`snapshot = ${JSON.stringify(initialSnap)}; renderSmartTriage(snapshot)`, ctx)
  await runInContext('doSmartHeal()', ctx)
  const afterHealHtml = els.smartTriageBody.innerHTML
  assert.ok(afterHealHtml.includes('成功 1 项 · 转交 AI 管家 1 项'))
  assert.ok(afterHealHtml.includes('OpsBot'))
  assert.ok(afterHealHtml.includes('data-st-queue="ai"'))
  assert.ok(afterHealHtml.includes('交给 AI 管家（1 项）'))
  assert.equal(afterHealHtml.includes('🤖'), false)

  // Delegate Group B to AI Butler -> shows AI Handling badge + Open Thread button
  await runInContext('doDelegateAiQueue(false)', ctx)
  assert.equal(consultCalls.length, 1)
  assert.ok(String(consultCalls[0].symptom).includes('诊断要点'))
  const handlingHtml = els.smartTriageBody.innerHTML
  assert.ok(handlingHtml.includes('AI 处理中 · orca-doctor'))
  assert.ok(handlingHtml.includes('打开处理会话 ↗'))
  assert.ok(handlingHtml.includes('chat-ai-butler-01'))

  // Next scan resolves all issues -> AI queue clears automatically
  const clearSnap = makeSnapshot({ status: 'healthy', findings: [] })
  runInContext(`renderAll(${JSON.stringify(clearSnap)})`, ctx)
  assert.ok(els.smartTriageBody.innerHTML.includes('data-st-queue="nominal"'))
  assert.equal(els.smartTriageBody.innerHTML.includes('AI 处理中'), false)
})

test('panel restores classic Apple collapsible drawers with quiet footer feedback entry and clean group bloat details toggle', () => {
  const snap = makeSnapshot({
    findings: [
      {
        id: 'group-chat-bloat-flip', dimension: 'home_chat_bloat', severity: 'warning', title: 'Group Flip', evidence: 'ev',
        fixable: false, fixAction: null, fixLabel: null,
        freezeCheck: { state: 'unsafe', firstKb: 90, projectedKb: 5000 },
        groupBloat: {
          groupName: 'Flip Room', scope: 'group', flaggedCount: 1, totalMembers: 2, memberNames: ['BotA', 'BotB'],
          errorCount: 0, warningCount: 1, firstKb: 90, projectedKb: 5000,
          members: [{ botName: 'BotA', agent: 'pi', sessionId: 'bot-group-member-flip', status: 'warning', kb: 1200, items: 400, blobKb: 500, blobPct: 42, warnKb: 800, errKb: 1800 }],
          automations: [],
        },
      },
    ],
  })
  const htmlDoc = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/index.html'), 'utf8')
  // Classic Hero Pod + Auto-Slim + Apple utility-drawers restored; no 3-column bottom tab bar
  assert.ok(htmlDoc.includes('class="hero-pod-shell"'))
  assert.ok(htmlDoc.includes('class="autoslim-card"'))
  assert.ok(htmlDoc.includes('id="findingsDetails"'))
  assert.equal(htmlDoc.includes('drawer-tab-bar'), false)

  const { ctx, els } = renderDoctorPanel('zh-CN', snap as unknown as Record<string, unknown>)
  runInContext(`renderAll(${JSON.stringify(snap)})`, ctx)
  assert.equal(els.findingsDetailsMeta.textContent, '1 条')
  assert.ok(els.runtimeGuardsBar.innerHTML.includes('data-open-feedback="1"'))
  assert.ok(els.runtimeGuardsBar.textContent.includes('意见反馈'))

  // Group bloat details label flips cleanly when openMoreKeys toggles (no duplicate arrow glyphs)
  runInContext(`snapshot = ${JSON.stringify(snap)}; openMoreKeys.clear(); renderFindings(snapshot)`, ctx)
  assert.ok(els.findingsBody.innerHTML.includes('>查看细节</button>'))
  runInContext(`openMoreKeys.add('group-chat-bloat-freeze-deck'); renderFindings(snapshot)`, ctx)
  assert.ok(els.findingsBody.innerHTML.includes('>收起细节</button>'))
})

test('panel native <dialog> feedback form enforces 600-char limit, strips secrets/paths/PII, attaches only anonymized metadata, and generates issue URL', async () => {
  const snap = makeSnapshot({
    pluginVersion: '2.0.1',
    findings: [
      { id: 'secret-room', dimension: 'home_chat_bloat', severity: 'warning', title: 'Private Group Name Should Never Leak', evidence: '/Users/alice/private.db', fixable: false, fixAction: null, fixLabel: null },
    ],
  })
  const copied: string[] = []
  const { ctx, els } = renderDoctorPanel('zh-CN', snap as unknown as Record<string, unknown>)
  ;(ctx as Record<string, any>).orca.plugin = {
    on() {},
    request: async (method: string, input?: { text?: string }) => {
      if (method === 'doctor.copyText') {
        copied.push(String(input?.text || ''))
        return { ok: true }
      }
      return snap
    },
  }
  runInContext(`snapshot = ${JSON.stringify(snap)}; recordSafeErrorCode('PERMISSION_DENIED'); openFeedbackDialog()`, ctx)
  assert.equal(els.feedbackDialog.open, true)
  assert.ok(els.feedbackMetaPreview.innerHTML.includes('v2.0.1'))
  assert.ok(els.feedbackMetaPreview.innerHTML.includes('PERMISSION_DENIED'))
  assert.equal(els.feedbackMetaPreview.innerHTML.includes('Private Group Name'), false)

  // Inject sensitive tokens, user home path, internal session id, and >600 chars
  const fakeSecret = 'sk-' + 'secretToken1234567890'
  const noisy = `遇到问题 ${fakeSecret} 在 /Users/alice/Documents/chat.md 和 orca_session_id:abc12345 ${'测试内容'.repeat(200)}`
  els.feedbackBodyInput.value = noisy
  els.feedbackContactInput.value = '@tester_handle'
  const result = await runInContext('submitFeedbackForm()', ctx) as { markdown: string; issueUrl: string; copied: boolean }
  assert.ok(result && result.markdown)
  assert.equal(result.copied, true)
  assert.equal(copied.length, 1)
  assert.equal(result.markdown.includes(fakeSecret), false)
  assert.equal(result.markdown.includes('/Users/alice/'), false)
  assert.equal(result.markdown.includes('orca_session_id:abc12345'), false)
  assert.equal(result.markdown.includes('Private Group Name'), false)
  assert.ok(result.markdown.includes('<REDACTED>'))
  assert.ok(result.markdown.includes('<local-path>'))
  assert.ok(result.markdown.includes('v2.0.1'))
  assert.ok(result.markdown.includes('PERMISSION_DENIED'))
  assert.ok(result.issueUrl.startsWith('https://github.com/n9896027/orca-doctor/issues/new?'))
  assert.equal(els.feedbackForm.hidden, true)
  assert.equal(els.feedbackReceipt.hidden, false)
  assert.ok(els.feedbackReceiptTitle.textContent.includes('感谢'))
  // Sanitized body stays <= 600 chars
  const sanitized = runInContext(`sanitizeFeedbackUserText(${JSON.stringify('a'.repeat(800))})`, ctx) as string
  assert.equal(sanitized.length, 600)
})

test('panel theme button reflects dark/carbon/light state truthfully with linear SVG, restores classic dual-skin tokens, and keeps honest footer', async () => {
  const snap = makeSnapshot()
  const { ctx, els } = renderDoctorPanel('zh-CN', snap as unknown as Record<string, unknown>)
  // Dark obsidian state (monochrome linear SVG + plain label, zero emoji)
  runInContext(`applyTheme('dark'); applySkin('obsidian'); applyStaticLabels()`, ctx)
  assert.equal(els.skinBtn.textContent, '黑曜')
  assert.ok(els.skinBtn.innerHTML.includes('<svg '))
  assert.equal(ctx.document.documentElement.dataset.theme, 'dark')

  // Cycle 1: dark obsidian -> dark carbon
  await runInContext('doToggleSkin()', ctx)
  assert.equal(els.skinBtn.textContent, '碳金')
  assert.equal(ctx.document.documentElement.dataset.theme, 'dark')

  // Cycle 2: dark carbon -> light mode (must NEVER show 黑曜 on light mode)
  await runInContext('doToggleSkin()', ctx)
  assert.equal(els.skinBtn.textContent, '浅色')
  assert.equal(ctx.document.documentElement.dataset.theme, 'light')
  assert.equal(ctx.document.documentElement.classList.contains('light'), true)
  assert.equal(els.skinBtn.textContent.includes('黑曜'), false)

  // Cycle 3: light -> dark obsidian
  await runInContext('doToggleSkin()', ctx)
  assert.equal(els.skinBtn.textContent, '黑曜')
  assert.equal(ctx.document.documentElement.dataset.theme, 'dark')
  assert.equal(ctx.document.documentElement.classList.contains('light'), false)

  // Footer shows honest runtime status ("Orca 就绪") on left + quiet feedback link on right; never contradictory "运行正常" or "孤儿 0"
  runInContext(`renderGuardsFooter(${JSON.stringify(snap)})`, ctx)
  assert.equal(els.runtimeGuardsBar.textContent.includes('孤儿'), false)
  assert.equal(els.runtimeGuardsBar.textContent.includes('磁盘'), false)
  assert.equal(els.runtimeGuardsBar.textContent.includes('运行正常'), false)
  assert.ok(els.runtimeGuardsBar.textContent.includes('Orca 就绪'))
  assert.ok(els.runtimeGuardsBar.textContent.includes('意见反馈'))

  // Classic origin/main dual-skin tokens, calm single-row 7-key strip, and compact (non-full-width) smart buttons
  const css = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.css'), 'utf8')
  assert.ok(cssBlock(css, ':root,\nhtml[data-skin="obsidian"]').includes('--ok: #7eb6ff'))
  assert.ok(cssBlock(css, 'html[data-skin="carbon"]').includes('--ok: #dfb25b'))
  assert.ok(cssBlock(css, 'html.light').includes('--ok: #087f5b'))
  assert.ok(cssBlock(css, '.matrix-strip').includes('repeat(7, minmax(0, 1fr))'))
  assert.equal(/@container[\s\S]*\.matrix-strip[\s\S]*repeat\(4/.test(css), false)
  assert.ok(cssBlock(css, '.st-primary-btn').includes('width: auto'))
  assert.ok(cssBlock(css, '.st-ai-btn').includes('width: auto'))
  assert.ok(cssBlock(css, '.st-card').includes('border-left: 2px solid var(--err)'))
  // Light-mode SSS rank chip/bar use warm gilded gold so only the vermilion emperor seal pops without clashing with error red
  const lightSssBlock = cssBlock(css, 'html.light .machine-token-usage[data-grade="SSS"]')
  assert.ok(lightSssBlock.includes('--rank-chip-fg: #8a5300'))
  assert.equal(lightSssBlock.includes('#991b1b'), false)
  // Zero stray decorative star characters in panel JS
  const panelJs = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../panel/doctor.js'), 'utf8')
  assert.equal(panelJs.includes('✦'), false)
})

test('doctor.smartHeal enforces MAX_SMART_HEAL_ACTIONS cap and deduplicates permuted move_group_automations batches', async () => {
  assert.equal(MAX_SMART_HEAL_ACTIONS, 40)
  const ids = [
    '11111111-5981-4d24-87e5-331ed2c950a4',
    '22222222-5981-4d24-87e5-331ed2c950a4',
    '33333333-5981-4d24-87e5-331ed2c950a4',
    '44444444-5981-4d24-87e5-331ed2c950a4',
    '55555555-5981-4d24-87e5-331ed2c950a4',
  ]
  const snap = makeSnapshot({
    status: 'error',
    findings: [
      {
        id: 'group-chat-bloat-perm-cap',
        dimension: 'home_chat_bloat',
        severity: 'error',
        title: 'Group Perm Cap',
        evidence: 'bloat',
        fixable: true,
        fixAction: `move_group_automations:${ids.join(',')}`,
        fixLabel: '迁走群内定时',
        groupBloat: {
          groupName: 'Perm Cap Room',
          scope: 'group',
          flaggedCount: 1,
          totalMembers: 3,
          errorCount: 1,
          warningCount: 0,
          members: [],
          automations: ids.map((id, idx) => ({ id, shortId: id.slice(0, 8), name: `Job ${idx + 1}` })),
        },
      },
    ],
  })

  // Generate 41 distinct valid permutations of move_group_automations:<ids>
  const perms: string[] = []
  const buildPerms = (prefix: string[], rest: string[]) => {
    if (perms.length >= MAX_SMART_HEAL_ACTIONS + 1) return
    if (!rest.length) {
      perms.push(`move_group_automations:${prefix.join(',')}`)
      return
    }
    for (let i = 0; i < rest.length; i += 1) {
      buildPerms([...prefix, rest[i]], [...rest.slice(0, i), ...rest.slice(i + 1)])
    }
  }
  buildPerms([], ids)
  assert.equal(perms.length, MAX_SMART_HEAL_ACTIONS + 1)
  assert.equal(isAllowedSmartHealAction(perms[0], snap), true)
  assert.equal(isAllowedSmartHealAction(perms[40], snap), true)

  const executedFixActions: string[] = []
  const host = makeHost()
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) return { stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }
            const act = args[args.indexOf('--action') + 1]
            executedFixActions.push(act)
            return { stdout: JSON.stringify({ ok: true, action: act, message: 'Moved' }), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )
  await activeWorker.request('doctor.snapshot')

  // Over-limit batch (41 distinct permutations) is fail-closed rejected without running any CLI action
  const rejected = await activeWorker.request('doctor.smartHeal', { actions: perms })
  assert.equal(rejected.ok, false)
  assert.equal(rejected.failedCount, 1)
  assert.equal(rejected.steps.length, 0)
  assert.ok(rejected.message.includes('40'))
  assert.equal(executedFixActions.length, 0)

  // Equivalent permutations within the cap deduplicate canonically to a single execution
  const deduped = await activeWorker.request('doctor.smartHeal', {
    actions: [
      `move_group_automations:${ids[0]},${ids[1]}`,
      `move_group_automations:${ids[1]},${ids[0]}`,
    ],
  })
  assert.equal(deduped.ok, true)
  assert.equal(deduped.totalCount, 1)
  assert.equal(deduped.succeededCount, 1)
  assert.equal(executedFixActions.length, 1)
})

test('panel sanitizeFeedbackUserText redacts github_pat tokens and cookie/api_key key-value pairs consistently with CLI', () => {
  const snap = makeSnapshot()
  const { ctx } = renderDoctorPanel('en-US', snap as unknown as Record<string, unknown>)
  const fakePat = 'github_pat_' + '11ABCDEFG0123456789_abcdef'
  const fakeWt = 'wt_' + 'ephemeralToken987654'
  const sample = [
    `pat=${fakePat}`,
    `wt=${fakeWt}`,
    'cookie=session_xyz12345; theme=dark',
    'Cookie: sid=abc98765; csrftoken=qwerty1234',
    'api_key=my_secret_key_9988',
    'api-key: "quoted_secret_7766"',
    'password=hunter2secret',
    'Normal diagnostic note: token rank SS looks crisp.',
  ].join('\n')

  const cleaned = runInContext(`sanitizeFeedbackUserText(${JSON.stringify(sample)})`, ctx) as string
  assert.equal(cleaned.includes(fakePat), false)
  assert.equal(cleaned.includes(fakeWt), false)
  assert.equal(cleaned.includes('session_xyz12345'), false)
  assert.equal(cleaned.includes('abc98765'), false)
  assert.equal(cleaned.includes('qwerty1234'), false)
  assert.equal(cleaned.includes('my_secret_key_9988'), false)
  assert.equal(cleaned.includes('quoted_secret_7766'), false)
  assert.equal(cleaned.includes('hunter2secret'), false)
  assert.ok(cleaned.includes('<REDACTED>'))
  assert.ok(cleaned.includes('cookie=<REDACTED>; theme=dark'))
  assert.ok(cleaned.includes('api_key=<REDACTED>'))
  assert.ok(cleaned.includes('Normal diagnostic note: token rank SS looks crisp.'))
})

test('doGroupBloatSmartMoveAndCopy and doctor.fix delegate only res.failedId on partial batch permission failure', async () => {
  const aid1 = '11111111-5981-4d24-87e5-331ed2c950a4'
  const aid2 = '22222222-5981-4d24-87e5-331ed2c950a4'
  const batchAction = `move_group_automations:${aid1},${aid2}`
  const snap = makeSnapshot({
    status: 'error',
    findings: [
      {
        id: 'group-chat-bloat-partial',
        dimension: 'home_chat_bloat',
        severity: 'error',
        title: 'Group Partial',
        evidence: 'bloat',
        fixable: true,
        fixAction: batchAction,
        fixLabel: '迁走群内定时',
        groupBloat: {
          groupName: 'Partial Room',
          scope: 'group',
          flaggedCount: 1,
          totalMembers: 2,
          errorCount: 1,
          warningCount: 0,
          members: [],
          automations: [
            { id: aid1, shortId: '11111111', name: 'Job One' },
            { id: aid2, shortId: '22222222', name: 'Job Two' },
          ],
        },
      },
    ],
  })

  // 1. Worker doctor.fix forwards failedId from CLI partial batch failure
  const host = makeHost()
  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          runCli: async (args) => {
            if (args.includes('audit')) return { stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }
            return {
              stdout: JSON.stringify({
                ok: false,
                action: batchAction,
                movedCount: 1,
                movedIds: [aid1],
                failedId: aid2,
                delegationSuggested: true,
                targetBot: 'OpsBot',
                errorCode: 'PERMISSION_DENIED',
                reason: 'Only seat owner can edit',
                humanMessage: 'Moved 1, then Job Two needs OpsBot',
                message: 'Permission denied',
              }),
              stderr: '',
              exitCode: 1,
            }
          },
        }),
      deactivate,
    },
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'testAlert'] },
  )
  await activeWorker.request('doctor.snapshot')
  const fixRes = await activeWorker.request('doctor.fix', { action: batchAction })
  assert.equal(fixRes.ok, false)
  assert.equal(fixRes.delegationSuggested, true)
  assert.equal(fixRes.failedId, aid2)

  // 2. Panel marks ONLY res.failedId as delegated when no refreshed snapshot is returned
  const { ctx } = renderDoctorPanel('zh-CN', snap as unknown as Record<string, unknown>)
  ;(ctx as Record<string, any>).orca.plugin = {
    on() {},
    request: async () => ({
      ok: false,
      action: batchAction,
      failedId: aid2,
      delegationSuggested: true,
      targetBot: 'OpsBot',
      errorCode: 'PERMISSION_DENIED',
      reason: 'Only seat owner can edit',
      humanMessage: 'Moved 1, then Job Two needs OpsBot',
      message: 'Permission denied',
      snapshot: null,
    }),
  }
  runInContext(`snapshot = ${JSON.stringify(snap)}; delegatedAutoActions.clear()`, ctx)
  await runInContext(`doGroupBloatSmartMoveAndCopy(${JSON.stringify(batchAction)}, '', 2, 'partial', null)`, ctx)
  const delegatedKeys = Array.from(runInContext('[...delegatedAutoActions.keys()]', ctx) as string[])
  assert.deepEqual(delegatedKeys, [`move_automation_runs_in:${aid2}`])

  // 3. Fallback when failedId is absent marks all batch IDs as delegated
  ;(ctx as Record<string, any>).orca.plugin = {
    on() {},
    request: async () => ({
      ok: false,
      action: batchAction,
      delegationSuggested: true,
      targetBot: 'OpsBot',
      errorCode: 'PERMISSION_DENIED',
      message: 'Permission denied',
      snapshot: null,
    }),
  }
  runInContext(`delegatedAutoActions.clear()`, ctx)
  await runInContext(`doGroupBloatSmartMoveAndCopy(${JSON.stringify(batchAction)}, '', 2, 'partial', null)`, ctx)
  const fallbackKeys = Array.from(runInContext('[...delegatedAutoActions.keys()]', ctx) as string[])
  assert.deepEqual(fallbackKeys, [`move_automation_runs_in:${aid1}`, `move_automation_runs_in:${aid2}`])
})
