import { readFileSync } from 'node:fs'
import { createContext, runInContext } from 'node:vm'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, assert, mockHost, mountWorker, test, type TestWorker } from 'orca/testing'
import type { DoctorSnapshot } from './protocol'
import { appendTrendSample, avvia, computeTrend, deactivate } from './worker'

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
  let releaseSlowFix: (() => void) | null = null

  const warnSnap = makeSnapshot({
    status: 'warning',
    summary: { passedDimensions: 6, totalDimensions: 7, errorCount: 0, warningCount: 1, fixableCount: 1 },
    findings: [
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

  releaseSlowFix?.()
  const r1 = await p1
  assert.equal(r1.ok, true)
  assert.equal(r1.snapshot?.status, 'healthy')
  assert.ok(activeWorker.posts.some((p) => p.event === 'doctor.updated'))
})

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
  let releaseSlowOpt: (() => void) | null = null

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
                    message: '已完成 1/1 项在线安全优化（累计释放 12.5 MB）',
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

  releaseSlowOpt?.()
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
  let releaseFirstSend: (() => void) | null = null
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

  releaseFirstSend?.()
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
    title: '群聊「测试群」alpha-bot 会话严重膨胀 (4200.0 KB)',
    evidence: 'session=bot-group-member-demo0001, items=3200, bytes=4300800 (阈值 3500 KB), 请移出再加回刷新',
    fixable: false,
    fixAction: null,
    fixLabel: null,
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
  assert.ok(sessionFinding.title.includes('+225 MB'))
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
        { id: 'daemon_health', label: '守护进程', status: 'passed', summary: '正常' },
        { id: 'chat_health', label: '聊天', status: 'warning', summary: '偏高' },
        { id: 'automation_health', label: '调度', status: 'passed', summary: '正常' },
        { id: 'plugin_health', label: '插件', status: 'passed', summary: '正常' },
        { id: 'policy_health', label: '守则', status: 'passed', summary: '正常' },
        { id: 'permission_health', label: '权限', status: 'passed', summary: '正常' },
        { id: 'runtime_health', label: '散热', status: 'passed', summary: '正常' },
      ],
      findings: [
        {
          id: 'chat-bloat-bot',
          dimension: 'chat_health',
          severity: 'warning',
          title: 'Bot 主聊天体积偏高',
          evidence: `current=${currentKb}KB`,
          fixable: false,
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
      { id: 'runtime_watchdog', label: '守护', status: 'warning', summary: '会话库增长' },
      { id: 'home_chat_bloat', label: '聊天', status: 'ok', summary: '正常' },
      { id: 'automation_health', label: '调度', status: 'warning', summary: '失败与卡死' },
      { id: 'plugin_health', label: '插件', status: 'ok', summary: '正常' },
      { id: 'soul_and_group_hygiene', label: '守则', status: 'ok', summary: '正常' },
      { id: 'mcp_privilege_boundary', label: '权限', status: 'ok', summary: '正常' },
      { id: 'mac_vitals_and_orphans', label: '散热', status: 'ok', summary: '正常' },
    ],
    findings: [
      {
        id: 'trend-session-db-growth',
        dimension: 'runtime_watchdog',
        severity: 'warning',
        title: 'Orca 会话库增长过快',
        evidence: 'session=715MB',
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
        fixLabel: '清理僵尸运行',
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
  const els: Record<string, ReturnType<typeof makePanelEl>> = {}
  const sandbox = {
    els,
    document: {
      documentElement: {
        classList: { contains: () => false, toggle() {}, add() {}, remove() {} },
        dataset: {},
        lang: '',
      },
      getElementById: (id: string) => els[id] || (els[id] = makePanelEl()),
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
  runInContext(source, ctx, { filename: panelPath })
  runInContext(`renderBotChatsChart(${JSON.stringify(snap)})`, ctx)
  return { els, ctx }
}

function makePanelEl() {
  const classes: Record<string, boolean> = {}
  const attrs: Record<string, string> = {}
  const el = {
    hidden: false,
    textContent: '',
    innerHTML: '',
    title: '',
    dataset: {} as Record<string, string>,
    classList: {
      toggle(name: string, on?: boolean) {
        classes[name] = on ?? !classes[name]
      },
      add(name: string) {
        classes[name] = true
      },
      remove(name: string) {
        classes[name] = false
      },
      contains: (name: string) => Boolean(classes[name]),
    },
    setAttribute(key: string, value: string) {
      attrs[key] = value
    },
    getAttribute: (key: string) => attrs[key] ?? null,
    addEventListener() {},
    querySelectorAll: () => [],
    closest: () => null,
  }
  return el
}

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
