const api = globalThis.orca
const $ = (id) => document.getElementById(id)

const CLEANNEST_REPO_URL = 'https://github.com/n9896027/CleanNest'
const CLEANNEST_BREW_CMD = 'brew install --cask n9896027/tap/cleannest'

function applyTheme(scheme) {
  const isLight = scheme === 'light' || document.documentElement.classList.contains('light')
  document.documentElement.classList.toggle('light', isLight)
}

if (api?.on) {
  api.on('theme', (payload) => applyTheme(payload?.colorScheme))
}
applyTheme(document.documentElement.classList.contains('light') ? 'light' : 'dark')

const initialRawLocale = String(api?.locale || navigator.language || 'en').toLowerCase()
let currentLang = initialRawLocale.startsWith('zh') ? 'zh' : 'en'
let snapshot = null
let scanning = false
let switchingLang = false
let consultingForm = false
let proposingBot = false
let testingAlert = false
let showAllBots = false
const fixingActions = new Set()
const failedFixMessages = new Map()
const consultingFindings = new Set()
const failedConsultMessages = new Map()
const localConsultedFindings = new Map()
let confirmReconsultFindingId = ''
let openingConsultChatId = ''
const openDimensions = new Set()
let autoOpenedOnLoad = false
let optimizingAction = ''
let fixingAll = false
let dismissBusy = false
const openMoreKeys = new Set()
let laterTierUserPref = null
let lastRenderedLaterOpen = false

const I18N = {
  zh: {
    statusLabels: { healthy: '健康正常', warning: '存在预警', error: '存在故障', neutral: '体检中' },
    dimShort: {
      runtime_watchdog: '守护',
      home_chat_bloat: '聊天',
      automation_health: '调度',
      plugin_health: '插件',
      soul_and_group_hygiene: '守则',
      mcp_privilege_boundary: '权限',
      mac_vitals_and_orphans: '散热',
    },
    rescanBtn: '立即体检',
    rescanBusy: '体检中…',
    langSwitchLabel: 'EN',
    findingsTitle: '异常处置队列',
    findingsNone: '0 项异常',
    findingsMeta: (e, w, f) => `故障 ${e} · 预警 ${w} · 可自愈 ${f}`,
    allClear: '7 大维度运行平稳，当前无需介入处理',
    loadingFindings: '正在采集 7 维运行态基线…',
    sevErr: '故障',
    sevWarn: '预警',
    fixing: '修复并复检中…',
    retryFix: '重试修复',
    fixDefault: '一键修复',
    consultFinding: '派单深度会诊',
    consultFindingBusy: '派单中…',
    retryConsult: '重试派单',
    consultDispatched: (bot, hhmm) => `✓ 已派单 · ${bot} (${hhmm})`,
    consultDispatchedNoTime: (bot) => `✓ 已派单 · ${bot}`,
    openConsultChatBtn: '打开会诊 ↗',
    openingConsultChatBtn: '打开中…',
    reconsultBtn: '重新派单',
    reconsultConfirmMsg: (bot) => `此前已向 ${bot} 派单，确认再次新建一条深度会诊会话？`,
    reconsultConfirmBtn: '确认新建会诊',
    reconsultCancelBtn: '取消',
    lastFixFailed: (m) => `上次修复失败：${m}`,
    lastConsultFailed: (m) => `上次派单失败：${m}`,
    stepsTitle: '怎么处理',
    evidenceTitle: '查看证据',
    copySteps: '复制步骤',
    copyIssue: '复制 Issue 草稿',
    stepsCopied: '已复制处理步骤。',
    issueCopied: '已复制 Issue 草稿（已匿名，不含群名、Bot 名和消息内容），可粘贴到 Orca 官方反馈渠道。',
    copyFallback: '剪贴板不可用，请手动复制：',
    groupCount: (n) => `${n} 项`,
    quickFixBar: (txt) => `可一键处理：${txt}`,
    quickFixBtn: '一键处理',
    quickFixBusy: '处理中…',
    trendChip: (h, d) => `会话库 ${h}h ${d >= 0 ? '+' : ''}${Math.round(d)}M`,
    trendCollecting: (h) => `趋势采集中（${h}/6h）`,
    worktimeChip: (hSpan, aSpan, ratio) => (ratio ? `工时 人/机 ${hSpan} / ${aSpan} · ${ratio}×` : `工时 人/机 ${hSpan} / ${aSpan}`),
    worktimeTip: (since, hHours, aHours, ratio, spawned, prs) =>
      `起算 ${since} · 自然时长 ${hHours}h / 智能体累计 ${aHours}h${ratio ? `（等效 ${ratio}× 并行）` : ''} · 已启动 ${spawned} 次 · 已创建 ${prs} PR`,
    verdictYou: (n) => `需要你处理 ${n} 件`,
    verdictAuto: (n) => `Doctor 能代劳 ${n} 件，点一下就好`,
    verdictLater: (n) => `没有急事，${n} 件可以稍后看`,
    verdictAllClear: '一切正常，不用管',
    verdictSubAuto: (n) => `Doctor 能代劳 ${n} 件`,
    verdictSubLater: (n) => `${n} 件可以稍后`,
    tierAuto: 'Doctor 能代劳',
    tierLater: (n) => `可以稍后（${n}）`,
    fixAllBtn: '一键处理',
    fixAllBusy: '处理中…',
    fixAllDone: (ok, total) => `已处理 ${ok}/${total} 件`,
    howTo: '更多',
    more: '更多',
    dismissBtn: '忽略',
    dismissBusy: '…',
    dismissErr: (e) => `忽略失败：${e}`,
    dismissedBar: (n) => `已忽略 ${n} 项`,
    restoreDismissedBtn: '恢复显示',
    dismissAllBtn: '全部忽略',
    autoSumStuck: (n) => `清理 ${n} 个卡死自动化运行`,
    autoSumRerun: (n) => `重跑 ${n} 个失败自动化`,
    rowLimit: (cur, lim) => `${cur} / 上限 ${lim}`,
    rowLater: '可稍后',
    moreRows: (n) => `还有 ${n} 项`,
    countBadge: (e, w) => (e && w ? `${e} 严重 · ${w} 可稍后` : e ? `${e} 严重` : `${w} 项`),
    findingsTotal: (n) => `共 ${n} 项`,
    openConsultErr: (e) => `打开会诊会话失败：${e}`,
    meterCur: (v) => `当前 ${v} KB`,
    meterLimit: (v, pct) => `阈值 ${v} KB (${pct}%)`,
    sessionChip: (s) => `会话 #${s}`,
    itemsChip: (n) => `${n} 条记录`,
    matchedChip: (s) => `匹配：${s}`,
    thermalTitle: '热力与算力波形',
    legTemp: '温度 °C',
    legCpu: 'CPU %',
    avg5m: (v) => `5m 均 ${v}°C`,
    avg5mEmpty: '5m 均 --',
    cpuRange: (c, lo, hi) => `CPU ${c} · 极值 ${lo}–${hi}°C`,
    cpuOnly: (c) => `CPU ${c}`,
    nowLabel: '现在',
    limit75: '75°C 警戒线',
    noCleanNestCurve: '安装开源 CleanNest 后解锁 30m 实时硬件温度波形',
    memoryTitle: '统一内存与核心守护',
    memReclaimable: (v) => `可回收 ${v} GB`,
    memPending: '内存待采样',
    memEmpty: '暂无内存分布桶数据',
    memBasicLoad: (cpu, disk) => `系统负载 ${cpu ?? '--'}% · 磁盘余 ${disk ?? '--'} GB`,
    cnPill: '⚡ CleanNest ↗',
    cnPromoTitle: '⚡ 联动 CleanNest 解锁硬件与孤儿进程遥测',
    cnPromoDesc: '安装开源 Apple 公证工具 CleanNest，即可显示 30 分钟核心温度曲线、统一内存分层光谱与孤儿 MCP 审计（零后台打扰）。',
    cnCopyBrew: '复制 brew install 命令',
    cnBrewCopied: '已复制 CleanNest 安装命令：',
    cnOpenRepo: 'CleanNest GitHub ↗',
    cnRepoCopied: '已复制 CleanNest GitHub 仓库地址：',
    orcaOffline: '离线',
    orphansLabel: (v) => `孤儿 ${v ?? '--'}`,
    diskFreeLabel: (v) => (typeof v === 'number' ? `磁盘余 ${v} GB` : '磁盘 --'),
    fleetWsTitle: '编队节点与工作区负载',
    fleetWsSingle: (wt) => `单机本机 · ${wt} 活跃工作区`,
    fleetWsMulti: (on, tot, wt) => `${on}/${tot} 节点在线 · ${wt} 活跃工作区`,
    fleetLocalTag: '本机',
    fleetRemoteTag: '配对',
    fleetStates: { online: '在线', strained: '承压', offline: '离线' },
    orcaAppLbl: 'Orca 客户端',
    mainLbl: 'Main',
    rendererLbl: '渲染',
    helpersLbl: 'Helpers',
    wsEmpty: '暂未探测到重度工作区内存记录',
    loadingWs: '正在读取 Orca 进程与配对节点负载…',
    wsSessLbl: (n) => `${n} 会话`,
    testAlertBtn: '发送测试通知',
    testAlertBusy: '发送中…',
    testAlertCallErr: (e) => `测试通知异常：${e}`,
    pollLive: (s) => `${s}s 实时`,
    pollBg: (s) => `${s}s 后台`,
    botChatsTitle: 'Bot 主聊天水位',
    botChatsMeta: (wt, bots) => `${wt} 活跃工作区 · ${bots} Bot`,
    botChatsEmpty: '暂无 Bot 主聊天采样明细',
    botFork: (n) => `${n} 分叉`,
    botMetric: (kb, items) => `<strong>${kb} KB</strong> · ${items} 条`,
    botLimitTip: (kb) => `膨胀阈值 ${kb} KB`,
    showAllBots: (n) => `查看全部 ${n} 个 Bot`,
    showTopBots: '收起至前 6 项',
    autoTitle: '自动化错峰刻度',
    autoMeta: (e, c, ev, o) => `${e}启用 · ${c}定时 · ${ev}事件 · ${o}单次`,
    autoEmpty: '暂无自动化调度采样数据',
    extraCron: (n) => `另有 ${n} 条非标准表达式周期任务在后台运行`,
    consultTitle: '未知错误会诊与急救',
    botOnline: (name) => `● 专职接诊：${name}`,
    botFallback: (name) => `暂派 ${name}（待建专职 Bot）`,
    botNone: '未检测到 Bot（待建）',
    symptomPlaceholder: '描述新异常（如：某 Bot 无响应、卡重连…）',
    consultBtn: '派单会诊',
    consultBusy: '派单中…',
    proposeDefault: '向现有 Bot 申请创建 orca-doctor',
    proposeBusy: '正在发送申请…',
    proposeSent: '已发送创建提案（去对应 Bot 主聊天确认）',
    copyCliBtn: '复制外部终端急救命令',
    dimsTitle: '7 维临床体检凭单',
    dimsMeta: (p, t) => `${p} / ${t} 通过`,
    dimNoDetails: '无额外明细',
    rescanOk: (p, t) => `已完成全量体检（${p}/${t} 通过）。`,
    rescanErr: (e) => `体检失败：${e}`,
    panelReloadHint: '插件已在后台更新或重启：请点 Orca 窗口右上角「Doctor」按钮关闭面板，再点一次重新打开。',
    fixOkDefault: '修复成功并已复检。',
    fixErrDefault: '修复失败，请检查日志或重试。',
    fixCallErr: (e) => `修复调用异常：${e}`,
    consultNeedSymptom: '请先输入一条需要排查的未知症状描述。',
    consultErrDefault: '派单失败。',
    consultCallErr: (e) => `派单请求异常：${e}`,
    proposeDoneDefault: '请求已处理。',
    proposeCallErr: (e) => `发送创建提案失败：${e}`,
    cliCopied: '已复制外部终端急救命令（Orca 卡死时可直接粘贴到任意终端/T3 Code 运行）：',
    cliFallback: '请复制以下外部终端急救命令：',
    snapshotErr: (e) => `读取体检数据失败：${e}`,
    optTitle: '流畅度体检与一键优化',
    optScoreText: (s) => `${s} / 100`,
    optAllBtn: '⚡ 一键安全优化',
    optAllBusy: '优化并复检中…',
    optAllCleanBtn: '在线项已精简',
    optStepRun: '执行',
    optStepBusy: '执行中…',
    optReversible: '可逆',
    optMetricsTabs: (t, a, busiest, bc) =>
      busiest ? `标签 ${t}（Agent ${a} · ${busiest} ${bc}）` : `标签 ${t}（Agent ${a}）`,
    optMetricsProc: (m, r) => `Main ${Math.round(m)}M · 渲染 ${Math.round(r)}M`,
    optMetricsDb: (db, wal, vault) => `Session DB ${(db + wal).toFixed(0)}M · Vault ${vault.toFixed(0)}M`,
    optOnlineLean: '暂无可在线一键清理的冗余项（旧日志/闲置仓/滞留终端均为 0）。',
    optSettingsWarnSummary: (w, tot) => `客户端流畅度设置核查：${w}/${tot} 项建议调整（改后自动变绿）`,
    optSettingsOkSummary: (tot) => `客户端流畅度设置核查：${tot}/${tot} 项已达推荐状态`,
    optSettingsOtherOk: (n) => `✓ 其余 ${n} 项已达推荐状态`,
    optSettingsAllOk: (n) => `✓ 全部 ${n} 项已达推荐状态`,
    optSettingCur: '当前',
    optSettingRec: '建议',
    optOkDefault: '安全优化已完成并复检。',
    optErrDefault: '安全优化未全部完成，请查看详情。',
    optCallErr: (e) => `优化调用异常：${e}`,
    settingsManualHint: '请在 Orca 设置（⌘,）中按下方路径手动调整，改后自动变绿',
    copySettingsBtn: '复制待调设置清单',
    settingsChecklistCopied: '已复制待调设置与 Orca 菜单路径清单：',
  },
  en: {
    statusLabels: { healthy: 'Healthy', warning: 'Warning', error: 'Critical', neutral: 'Scanning' },
    dimShort: {
      runtime_watchdog: 'Guard',
      home_chat_bloat: 'Chats',
      automation_health: 'Cron',
      plugin_health: 'Plugs',
      soul_and_group_hygiene: 'SOUL',
      mcp_privilege_boundary: 'MCP',
      mac_vitals_and_orphans: 'Mac',
    },
    rescanBtn: 'Scan',
    rescanBusy: 'Scanning…',
    langSwitchLabel: '中',
    findingsTitle: 'Action Queue',
    findingsNone: '0 issues',
    findingsMeta: (e, w, f) => `${e} err · ${w} warn · ${f} fixable`,
    allClear: 'All 7 diagnostic dimensions passed. No manual intervention required.',
    loadingFindings: 'Collecting 7-dimension runtime baseline…',
    sevErr: 'ERR',
    sevWarn: 'WARN',
    fixing: 'Fixing & Rescanning…',
    retryFix: 'Retry Fix',
    fixDefault: 'Auto-Fix',
    consultFinding: 'Diagnose via Bot',
    consultFindingBusy: 'Dispatching…',
    retryConsult: 'Retry Dispatch',
    consultDispatched: (bot, hhmm) => `✓ Dispatched · ${bot} (${hhmm})`,
    consultDispatchedNoTime: (bot) => `✓ Dispatched · ${bot}`,
    openConsultChatBtn: 'Open chat ↗',
    openingConsultChatBtn: 'Opening…',
    reconsultBtn: 'Re-dispatch',
    reconsultConfirmMsg: (bot) => `Already dispatched to ${bot}. Start another diagnostic thread?`,
    reconsultConfirmBtn: 'Confirm New Thread',
    reconsultCancelBtn: 'Cancel',
    lastFixFailed: (m) => `Last fix failed: ${m}`,
    lastConsultFailed: (m) => `Last dispatch failed: ${m}`,
    stepsTitle: 'How to fix',
    evidenceTitle: 'Evidence',
    copySteps: 'Copy steps',
    copyIssue: 'Copy issue draft',
    stepsCopied: 'Steps copied.',
    issueCopied: 'Issue draft copied (anonymized: no group names, bot names, or message text). Paste it into an Orca feedback channel.',
    copyFallback: 'Clipboard unavailable; copy manually:',
    groupCount: (n) => `${n} items`,
    quickFixBar: (txt) => `Ready to fix: ${txt}`,
    quickFixBtn: 'Fix now',
    quickFixBusy: 'Fixing…',
    trendChip: (h, d) => `Session DB ${h}h ${d >= 0 ? '+' : ''}${Math.round(d)}M`,
    trendCollecting: (h) => `Collecting trend (${h}/6h)`,
    worktimeChip: (hSpan, aSpan, ratio) => (ratio ? `Worktime Human/AI ${hSpan} / ${aSpan} · ${ratio}×` : `Worktime Human/AI ${hSpan} / ${aSpan}`),
    worktimeTip: (since, hHours, aHours, ratio, spawned, prs) =>
      `Since ${since} · Wall ${hHours}h / Agent ${aHours}h${ratio ? ` (${ratio}× parallel)` : ''} · ${spawned} spawned · ${prs} PRs`,
    verdictYou: (n) => `${n} thing${n > 1 ? 's' : ''} need${n > 1 ? '' : 's'} you`,
    verdictAuto: (n) => `Doctor can handle ${n} item${n > 1 ? 's' : ''} in one click`,
    verdictLater: (n) => `Nothing urgent · ${n} can wait`,
    verdictAllClear: 'All good, nothing to do',
    verdictSubAuto: (n) => `Doctor can handle ${n}`,
    verdictSubLater: (n) => `${n} can wait`,
    tierAuto: 'Doctor can handle',
    tierLater: (n) => `Can wait (${n})`,
    fixAllBtn: 'Fix all',
    fixAllBusy: 'Fixing…',
    fixAllDone: (ok, total) => `Handled ${ok}/${total}`,
    howTo: 'More',
    more: 'More',
    dismissBtn: 'Dismiss',
    dismissBusy: '…',
    dismissErr: (e) => `Failed to dismiss: ${e}`,
    dismissedBar: (n) => `${n} dismissed`,
    restoreDismissedBtn: 'Restore',
    dismissAllBtn: 'Dismiss all',
    autoSumStuck: (n) => `Clear ${n} stuck automation run${n > 1 ? 's' : ''}`,
    autoSumRerun: (n) => `Rerun ${n} failed automation${n > 1 ? 's' : ''}`,
    rowLimit: (cur, lim) => `${cur} / limit ${lim}`,
    rowLater: 'can wait',
    moreRows: (n) => `${n} more`,
    countBadge: (e, w) => (e && w ? `${e} critical · ${w} can wait` : e ? `${e} critical` : `${w} items`),
    findingsTotal: (n) => `${n} total`,
    openConsultErr: (e) => `Failed to open diagnostic chat: ${e}`,
    meterCur: (v) => `Current ${v} KB`,
    meterLimit: (v, pct) => `Limit ${v} KB (${pct}%)`,
    sessionChip: (s) => `Session #${s}`,
    itemsChip: (n) => `${n} items`,
    matchedChip: (s) => `Matched: ${s}`,
    thermalTitle: 'Thermal & CPU Waveform',
    legTemp: 'Temp °C',
    legCpu: 'CPU %',
    avg5m: (v) => `5m avg ${v}°C`,
    avg5mEmpty: '5m avg --',
    cpuRange: (c, lo, hi) => `CPU ${c} · ${lo}–${hi}°C`,
    cpuOnly: (c) => `CPU ${c}`,
    nowLabel: 'Now',
    limit75: '75°C threshold',
    noCleanNestCurve: 'Install open-source CleanNest to unlock 30m Apple Silicon thermal waveform',
    memoryTitle: 'Unified Memory & Guards',
    memReclaimable: (v) => `Free ${v} GB`,
    memPending: 'Memory pending',
    memEmpty: 'No memory bucket telemetry available',
    memBasicLoad: (cpu, disk) => `CPU load ${cpu ?? '--'}% · Disk free ${disk ?? '--'} GB`,
    cnPill: '⚡ CleanNest ↗',
    cnPromoTitle: '⚡ Unlock Hardware Thermal & Orphan MCP Telemetry with CleanNest',
    cnPromoDesc: 'Install open-source notarized CleanNest for macOS to enable live 30m temperature curves, unified memory spectrum, and orphan MCP auditing.',
    cnCopyBrew: 'Copy brew install',
    cnBrewCopied: 'Copied CleanNest install command:',
    cnOpenRepo: 'CleanNest GitHub ↗',
    cnRepoCopied: 'Copied CleanNest GitHub URL:',
    orcaOffline: 'offline',
    orphansLabel: (v) => `Orphans ${v ?? '--'}`,
    diskFreeLabel: (v) => (typeof v === 'number' ? `Disk ${v} GB` : 'Disk --'),
    fleetWsTitle: 'Fleet & Active Workspaces',
    fleetWsSingle: (wt) => `Local host · ${wt} active`,
    fleetWsMulti: (on, tot, wt) => `${on}/${tot} online · ${wt} active`,
    fleetLocalTag: 'Local',
    fleetRemoteTag: 'Paired',
    fleetStates: { online: 'Online', strained: 'Strained', offline: 'Offline' },
    orcaAppLbl: 'Orca App',
    mainLbl: 'Main',
    rendererLbl: 'Renderer',
    helpersLbl: 'Helpers',
    wsEmpty: 'No heavy workspace load detected',
    loadingWs: 'Reading Orca & workspace telemetry…',
    wsSessLbl: (n) => `${n} sess`,
    testAlertBtn: 'Test Alert',
    testAlertBusy: 'Sending…',
    testAlertCallErr: (e) => `Test alert failed: ${e}`,
    pollLive: (s) => `${s}s live`,
    pollBg: (s) => `${s}s bg`,
    botChatsTitle: 'Bot Context Gauges',
    botChatsMeta: (wt, bots) => `${wt} active · ${bots} bots`,
    botChatsEmpty: 'No bot Home Chat samples found',
    botFork: (n) => `${n} fork`,
    botMetric: (kb, items) => `<strong>${kb} KB</strong> · ${items}`,
    botLimitTip: (kb) => `Bloat limit ${kb} KB`,
    showAllBots: (n) => `Show all ${n} bots`,
    showTopBots: 'Show top 6',
    autoTitle: '60m Cron Distribution',
    autoMeta: (e, c, ev, o) => `${e} on · ${c} cron · ${ev} evt · ${o} 1x`,
    autoEmpty: 'No automation schedule telemetry',
    extraCron: (n) => `+${n} non-standard interval job(s) running in background`,
    consultTitle: 'Diagnosis & External Rescue',
    botOnline: (name) => `● Dedicated: ${name}`,
    botFallback: (name) => `Fallback: ${name}`,
    botNone: 'No bots found yet',
    symptomPlaceholder: 'Describe issue (e.g., stuck bot, stalled worker)…',
    consultBtn: 'Diagnose',
    consultBusy: 'Sending…',
    proposeDefault: 'Propose Dedicated orca-doctor Bot',
    proposeBusy: 'Sending proposal…',
    proposeSent: 'Proposal sent (confirm card in Bot Home Chat)',
    copyCliBtn: 'Copy External Rescue CLI',
    dimsTitle: '7-Dimension Clinical Report',
    dimsMeta: (p, t) => `${p} / ${t} passed`,
    dimNoDetails: 'No extra details',
    rescanOk: (p, t) => `Full audit complete (${p}/${t} passed).`,
    rescanErr: (e) => `Audit failed: ${e}`,
    panelReloadHint: 'Plugin was updated or restarted: click the "Doctor" button in Orca’s top-right toolbar to close this panel, then click it again to reopen.',
    fixOkDefault: 'Fix applied and re-verified.',
    fixErrDefault: 'Fix failed. Check logs or retry.',
    fixCallErr: (e) => `Fix invocation failed: ${e}`,
    consultNeedSymptom: 'Enter a symptom description first.',
    consultErrDefault: 'Dispatch failed.',
    consultCallErr: (e) => `Dispatch error: ${e}`,
    proposeDoneDefault: 'Proposal handled.',
    proposeCallErr: (e) => `Failed to send proposal: ${e}`,
    cliCopied: 'Copied external rescue command (run outside Orca if it freezes):',
    cliFallback: 'Copy this external rescue CLI command:',
    snapshotErr: (e) => `Failed to load audit snapshot: ${e}`,
    optTitle: 'Performance Optimizer',
    optScoreText: (s) => `${s} / 100`,
    optAllBtn: '⚡ 1-Click Optimize',
    optAllBusy: 'Optimizing…',
    optAllCleanBtn: 'All Clean',
    optStepRun: 'Run',
    optStepBusy: 'Running…',
    optReversible: 'Reversible',
    optMetricsTabs: (t, a, busiest, bc) =>
      busiest ? `Tabs ${t} (${a} agent · ${busiest} ${bc})` : `Tabs ${t} (${a} agent)`,
    optMetricsProc: (m, r) => `Main ${Math.round(m)}M · Rend ${Math.round(r)}M`,
    optMetricsDb: (db, wal, vault) => `Session DB ${(db + wal).toFixed(0)}M · Vault ${vault.toFixed(0)}M`,
    optOnlineLean: 'No safe online cleanups pending (rotated logs, stale repos & reclaimable workers are clear).',
    optSettingsWarnSummary: (w, tot) => `Client Performance Settings: ${w}/${tot} recommended to tune (auto-updates)`,
    optSettingsOkSummary: (tot) => `Client Performance Settings: ${tot}/${tot} optimal`,
    optSettingsOtherOk: (n) => `✓ ${n} other setting${n > 1 ? 's' : ''} optimal`,
    optSettingsAllOk: (n) => `✓ All ${n} settings optimal`,
    optSettingCur: 'Now',
    optSettingRec: 'Target',
    optOkDefault: 'Safe optimization complete and re-verified.',
    optErrDefault: 'Optimization did not finish cleanly.',
    optCallErr: (e) => `Optimize call failed: ${e}`,
    settingsManualHint: 'Adjust manually in Orca Settings (⌘,) using the paths below; lights turn green automatically',
    copySettingsBtn: 'Copy settings checklist',
    settingsChecklistCopied: 'Copied recommended settings & menu paths:',
  },
}

function t() {
  return I18N[currentLang] || I18N.en
}

const MEM_COLORS = {
  localModelRuntime: 'var(--c-model)',
  generalApps: 'var(--c-apps)',
  agentAndMCPStack: 'var(--c-agent)',
  kernelWiredAndCompressed: 'var(--c-kern)',
  containersAndVMs: 'var(--c-vm)',
  freeAndReclaimable: 'var(--c-free)',
}

function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function showBanner(tone, message, codeText = '') {
  const el = $('feedbackBanner')
  if (!message) {
    el.hidden = true
    el.innerHTML = ''
    return
  }
  el.hidden = false
  el.dataset.tone = tone
  el.innerHTML =
    escapeHtml(message) + (codeText ? `<code>${escapeHtml(codeText)}</code>` : '')
}

function statusGlyph(status) {
  if (status === 'error') return '✕'
  if (status === 'warning') return '!'
  return '✓'
}

function applyStaticLabels() {
  const dict = t()
  document.documentElement.lang = currentLang === 'zh' ? 'zh-CN' : 'en'
  $('langBtn').textContent = dict.langSwitchLabel
  $('rescanBtn').textContent = scanning ? dict.rescanBusy : dict.rescanBtn
  $('findingsTitle').textContent = dict.findingsTitle
  if ($('optimizerTitle')) $('optimizerTitle').textContent = dict.optTitle
  $('thermalTitle').textContent = dict.thermalTitle
  $('legTempLbl').textContent = dict.legTemp
  $('legCpuLbl').textContent = dict.legCpu
  $('memoryTitle').textContent = dict.memoryTitle
  if ($('fleetWsTitle')) $('fleetWsTitle').textContent = dict.fleetWsTitle
  if ($('loadingWsNote')) $('loadingWsNote').textContent = dict.loadingWs
  $('botChatsTitle').textContent = dict.botChatsTitle
  $('autoRulerTitle').textContent = dict.autoTitle
  $('consultTitle').textContent = dict.consultTitle
  $('symptomInput').placeholder = dict.symptomPlaceholder
  $('consultBtn').textContent = consultingForm ? dict.consultBusy : dict.consultBtn
  if ($('testAlertBtn')) $('testAlertBtn').textContent = testingAlert ? dict.testAlertBusy : dict.testAlertBtn
  $('copyCliBtn').textContent = dict.copyCliBtn
  $('dimsTitle').textContent = dict.dimsTitle
  if ($('loadingFindingsNote')) {
    $('loadingFindingsNote').textContent = dict.loadingFindings
  }
  if (!snapshot) {
    $('statusBadge').textContent = dict.statusLabels.neutral
    $('findingsMeta').textContent = dict.findingsNone
  }
}

function renderHeaderAndMatrix(snap) {
  const dict = t()
  const dot = $('pulseDot')
  const badge = $('statusBadge')
  dot.dataset.state = snap.status
  badge.dataset.state = snap.status
  badge.textContent = dict.statusLabels[snap.status] || snap.status

  const timeOnly = String(snap.generatedAtText || '').split(' ').pop() || '--:--:--'
  $('scanStamp').textContent = timeOnly

  const strip = $('matrixStrip')
  const dims = snap.dimensions || []
  const dimCounts = new Map()
  for (const f of snap.findings || []) {
    if (f?.dimension) dimCounts.set(f.dimension, (dimCounts.get(f.dimension) || 0) + 1)
  }
  strip.innerHTML = dims
    .map((d) => {
      const label = dict.dimShort[d.id] || d.title.slice(0, 4)
      const count = dimCounts.get(d.id) || 0
      const glyph = d.status !== 'ok' && count > 1 ? `${statusGlyph(d.status)}${count}` : statusGlyph(d.status)
      return `
        <button
          type="button"
          class="matrix-cell is-${escapeHtml(d.status)}"
          data-jump-dim="${escapeHtml(d.id)}"
          title="${escapeHtml(d.title)}: ${escapeHtml(d.summary)}"
        >
          <span class="matrix-icon" aria-hidden="true">${escapeHtml(glyph)}</span>
          <span class="matrix-lbl">${escapeHtml(label)}</span>
        </button>
      `
    })
    .join('')
}

function parseEvidenceForDisplay(finding, botChats, groupChats) {
  const dict = t()
  const raw = String(finding.evidence || '').trim()
  const chips = []
  let prose = ''

  if (/^(?:session|items|bytes|matched)=/i.test(raw)) {
    const parts = raw.split(',').map((s) => s.trim()).filter(Boolean)
    for (const part of parts) {
      const mSession = /^session=([A-Za-z0-9_-]+)$/i.exec(part)
      const mItems = /^items=(\d+)$/i.exec(part)
      const mBytes = /^bytes=(\d+)(?:\s*\((.+)\))?$/i.exec(part)
      const mMatched = /^matched=(.+)$/i.exec(part)
      if (mSession) {
        chips.push(dict.sessionChip(mSession[1]))
      } else if (mItems) {
        chips.push(dict.itemsChip(mItems[1]))
      } else if (mBytes) {
        if (mBytes[2]) chips.push(mBytes[2])
      } else if (mMatched) {
        chips.push(dict.matchedChip(mMatched[1].trim()))
      } else if (part.length <= 28 && !/\s/.test(part)) {
        chips.push(part)
      } else {
        prose = prose ? `${prose} · ${part}` : part
      }
    }
  } else {
    prose = raw
  }

  let meter = null
  const isHomeBloat = finding.id?.startsWith('chat-bloat-')
  const isGroupBloat = finding.id?.startsWith('group-chat-bloat-')
  if (finding.dimension === 'home_chat_bloat' && (isHomeBloat || isGroupBloat)) {
    const mTitleKb = /\(([0-9.]+)\s*KB\)/i.exec(finding.title || '')
    const mThreshKb = /(?:阈值|建议\s*<|limit|target\s*<)\s*([0-9.]+)\s*KB/i.exec(raw) || /([0-9.]+)\s*KB/i.exec(raw)
    let curKb = mTitleKb ? Number(mTitleKb[1]) : null
    let limitKb = mThreshKb ? Number(mThreshKb[1]) : null
    if ((curKb == null || limitKb == null) && isHomeBloat && Array.isArray(botChats)) {
      const matched = botChats.find((b) => (finding.title || '').startsWith(b.name))
      if (matched) {
        curKb = matched.kb
        limitKb = finding.severity === 'error' ? matched.errKb : matched.warnKb
      }
    }
    if ((curKb == null || limitKb == null) && isGroupBloat && Array.isArray(groupChats)) {
      const matched = groupChats.find(
        (g) => (finding.title || '').includes(g.groupName) && (finding.title || '').includes(g.botName),
      )
      if (matched) {
        curKb = matched.kb
        limitKb = finding.severity === 'error' ? matched.errKb : matched.warnKb
      }
    }
    if (curKb && limitKb && limitKb > 0) {
      const pct = Math.round((curKb / limitKb) * 100)
      const scaleMax = Math.max(limitKb * 1.45, curKb * 1.05)
      meter = {
        curKb,
        limitKb,
        pct,
        fillPct: Math.min(100, Math.round((curKb / scaleMax) * 100)),
        tickPct: Math.min(98, Math.round((limitKb / scaleMax) * 100)),
      }
    }
  }

  return { chips, prose, meter }
}

function formatClockHHMM(tsMs) {
  if (typeof tsMs !== 'number' || !Number.isFinite(tsMs) || tsMs <= 0) return ''
  const d = new Date(tsMs)
  if (Number.isNaN(d.getTime())) return ''
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

function getConsultedRecord(snap, findingId) {
  if (!findingId) return null
  const fromSnap = snap?.consultedFindings?.[findingId]
  if (fromSnap && typeof fromSnap === 'object') return fromSnap
  return localConsultedFindings.get(findingId) || null
}

function isBatchAutoFixable(f) {
  return Boolean(f && f.fixable && f.fixAction && !String(f.fixAction).startsWith('rerun_automation:'))
}

function isDismissibleFinding(f) {
  return Boolean(f && f.id && (!f.fixable || String(f.fixAction || '').startsWith('rerun_automation:')))
}

function groupFindings(findings) {
  const groups = []
  const byKey = new Map()
  for (const f of findings || []) {
    const key = f.groupKey || `single:${f.id}`
    let g = byKey.get(key)
    if (!g) {
      g = { key, items: [] }
      byKey.set(key, g)
      groups.push(g)
    }
    g.items.push(f)
  }
  for (const g of groups) {
    g.items.sort((a, b) => (a.severity === 'error' ? 0 : 1) - (b.severity === 'error' ? 0 : 1))
    g.errorCount = g.items.filter((f) => f.severity === 'error').length
    g.severity = g.errorCount > 0 ? 'error' : 'warning'
    g.lead = g.items[0]
    g.fixable = g.items.every((f) => f.fixable && f.fixAction)
    g.autoBatchable = g.items.every(isBatchAutoFixable)
  }
  return groups
}

function mergeGroupSteps(items) {
  const maxLen = Math.max(0, ...items.map((f) => (Array.isArray(f.steps) ? f.steps.length : 0)))
  const out = []
  const seen = new Set()
  for (let i = 0; i < maxLen; i += 1) {
    for (const f of items) {
      const step = Array.isArray(f.steps) ? f.steps[i] : undefined
      if (typeof step === 'string' && step && !seen.has(step)) {
        seen.add(step)
        out.push(step)
      }
    }
  }
  return out
}

function fmtKb(kb) {
  const n = Number(kb) || 0
  return n >= 1024 ? `${(n / 1024).toFixed(1)} MB` : `${Math.round(n)} KB`
}

/** Sort every finding into: Doctor can do it / needs you / can wait. */
function triageFindings(snap) {
  const groups = groupFindings(snap.findings)
  const autoItems = []
  const you = []
  const later = []
  for (const g of groups) {
    if (g.autoBatchable) {
      for (const f of g.items) autoItems.push({ kind: 'fix', label: f.summary || f.title, action: f.fixAction })
    } else if (g.severity === 'error') {
      you.push(g)
    } else {
      later.push(g)
    }
  }
  for (const a of snap.telemetry?.optimizer?.autoActions || []) {
    autoItems.push({ kind: 'optimize', label: a.title, action: a.action })
  }
  return { autoItems, you, later }
}

function fixButtonHtml(f) {
  const dict = t()
  const actionKey = f.fixAction || ''
  if (!f.fixable || !actionKey) return ''
  const isFixing = fixingActions.has(actionKey)
  const failMsg = failedFixMessages.get(actionKey)
  const label = isFixing ? dict.fixing : failMsg ? dict.retryFix : f.fixLabel || dict.fixDefault
  return `<button type="button" class="btn btn-primary btn-compact" data-fix="${escapeHtml(actionKey)}" ${isFixing ? 'disabled' : ''}>${escapeHtml(label)}</button>`
}

function consultActionsHtml(f, snap) {
  const dict = t()
  const isConsultingThis = consultingFindings.has(f.id)
  const consultFailMsg = failedConsultMessages.get(f.id) || ''
  const consulted = getConsultedRecord(snap, f.id)
  const isConfirmingReconsult = confirmReconsultFindingId === f.id
  let actionHtml = ''
  let confirmHtml = ''
  if (isConsultingThis) {
    actionHtml = `<button type="button" class="btn btn-ghost btn-compact" data-consult-finding="${escapeHtml(f.id)}" disabled>${escapeHtml(dict.consultFindingBusy)}</button>`
  } else if (consulted) {
    const hhmm = formatClockHHMM(consulted.dispatchedAt)
    const botName = consulted.targetBot || 'bot'
    const badgeText = hhmm ? dict.consultDispatched(botName, hhmm) : dict.consultDispatchedNoTime(botName)
    const isOpeningThis = Boolean(consulted.chatId) && openingConsultChatId === consulted.chatId
    const openBtnHtml = consulted.chatId
      ? `<button type="button" class="btn btn-secondary btn-compact" data-open-consult-bot="${escapeHtml(botName)}" data-open-consult-chat="${escapeHtml(consulted.chatId)}" ${isOpeningThis ? 'disabled' : ''}>${escapeHtml(isOpeningThis ? dict.openingConsultChatBtn : dict.openConsultChatBtn)}</button>`
      : ''
    const reconsultArmHtml = isConfirmingReconsult
      ? ''
      : `<button type="button" class="btn btn-ghost btn-compact" data-reconsult-arm="${escapeHtml(f.id)}">${escapeHtml(dict.reconsultBtn)}</button>`
    actionHtml = `
      <span class="consult-dispatched-badge" title="${escapeHtml(consulted.subject || badgeText)}">${escapeHtml(badgeText)}</span>
      ${openBtnHtml}${reconsultArmHtml}`
    if (isConfirmingReconsult) {
      confirmHtml = `
        <div class="finding-reconsult-confirm">
          <p class="opt-tune-note">${escapeHtml(dict.reconsultConfirmMsg(botName))}</p>
          <div class="opt-tune-actions">
            <button type="button" class="btn btn-warn-confirm btn-compact" data-reconsult-confirm="${escapeHtml(f.id)}">${escapeHtml(dict.reconsultConfirmBtn)}</button>
            <button type="button" class="btn btn-ghost btn-compact" data-reconsult-cancel="1">${escapeHtml(dict.reconsultCancelBtn)}</button>
          </div>
        </div>`
    }
  } else {
    const consultLabel = consultFailMsg ? dict.retryConsult : dict.consultFinding
    actionHtml = `<button type="button" class="btn btn-ghost btn-compact" data-consult-finding="${escapeHtml(f.id)}">${escapeHtml(consultLabel)}</button>`
  }
  return { actionHtml, confirmHtml, consultFailMsg }
}

function summarizeAutoItems(autoItems, dict) {
  let stuckCount = 0
  let rerunCount = 0
  const ordered = []
  for (const item of autoItems) {
    const act = String(item.action || '')
    if (act.startsWith('cancel_stuck_automation_run:')) {
      if (stuckCount === 0) ordered.push({ kind: 'stuck' })
      stuckCount += 1
    } else if (act.startsWith('rerun_automation:')) {
      if (rerunCount === 0) ordered.push({ kind: 'rerun' })
      rerunCount += 1
    } else {
      ordered.push({ kind: 'single', label: item.label })
    }
  }
  return ordered.map((entry) => {
    if (entry.kind === 'stuck') return dict.autoSumStuck(stuckCount)
    if (entry.kind === 'rerun') return dict.autoSumRerun(rerunCount)
    return entry.label
  })
}

function renderAutoTier(tri) {
  const dict = t()
  if (!tri.autoItems.length) return ''
  const lines = summarizeAutoItems(tri.autoItems, dict)
  const shown = lines.slice(0, 3)
  const extra = lines.length - shown.length
  const busy = fixingAll || Boolean(optimizingAction) || fixingActions.size > 0
  return `
    <section class="tier tier-auto">
      <div class="tier-row">
        <div class="tier-main">
          <span class="tier-label">${escapeHtml(dict.tierAuto)}</span>
          <ul class="tier-auto-list">
            ${shown.map((lbl) => `<li>${escapeHtml(lbl)}</li>`).join('')}
            ${extra > 0 ? `<li class="is-more">${escapeHtml(dict.moreRows(extra))}</li>` : ''}
          </ul>
        </div>
        <button type="button" class="btn btn-primary btn-compact" data-fix-all="1" ${busy ? 'disabled' : ''}>${escapeHtml(busy ? dict.fixAllBusy : dict.fixAllBtn)}</button>
      </div>
    </section>`
}

function rowsHtml(g, maxRows) {
  const dict = t()
  const rows = g.items.slice(0, maxRows)
  const rest = g.items.length - rows.length
  return `
    <ul class="tri-rows">
      ${rows
        .map((f) => {
          const isErr = f.severity === 'error'
          const m = f.metric
          const size =
            m && Number(m.currentKb) > 0 && Number(m.limitKb) > 0
              ? dict.rowLimit(fmtKb(m.currentKb), fmtKb(m.limitKb))
              : ''
          const laterTag = !isErr && g.errorCount > 0 ? `<span class="tri-later-tag">${escapeHtml(dict.rowLater)}</span>` : ''
          return `
            <li class="tri-row">
              <i class="tri-dot ${isErr ? 'is-err' : 'is-warn'}" aria-hidden="true"></i>
              <span class="tri-row-text">${escapeHtml(f.summary || f.title)}${laterTag}</span>
              ${size ? `<span class="tri-row-size">${escapeHtml(size)}</span>` : ''}
            </li>`
        })
        .join('')}
      ${rest > 0 ? `<li class="tri-row tri-row-more">${escapeHtml(dict.moreRows(rest))}</li>` : ''}
    </ul>`
}

function detailsHtml(g, snap, label, openByDefault) {
  const dict = t()
  const steps = mergeGroupSteps(g.items)
  const issueDraft = g.items.map((f) => f.issueDraft).find((d) => d && d.title && d.body)
  const consult = consultActionsHtml(g.lead, snap)
  const failHint = consult.consultFailMsg
    ? `<span class="finding-fail-hint">${escapeHtml(dict.lastConsultFailed(consult.consultFailMsg))}</span>`
    : ''
  const buttons = [
    steps.length > 1 ? `<button type="button" class="btn btn-secondary btn-compact" data-copy-steps="${escapeHtml(g.key)}">${escapeHtml(dict.copySteps)}</button>` : '',
    issueDraft ? `<button type="button" class="btn btn-secondary btn-compact" data-copy-issue="${escapeHtml(g.key)}">${escapeHtml(dict.copyIssue)}</button>` : '',
    consult.actionHtml,
  ]
    .filter(Boolean)
    .join('')
  return `
    <details class="tri-more" data-more-key="${escapeHtml(g.key)}" ${openByDefault ? 'open' : ''}>
      <summary>${escapeHtml(label)}</summary>
      ${steps.length ? `<ol class="tri-steps">${steps.map((s) => `<li>${escapeHtml(s)}</li>`).join('')}</ol>` : ''}
      <details class="finding-evidence-fold">
        <summary>${escapeHtml(dict.evidenceTitle)}</summary>
        ${g.items.map((f) => `<p class="finding-evidence">${escapeHtml(f.evidence)}</p>`).join('')}
      </details>
      ${failHint}
      <div class="finding-actions">${buttons}</div>
      ${consult.confirmHtml}
    </details>`
}

function groupTitleOf(g) {
  const dict = t()
  if (g.items.length > 1) return `${g.lead.groupTitle || g.lead.title} · ${dict.groupCount(g.items.length)}`
  return g.lead.title
}

function dismissBtnHtml(g) {
  const dict = t()
  const ids = g.items.filter(isDismissibleFinding).map((f) => f.id)
  if (!ids.length) return ''
  return `<button type="button" class="btn btn-ghost btn-compact tri-dismiss-btn" data-dismiss-ids="${escapeHtml(ids.join(','))}" ${dismissBusy ? 'disabled' : ''}>${escapeHtml(dict.dismissBtn)}</button>`
}

function renderYouCard(g, snap) {
  const dict = t()
  const isOpen = openMoreKeys.has(g.key)
  const m = g.items.length === 1 ? g.lead.metric : null
  const metricLine =
    m && Number(m.currentKb) > 0 && Number(m.limitKb) > 0
      ? `<span class="tri-single-metric">${escapeHtml(dict.rowLimit(fmtKb(m.currentKb), fmtKb(m.limitKb)))}</span>`
      : ''
  return `
    <article class="tri-card is-you" data-dim="${escapeHtml(g.lead.dimension || '')}">
      <div class="tri-card-top">
        <h3 class="tri-title">${escapeHtml(groupTitleOf(g))}</h3>
        ${dismissBtnHtml(g)}
      </div>
      ${g.lead.hint || metricLine ? `<p class="tri-hint">${escapeHtml(g.lead.hint || '')}${metricLine}</p>` : ''}
      ${g.items.length > 1 ? rowsHtml(g, 4) : ''}
      ${detailsHtml(g, snap, dict.more, isOpen)}
    </article>`
}

function renderLaterTier(tri, snap) {
  const dict = t()
  if (!tri.later.length) return ''
  const laterItemCount = tri.later.reduce((sum, g) => sum + g.items.length, 0)
  const defaultOpen = !tri.you.length && !tri.autoItems.length
  const tierOpen = laterTierUserPref !== null ? laterTierUserPref : defaultOpen
  lastRenderedLaterOpen = tierOpen
  const allDismissIds = tri.later.flatMap((g) => g.items.filter(isDismissibleFinding).map((f) => f.id))
  const dismissAllHtml =
    allDismissIds.length > 1
      ? `<button type="button" class="btn-link tier-dismiss-all" data-dismiss-ids="${escapeHtml(allDismissIds.join(','))}" ${dismissBusy ? 'disabled' : ''}>${escapeHtml(dict.dismissAllBtn)}</button>`
      : ''
  const items = tri.later
    .map((g) => {
      const isOpen = openMoreKeys.has(g.key)
      const oneLine = g.lead.hint || g.lead.summary || ''
      const fixHtml = g.items.length === 1 && g.lead.fixable && g.lead.fixAction ? fixButtonHtml(g.lead) : ''
      return `
        <div class="tri-later-item" data-dim="${escapeHtml(g.lead.dimension || '')}">
          <div class="tri-later-head">
            <span class="tri-later-title">${escapeHtml(groupTitleOf(g))}</span>
            <span class="tri-later-actions">${fixHtml}${dismissBtnHtml(g)}</span>
          </div>
          ${oneLine ? `<p class="tri-hint is-muted">${escapeHtml(oneLine)}</p>` : ''}
          ${g.items.length > 1 ? rowsHtml(g, 4) : ''}
          ${detailsHtml(g, snap, dict.more, isOpen)}
        </div>`
    })
    .join('')
  return `
    <details class="tier tier-later" ${tierOpen ? 'open' : ''}>
      <summary class="tier-later-summary"><span>${escapeHtml(dict.tierLater(laterItemCount))}</span>${dismissAllHtml}</summary>
      <div class="tier-later-body">${items}</div>
    </details>`
}

function renderDismissedFooter(count) {
  const dict = t()
  if (!count) return ''
  return `
    <div class="dismissed-bar">
      <span>${escapeHtml(dict.dismissedBar(count))}</span>
      <button type="button" class="btn-link" data-restore-dismissed="1" ${dismissBusy ? 'disabled' : ''}>${escapeHtml(dict.restoreDismissedBtn)}</button>
    </div>`
}

function renderFindings(snap) {
  const dict = t()
  const meta = $('findingsMeta')
  const listEl = $('findingsBody')
  const total = snap.findings.length
  const dismissedCount = Number(snap.dismissedCount) || 0
  const tri = triageFindings(snap)
  meta.textContent = total ? dict.findingsTotal(total) : dict.findingsNone

  if (!tri.autoItems.length && !tri.you.length && !tri.later.length) {
    listEl.innerHTML = `
      <div class="verdict is-ok">
        <span class="verdict-dot" aria-hidden="true"></span>
        <span class="verdict-text"><strong>${escapeHtml(dict.verdictAllClear)}</strong></span>
        ${dismissedCount > 0 ? `<button type="button" class="btn-link verdict-restore" data-restore-dismissed="1" ${dismissBusy ? 'disabled' : ''}>${escapeHtml(`${dict.dismissedBar(dismissedCount)} · ${dict.restoreDismissedBtn}`)}</button>` : ''}
      </div>`
    return
  }

  const youHtml = tri.you.length
    ? `<section class="tier tier-you">${tri.you.map((g) => renderYouCard(g, snap)).join('')}</section>`
    : ''
  listEl.innerHTML = renderAutoTier(tri) + youHtml + renderLaterTier(tri, snap) + renderDismissedFooter(dismissedCount)
}

async function doDismissFindings(ids) {
  if (dismissBusy || !api?.plugin || !ids?.length) return
  dismissBusy = true
  if (snapshot) renderFindings(snapshot)
  try {
    const res = await api.plugin.request('doctor.dismissFinding', { ids })
    if (res?.snapshot) renderAll(res.snapshot)
  } catch (err) {
    showBanner('err', t().dismissErr(err?.message || err))
  } finally {
    dismissBusy = false
    if (snapshot) renderFindings(snapshot)
  }
}

async function doRestoreDismissed() {
  if (dismissBusy || !api?.plugin) return
  dismissBusy = true
  if (snapshot) renderFindings(snapshot)
  try {
    const res = await api.plugin.request('doctor.restoreDismissed')
    if (res?.snapshot) renderAll(res.snapshot)
  } catch (err) {
    showBanner('err', t().dismissErr(err?.message || err))
  } finally {
    dismissBusy = false
    if (snapshot) renderFindings(snapshot)
  }
}

async function doFixAll() {
  if (fixingAll || !api?.plugin || !snapshot) return
  const dict = t()
  const tri = triageFindings(snapshot)
  if (!tri.autoItems.length) return
  fixingAll = true
  renderFindings(snapshot)
  let ok = 0
  let lastSnap = null
  const failures = []
  try {
    for (const item of tri.autoItems.filter((a) => a.kind === 'fix')) {
      try {
        const res = await api.plugin.request('doctor.fix', { action: item.action })
        if (res?.snapshot) lastSnap = res.snapshot
        if (res?.ok) ok += 1
        else failures.push(res?.message || item.label)
      } catch (err) {
        failures.push(err?.message || String(err))
      }
    }
    if (tri.autoItems.some((a) => a.kind === 'optimize')) {
      const optCount = tri.autoItems.filter((a) => a.kind === 'optimize').length
      try {
        const res = await api.plugin.request('doctor.optimize', { action: 'optimize_all:safe' })
        if (res?.snapshot) lastSnap = res.snapshot
        if (res?.ok) ok += optCount
        else failures.push(res?.message || 'optimize')
      } catch (err) {
        failures.push(err?.message || String(err))
      }
    }
  } finally {
    fixingAll = false
    laterTierUserPref = null
    if (lastSnap) renderAll(lastSnap)
    else if (snapshot) renderFindings(snapshot)
  }
  const msg = dict.fixAllDone(ok, tri.autoItems.length)
  showBanner(failures.length ? 'err' : 'ok', failures.length ? `${msg}：${failures[0]}` : msg)
}

async function copyQuiet(text, okMsg) {
  const dict = t()
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      showBanner('ok', okMsg)
      return
    }
  } catch {
    // clipboard restricted inside the panel frame
  }
  showBanner('ok', dict.copyFallback, text)
}

function renderThermalChart(snap) {
  const dict = t()
  const mac = snap.vitals.mac || {}
  const hist = snap.telemetry?.macHistory || []
  const headEl = $('thermalHeadline')
  const cpuEl = $('cpuHeadline')
  const wrapEl = $('thermalChartWrap')

  const tNow = mac.tempNowC
  const tAvg = mac.temp5mAvgC
  const hot =
    (mac.thermalState && mac.thermalState !== 'nominal' && mac.thermalState !== 'unknown') ||
    (typeof tAvg === 'number' && tAvg >= 75)
  const severe = typeof tAvg === 'number' && tAvg >= 88
  const toneClass = severe ? 'is-err' : hot ? 'is-warn' : 'is-ok'

  const nowStr = typeof tNow === 'number' ? `${tNow.toFixed(1)}°C` : typeof mac.cpuPercent === 'number' ? `CPU ${mac.cpuPercent.toFixed(1)}%` : '--°C'
  const avgStr = typeof tAvg === 'number' ? dict.avg5m(tAvg.toFixed(1)) : mac.cleannestInstalled ? dict.avg5mEmpty : (mac.diskFreeGb != null ? dict.diskFreeLabel(mac.diskFreeGb) : '')
  const fanStr = typeof mac.fanRpm === 'number' ? `${mac.fanRpm} RPM` : ''
  headEl.innerHTML = `
    <span class="kpi-num ${toneClass}">${escapeHtml(nowStr)}</span>
    ${avgStr ? `<span class="kpi-pill">${escapeHtml(avgStr)}</span>` : ''}
    ${fanStr ? `<span class="kpi-pill">${escapeHtml(fanStr)}</span>` : ''}
  `

  const cpuVal = typeof mac.cpuPercent === 'number' ? `${mac.cpuPercent.toFixed(1)}%` : '--%'
  if (hist.length >= 2) {
    const temps = hist.map((p) => p.tempC).filter((n) => typeof n === 'number')
    const minT = Math.min(...temps).toFixed(1)
    const maxT = Math.max(...temps).toFixed(1)
    cpuEl.textContent = dict.cpuRange(cpuVal, minT, maxT)
  } else {
    cpuEl.textContent = dict.cpuOnly(cpuVal)
  }

  if (hist.length < 2) {
    if (typeof tNow !== 'number') {
      const cpuNum = typeof mac.cpuPercent === 'number' ? Math.min(100, Math.max(4, Math.round(mac.cpuPercent))) : null
      wrapEl.innerHTML =
        cpuNum !== null
          ? `
            <div class="thermo-fallback">
              <div class="thermo-track">
                <div class="thermo-fill" style="width:${cpuNum}%;background:var(--info)"></div>
              </div>
              <div class="finding-meter-labels">
                <span>${escapeHtml(dict.memBasicLoad(mac.cpuPercent?.toFixed(1), mac.diskFreeGb))}</span>
                <span>100%</span>
              </div>
            </div>
          `
          : `<p class="empty-inline">${escapeHtml(dict.noCleanNestCurve)}</p>`
      return
    }
    const fillPct = Math.min(100, Math.max(4, Math.round(((tNow - 25) / 75) * 100)))
    wrapEl.innerHTML = `
      <div class="thermo-fallback">
        <div class="thermo-track">
          <div class="thermo-fill ${toneClass === 'is-ok' ? '' : toneClass}" style="width:${fillPct}%"></div>
        </div>
        <div class="finding-meter-labels">
          <span>25°C</span>
          <span>${escapeHtml(dict.limit75)}</span>
          <span>100°C</span>
        </div>
      </div>
    `
    return
  }

  const W = 360
  const H = 92
  const padL = 6
  const padR = 34
  const padT = 10
  const padB = 18
  const plotW = W - padL - padR
  const plotH = H - padT - padB

  const temps = hist.map((p) => p.tempC)
  const rawMin = Math.min(...temps)
  const rawMax = Math.max(...temps)
  const yMin = Math.floor(Math.min(35, rawMin - 4) / 5) * 5
  const yMax = Math.ceil(Math.max(80, rawMax + 5) / 5) * 5
  const spanY = Math.max(10, yMax - yMin)

  const xOf = (idx) => padL + (idx / (hist.length - 1)) * plotW
  const yTempOf = (tVal) => padT + (1 - (tVal - yMin) / spanY) * plotH
  const yCpuOf = (c) => padT + (1 - Math.min(100, Math.max(0, c)) / 100) * plotH

  const tempPts = hist.map((p, i) => [Number(xOf(i).toFixed(1)), Number(yTempOf(p.tempC).toFixed(1))])
  const tempLinePath = tempPts.map((pt, i) => `${i === 0 ? 'M' : 'L'}${pt[0]},${pt[1]}`).join(' ')
  const areaBottom = padT + plotH
  const tempAreaPath = `${tempLinePath} L${tempPts[tempPts.length - 1][0]},${areaBottom} L${tempPts[0][0]},${areaBottom} Z`

  const cpuPts = hist
    .map((p, i) => (typeof p.cpuPct === 'number' ? [Number(xOf(i).toFixed(1)), Number(yCpuOf(p.cpuPct).toFixed(1))] : null))
    .filter(Boolean)
  const cpuLinePath =
    cpuPts.length >= 2
      ? cpuPts.map((pt, i) => `${i === 0 ? 'M' : 'L'}${pt[0]},${pt[1]}`).join(' ')
      : ''

  const yThresh = Number(yTempOf(75).toFixed(1))
  const midVal = Math.round((yMin + yMax) / 2)
  const yMid = Number(yTempOf(midVal).toFixed(1))

  const spanMin = Math.max(1, Math.round((hist[hist.length - 1].ts - hist[0].ts) / 60))
  const midMin = Math.max(1, Math.round(spanMin / 2))
  const lastPt = tempPts[tempPts.length - 1]
  const strokeColor = severe ? 'var(--err)' : hot ? 'var(--warn)' : 'var(--ok)'

  wrapEl.innerHTML = `
    <svg class="tele-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(dict.thermalTitle)}">
      <defs>
        <linearGradient id="tempAreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${strokeColor}" stop-opacity="0.24" />
          <stop offset="100%" stop-color="${strokeColor}" stop-opacity="0.01" />
        </linearGradient>
      </defs>
      <line class="svg-grid" x1="${padL}" y1="${padT}" x2="${padL + plotW}" y2="${padT}" />
      <line class="svg-grid" x1="${padL}" y1="${yMid}" x2="${padL + plotW}" y2="${yMid}" />
      <line class="svg-grid" x1="${padL}" y1="${areaBottom}" x2="${padL + plotW}" y2="${areaBottom}" />
      <line class="svg-thresh" x1="${padL}" y1="${yThresh}" x2="${padL + plotW}" y2="${yThresh}" />
      <text class="svg-axis-lbl" x="${padL + plotW + 4}" y="${padT + 4}">${yMax}°</text>
      <text class="svg-thresh-lbl" x="${padL + plotW + 4}" y="${yThresh + 3}">75°</text>
      <text class="svg-axis-lbl" x="${padL + plotW + 4}" y="${areaBottom + 3}">${yMin}°</text>
      ${cpuLinePath ? `<path class="svg-cpu-line" d="${cpuLinePath}" />` : ''}
      <path d="${tempAreaPath}" fill="url(#tempAreaGrad)" />
      <path class="svg-temp-line ${toneClass}" d="${tempLinePath}" />
      <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="5" fill="${strokeColor}" opacity="0.22" />
      <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="2.7" fill="${strokeColor}" />
      <text class="svg-axis-lbl" x="${padL}" y="${H - 3}">-${spanMin}m</text>
      <text class="svg-axis-lbl" x="${padL + plotW / 2}" y="${H - 3}" text-anchor="middle">-${midMin}m</text>
      <text class="svg-axis-lbl" x="${padL + plotW}" y="${H - 3}" text-anchor="end">${escapeHtml(dict.nowLabel)}</text>
    </svg>
  `
}

function shortDaemonName(label) {
  const parts = String(label || '').split('.')
  if (parts.length >= 3) return parts.slice(2).join('.')
  return label
}

function renderMemoryAndGuards(snap) {
  const dict = t()
  const mac = snap.vitals.mac || {}
  const rt = snap.vitals.runtime || {}
  const metaEl = $('memPressureMeta')
  const wrapEl = $('memoryBarWrap')
  const guardsEl = $('runtimeGuardsBar')
  const cnBadge = $('cnBadgeBtn')
  const cnPromo = $('cnPromoBox')

  const press = mac.memoryPressure || 'unknown'
  const freeStr = typeof mac.freeReclaimableGb === 'number' ? dict.memReclaimable(mac.freeReclaimableGb) : dict.memPending
  metaEl.textContent = `${freeStr} · ${press}`

  const cnInstalled = mac.cleannestInstalled !== false
  cnBadge.textContent = dict.cnPill
  cnBadge.hidden = !cnInstalled

  if (!cnInstalled) {
    cnPromo.hidden = false
    cnPromo.innerHTML = `
      <div class="cn-promo-title">${escapeHtml(dict.cnPromoTitle)}</div>
      <div class="cn-promo-desc">${escapeHtml(dict.cnPromoDesc)}</div>
      <div class="cn-promo-actions">
        <button type="button" class="btn btn-primary" data-cn-action="brew">${escapeHtml(dict.cnCopyBrew)}</button>
        <button type="button" class="btn btn-secondary" data-cn-action="repo">${escapeHtml(dict.cnOpenRepo)}</button>
      </div>
    `
  } else {
    cnPromo.hidden = true
    cnPromo.innerHTML = ''
  }

  let buckets = snap.telemetry?.memoryBuckets || []
  if (!buckets.length && (typeof mac.localModelGb === 'number' || typeof mac.freeReclaimableGb === 'number')) {
    const model = mac.localModelGb || 0
    const free = mac.freeReclaimableGb || 0
    const total = Math.max(1, model + free)
    buckets = [
      ...(model > 0
        ? [{ kind: 'localModelRuntime', label: currentLang === 'zh' ? '本地模型运行时' : 'Local Model Runtime', gb: model, share: model / total }]
        : []),
      ...(free > 0
        ? [{ kind: 'freeAndReclaimable', label: currentLang === 'zh' ? '空闲与可回收缓存' : 'Free & Reclaimable', gb: free, share: free / total }]
        : []),
    ]
  }

  if (!buckets.length) {
    wrapEl.innerHTML = `<p class="empty-inline">${escapeHtml(dict.memEmpty)}</p>`
  } else {
    const segsHtml = buckets
      .map((b) => {
        const pct = Math.max(0.5, Number((b.share * 100).toFixed(2)))
        const color = MEM_COLORS[b.kind] || 'var(--muted)'
        return `<span class="mem-seg" style="flex:${pct} 0 3px;background:${color}" title="${escapeHtml(b.label)} ${Number(b.gb || 0).toFixed(1)} GB (${Math.round(b.share * 100)}%)"></span>`
      })
      .join('')

    const legendHtml = buckets
      .map((b) => {
        const color = MEM_COLORS[b.kind] || 'var(--muted)'
        const pctText = Math.round((b.share || 0) * 100)
        const gbText = Number(b.gb || 0).toFixed(1)
        return `
          <div class="mem-leg-row">
            <span class="mem-leg-left">
              <i class="mem-dot" style="background:${color}"></i>
              <span class="mem-leg-name">${escapeHtml(b.label)}</span>
            </span>
            <span class="mem-leg-val">${gbText} GB · ${pctText}%</span>
          </div>
        `
      })
      .join('')

    wrapEl.innerHTML = `
      <div class="mem-spectrum" role="img" aria-label="${escapeHtml(dict.memoryTitle)}">${segsHtml}</div>
      <div class="mem-legend">${legendHtml}</div>
    `
  }

  const rtOk = rt.appRunning && rt.runtimeReachable && rt.graphReady
  const orph = mac.orphanMcpCount
  const orphTone = typeof orph === 'number' && orph > 0 ? 'is-warn' : 'is-ok'
  const diskStr = dict.diskFreeLabel(mac.diskFreeGb)

  const daemonPills = (rt.daemons || [])
    .slice(0, 4)
    .map((d) => {
      const name = shortDaemonName(d.label)
      return `<span class="guard-pill" title="${escapeHtml(d.label)}"><i class="guard-dot ${d.ok ? 'is-ok' : 'is-warn'}"></i>${escapeHtml(name)}</span>`
    })
    .join('')

  const orphanPill = cnInstalled
    ? `<span class="guard-pill"><i class="guard-dot ${orphTone}"></i>${escapeHtml(dict.orphansLabel(orph))}</span>`
    : ''

  guardsEl.innerHTML = `
    <span class="guard-pill"><i class="guard-dot ${rtOk ? 'is-ok' : 'is-err'}"></i>Orca ${rt.pid ? `PID ${rt.pid}` : dict.orcaOffline}</span>
    ${daemonPills}
    ${orphanPill}
    <span class="guard-pill">${escapeHtml(diskStr)}</span>
  `
}

function renderBotChatsChart(snap) {
  const dict = t()
  const wk = snap.vitals.workers || {}
  const bots = snap.telemetry?.botChats || []
  const metaEl = $('botChatsMeta')
  const listEl = $('botChatsList')
  const footEl = $('botChatsFoot')
  const toggleBtn = $('toggleAllBotsBtn')

  metaEl.textContent = dict.botChatsMeta(wk.activeWorktreeCount, wk.botCount)

  if (!bots.length) {
    footEl.hidden = true
    listEl.innerHTML = `<p class="empty-inline">${escapeHtml(dict.botChatsEmpty)}</p>`
    return
  }

  const maxKb = Math.max(...bots.map((b) => Number(b.kb) || 0))
  const scaleMax = Math.max(960, maxKb * 1.08)
  const visible = showAllBots ? bots : bots.slice(0, 6)

  listEl.innerHTML = visible
    .map((b) => {
      const fillPct = Math.min(100, Math.max(1.5, Number((((b.kb || 0) / scaleMax) * 100).toFixed(1))))
      const tickPct = Math.min(98, Number((((b.errKb || 900) / scaleMax) * 100).toFixed(1)))
      const forkTag = b.forkCount > 0 ? `<span class="bot-fork-tag">${escapeHtml(dict.botFork(b.forkCount))}</span>` : ''
      return `
        <div class="bot-row is-${escapeHtml(b.status)}">
          <div class="bot-row-top">
            <span class="bot-ident">
              <span class="bot-name">${escapeHtml(b.name)}</span>
              <span class="bot-agent-tag">${escapeHtml(b.agent)}</span>
              ${forkTag}
            </span>
            <span class="bot-metric">${dict.botMetric(Number(b.kb || 0).toFixed(1), b.items)}</span>
          </div>
          <div class="bot-track">
            <div class="bot-fill" style="width:${fillPct}%"></div>
            <div class="bot-thresh-tick" style="left:${tickPct}%" title="${escapeHtml(dict.botLimitTip(b.errKb))}"></div>
          </div>
        </div>
      `
    })
    .join('')

  if (bots.length > 6) {
    footEl.hidden = false
    toggleBtn.textContent = showAllBots ? dict.showTopBots : dict.showAllBots(bots.length)
  } else {
    footEl.hidden = true
  }
}

function pad2(n) {
  return String(n).padStart(2, '0')
}

function formatCronMoment(job) {
  const mins = (job.minutes || []).map((m) => `:${pad2(m)}`).join('/')
  if (job.hourly) {
    return job.hourSpec === '*' ? mins : `${job.hourSpec}h ${mins}`
  }
  const h = /^\d+$/.test(String(job.hourSpec || '')) ? pad2(Number(job.hourSpec)) : job.hourSpec
  return `${h}:${pad2(job.minutes?.[0] ?? 0)}`
}

function renderAutomationRuler(snap) {
  const dict = t()
  const auto = snap.telemetry?.automations
  const metaEl = $('autoMeta')
  const wrapEl = $('autoRulerWrap')

  if (!auto) {
    metaEl.textContent = '--'
    wrapEl.innerHTML = `<p class="empty-inline">${escapeHtml(dict.autoEmpty)}</p>`
    return
  }

  metaEl.textContent = dict.autoMeta(auto.enabledCount, auto.cronCount, auto.eventCount, auto.onceCount)

  const W = 360
  const H = 48
  const padL = 12
  const padR = 12
  const rulerW = W - padL - padR
  const baseY = 26
  const xOfMin = (m) => Number((padL + (m / 59) * rulerW).toFixed(1))

  let nowMin = null
  const mTime = /\b(\d{2}):(\d{2}):\d{2}\b/.exec(snap.generatedAtText || '')
  if (mTime) nowMin = Number(mTime[2])

  const collideSet = new Set(auto.collidingMinutes || [])
  const minuteStacks = new Map()
  const pins = []
  for (const job of auto.cronJobs || []) {
    for (const m of job.minutes || []) {
      const idx = minuteStacks.get(m) || 0
      minuteStacks.set(m, idx + 1)
      pins.push({ job, m, stack: idx })
    }
  }

  const ticksHtml = [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 59]
    .map((m) => {
      const x = xOfMin(m)
      const major = m === 0 || m === 15 || m === 30 || m === 45 || m === 59
      const h = major ? 6 : 3
      const lbl = major ? `<text class="svg-axis-lbl" x="${x}" y="${H - 3}" text-anchor="middle">:${pad2(m)}</text>` : ''
      return `<line x1="${x}" y1="${baseY}" x2="${x}" y2="${baseY + h}" stroke="var(--line)" stroke-width="1" />${lbl}`
    })
    .join('')

  const nowHtml =
    nowMin !== null
      ? (() => {
          const nx = xOfMin(nowMin)
          return `<polygon points="${nx - 3},3 ${nx + 3},3 ${nx},8" fill="var(--accent)" /><line x1="${nx}" y1="8" x2="${nx}" y2="${baseY}" stroke="var(--accent)" stroke-width="1" opacity="0.5" />`
        })()
      : ''

  const pinsHtml = pins
    .map(({ job, m, stack }) => {
      const x = xOfMin(m)
      const cy = Math.max(6, baseY - 8 - stack * 7)
      const isCollide = collideSet.has(m)
      const isPi = job.agent === 'pi'
      const color = isCollide ? 'var(--err)' : isPi ? 'var(--ok)' : 'var(--info)'
      const ring = isCollide ? `<circle cx="${x}" cy="${cy}" r="6" fill="none" stroke="var(--err)" stroke-width="1.2" />` : ''
      const stem = stack === 0 ? `<line x1="${x}" y1="${cy}" x2="${x}" y2="${baseY}" stroke="${color}" stroke-width="1.2" opacity="0.65" />` : ''
      const shape = job.hourly
        ? `<circle cx="${x}" cy="${cy}" r="3.2" fill="${color}" />`
        : `<circle cx="${x}" cy="${cy}" r="2.8" fill="var(--surface)" stroke="${color}" stroke-width="1.6" />`
      return `<g><title>${escapeHtml(job.name)} (${escapeHtml(job.rrule)})</title>${stem}${ring}${shape}</g>`
    })
    .join('')

  const chipsHtml = (auto.cronJobs || [])
    .map((job) => {
      const isCollide = (job.minutes || []).some((m) => collideSet.has(m))
      const dotCls = isCollide ? 'is-collide' : !job.hourly ? 'is-daily' : job.agent === 'pi' ? 'is-pi' : ''
      return `
        <div class="cron-chip ${isCollide ? 'is-collide' : ''}" title="${escapeHtml(job.name)} · ${escapeHtml(job.rrule)}">
          <i class="cron-dot ${dotCls}" aria-hidden="true"></i>
          <span class="cron-time">${escapeHtml(formatCronMoment(job))}</span>
          <span class="cron-name">${escapeHtml(job.name)}</span>
        </div>
      `
    })
    .join('')

  const extraCron = auto.cronCount - (auto.cronJobs || []).length
  const noteHtml =
    extraCron > 0 ? `<p class="cron-note">${escapeHtml(dict.extraCron(extraCron))}</p>` : ''

  wrapEl.innerHTML = `
    <svg class="tele-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(dict.autoTitle)}">
      <line x1="${padL}" y1="${baseY}" x2="${padL + rulerW}" y2="${baseY}" stroke="var(--line)" stroke-width="1.4" />
      ${ticksHtml}
      ${nowHtml}
      ${pinsHtml}
    </svg>
    <div class="cron-chips">${chipsHtml}</div>
    ${noteHtml}
  `
}

function renderConsultSection(snap) {
  const dict = t()
  const wk = snap.vitals.workers || {}
  const botMeta = $('botStateMeta')
  const proposeBtn = $('proposeBotBtn')

  if (wk.doctorBotExists && wk.doctorBotName) {
    botMeta.className = 'bot-route-pill is-online'
    botMeta.textContent = dict.botOnline(wk.doctorBotName)
    proposeBtn.hidden = true
  } else if (wk.fallbackBotName) {
    botMeta.className = 'bot-route-pill'
    botMeta.textContent = dict.botFallback(wk.fallbackBotName)
    proposeBtn.hidden = false
    proposeBtn.disabled = proposingBot
    if (proposingBot) {
      proposeBtn.textContent = dict.proposeBusy
    } else if (snap.proposeBotRequestedAt) {
      proposeBtn.textContent = dict.proposeSent
    } else {
      proposeBtn.textContent = dict.proposeDefault
    }
  } else {
    botMeta.className = 'bot-route-pill'
    botMeta.textContent = dict.botNone
    proposeBtn.hidden = true
  }
}

function renderDimensions(snap) {
  const dict = t()
  $('dimsMeta').textContent = dict.dimsMeta(snap.summary.passedDimensions, snap.summary.totalDimensions)
  if (!autoOpenedOnLoad) {
    for (const d of snap.dimensions) {
      if (d.status !== 'ok') openDimensions.add(d.id)
    }
    autoOpenedOnLoad = true
  }

  const list = $('dimsList')
  const prevScroll = list.scrollTop
  list.innerHTML = snap.dimensions
    .map((d) => {
      const isOpen = openDimensions.has(d.id)
      const detailsHtml = (d.details || []).map((line) => `<li>${escapeHtml(line)}</li>`).join('')
      return `
        <details class="dim-item" id="dim-${escapeHtml(d.id)}" data-dim="${escapeHtml(d.id)}" data-status="${escapeHtml(d.status)}" ${isOpen ? 'open' : ''}>
          <summary class="dim-summary">
            <span class="dim-glyph is-${escapeHtml(d.status)}" aria-hidden="true">${statusGlyph(d.status)}</span>
            <span class="dim-title-wrap">
              <span class="dim-title">${escapeHtml(d.title)}</span>
              <span class="dim-sub">${escapeHtml(d.summary)}</span>
            </span>
            <svg class="dim-chev" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg>
          </summary>
          <ul class="dim-details">${detailsHtml || `<li>${escapeHtml(dict.dimNoDetails)}</li>`}</ul>
        </details>
      `
    })
    .join('')
  list.scrollTop = prevScroll
}

function formatMbCompact(mb) {
  const n = Number(mb) || 0
  if (n >= 1024) return `${(n / 1024).toFixed(2)} GB`
  return `${Math.round(n)} MB`
}

function renderFleetAndWorkspaces(snap) {
  const dict = t()
  const metaEl = $('fleetWsMeta')
  const nodesEl = $('fleetNodesWrap')
  const appEl = $('orcaAppBarWrap')
  const listEl = $('workspacesList')
  if (!metaEl || !nodesEl || !appEl || !listEl) return

  const nodes = snap.telemetry?.fleetNodes || []
  const appProc = snap.telemetry?.orcaProcess || null
  const workspaces = snap.telemetry?.busiestWorkspaces || []
  const onlineCount = nodes.filter((n) => n.status === 'online' || n.status === 'strained').length
  const totalActiveWt = nodes.reduce((acc, n) => acc + (Number(n.activeWorktrees) || 0), 0)

  if (nodes.length > 1) {
    metaEl.textContent = dict.fleetWsMulti(onlineCount, nodes.length, totalActiveWt)
    nodesEl.hidden = false
    nodesEl.innerHTML = nodes
      .map((n) => {
        const cls = n.status === 'offline' ? 'is-offline' : n.status === 'strained' ? 'is-strained' : 'is-online'
        const stTone = n.status === 'offline' ? 'is-err' : n.status === 'strained' ? 'is-warn' : 'is-ok'
        const roleTxt = n.isLocal ? dict.fleetLocalTag : dict.fleetRemoteTag
        const stTxt = dict.fleetStates[n.status] || n.status
        const metricsHtml =
          n.status === 'offline'
            ? `<div class="fleet-last">${escapeHtml(n.lastReadingText || n.note || '--')}</div>`
            : `<div class="fleet-node-metrics">CPU ${n.cpuPercent ?? '--'}% · RAM ${n.memoryUsagePercent ?? '--'}% · ${n.activeWorktrees || 0} WT</div>`
        return `
          <div class="fleet-node-card ${cls}" title="${escapeHtml(n.name)}">
            <div class="fleet-node-head">
              <span class="fleet-node-id">
                <i class="guard-dot ${stTone}" aria-hidden="true"></i>
                <span class="fleet-node-name">${escapeHtml(n.name)}</span>
                <span class="fleet-role-tag">${escapeHtml(roleTxt)}</span>
              </span>
              <span class="fleet-state-txt ${stTone}">${escapeHtml(stTxt)}</span>
            </div>
            ${metricsHtml}
          </div>
        `
      })
      .join('')
  } else {
    nodesEl.hidden = true
    nodesEl.innerHTML = ''
    const localActive = nodes[0]?.activeWorktrees ?? workspaces.length
    metaEl.textContent = dict.fleetWsSingle(localActive)
  }

  if (appProc && appProc.totalMb > 0) {
    appEl.hidden = false
    const rendWarn = appProc.rendererMb >= 2200
    appEl.innerHTML = `
      <span class="app-proc-pill is-total">${escapeHtml(dict.orcaAppLbl)} ${formatMbCompact(appProc.totalMb)}</span>
      <span class="app-proc-pill">${escapeHtml(dict.mainLbl)} ${Math.round(appProc.mainMb)}M</span>
      <span class="app-proc-pill ${rendWarn ? 'is-warn' : ''}">${escapeHtml(dict.rendererLbl)} ${Math.round(appProc.rendererMb)}M</span>
      <span class="app-proc-pill">${escapeHtml(dict.helpersLbl)} ${Math.round(appProc.otherMb)}M</span>
    `
  } else {
    appEl.hidden = true
    appEl.innerHTML = ''
  }

  if (!workspaces.length) {
    listEl.innerHTML = `<p class="empty-inline">${escapeHtml(dict.wsEmpty)}</p>`
    return
  }

  const maxMem = Math.max(512, ...workspaces.map((w) => Number(w.memoryMb) || 0))
  listEl.innerHTML = workspaces
    .slice(0, 5)
    .map((w) => {
      const pct = Math.min(100, Math.max(2, Number((((w.memoryMb || 0) / maxMem) * 100).toFixed(1))))
      const isHot = w.memoryMb >= 2048 || w.cpuPct >= 80
      const agentTag = w.topAgent ? `<span class="bot-agent-tag">${escapeHtml(w.topAgent)}</span>` : ''
      const cpuTag = w.cpuPct >= 1 ? `${Number(w.cpuPct).toFixed(0)}% CPU · ` : ''
      return `
        <div class="bot-row">
          <div class="bot-row-top">
            <span class="bot-ident">
              <span class="bot-name">${escapeHtml(w.worktreeName)}</span>
              ${agentTag}
            </span>
            <span class="bot-metric"><strong>${formatMbCompact(w.memoryMb)}</strong> · ${cpuTag}${escapeHtml(dict.wsSessLbl(w.sessionCount || 0))}</span>
          </div>
          <div class="bot-track">
            <div class="ws-fill ${isHot ? 'is-warn' : ''}" style="width:${pct}%"></div>
          </div>
        </div>
      `
    })
    .join('')
}

function fmtWorktimeSpan(ms, lang) {
  const n = Math.max(0, Number(ms) || 0)
  const days = n / 86_400_000
  if (days >= 0.1) return `${days.toFixed(1)}${lang === 'en' ? 'd' : '天'}`
  const hours = n / 3_600_000
  if (hours >= 1) return `${hours.toFixed(1)}${lang === 'en' ? 'h' : '小时'}`
  return `${Math.max(1, Math.round(n / 60_000))}${lang === 'en' ? 'm' : '分'}`
}

function renderOptimizer(snap) {
  const dict = t()
  const sec = $('optimizerSection')
  if (!sec) return
  const opt = snap.telemetry?.optimizer
  if (!opt) {
    sec.hidden = true
    return
  }
  sec.hidden = false

  const scorePill = $('optimizerScorePill')
  if (scorePill) {
    scorePill.textContent = dict.optScoreText(opt.score ?? '--')
    scorePill.dataset.level = opt.level || 'moderate'
  }

  const summaryEl = $('optimizerSummary')
  if (summaryEl) {
    summaryEl.hidden = true
  }

  const actions = Array.isArray(opt.autoActions) ? opt.autoActions : []
  const busy = Boolean(optimizingAction)
  const allBtn = $('optimizeAllBtn')
  if (allBtn) {
    if (busy) {
      allBtn.disabled = true
      allBtn.textContent = dict.optAllBusy
    } else if (!actions.length) {
      allBtn.disabled = true
      allBtn.textContent = dict.optAllCleanBtn
    } else {
      allBtn.disabled = false
      allBtn.textContent = dict.optAllBtn
    }
  }

  const m = opt.metrics || {}
  const metricsEl = $('optimizerMetricsStrip')
  if (metricsEl) {
    const chips = []
    const us = snap.telemetry?.usageStats
    if (us && (Number(us.agentTimeMs) > 0 || Number(us.totalAgentsSpawned) > 0)) {
      const hSpan = fmtWorktimeSpan(us.humanTimeMs, currentLang)
      const aSpan = fmtWorktimeSpan(us.agentTimeMs, currentLang)
      const ratio = typeof us.parallelRatio === 'number' && us.parallelRatio > 0 ? us.parallelRatio.toFixed(1) : ''
      const hHours = ((Number(us.humanTimeMs) || 0) / 3_600_000).toFixed(1)
      const aHours = ((Number(us.agentTimeMs) || 0) / 3_600_000).toFixed(1)
      const spawnedTxt = Number(us.totalAgentsSpawned || 0).toLocaleString()
      const prsTxt = Number(us.totalPRsCreated || 0).toLocaleString()
      chips.push({
        text: dict.worktimeChip(hSpan, aSpan, ratio),
        cls: 'is-worktime',
        title: dict.worktimeTip(us.sinceText || '--', hHours, aHours, ratio, spawnedTxt, prsTxt),
      })
    }
    chips.push(
      { text: dict.optMetricsTabs(m.totalTabs ?? 0, m.agentTabs ?? 0, m.busiestTabWorkspace, m.busiestTabCount ?? 0), cls: '', title: '' },
      { text: dict.optMetricsProc(m.mainMb ?? 0, m.rendererMb ?? 0), cls: '', title: '' },
      { text: dict.optMetricsDb(m.sessionDbMb ?? 0, m.sessionWalMb ?? 0, m.aiVaultDbMb ?? 0), cls: '', title: '' },
    )
    const trend = snap.telemetry?.trend
    if (trend) {
      chips.push({
        text: trend.ready
          ? dict.trendChip(trend.windowHours, trend.sessionDeltaMb)
          : dict.trendCollecting(Math.floor(trend.hoursCollected || 0)),
        cls: '',
        title: '',
      })
    }
    metricsEl.innerHTML = chips
      .map((c) => `<span class="ev-chip${c.cls ? ` ${c.cls}` : ''}"${c.title ? ` title="${escapeHtml(c.title)}"` : ''}>${escapeHtml(c.text)}</span>`)
      .join('')
  }

  const actList = $('optimizerActionsList')
  if (actList) {
    actList.hidden = true
    actList.innerHTML = ''
  }

  const checks = Array.isArray(opt.settingChecks) ? opt.settingChecks : []
  const warnChecks = checks.filter((c) => c.status === 'warn')
  const warnCnt = warnChecks.length
  const okCnt = checks.length - warnCnt
  const summaryTextEl = $('optimizerSettingsSummaryText')
  const settingsListEl = $('optimizerSettingsList')
  if (summaryTextEl) {
    summaryTextEl.textContent =
      warnCnt > 0 ? dict.optSettingsWarnSummary(warnCnt, checks.length) : dict.optSettingsOkSummary(checks.length)
  }

  const toolbarEl = $('optimizerSettingsToolbar')
  if (toolbarEl) {
    if (warnCnt === 0) {
      toolbarEl.hidden = true
      toolbarEl.innerHTML = ''
    } else {
      toolbarEl.hidden = false
      toolbarEl.innerHTML = `
        <div class="opt-tune-row">
          <span class="opt-tune-done" style="color:var(--text-2);font-weight:400">${escapeHtml(dict.settingsManualHint)}</span>
          <button type="button" class="btn btn-secondary btn-compact" data-copy-settings="1">${escapeHtml(dict.copySettingsBtn)}</button>
        </div>`
    }
  }

  if (settingsListEl) {
    const warnHtml = warnChecks
      .map((c) => {
        return `
          <div class="opt-setting-row is-warn">
            <span class="opt-setting-glyph is-warn" aria-hidden="true">!</span>
            <div class="opt-setting-body">
              <div class="opt-setting-top">
                <span class="opt-setting-title">${escapeHtml(c.title)}</span>
                <span class="opt-setting-cur">${escapeHtml(c.current)}</span>
              </div>
              <div class="opt-setting-rec">${escapeHtml(dict.optSettingRec)}: ${escapeHtml(c.recommended)}</div>
              <div class="opt-setting-path">${escapeHtml(c.path)}</div>
            </div>
          </div>
        `
      })
      .join('')
    const okNoteHtml =
      okCnt > 0
        ? `<p class="opt-settings-ok-note">${escapeHtml(warnCnt > 0 ? dict.optSettingsOtherOk(okCnt) : dict.optSettingsAllOk(okCnt))}</p>`
        : ''
    settingsListEl.innerHTML = warnHtml + okNoteHtml
  }
}

function renderAll(snap) {
  snapshot = snap
  if (snap && typeof snap.consultedFindings === 'object' && snap.consultedFindings !== null) {
    for (const [fid, rec] of localConsultedFindings.entries()) {
      if (snap.consultedFindings[fid]) {
        localConsultedFindings.set(fid, snap.consultedFindings[fid])
      } else if (typeof snap.generatedAt === 'number' && rec.dispatchedAt <= snap.generatedAt) {
        localConsultedFindings.delete(fid)
      }
    }
  }
  if (confirmReconsultFindingId && !snap?.findings?.some((f) => f.id === confirmReconsultFindingId)) {
    confirmReconsultFindingId = ''
  }
  if (snap.language === 'zh' || snap.language === 'en') {
    currentLang = snap.language
  }
  applyStaticLabels()
  const verEl = $('versionPill')
  if (verEl) {
    const dict = t()
    const ver = snap.pluginVersion || '1.4.4'
    const isFast = snap.pollMode === 'fast'
    const interval = snap.pollIntervalSeconds || (isFast ? 15 : 60)
    const rateTxt = isFast ? dict.pollLive(interval) : dict.pollBg(interval)
    verEl.textContent = `v${ver}`
    verEl.classList.toggle('is-slow', !isFast)
    verEl.title = `Doctor for Orca v${ver} · ${rateTxt}`
  }
  renderHeaderAndMatrix(snap)
  renderFindings(snap)
  renderOptimizer(snap)
  renderThermalChart(snap)
  renderMemoryAndGuards(snap)
  renderFleetAndWorkspaces(snap)
  renderBotChatsChart(snap)
  renderAutomationRuler(snap)
  renderConsultSection(snap)
  renderDimensions(snap)
}

async function copyTextWithFeedback(text, copiedMsg, fallbackMsg) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      showBanner('ok', copiedMsg, text)
      return
    }
  } catch {
    // clipboard restricted
  }
  showBanner('ok', fallbackMsg, text)
}

async function openCleanNestRepo() {
  const dict = t()
  try {
    if (api?.shell?.openExternal) {
      await api.shell.openExternal(CLEANNEST_REPO_URL)
      return
    }
  } catch {
    // fall back to clipboard copy if Orca window is hidden
  }
  await copyTextWithFeedback(CLEANNEST_REPO_URL, dict.cnRepoCopied, dict.cnRepoCopied)
}

async function doToggleLanguage() {
  if (switchingLang || !api?.plugin) return
  const next = currentLang === 'zh' ? 'en' : 'zh'
  currentLang = next
  applyStaticLabels()
  if (snapshot) renderAll({ ...snapshot, language: next })
  switchingLang = true
  $('langBtn').disabled = true
  try {
    const updated = await api.plugin.request('doctor.setLanguage', { language: next })
    renderAll(updated)
  } catch (err) {
    showBanner('err', String(err?.message || err))
  } finally {
    switchingLang = false
    $('langBtn').disabled = false
  }
}

async function doRescan() {
  if (scanning || !api?.plugin) return
  const dict = t()
  scanning = true
  const btn = $('rescanBtn')
  btn.disabled = true
  btn.textContent = dict.rescanBusy
  let timer = null
  try {
    const rescanPromise = api.plugin.request('doctor.rescan')
    const timeoutPromise = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('timeout')), 28000)
    })
    const next = await Promise.race([rescanPromise, timeoutPromise])
    renderAll(next)
    showBanner('ok', t().rescanOk(next.summary.passedDimensions, next.summary.totalDimensions))
  } catch (err) {
    const msg = String(err?.message || err || '')
    const staleChannel = /channel|disposed|closed|disconnected|not running|timeout/i.test(msg)
    showBanner('err', staleChannel ? t().panelReloadHint : t().rescanErr(msg))
  } finally {
    if (timer) clearTimeout(timer)
    scanning = false
    btn.disabled = false
    btn.textContent = t().rescanBtn
  }
}

async function doFix(action) {
  if (!action || fixingActions.has(action) || !api?.plugin) return
  fixingActions.add(action)
  failedFixMessages.delete(action)
  if (snapshot) renderFindings(snapshot)

  try {
    const res = await api.plugin.request('doctor.fix', { action })
    if (res?.snapshot) renderAll(res.snapshot)
    const dict = t()
    if (res?.ok) {
      showBanner('ok', res.message || dict.fixOkDefault)
    } else {
      failedFixMessages.set(action, res?.message || dict.fixErrDefault)
      if (snapshot) renderFindings(snapshot)
      showBanner('err', res?.message || dict.fixErrDefault)
    }
  } catch (err) {
    const msg = err?.message || String(err)
    failedFixMessages.set(action, msg)
    if (snapshot) renderFindings(snapshot)
    showBanner('err', t().fixCallErr(msg))
  } finally {
    fixingActions.delete(action)
    if (snapshot) renderFindings(snapshot)
  }
}

async function doOptimize(action = 'optimize_all:safe') {
  if (!action || optimizingAction || !api?.plugin) return
  optimizingAction = action
  if (snapshot) {
    renderOptimizer(snapshot)
    renderFindings(snapshot)
  }
  try {
    const res = await api.plugin.request('doctor.optimize', { action })
    if (res?.snapshot) renderAll(res.snapshot)
    const dict = t()
    showBanner(res?.ok ? 'ok' : 'err', res?.message || (res?.ok ? dict.optOkDefault : dict.optErrDefault))
  } catch (err) {
    showBanner('err', t().optCallErr(err?.message || String(err)))
  } finally {
    optimizingAction = ''
    if (snapshot) {
      renderOptimizer(snapshot)
      renderFindings(snapshot)
    }
  }
}

async function doConsult(symptom, findingId, options = {}) {
  if (!api?.plugin) return
  const dict = t()
  const clean = String(symptom || '').trim()
  const fid = typeof findingId === 'string' && findingId.trim() ? findingId.trim() : ''
  const force = options.force === true

  if (!clean) {
    showBanner('err', dict.consultNeedSymptom)
    return
  }

  if (fid) {
    if (consultingFindings.has(fid)) return
    consultingFindings.add(fid)
    failedConsultMessages.delete(fid)
    if (confirmReconsultFindingId === fid) confirmReconsultFindingId = ''
    if (snapshot) renderFindings(snapshot)
    try {
      const res = await api.plugin.request('doctor.consult', { symptom: clean, findingId: fid, force })
      if (res?.ok) {
        const recFromSnap = res.snapshot?.consultedFindings?.[fid]
        const nextRec = recFromSnap || {
          key: `finding:${fid}`,
          findingId: fid,
          targetBot: res.targetBot || '',
          dispatchedAt: res.dispatchedAt || Date.now(),
          chatId: res.chatId ?? null,
          subject: clean.slice(0, 60),
        }
        localConsultedFindings.set(fid, nextRec)
        if (res.snapshot) {
          renderAll(res.snapshot)
        } else if (snapshot) {
          snapshot = {
            ...snapshot,
            consultedFindings: { ...(snapshot.consultedFindings || {}), [fid]: nextRec },
          }
          renderFindings(snapshot)
        }
        showBanner('ok', res.message)
      } else {
        const msg = res?.message || t().consultErrDefault
        if (!res?.alreadyDispatched) {
          failedConsultMessages.set(fid, msg)
        }
        showBanner('err', msg)
      }
    } catch (err) {
      const msg = err?.message || String(err)
      failedConsultMessages.set(fid, msg)
      showBanner('err', t().consultCallErr(msg))
    } finally {
      consultingFindings.delete(fid)
      if (snapshot) renderFindings(snapshot)
    }
    return
  }

  if (consultingForm) return
  consultingForm = true
  const btn = $('consultBtn')
  btn.disabled = true
  btn.textContent = dict.consultBusy
  try {
    const res = await api.plugin.request('doctor.consult', { symptom: clean, force })
    if (res?.ok) {
      $('symptomInput').value = ''
      showBanner('ok', res.message)
    } else {
      showBanner('err', res?.message || t().consultErrDefault)
    }
  } catch (err) {
    showBanner('err', t().consultCallErr(err?.message || err))
  } finally {
    consultingForm = false
    btn.disabled = false
    btn.textContent = t().consultBtn
  }
}

async function doOpenConsultChat(targetBot, chatId) {
  if (!targetBot || !chatId || openingConsultChatId || !api?.plugin) return
  openingConsultChatId = chatId
  if (snapshot) renderFindings(snapshot)
  try {
    const res = await api.plugin.request('doctor.openConsultChat', { targetBot, chatId })
    showBanner(res?.ok ? 'ok' : 'err', res?.message || 'OK')
  } catch (err) {
    showBanner('err', t().openConsultErr(err?.message || String(err)))
  } finally {
    openingConsultChatId = ''
    if (snapshot) renderFindings(snapshot)
  }
}

async function doProposeBot() {
  if (proposingBot || !api?.plugin) return
  proposingBot = true
  if (snapshot) renderConsultSection(snapshot)
  try {
    const res = await api.plugin.request('doctor.proposeBot')
    if (snapshot && res?.requestedAt) {
      snapshot.proposeBotRequestedAt = res.requestedAt
    }
    showBanner(res?.ok ? 'ok' : 'err', res?.message || t().proposeDoneDefault)
  } catch (err) {
    showBanner('err', t().proposeCallErr(err?.message || err))
  } finally {
    proposingBot = false
    if (snapshot) renderConsultSection(snapshot)
  }
}

async function copyEmergencyCmd() {
  const dict = t()
  const cmd = snapshot?.cliCommand || 'python3 skills/orca-doctor/scripts/orca_doctor_cli.py audit'
  await copyTextWithFeedback(cmd, dict.cliCopied, dict.cliFallback)
}

async function doTestAlert() {
  if (testingAlert || !api?.plugin) return
  const btn = $('testAlertBtn')
  const dict = t()
  testingAlert = true
  if (btn) {
    btn.disabled = true
    btn.textContent = dict.testAlertBusy
  }
  try {
    const res = await api.plugin.request('doctor.testAlert')
    showBanner(res?.ok ? 'ok' : 'err', res?.message || 'OK')
  } catch (err) {
    showBanner('err', t().testAlertCallErr(err?.message || err))
  } finally {
    testingAlert = false
    if (btn) {
      btn.disabled = false
      btn.textContent = t().testAlertBtn
    }
  }
}

$('langBtn').addEventListener('click', () => void doToggleLanguage())
$('rescanBtn').addEventListener('click', () => void doRescan())
if ($('optimizeAllBtn')) {
  $('optimizeAllBtn').addEventListener('click', () => void doOptimize('optimize_all:safe'))
}
if ($('optimizerActionsList')) {
  $('optimizerActionsList').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-opt-action]')
    if (btn && btn.dataset.optAction) {
      void doOptimize(btn.dataset.optAction)
    }
  })
}
if ($('optimizerSettingsToolbar')) {
  $('optimizerSettingsToolbar').addEventListener('click', (e) => {
    const copyBtn = e.target.closest('[data-copy-settings]')
    if (copyBtn && snapshot) {
      const checks = (snapshot.telemetry?.optimizer?.settingChecks || []).filter((c) => c.status === 'warn')
      if (checks.length) {
        const lines = checks.map((c, idx) => `${idx + 1}. ${c.title} — ${c.recommended} (${c.path})`)
        const dict = t()
        void copyTextWithFeedback(lines.join('\n'), dict.settingsChecklistCopied, dict.copyFallback)
      }
    }
  })
}
$('proposeBotBtn').addEventListener('click', () => void doProposeBot())
if ($('testAlertBtn')) $('testAlertBtn').addEventListener('click', () => void doTestAlert())
$('copyCliBtn').addEventListener('click', () => void copyEmergencyCmd())
$('cnBadgeBtn').addEventListener('click', () => void openCleanNestRepo())
$('cnPromoBox').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-cn-action]')
  if (!btn) return
  const act = btn.dataset.cnAction
  const dict = t()
  if (act === 'brew') {
    void copyTextWithFeedback(CLEANNEST_BREW_CMD, dict.cnBrewCopied, dict.cnBrewCopied)
  } else if (act === 'repo') {
    void openCleanNestRepo()
  }
})

$('consultForm').addEventListener('submit', (e) => {
  e.preventDefault()
  void doConsult($('symptomInput').value)
})

$('toggleAllBotsBtn').addEventListener('click', () => {
  showAllBots = !showAllBots
  if (snapshot) renderBotChatsChart(snapshot)
})

$('matrixStrip').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-jump-dim]')
  if (!btn) return
  const dimId = btn.dataset.jumpDim
  if (!dimId) return
  const card = [...$('findingsBody').querySelectorAll('[data-dim]')].find((el) => el.dataset.dim === dimId)
  if (card) {
    const laterDetails = card.closest('.tier-later')
    if (laterDetails instanceof HTMLDetailsElement && !laterDetails.open) {
      laterTierUserPref = true
      lastRenderedLaterOpen = true
      laterDetails.open = true
    }
    card.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    return
  }
  openDimensions.add(dimId)
  const target = document.getElementById(`dim-${dimId}`)
  if (target instanceof HTMLDetailsElement) {
    target.open = true
    target.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
})

$('findingsBody').addEventListener('click', (e) => {
  const fixAllBtn = e.target.closest('[data-fix-all]')
  if (fixAllBtn) {
    void doFixAll()
    return
  }
  const dismissBtn = e.target.closest('[data-dismiss-ids]')
  if (dismissBtn) {
    e.preventDefault()
    e.stopPropagation()
    const raw = dismissBtn.dataset.dismissIds || ''
    const ids = raw.split(',').map((s) => s.trim()).filter(Boolean)
    if (ids.length) void doDismissFindings(ids)
    return
  }
  const restoreBtn = e.target.closest('[data-restore-dismissed]')
  if (restoreBtn) {
    void doRestoreDismissed()
    return
  }
  const copyStepsBtn = e.target.closest('[data-copy-steps]')
  if (copyStepsBtn && snapshot) {
    const g = groupFindings(snapshot.findings).find((x) => x.key === copyStepsBtn.dataset.copySteps)
    if (g) {
      const steps = mergeGroupSteps(g.items)
      const header = g.items.length > 1 ? g.lead.groupTitle || g.lead.title : g.lead.title
      const text = [header, ...steps.map((s, i) => `${i + 1}. ${s}`)].join('\n')
      void copyQuiet(text, t().stepsCopied)
    }
    return
  }
  const copyIssueBtn = e.target.closest('[data-copy-issue]')
  if (copyIssueBtn && snapshot) {
    const g = groupFindings(snapshot.findings).find((x) => x.key === copyIssueBtn.dataset.copyIssue)
    const draft = g ? g.items.map((f) => f.issueDraft).find((d) => d && d.title && d.body) : null
    if (draft) {
      void copyQuiet(`${draft.title}\n\n${draft.body}`, t().issueCopied)
    }
    return
  }
  const fixBtn = e.target.closest('[data-fix]')
  if (fixBtn) {
    void doFix(fixBtn.dataset.fix)
    return
  }
  const openBtn = e.target.closest('[data-open-consult-chat]')
  if (openBtn) {
    void doOpenConsultChat(openBtn.dataset.openConsultBot, openBtn.dataset.openConsultChat)
    return
  }
  const armReconsultBtn = e.target.closest('[data-reconsult-arm]')
  if (armReconsultBtn && armReconsultBtn.dataset.reconsultArm) {
    confirmReconsultFindingId = armReconsultBtn.dataset.reconsultArm
    if (snapshot) renderFindings(snapshot)
    return
  }
  const cancelReconsultBtn = e.target.closest('[data-reconsult-cancel]')
  if (cancelReconsultBtn) {
    confirmReconsultFindingId = ''
    if (snapshot) renderFindings(snapshot)
    return
  }
  const confirmReconsultBtn = e.target.closest('[data-reconsult-confirm]')
  if (confirmReconsultBtn && snapshot) {
    const f = snapshot.findings.find((x) => x.id === confirmReconsultBtn.dataset.reconsultConfirm)
    if (f) {
      const prefix =
        currentLang === 'en'
          ? 'Diagnose and propose safest fix:'
          : '请定位并给出安全处理方案：'
      void doConsult(`${prefix} ${f.title} (${f.evidence})`, f.id, { force: true })
    }
    return
  }
  const consultBtn = e.target.closest('[data-consult-finding]')
  if (consultBtn && snapshot) {
    const f = snapshot.findings.find((x) => x.id === consultBtn.dataset.consultFinding)
    if (f) {
      const prefix =
        currentLang === 'en'
          ? 'Diagnose and propose safest fix:'
          : '请定位并给出安全处理方案：'
      void doConsult(`${prefix} ${f.title} (${f.evidence})`, f.id)
    }
  }
})

$('findingsBody').addEventListener(
  'toggle',
  (e) => {
    const el = e.target
    if (!(el instanceof HTMLDetailsElement)) return
    if (el.classList.contains('tier-later')) {
      if (el.open !== lastRenderedLaterOpen) {
        laterTierUserPref = el.open
        lastRenderedLaterOpen = el.open
      }
    } else if (el.dataset.moreKey) {
      if (el.open) openMoreKeys.add(el.dataset.moreKey)
      else openMoreKeys.delete(el.dataset.moreKey)
    }
  },
  true,
)

$('dimsList').addEventListener(
  'toggle',
  (e) => {
    const item = e.target
    if (item instanceof HTMLDetailsElement && item.dataset.dim) {
      if (item.open) openDimensions.add(item.dataset.dim)
      else openDimensions.delete(item.dataset.dim)
    }
  },
  true,
)

applyStaticLabels()

if (api?.plugin) {
  const sendHeartbeat = (visible) => {
    void api.plugin.request('doctor.heartbeat', { visible }).catch(() => undefined)
  }
  api.plugin.on('doctor.updated', (payload) => {
    if (payload?.snapshot) renderAll(payload.snapshot)
  })
  document.addEventListener('visibilitychange', () => {
    sendHeartbeat(document.visibilityState !== 'hidden')
  })
  setInterval(() => {
    if (document.visibilityState !== 'hidden') {
      sendHeartbeat(true)
    }
  }, 10000)
  void api.plugin
    .request('doctor.snapshot', { locale: api?.locale || navigator.language || 'en' })
    .then((snap) => {
      renderAll(snap)
      sendHeartbeat(document.visibilityState !== 'hidden')
    })
    .catch((err) => {
      $('findingsBody').innerHTML = `<p class="empty-note">${escapeHtml(t().snapshotErr(err?.message || err))}</p>`
    })
}
