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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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

test('doctor.tuneSettings previews changes, spawns detached helper with --restart, handles clean state, and respects fixLock', async () => {
  const host = makeHost({ language: 'zh' })
  let needsTune = true
  let hasBackup = true
  const detachedCalls: Array<{ cmd: string; args: string[] }> = []
  let releaseAudit: (() => void) | null = null

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          spawnDetached: (cmd, args) => {
            detachedCalls.push({ cmd, args })
          },
          runCli: async (args) => {
            if (args.includes('audit')) {
              return { stdout: JSON.stringify(makeSnapshot()), stderr: '', exitCode: 0 }
            }
            if (args.includes('tune-settings') && args.includes('--preview')) {
              return {
                stdout: JSON.stringify({
                  ok: true,
                  mode: 'preview',
                  changedKeys: needsTune ? ['visual_blur', 'pr_auto_refresh'] : [],
                  canRestore: hasBackup,
                }),
                stderr: '',
                exitCode: 0,
              }
            }
            if (args.includes('fix')) {
              await new Promise<void>((resolve) => {
                releaseAudit = resolve
              })
              return { stdout: JSON.stringify({ ok: true, message: 'done' }), stderr: '', exitCode: 0 }
            }
            return { stdout: '{}', stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    {
      host,
      events: ['agent.status.changed', 'workspace.changed'],
      commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'],
    },
  )

  await activeWorker.request('doctor.snapshot')

  // 1. Apply spawns detached tune-settings with --apply --restart --detached-delay 1.2
  const applyRes = await activeWorker.request('doctor.tuneSettings', { mode: 'apply' })
  assert.equal(applyRes.ok, true)
  assert.equal(applyRes.scheduled, true)
  assert.equal(applyRes.mode, 'apply')
  assert.deepEqual(applyRes.changedKeys, ['visual_blur', 'pr_auto_refresh'])
  assert.equal(detachedCalls.length, 1)
  assert.ok(detachedCalls[0].args.includes('--apply'))
  assert.ok(detachedCalls[0].args.includes('--restart'))
  assert.ok(detachedCalls[0].args.includes('--detached-delay'))

  // 2. Restore spawns detached tune-settings --restore
  const restRes = await activeWorker.request('doctor.tuneSettings', { mode: 'restore' })
  assert.equal(restRes.ok, true)
  assert.equal(restRes.scheduled, true)
  assert.equal(restRes.mode, 'restore')
  assert.equal(detachedCalls.length, 2)
  assert.ok(detachedCalls[1].args.includes('--restore'))

  // 3. When nothing needs tuning, do not schedule restart
  needsTune = false
  const noopRes = await activeWorker.request('doctor.tuneSettings', { mode: 'apply' })
  assert.equal(noopRes.ok, true)
  assert.equal(noopRes.scheduled, false)
  assert.equal(detachedCalls.length, 2)

  // 4. Concurrent fixLock blocks doctor.tuneSettings cleanly
  needsTune = true
  const slowFix = activeWorker.request('doctor.fix', { action: 'dedupe_automation_triggers:auto_1' })
  const blocked = await activeWorker.request('doctor.tuneSettings', { mode: 'apply' })
  assert.equal(blocked.ok, false)
  assert.equal(blocked.scheduled, false)
  assert.ok(blocked.message.includes('进行中'))
  releaseAudit?.()
  await slowFix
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
    { host, events: ['agent.status.changed', 'workspace.changed'], commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'] },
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
      commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'],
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

test('doctor.pruneGroupFrozen previews pending bloat and schedules detached offline trim & restart', async () => {
  const host = makeHost({ language: 'zh' })
  const snap = makeSnapshot()
  const spawned: Array<{ cmd: string; args: string[] }> = []
  let pendingMsgs = 149

  activeWorker = await mountWorker(
    {
      default: (orca) =>
        avvia(orca, {
          cliScriptPath: '/tmp/fake_doctor_cli.py',
          spawnDetached: (cmd, args) => spawned.push({ cmd, args }),
          runCli: async (args) => {
            if (args.includes('prune-group-frozen') && args.includes('--preview')) {
              return {
                stdout: JSON.stringify({
                  ok: true,
                  mode: 'preview',
                  affectedGroups: pendingMsgs > 0 ? 1 : 0,
                  affectedMessages: pendingMsgs,
                  reclaimMb: pendingMsgs > 0 ? 28.9 : 0,
                  message: pendingMsgs > 0 ? '待瘦身 1 个群 / 149 条消息' : '无冗余快照',
                }),
                stderr: '',
                exitCode: 0,
              }
            }
            return { stdout: JSON.stringify(snap), stderr: '', exitCode: 0 }
          },
        }),
      deactivate,
    },
    {
      host,
      events: ['agent.status.changed', 'workspace.changed'],
      commands: ['show', 'scan', 'optimize', 'tuneSettings', 'testAlert'],
    },
  )

  const applyRes = await activeWorker.request('doctor.pruneGroupFrozen', { mode: 'apply' })
  assert.equal(applyRes.ok, true)
  assert.equal(applyRes.scheduled, true)
  assert.equal(applyRes.affectedMessages, 149)
  assert.equal(spawned.length, 1)
  assert.ok(spawned[0]!.args.includes('prune-group-frozen'))
  assert.ok(spawned[0]!.args.includes('--apply'))
  assert.ok(spawned[0]!.args.includes('--restart'))
  assert.ok(spawned[0]!.args.includes('1.2'))

  pendingMsgs = 0
  const cleanRes = await activeWorker.request('doctor.pruneGroupFrozen', { mode: 'apply' })
  assert.equal(cleanRes.ok, true)
  assert.equal(cleanRes.scheduled, false)
  assert.equal(cleanRes.affectedMessages, 0)
  assert.equal(spawned.length, 1)
})
