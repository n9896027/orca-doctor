const api = globalThis.orca
const $ = (id) => document.getElementById(id)

const CLEANNEST_REPO_URL = 'https://github.com/n9896027/CleanNest'
const CLEANNEST_BREW_CMD = 'brew install --cask n9896027/tap/cleannest'
const SKIN_STORAGE_KEY = 'orca.doctor.skin'

function applyTheme(scheme) {
  const isLight = scheme === 'light' || document.documentElement.classList.contains('light')
  document.documentElement.classList.toggle('light', isLight)
}

if (api?.on) {
  api.on('theme', (payload) => applyTheme(payload?.colorScheme))
}
applyTheme(document.documentElement.classList.contains('light') ? 'light' : 'dark')

function normalizeSkin(raw) {
  return raw === 'carbon' ? 'carbon' : 'obsidian'
}

function readStoredSkin() {
  try {
    return normalizeSkin(globalThis.localStorage?.getItem(SKIN_STORAGE_KEY))
  } catch {
    return 'obsidian'
  }
}

function writeStoredSkin(skin) {
  try {
    globalThis.localStorage?.setItem(SKIN_STORAGE_KEY, skin)
  } catch {
    // ignore storage restriction
  }
}

const initialRawLocale = String(api?.locale || navigator.language || 'en').toLowerCase()
let currentLang = initialRawLocale.startsWith('zh') ? 'zh' : 'en'
let currentSkin = readStoredSkin()
document.documentElement.dataset.skin = currentSkin

let snapshot = null
let scanning = false
let switchingLang = false
let switchingSkin = false
let consultingForm = false
let proposingBot = false
let testingAlert = false
let showAllBots = false
let activeDeckTab = 'ws'
const fixingActions = new Set()
const failedFixMessages = new Map()
const consultingFindings = new Set()
const failedConsultMessages = new Map()
const localConsultedFindings = new Map()
let confirmReconsultFindingId = ''
let openingConsultChatId = ''
const openDimensions = new Set()
let activeInspectorDim = ''
let autoOpenedOnLoad = false
let optimizingAction = ''
let fixingAll = false
let dismissBusy = false
const openMoreKeys = new Set()
let laterTierUserPref = null
let lastRenderedLaterOpen = false

function applySkin(skin) {
  currentSkin = normalizeSkin(skin)
  document.documentElement.dataset.skin = currentSkin
  writeStoredSkin(currentSkin)
}

const I18N = {
  zh: {
    statusLabels: { healthy: '正常', warning: '待处理', error: '故障', neutral: '扫描中' },
    skinObsidian: '◆ 黑曜',
    skinCarbon: '◆ 碳金',
    skinTip: '切换主题材质（A1 黑曜薄膜 ⇄ A3 锻造碳金）',
    dimShort: {
      runtime_watchdog: '守护',
      home_chat_bloat: '聊天',
      automation_health: '调度',
      plugin_health: '插件',
      soul_and_group_hygiene: '守则',
      mcp_privilege_boundary: '权限',
      mac_vitals_and_orphans: '散热',
    },
    rescanTitle: '立即体检',
    rescanBusy: '…',
    langSwitchLabel: 'EN',
    ledNominal: (p, tot) => `${p}/${tot} 正常`,
    ledIgnored: (n) => `${n} 已忽略`,
    restoreTitle: '恢复已忽略项',
    dimStatusLabels: { ok: '正常', warning: '待处理', error: '故障' },
    locateCardBtn: '定位卡片 ↓',
    closeInspectorTitle: '收起维度详情',
    heroLeverageKicker: 'AI 算力杠杆',
    heroSmoothKicker: '客户端流畅度',
    heroWorktime: (hSpan, aSpan) => `人 ${hSpan} → 机 ${aSpan}`,
    heroWorktimePending: '人机工时采集中',
    heroSmoothSub: (tabs, warn, tot) => (warn > 0 ? `${tabs} 标签 · ${warn}/${tot} 待调` : `${tabs} 标签 · 设置最优`),
    heroFootLeft: (since, spawned) => `起算 ${since} · ${spawned} 启动`,
    heroFootLeftFallback: (tabs, agents) => `标签 ${tabs} · Agent ${agents}`,
    heroFootRight: (prs, dbMb, deltaStr) => `${prs} PR · 库 ${dbMb}M${deltaStr}`,
    heroFootRightFallback: (dbMb, deltaStr) => `会话库 ${dbMb}M${deltaStr}`,
    heroScaleTip: (since, hHours, aHours, ratio, spawned, prs) =>
      `起算 ${since} · 自然时长 ${hHours}h / 智能体累计 ${aHours}h${ratio ? `（等效 ${ratio}× 并行）` : ''} · ${spawned} 次启动 · ${prs} PR`,
    healBtnObsidian: (n) => `一键自愈 ${n} 项 ✦`,
    healBtnCarbon: (n) => `一键自愈 ${n} 项 ◆`,
    healSubBase: '合并队列与安全优化，一次收口',
    healSub: (dismissed) => (dismissed > 0 ? `合并队列与安全优化 · ${dismissed} 项已忽略` : '合并队列与安全优化，一次收口'),
    nominalLine: '运行态最优 · 在线清理项已精简',
    dismissedBar: (n) => `已忽略 ${n} 项`,
    restoreDismissedBtn: '恢复显示',
    findingsNone: '0 项异常',
    loadingFindings: '正在采集 7 维运行态基线…',
    fixing: '处理中…',
    retryFix: '重试',
    fixDefault: '自动处理',
    consultFinding: '派单深度会诊',
    consultFindingBusy: '派单中…',
    retryConsult: '重试派单',
    consultDispatched: (bot, hhmm) => `✓ 已派单 · ${bot} (${hhmm})`,
    consultDispatchedNoTime: (bot) => `✓ 已派单 · ${bot}`,
    openConsultChatBtn: '打开会诊 ↗',
    openingConsultChatBtn: '打开中…',
    reconsultBtn: '重新派单',
    reconsultConfirmMsg: (bot) => `此前已向 ${bot} 派单，确认再次新建一条深度会诊会话？`,
    reconsultConfirmBtn: '确认新建',
    reconsultCancelBtn: '取消',
    lastConsultFailed: (m) => `上次派单失败：${m}`,
    evidenceTitle: '查看证据',
    copySteps: '复制步骤',
    copyIssue: '复制 Issue 草稿',
    stepsCopied: '已复制处理步骤。',
    issueCopied: '已复制匿名 Issue 草稿，可提交至 Orca 官方反馈渠道。',
    cmdCopied: '已复制命令。',
    botBlobSplit: (textKb, zstdKb, plainKb) => `文本 ${textKb} KB · zstd ${zstdKb} KB · 明文工具 ${plainKb} KB`,
    lostReplyLine: (bot, n, kb) => `${bot} · ${n} 条回复未落地 · 摘录 ${kb} KB`,
    copyFallback: '剪贴板不可用，请手动复制：',
    groupCount: (n) => `${n} 项`,
    tierLater: (n) => `可稍后处理（${n}）`,
    fixAllBusy: '自愈中…',
    fixAllDone: (ok, total) => `已自愈 ${ok}/${total} 项`,
    more: '详情',
    dismissBtn: '忽略',
    dismissAllBtn: '全部忽略',
    dismissErr: (e) => `忽略失败：${e}`,
    autoSumStuck: (n) => `清理 ${n} 个卡死调度`,
    autoSumRerun: (n) => `重跑 ${n} 个失败自动化`,
    rowLimit: (cur, lim) => `${cur} / 上限 ${lim}`,
    rowLater: '可稍后',
    moreRows: (n) => `还有 ${n} 项`,
    openConsultErr: (e) => `打开会诊会话失败：${e}`,
    vitalsTitle: '统一内存 & 热力',
    vitalsHead: (freeStr, tempStr) => [freeStr, tempStr].filter(Boolean).join(' · ') || '--',
    memReclaimable: (v) => `余 ${v}G`,
    memPending: '内存待采样',
    memEmpty: '暂无内存分布桶数据',
    memShortLabels: {
      localModelRuntime: '模型',
      generalApps: '应用',
      agentAndMCPStack: 'Agent',
      kernelWiredAndCompressed: '内核',
      containersAndVMs: '容器',
      freeAndReclaimable: '可回收',
    },
    memBasicLoad: (cpu, disk) => `负载 ${cpu ?? '--'}% · 磁盘余 ${disk ?? '--'}G`,
    noCleanNestCurve: '安装 CleanNest 后显示 30m 实时热力波形',
    avg5m: (v) => `均 ${v}°C`,
    avg5mEmpty: '均 --',
    cpuRange: (c, lo, hi) => `CPU ${c} · ${lo}–${hi}°C`,
    cpuOnly: (c) => `CPU ${c}`,
    limit75: '75°C 警戒线',
    cnPill: 'CleanNest ↗',
    cnPromoTitle: '联动 CleanNest 解锁硬件热力与孤儿审计',
    cnPromoDesc: '安装开源 Apple 公证工具 CleanNest 后显示 30 分钟核心温度与内存光谱。',
    cnCopyBrew: '复制 brew 安装命令',
    cnBrewCopied: '已复制 CleanNest 安装命令：',
    cnOpenRepo: 'CleanNest GitHub ↗',
    cnRepoCopied: '已复制 CleanNest 仓库地址：',
    wtHygieneTitle: '闲置工作区',
    wtHygieneTitleCount: (n, bytes) => `闲置工作区 · ${n} 可回收 · ${bytes}`,
    wtHygieneNoDelete: '只读统计。Doctor 不删除文件；回收请复制官方命令，缓存请在 CleanNest（cleannest.si）中查看。',
    wtHygieneCopyRm: '复制回收命令',
    wtHygieneCleanNest: '复制 CleanNest 地址',
    wtHygienePartial: '这次只统计了部分缓存文件，体积可能偏低。',
    deckTabWs: (n) => `工作区 ${n}`,
    deckTabBots: (n) => `Bot 水位 ${n}`,
    deckTabCron: (n) => `定时 ${n}`,
    fleetLocalTag: '本机',
    fleetRemoteTag: '配对',
    fleetStates: { online: '在线', strained: '承压', offline: '离线' },
    orcaAppLbl: 'Orca 本体',
    orcaProcTag: (m, r) => `${Math.round(m)}+${Math.round(r)}M`,
    wsEmpty: '暂未探测到重度工作区负载',
    loadingWs: '正在读取编队与工作区负载…',
    wsSessLbl: (n) => `${n} 会话`,
    botChatsMeta: (wt, bots) => `${wt} 活跃区 · ${bots} Bot`,
    botChatsEmpty: '暂无 Bot 主聊天明细',
    botFork: (n) => `${n} 分叉`,
    botMetric: (kb, items) => `${kb} KB · ${items} 条`,
    botLimitTip: (kb) => `膨胀阈值 ${kb} KB`,
    showAllBots: (n) => `查看全部 ${n} 个 Bot`,
    showTopBots: '收起至前 6 项',
    botViewLayers: '三层 & Token',
    botViewSize: '会话体积',
    ledgerTip: '24h 累计每轮上下文窗口读数（不是账单 token）',
    ledgerLine: (turns, tok) => `24h · ${turns} 轮 · ${tok} tok`,
    ledgerTurnsOnly: (turns) => `24h · ${turns} 轮 · tok N/A`,
    ledgerIdle: '24h · 0 轮 · 空闲',
    mismatchClear: '0 错配',
    mismatchHot: (n) => `${n} 错配`,
    layerIdle: '0 轮 · 空闲',
    layerTurnsOnly: (n) => `${n} 轮 · tok N/A`,
    layerTurnsTokens: (n, tok) => `${n} 轮 · ${tok} tok`,
    layerEffortDefault: 'default',
    layerModelEmpty: '未钉模型',
    layerCopy: '复制调优命令',
    layerReasons: {
      deprecated_argon: 'Argon 已退出，建议改钉 Neon',
      high_freq_heavy_carbon: '高频 Antigravity 仍使用 Carbon 重模型',
      extreme_effort_overkill: '轮次偏高或本地引擎不宜使用极高 effort',
      unlocked_model: '该引擎未钉住启动模型',
      home_model_drift: '主会话模型已偏离启动配置',
    },
    unassignedWorkers: (turns, tok) => `独立子工作区 Workers · ${turns} 轮 · ${tok}`,
    autoMeta: (e, c, ev, o) => `${e}启用 · ${c}定时 · ${ev}事件 · ${o}单次`,
    autoEmpty: '暂无自动化调度数据',
    extraCron: (n) => `另有 ${n} 条后台周期任务`,
    cronPeriods: [
      { key: 'morning', name: '早', range: '06–12' },
      { key: 'afternoon', name: '中', range: '12–18' },
      { key: 'evening', name: '晚', range: '18–24' },
      { key: 'night', name: '夜', range: '00–06' },
    ],
    cronCadenceName: '全天',
    cronCadenceRange: '轮巡',
    cronPeriodIdle: '空闲 · 无定点任务',
    dayLabels: { wkdy: '工作日', wknd: '周末', d0: '周日', d1: '周一', d2: '周二', d3: '周三', d4: '周四', d5: '周五', d6: '周六' },
    optSettingsWarnSummary: (w, tot) => `流畅度设置核查：${w}/${tot} 项建议调整`,
    optSettingsOkSummary: (tot) => `流畅度设置核查：${tot}/${tot} 项已达推荐`,
    optSettingsOtherOk: (n) => `✓ 其余 ${n} 项已达推荐状态`,
    optSettingsAllOk: (n) => `✓ 全部 ${n} 项已达推荐状态`,
    optSettingRec: '建议',
    settingsManualHint: '在 Orca 设置（⌘,）调整后自动变绿',
    copySettingsBtn: '复制清单',
    settingsChecklistCopied: '已复制待调设置与路径：',
    consultTitle: '深度会诊 & 急救',
    botOnline: (name) => `● 接诊：${name}`,
    botFallback: (name) => `暂派 ${name}`,
    botNone: '待建 Bot',
    symptomPlaceholder: '描述新异常（如：某 Bot 无响应…）',
    consultBtn: '派单会诊',
    consultBusy: '派单中…',
    proposeDefault: '创建 orca-doctor Bot',
    proposeBusy: '发送中…',
    proposeSent: '已发提案（去主聊天确认）',
    testAlertBtn: '测试通知',
    testAlertBusy: '发送中…',
    testAlertCallErr: (e) => `测试通知异常：${e}`,
    copyCliBtn: '复制终端急救命令',
    dimsTitle: '7 维体检凭单',
    dimsMeta: (p, t) => `${p}/${t}`,
    dimNoDetails: '无额外明细',
    orcaOffline: '离线',
    daemonsOnline: (n, orph) => (typeof orph === 'number' ? `${n} 守护在线 · 孤儿 ${orph}` : `${n} 守护在线`),
    orphansLabel: (v) => `孤儿 ${v ?? '--'}`,
    diskFreeLabel: (v) => (typeof v === 'number' ? `磁盘余 ${v}G` : '磁盘 --'),
    pollLive: (s) => `${s}s 实时`,
    pollBg: (s) => `${s}s 后台`,
    rescanOk: (p, t) => `体检完成（${p}/${t} 通过）。`,
    rescanErr: (e) => `体检失败：${e}`,
    panelReloadHint: '插件已在后台重启：请点 Orca 右上角「Doctor」关闭再重开面板。',
    fixOkDefault: '修复成功并已复检。',
    fixErrDefault: '修复失败，请重试。',
    fixCallErr: (e) => `修复调用异常：${e}`,
    consultNeedSymptom: '请先输入异常症状描述。',
    consultErrDefault: '派单失败。',
    consultCallErr: (e) => `派单请求异常：${e}`,
    proposeDoneDefault: '请求已处理。',
    proposeCallErr: (e) => `发送创建提案失败：${e}`,
    cliCopied: '已复制外部终端急救命令：',
    cliFallback: '请复制外部终端急救命令：',
    snapshotErr: (e) => `读取体检数据失败：${e}`,
    optOkDefault: '安全优化完成并已复检。',
    optErrDefault: '安全优化未全部完成。',
    optCallErr: (e) => `优化调用异常：${e}`,
  },
  en: {
    statusLabels: { healthy: 'Nominal', warning: 'Attention', error: 'Critical', neutral: 'Scanning' },
    skinObsidian: '◆ Obsidian',
    skinCarbon: '◆ Carbon',
    skinTip: 'Toggle material skin (A1 Obsidian Halo ⇄ A3 Forged Carbon Gold)',
    dimShort: {
      runtime_watchdog: 'Core',
      home_chat_bloat: 'Chat',
      automation_health: 'Cron',
      plugin_health: 'Plug',
      soul_and_group_hygiene: 'SOUL',
      mcp_privilege_boundary: 'MCP',
      mac_vitals_and_orphans: 'Mac',
    },
    rescanTitle: 'Rescan now',
    rescanBusy: '…',
    langSwitchLabel: '中',
    ledNominal: (p, tot) => `${p}/${tot} nominal`,
    ledIgnored: (n) => `${n} muted`,
    restoreTitle: 'Restore muted items',
    dimStatusLabels: { ok: 'OK', warning: 'Warn', error: 'Error' },
    locateCardBtn: 'Locate ↓',
    closeInspectorTitle: 'Close dimension details',
    heroLeverageKicker: 'PARALLEL LEVERAGE',
    heroSmoothKicker: 'SMOOTHNESS',
    heroWorktime: (hSpan, aSpan) => `Human ${hSpan} → AI ${aSpan}`,
    heroWorktimePending: 'Collecting worktime',
    heroSmoothSub: (tabs, warn, tot) => (warn > 0 ? `${tabs} tabs · ${warn}/${tot} tune` : `${tabs} tabs · optimal`),
    heroFootLeft: (since, spawned) => `Since ${since} · ${spawned} runs`,
    heroFootLeftFallback: (tabs, agents) => `${tabs} tabs · ${agents} agent`,
    heroFootRight: (prs, dbMb, deltaStr) => `${prs} PRs · DB ${dbMb}M${deltaStr}`,
    heroFootRightFallback: (dbMb, deltaStr) => `Session DB ${dbMb}M${deltaStr}`,
    heroScaleTip: (since, hHours, aHours, ratio, spawned, prs) =>
      `Since ${since} · Wall ${hHours}h / Agent ${aHours}h${ratio ? ` (${ratio}× parallel)` : ''} · ${spawned} spawned · ${prs} PRs`,
    healBtnObsidian: (n) => `Self-Heal ${n} ✦`,
    healBtnCarbon: (n) => `Self-Heal ${n} ◆`,
    healSubBase: 'Unified queue & safe cleanup',
    healSub: (dismissed) => (dismissed > 0 ? `Unified queue & safe cleanup · ${dismissed} muted` : 'Unified queue & safe cleanup'),
    nominalLine: 'Runtime optimal · online cleanups clear',
    dismissedBar: (n) => `${n} muted`,
    restoreDismissedBtn: 'Restore',
    findingsNone: '0 issues',
    loadingFindings: 'Collecting 7-dimension runtime baseline…',
    fixing: 'Working…',
    retryFix: 'Retry',
    fixDefault: 'Auto-Fix',
    consultFinding: 'Diagnose via Bot',
    consultFindingBusy: 'Dispatching…',
    retryConsult: 'Retry Dispatch',
    consultDispatched: (bot, hhmm) => `✓ Sent · ${bot} (${hhmm})`,
    consultDispatchedNoTime: (bot) => `✓ Sent · ${bot}`,
    openConsultChatBtn: 'Open chat ↗',
    openingConsultChatBtn: 'Opening…',
    reconsultBtn: 'Re-dispatch',
    reconsultConfirmMsg: (bot) => `Already dispatched to ${bot}. Open a new thread?`,
    reconsultConfirmBtn: 'Confirm',
    reconsultCancelBtn: 'Cancel',
    lastConsultFailed: (m) => `Dispatch failed: ${m}`,
    evidenceTitle: 'Evidence',
    copySteps: 'Copy steps',
    copyIssue: 'Copy issue draft',
    stepsCopied: 'Steps copied.',
    issueCopied: 'Anonymized issue draft copied.',
    cmdCopied: 'Command copied.',
    botBlobSplit: (textKb, zstdKb, plainKb) => `text ${textKb} KB · zstd ${zstdKb} KB · plain tools ${plainKb} KB`,
    lostReplyLine: (bot, n, kb) => `${bot} · ${n} unposted · excerpt ${kb} KB`,
    copyFallback: 'Clipboard unavailable; copy manually:',
    groupCount: (n) => `${n} items`,
    tierLater: (n) => `Can wait (${n})`,
    fixAllBusy: 'Healing…',
    fixAllDone: (ok, total) => `Healed ${ok}/${total}`,
    more: 'Details',
    dismissBtn: 'Mute',
    dismissAllBtn: 'Mute all',
    dismissErr: (e) => `Failed to mute: ${e}`,
    autoSumStuck: (n) => `Clear ${n} stuck run${n > 1 ? 's' : ''}`,
    autoSumRerun: (n) => `Rerun ${n} failed job${n > 1 ? 's' : ''}`,
    rowLimit: (cur, lim) => `${cur} / limit ${lim}`,
    rowLater: 'later',
    moreRows: (n) => `${n} more`,
    openConsultErr: (e) => `Failed to open chat: ${e}`,
    vitalsTitle: 'MEMORY & THERMAL',
    vitalsHead: (freeStr, tempStr) => [freeStr, tempStr].filter(Boolean).join(' · ') || '--',
    memReclaimable: (v) => `Free ${v}G`,
    memPending: 'Memory pending',
    memEmpty: 'No memory bucket data',
    memShortLabels: {
      localModelRuntime: 'Model',
      generalApps: 'Apps',
      agentAndMCPStack: 'Agent',
      kernelWiredAndCompressed: 'Kern',
      containersAndVMs: 'VM',
      freeAndReclaimable: 'Free',
    },
    memBasicLoad: (cpu, disk) => `CPU ${cpu ?? '--'}% · Disk ${disk ?? '--'}G`,
    noCleanNestCurve: 'Install CleanNest for 30m Apple Silicon thermal curve',
    avg5m: (v) => `Avg ${v}°C`,
    avg5mEmpty: 'Avg --',
    cpuRange: (c, lo, hi) => `CPU ${c} · ${lo}–${hi}°C`,
    cpuOnly: (c) => `CPU ${c}`,
    limit75: '75°C threshold',
    cnPill: 'CleanNest ↗',
    cnPromoTitle: 'Unlock Hardware Thermal & Orphan MCP with CleanNest',
    cnPromoDesc: 'Install open-source notarized CleanNest for live 30m temperature curves and unified memory.',
    cnCopyBrew: 'Copy brew install',
    cnBrewCopied: 'Copied CleanNest install command:',
    cnOpenRepo: 'CleanNest GitHub ↗',
    cnRepoCopied: 'Copied CleanNest GitHub URL:',
    wtHygieneTitle: 'Idle worktrees',
    wtHygieneTitleCount: (n, bytes) => `Idle worktrees · ${n} reclaimable · ${bytes}`,
    wtHygieneNoDelete: 'Read-only totals. Doctor does not delete files. Copy the official reclaim command, and review caches in CleanNest (cleannest.si).',
    wtHygieneCopyRm: 'Copy reclaim command',
    wtHygieneCleanNest: 'Copy CleanNest link',
    wtHygienePartial: 'This pass counted only part of the cache, so the size can be low.',
    deckTabWs: (n) => `Workspaces ${n}`,
    deckTabBots: (n) => `Bots ${n}`,
    deckTabCron: (n) => `Cron ${n}`,
    fleetLocalTag: 'Local',
    fleetRemoteTag: 'Paired',
    fleetStates: { online: 'Online', strained: 'Strained', offline: 'Offline' },
    orcaAppLbl: 'Orca App',
    orcaProcTag: (m, r) => `${Math.round(m)}+${Math.round(r)}M`,
    wsEmpty: 'No heavy workspace load detected',
    loadingWs: 'Reading fleet & workspace telemetry…',
    wsSessLbl: (n) => `${n} sess`,
    botChatsMeta: (wt, bots) => `${wt} active · ${bots} bots`,
    botChatsEmpty: 'No bot session details',
    botFork: (n) => `${n} forks`,
    botMetric: (kb, items) => `${kb} KB · ${items}`,
    botLimitTip: (kb) => `Limit ${kb} KB`,
    showAllBots: (n) => `Show all ${n} bots`,
    showTopBots: 'Show top 6',
    botViewLayers: '3-Layer & Tokens',
    botViewSize: 'Chat Size',
    ledgerTip: '24h cumulative per-turn context tokens (window reads, not billed usage)',
    ledgerLine: (turns, tok) => `24h · ${turns} turns · ${tok} tok`,
    ledgerTurnsOnly: (turns) => `24h · ${turns} turns · tok N/A`,
    ledgerIdle: '24h · 0 turns · Idle',
    mismatchClear: '0 mismatches',
    mismatchHot: (n) => `${n} mismatches`,
    layerIdle: '0 turns · Idle',
    layerTurnsOnly: (n) => `${n} turns · tok N/A`,
    layerTurnsTokens: (n, tok) => `${n} turns · ${tok} tok`,
    layerEffortDefault: 'default',
    layerModelEmpty: 'unpinned',
    layerCopy: 'Copy Fix',
    layerReasons: {
      deprecated_argon: 'Argon is retired; pin Neon instead',
      high_freq_heavy_carbon: 'High-frequency Antigravity is still on a heavy Carbon model',
      extreme_effort_overkill: 'Extreme effort is costly at this turn rate',
      unlocked_model: 'This agent has no pinned launch model',
      home_model_drift: 'Home session model drifted from launch config',
    },
    unassignedWorkers: (turns, tok) => `Independent child-worktree workers · ${turns} turns · ${tok}`,
    autoMeta: (e, c, ev, o) => `${e} on · ${c} cron · ${ev} evt · ${o} 1x`,
    autoEmpty: 'No automation telemetry',
    extraCron: (n) => `+${n} background schedule(s)`,
    cronPeriods: [
      { key: 'morning', name: 'Morn', range: '06–12' },
      { key: 'afternoon', name: 'Noon', range: '12–18' },
      { key: 'evening', name: 'Eve', range: '18–24' },
      { key: 'night', name: 'Night', range: '00–06' },
    ],
    cronCadenceName: '24h',
    cronCadenceRange: 'loop',
    cronPeriodIdle: 'Quiet · no fixed jobs',
    dayLabels: { wkdy: 'Wkdy', wknd: 'Wknd', d0: 'Sun', d1: 'Mon', d2: 'Tue', d3: 'Wed', d4: 'Thu', d5: 'Fri', d6: 'Sat' },
    optSettingsWarnSummary: (w, tot) => `Client Settings: ${w}/${tot} recommended to tune`,
    optSettingsOkSummary: (tot) => `Client Settings: ${tot}/${tot} optimal`,
    optSettingsOtherOk: (n) => `✓ ${n} other setting${n > 1 ? 's' : ''} optimal`,
    optSettingsAllOk: (n) => `✓ All ${n} settings optimal`,
    optSettingRec: 'Target',
    settingsManualHint: 'Adjust in Orca Settings (⌘,) and lights turn green automatically',
    copySettingsBtn: 'Copy checklist',
    settingsChecklistCopied: 'Copied recommended settings & menu paths:',
    consultTitle: 'Diagnosis & Rescue',
    botOnline: (name) => `● Bot: ${name}`,
    botFallback: (name) => `Fallback: ${name}`,
    botNone: 'No bots yet',
    symptomPlaceholder: 'Describe issue (e.g., stalled bot)…',
    consultBtn: 'Diagnose',
    consultBusy: 'Sending…',
    proposeDefault: 'Create orca-doctor Bot',
    proposeBusy: 'Sending…',
    proposeSent: 'Proposal sent (confirm in Home Chat)',
    testAlertBtn: 'Test Alert',
    testAlertBusy: 'Sending…',
    testAlertCallErr: (e) => `Test alert failed: ${e}`,
    copyCliBtn: 'Copy External Rescue CLI',
    dimsTitle: '7-Dimension Report',
    dimsMeta: (p, t) => `${p}/${t}`,
    dimNoDetails: 'No extra details',
    orcaOffline: 'offline',
    daemonsOnline: (n, orph) => (typeof orph === 'number' ? `${n} daemons online · Orphans ${orph}` : `${n} daemons online`),
    orphansLabel: (v) => `Orphans ${v ?? '--'}`,
    diskFreeLabel: (v) => (typeof v === 'number' ? `Disk ${v}G` : 'Disk --'),
    pollLive: (s) => `${s}s live`,
    pollBg: (s) => `${s}s bg`,
    rescanOk: (p, t) => `Audit complete (${p}/${t} passed).`,
    rescanErr: (e) => `Audit failed: ${e}`,
    panelReloadHint: 'Plugin updated or restarted: click "Doctor" in Orca’s top-right toolbar to close & reopen.',
    fixOkDefault: 'Fix applied and re-verified.',
    fixErrDefault: 'Fix failed.',
    fixCallErr: (e) => `Fix call failed: ${e}`,
    consultNeedSymptom: 'Enter a symptom description first.',
    consultErrDefault: 'Dispatch failed.',
    consultCallErr: (e) => `Dispatch error: ${e}`,
    proposeDoneDefault: 'Proposal handled.',
    proposeCallErr: (e) => `Proposal failed: ${e}`,
    cliCopied: 'Copied external rescue command:',
    cliFallback: 'Copy external rescue CLI:',
    snapshotErr: (e) => `Failed to load snapshot: ${e}`,
    optOkDefault: 'Safe optimization complete.',
    optErrDefault: 'Optimization incomplete.',
    optCallErr: (e) => `Optimize call failed: ${e}`,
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
  if (!el) return
  if (!message) {
    el.hidden = true
    el.className = 'banner'
    el.innerHTML = ''
    return
  }
  el.hidden = false
  el.dataset.tone = tone
  el.className = `banner is-${tone}`
  el.innerHTML = escapeHtml(message) + (codeText ? `<code class="banner-code">${escapeHtml(codeText)}</code>` : '')
}

function statusGlyph(status) {
  if (status === 'error') return '✕'
  if (status === 'warning') return '!'
  return '✓'
}

function fmtKb(kb) {
  const n = Number(kb) || 0
  return n >= 1024 ? `${(n / 1024).toFixed(1)} MB` : `${Math.round(n)} KB`
}

function fmtBytes(bytes) {
  const n = Math.max(0, Number(bytes) || 0)
  if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${Math.round(n)} B`
}

function fmtWorktimeSpan(ms, lang) {
  const n = Math.max(0, Number(ms) || 0)
  const days = n / 86_400_000
  if (days >= 0.1) return `${days.toFixed(1)}${lang === 'en' ? 'd' : '天'}`
  const hours = n / 3_600_000
  if (hours >= 1) return `${hours.toFixed(1)}${lang === 'en' ? 'h' : '小时'}`
  return `${Math.max(1, Math.round(n / 60_000))}${lang === 'en' ? 'm' : '分'}`
}

function formatMbCompact(mb) {
  const n = Number(mb) || 0
  if (n >= 1024) return `${(n / 1024).toFixed(2)} GB`
  return `${Math.round(n)} MB`
}

function applyStaticLabels() {
  const dict = t()
  document.documentElement.lang = currentLang === 'zh' ? 'zh-CN' : 'en'
  const langBtn = $('langBtn')
  if (langBtn) langBtn.textContent = dict.langSwitchLabel
  const skinBtn = $('skinBtn')
  if (skinBtn) {
    skinBtn.textContent = currentSkin === 'carbon' ? dict.skinCarbon : dict.skinObsidian
    skinBtn.title = dict.skinTip
  }
  const rescanBtn = $('rescanBtn')
  if (rescanBtn) {
    rescanBtn.textContent = scanning ? dict.rescanBusy : '↻'
    if (!snapshot) rescanBtn.title = dict.rescanTitle
  }
  if ($('heroLeverageKicker')) $('heroLeverageKicker').textContent = dict.heroLeverageKicker
  if ($('optimizerTitle')) $('optimizerTitle').textContent = dict.heroSmoothKicker
  if ($('memoryTitle')) $('memoryTitle').textContent = dict.vitalsTitle
  if ($('loadingWsNote')) $('loadingWsNote').textContent = dict.loadingWs
  if ($('consultTitle')) $('consultTitle').textContent = dict.consultTitle
  if ($('symptomInput')) $('symptomInput').placeholder = dict.symptomPlaceholder
  if ($('consultBtn')) $('consultBtn').textContent = consultingForm ? dict.consultBusy : dict.consultBtn
  if ($('testAlertBtn')) $('testAlertBtn').textContent = testingAlert ? dict.testAlertBusy : dict.testAlertBtn
  if ($('copyCliBtn')) $('copyCliBtn').textContent = dict.copyCliBtn
  if ($('dimsTitle')) $('dimsTitle').textContent = dict.dimsTitle
  if ($('worktreeHygieneTitle') && !snapshot) $('worktreeHygieneTitle').textContent = dict.wtHygieneTitle
  if ($('loadingFindingsNote')) $('loadingFindingsNote').textContent = dict.loadingFindings
  if (!snapshot) {
    if ($('statusBadge')) $('statusBadge').textContent = dict.statusLabels.neutral
    if ($('tabBtnWs')) $('tabBtnWs').textContent = dict.deckTabWs(0)
    if ($('tabBtnBots')) $('tabBtnBots').textContent = dict.deckTabBots(0)
    if ($('tabBtnCron')) $('tabBtnCron').textContent = dict.deckTabCron(0)
  }
}

function renderHeaderAndMatrix(snap) {
  const dict = t()
  const dot = $('pulseDot')
  const badge = $('statusBadge')
  if (dot) dot.dataset.state = snap.status
  if (badge) {
    badge.dataset.state = snap.status
    badge.textContent = dict.statusLabels[snap.status] || snap.status
  }

  const rescanBtn = $('rescanBtn')
  if (rescanBtn && !scanning) {
    const timeOnly = String(snap.generatedAtText || '').split(' ').pop() || '--:--:--'
    rescanBtn.title = `${dict.rescanTitle} · ${timeOnly}`
  }

  const strip = $('matrixStrip')
  const dims = snap.dimensions || []
  if (activeInspectorDim && !dims.some((d) => d.id === activeInspectorDim)) {
    activeInspectorDim = ''
  }
  const dimCounts = new Map()
  for (const f of snap.findings || []) {
    if (f?.dimension) dimCounts.set(f.dimension, (dimCounts.get(f.dimension) || 0) + 1)
  }
  if (strip) {
    strip.innerHTML = dims
      .map((d) => {
        const count = dimCounts.get(d.id) || 0
        const shortLbl = dict.dimShort[d.id] || d.title
        const titleTxt = count > 0 ? `${shortLbl} (${count}): ${d.summary}` : `${shortLbl}: ${d.summary}`
        const isActive = activeInspectorDim === d.id
        return `<button type="button" class="matrix-cell is-${escapeHtml(d.status)}${isActive ? ' is-active' : ''}" data-jump-dim="${escapeHtml(d.id)}" aria-expanded="${isActive ? 'true' : 'false'}" title="${escapeHtml(titleTxt)}" aria-label="${escapeHtml(titleTxt)}"><i class="matrix-dot" aria-hidden="true"></i><span class="matrix-lbl">${escapeHtml(shortLbl)}</span></button>`
      })
      .join('')
  }

  renderDimInspector(snap)
}

function renderDimInspector(snap) {
  const dict = t()
  const insp = $('dimInspector')
  if (!insp) return
  if (!activeInspectorDim) {
    insp.hidden = true
    insp.innerHTML = ''
    return
  }
  const dim = (snap.dimensions || []).find((d) => d.id === activeInspectorDim)
  if (!dim) {
    insp.hidden = true
    insp.innerHTML = ''
    return
  }

  const stLbl = dict.dimStatusLabels?.[dim.status] || dim.status
  const dimFindings = (snap.findings || []).filter((f) => f?.dimension === dim.id)
  let rowsHtmlList = ''
  if (dimFindings.length) {
    rowsHtmlList = dimFindings
      .slice(0, 3)
      .map((f) => {
        const busyFix = Boolean(f.fixAction && fixingActions.has(f.fixAction))
        const actionBtn =
          f.fixable && f.fixAction
            ? `<button type="button" class="btn btn-primary btn-compact" data-fix="${escapeHtml(f.fixAction)}" ${busyFix || fixingAll ? 'disabled' : ''}>${escapeHtml(busyFix ? dict.fixing : f.fixLabel || dict.fixDefault)}</button>`
            : `<button type="button" class="btn btn-ghost btn-compact" data-locate-dim="${escapeHtml(dim.id)}">${escapeHtml(dict.locateCardBtn)}</button>`
        return `<li class="dim-insp-row"><span class="dim-insp-row-txt" title="${escapeHtml(f.title)}">${escapeHtml(f.summary || f.title)}</span>${actionBtn}</li>`
      })
      .join('')
  } else if (Array.isArray(dim.details) && dim.details.length) {
    rowsHtmlList = dim.details
      .slice(0, 3)
      .map((line) => `<li class="dim-insp-row"><span class="dim-insp-row-txt" title="${escapeHtml(line)}">${escapeHtml(line)}</span></li>`)
      .join('')
  }

  insp.hidden = false
  insp.innerHTML = `
    <div class="dim-insp-head">
      <div class="dim-insp-title-group">
        <i class="matrix-dot" aria-hidden="true"></i>
        <span class="dim-insp-title">${escapeHtml(dim.title)}</span>
        <span class="dim-insp-pill is-${escapeHtml(dim.status)}">${escapeHtml(stLbl)}</span>
      </div>
      <button type="button" class="dim-insp-close" data-close-inspector="1" title="${escapeHtml(dict.closeInspectorTitle)}" aria-label="${escapeHtml(dict.closeInspectorTitle)}">×</button>
    </div>
    <div class="dim-insp-summary">${escapeHtml(dim.summary)}</div>
    ${rowsHtmlList ? `<ul class="dim-insp-list">${rowsHtmlList}</ul>` : ''}`
}

function renderWorktreeHygiene(snap) {
  const box = $('worktreeHygieneDetails')
  const body = $('worktreeHygieneBody')
  const title = $('worktreeHygieneTitle')
  if (!box || !body) return
  const dict = t()
  const report = snap?.telemetry?.worktreeHygiene
  const rows = Array.isArray(report?.squashReclaimable) ? report.squashReclaimable : []
  const cache = report?.exclusiveBuildCache || {}
  const items = Array.isArray(cache.items) ? cache.items : []
  const bytes = Number(cache.totalExclusiveBytes) || 0
  const show = rows.length > 0 || bytes > 0
  box.hidden = !show
  if (title) title.textContent = show ? dict.wtHygieneTitleCount(rows.length, fmtBytes(bytes)) : dict.wtHygieneTitle
  if (!show) {
    body.innerHTML = ''
    return
  }
  const safeRows = rows.filter((row) => {
    const cmd = String(row?.command || '')
    return cmd && !cmd.includes('--force') && cmd.startsWith('orca worktree rm --worktree ') && cmd.endsWith(' --delete-branch')
  })
  const cmdHtml = safeRows
    .slice(0, 8)
    .map((row) => {
      const cmd = String(row.command)
      const label = row.name || row.worktreeId || ''
      return `<div class="wt-row"><span class="wt-row-name">${escapeHtml(label)}</span><span class="mono wt-row-meta">${escapeHtml(row.mergeKind || '')}</span><button type="button" class="btn btn-compact" data-copy-cmd="${escapeHtml(cmd)}">${escapeHtml(dict.wtHygieneCopyRm)}</button></div>`
    })
    .join('')
  const itemHtml = items
    .slice(0, 8)
    .map((item) => {
      const wsName = String(item?.worktreeName || item?.displayName || item?.name || '').trim()
      const kind = String(item?.kind || '').trim()
      const cacheLabel = wsName && kind ? `${wsName}/${kind}` : wsName || kind || String(item?.path || '')
      return `<div class="wt-row"><span class="wt-row-name">${escapeHtml(cacheLabel)}</span><span class="mono wt-row-meta">${escapeHtml(fmtBytes(item.exclusiveBytes))}</span></div>`
    })
    .join('')
  const partialHtml = cache.truncated ? `<p class="wt-note">${escapeHtml(dict.wtHygienePartial)}</p>` : ''
  const site = String(cache.cleanNest?.site || 'https://cleannest.si')
  body.innerHTML = `
    <p class="wt-note">${escapeHtml(dict.wtHygieneNoDelete)}</p>
    ${cmdHtml}
    ${itemHtml}
    ${partialHtml}
    <div class="wt-row"><button type="button" class="btn btn-compact" data-copy-cmd="${escapeHtml(site)}">${escapeHtml(dict.wtHygieneCleanNest)}</button></div>`
}

function renderHeroPod(snap) {
  const dict = t()
  const opt = snap.telemetry?.optimizer
  const us = snap.telemetry?.usageStats
  const trend = snap.telemetry?.trend
  const m = opt?.metrics || {}

  const levEl = $('heroLeverageVal')
  const workSubEl = $('heroWorktimeSub')
  if (levEl && workSubEl) {
    if (us && (Number(us.agentTimeMs) > 0 || Number(us.totalAgentsSpawned) > 0)) {
      const ratio = typeof us.parallelRatio === 'number' && us.parallelRatio > 0 ? us.parallelRatio.toFixed(1) : ''
      levEl.innerHTML = ratio ? `${escapeHtml(ratio)}<small>×</small>` : '--'
      workSubEl.textContent = dict.heroWorktime(
        fmtWorktimeSpan(us.humanTimeMs, currentLang),
        fmtWorktimeSpan(us.agentTimeMs, currentLang),
      )
    } else {
      levEl.textContent = '--'
      workSubEl.textContent = dict.heroWorktimePending
    }
  }

  const scoreEl = $('optimizerScorePill')
  if (scoreEl) {
    const score = opt?.score ?? '--'
    scoreEl.innerHTML = `${escapeHtml(String(score))}<small>/100</small>`
    scoreEl.dataset.level = opt?.level || 'moderate'
  }

  const checks = Array.isArray(opt?.settingChecks) ? opt.settingChecks : []
  const warnCnt = checks.filter((c) => c.status === 'warn').length
  const smoothSubEl = $('heroSmoothSub')
  if (smoothSubEl) {
    smoothSubEl.textContent = dict.heroSmoothSub(m.totalTabs ?? 0, warnCnt, checks.length || 6)
    smoothSubEl.classList.toggle('has-warn', warnCnt > 0)
  }

  const scaleWrap = $('heroScaleWrap')
  if (scaleWrap) {
    const humanMs = Math.max(0, Number(us?.humanTimeMs) || 0)
    const agentMs = Math.max(0, Number(us?.agentTimeMs) || 0)
    const share = agentMs > 0 ? Math.max(0.05, Math.min(0.95, humanMs / agentMs)) : 0.17
    const hHours = (humanMs / 3_600_000).toFixed(1)
    const aHours = (agentMs / 3_600_000).toFixed(1)
    const ratioStr = typeof us?.parallelRatio === 'number' && us.parallelRatio > 0 ? us.parallelRatio.toFixed(1) : ''
    const spawnedStr = Number(us?.totalAgentsSpawned || 0).toLocaleString()
    const prsStr = Number(us?.totalPRsCreated || 0).toLocaleString()
    const tipAttr = us
      ? ` title="${escapeHtml(dict.heroScaleTip(us.sinceText || '--', hHours, aHours, ratioStr, spawnedStr, prsStr))}"`
      : ''

    if (currentSkin === 'carbon') {
      const humanTicks = agentMs > 0 ? Math.max(1, Math.min(20, Math.round(share * 24))) : 4
      const ticks = Array.from({ length: 24 }, (_, idx) => {
        const cls = idx < humanTicks ? 'is-human' : 'is-ai'
        return `<i class="gold-tick ${cls}"></i>`
      }).join('')
      scaleWrap.innerHTML = `<div class="gold-ruler"${tipAttr}>${ticks}</div>`
    } else {
      const knobPct = Math.round(share * 100)
      scaleWrap.innerHTML = `<div class="pearl-track"${tipAttr}><div class="pearl-knob" style="left:${knobPct}%"></div></div>`
    }
  }

  const footL = $('heroFootLeft')
  const footR = $('heroFootRight')
  const dbMb = Math.round((Number(m.sessionDbMb) || 0) + (Number(m.sessionWalMb) || 0))
  const deltaStr =
    trend && trend.ready
      ? ` (${trend.sessionDeltaMb >= 0 ? '+' : ''}${Math.round(trend.sessionDeltaMb)}M)`
      : ''
  if (footL) {
    if (us) {
      const sinceShort = String(us.sinceText || '').slice(5, 10) || '--'
      footL.textContent = dict.heroFootLeft(sinceShort, Number(us.totalAgentsSpawned || 0).toLocaleString())
    } else {
      footL.textContent = dict.heroFootLeftFallback(m.totalTabs ?? 0, m.agentTabs ?? 0)
    }
  }
  if (footR) {
    if (us) {
      footR.textContent = dict.heroFootRight(Number(us.totalPRsCreated || 0).toLocaleString(), dbMb, deltaStr)
    } else {
      footR.textContent = dict.heroFootRightFallback(dbMb, deltaStr)
    }
  }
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

function fixButtonHtml(f) {
  const dict = t()
  const actionKey = f.fixAction || ''
  if (!f.fixable || !actionKey) return ''
  const isFixing = fixingActions.has(actionKey)
  const failMsg = failedFixMessages.get(actionKey)
  const label = isFixing ? dict.fixing : failMsg ? dict.retryFix : f.fixLabel || dict.fixDefault
  return `<button type="button" class="btn btn-primary" data-fix="${escapeHtml(actionKey)}" ${isFixing ? 'disabled' : ''}>${escapeHtml(label)}</button>`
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
    actionHtml = `<button type="button" class="btn btn-ghost" data-consult-finding="${escapeHtml(f.id)}" disabled>${escapeHtml(dict.consultFindingBusy)}</button>`
  } else if (consulted) {
    const hhmm = formatClockHHMM(consulted.dispatchedAt)
    const botName = consulted.targetBot || 'bot'
    const badgeText = hhmm ? dict.consultDispatched(botName, hhmm) : dict.consultDispatchedNoTime(botName)
    const isOpeningThis = Boolean(consulted.chatId) && openingConsultChatId === consulted.chatId
    const openBtnHtml = consulted.chatId
      ? `<button type="button" class="btn" data-open-consult-bot="${escapeHtml(botName)}" data-open-consult-chat="${escapeHtml(consulted.chatId)}" ${isOpeningThis ? 'disabled' : ''}>${escapeHtml(isOpeningThis ? dict.openingConsultChatBtn : dict.openConsultChatBtn)}</button>`
      : ''
    const reconsultArmHtml = isConfirmingReconsult
      ? ''
      : `<button type="button" class="btn btn-ghost" data-reconsult-arm="${escapeHtml(f.id)}">${escapeHtml(dict.reconsultBtn)}</button>`
    actionHtml = `<span class="consult-dispatched-badge" title="${escapeHtml(consulted.subject || badgeText)}">${escapeHtml(badgeText)}</span>${openBtnHtml}${reconsultArmHtml}`
    if (isConfirmingReconsult) {
      confirmHtml = `
        <div class="finding-reconsult-confirm">
          <p>${escapeHtml(dict.reconsultConfirmMsg(botName))}</p>
          <div class="opt-tune-actions">
            <button type="button" class="btn btn-warn-confirm" data-reconsult-confirm="${escapeHtml(f.id)}">${escapeHtml(dict.reconsultConfirmBtn)}</button>
            <button type="button" class="btn btn-ghost" data-reconsult-cancel="1">${escapeHtml(dict.reconsultCancelBtn)}</button>
          </div>
        </div>`
    }
  } else {
    const consultLabel = consultFailMsg ? dict.retryConsult : dict.consultFinding
    actionHtml = `<button type="button" class="btn btn-ghost" data-consult-finding="${escapeHtml(f.id)}">${escapeHtml(consultLabel)}</button>`
  }
  return { actionHtml, confirmHtml, consultFailMsg }
}

function renderAutoTier(tri, dismissedCount) {
  const dict = t()
  if (!tri.autoItems.length) return ''
  const lines = summarizeAutoItems(tri.autoItems, dict)
  const headline = lines.slice(0, 2).join(' + ') + (lines.length > 2 ? ` (+${lines.length - 2})` : '')
  const busy = fixingAll || Boolean(optimizingAction) || fixingActions.size > 0
  const btnText = busy
    ? dict.fixAllBusy
    : currentSkin === 'carbon'
      ? dict.healBtnCarbon(tri.autoItems.length)
      : dict.healBtnObsidian(tri.autoItems.length)
  const subHtml =
    dismissedCount > 0
      ? `${escapeHtml(dict.healSubBase || dict.healSub(0))} · <button type="button" class="hud-restore-link" data-restore-dismissed="1" title="${escapeHtml(dict.restoreTitle)}" ${dismissBusy ? 'disabled' : ''}>${escapeHtml(dict.ledIgnored(dismissedCount))} ↺</button>`
      : escapeHtml(dict.healSub(0))
  return `
    <div class="heal-strip-shell">
      <div class="heal-strip">
        <div class="heal-copy">
          <div class="heal-title" title="${escapeHtml(lines.join(' · '))}">${escapeHtml(headline)}</div>
          <div class="heal-sub">${subHtml}</div>
        </div>
        <button type="button" class="btn-heal" data-fix-all="1" ${busy ? 'disabled' : ''}>${escapeHtml(btnText)}</button>
      </div>
    </div>`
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
          const size = m && Number(m.currentKb) > 0 && Number(m.limitKb) > 0 ? dict.rowLimit(fmtKb(m.currentKb), fmtKb(m.limitKb)) : ''
          return `
            <li class="tri-row">
              <i class="tri-dot ${isErr ? 'is-err' : 'is-warn'}" aria-hidden="true"></i>
              <span class="tri-row-text">${escapeHtml(f.summary || f.title)}</span>
              ${size ? `<span class="tri-row-size">${escapeHtml(size)}</span>` : ''}
            </li>`
        })
        .join('')}
      ${rest > 0 ? `<li class="tri-row"><span class="tri-row-text">${escapeHtml(dict.moreRows(rest))}</span></li>` : ''}
    </ul>`
}

function copyCommandsOf(g) {
  const out = []
  const seen = new Set()
  for (const f of g.items || []) {
    for (const cmd of f.copyCommands || []) {
      if (!cmd || typeof cmd.text !== 'string' || !cmd.text || seen.has(cmd.text)) continue
      seen.add(cmd.text)
      out.push(cmd)
    }
  }
  return out
}

function detailsHtml(g, snap, label, openByDefault) {
  const dict = t()
  const steps = mergeGroupSteps(g.items)
  const issueDraft = g.items.map((f) => f.issueDraft).find((d) => d && d.title && d.body)
  const consult = consultActionsHtml(g.lead, snap)
  const failHint = consult.consultFailMsg
    ? `<span class="finding-fail-hint">${escapeHtml(dict.lastConsultFailed(consult.consultFailMsg))}</span>`
    : ''
  const copyCmdBtns = copyCommandsOf(g)
    .map(
      (cmd) =>
        `<button type="button" class="btn" data-copy-cmd="${escapeHtml(cmd.text)}">${escapeHtml(cmd.label || dict.cmdCopied)}</button>`,
    )
    .join('')
  const buttons = [
    copyCmdBtns,
    steps.length > 1 ? `<button type="button" class="btn" data-copy-steps="${escapeHtml(g.key)}">${escapeHtml(dict.copySteps)}</button>` : '',
    issueDraft ? `<button type="button" class="btn" data-copy-issue="${escapeHtml(g.key)}">${escapeHtml(dict.copyIssue)}</button>` : '',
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
  return `<button type="button" class="btn btn-ghost" data-dismiss-ids="${escapeHtml(ids.join(','))}" ${dismissBusy ? 'disabled' : ''}>${escapeHtml(dict.dismissBtn)}</button>`
}

function lostReplyHtml(g) {
  const dict = t()
  const lost = g.lead && g.lead.lostReply
  if (!lost || !lost.latest) return ''
  const kb = Number(lost.latest.excerptKb)
  if (!Number.isFinite(kb)) return ''
  const bot = String(lost.latest.botName || g.lead.botName || '')
  const count = Number(lost.missingReplyCount || 1)
  return `<p class="tri-hint">${escapeHtml(dict.lostReplyLine(bot, count, kb.toFixed(1)))}</p>`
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
      ${g.items.length === 1 ? lostReplyHtml(g) : ''}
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
          ${g.items.length === 1 ? lostReplyHtml(g) : ''}
          ${g.items.length > 1 ? rowsHtml(g, 4) : ''}
          ${detailsHtml(g, snap, dict.more, isOpen)}
        </div>`
    })
    .join('')
  return `
    <details class="tier-later" ${tierOpen ? 'open' : ''}>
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
  const listEl = $('findingsBody')
  if (!listEl) return
  const dismissedCount = Number(snap.dismissedCount) || 0
  const tri = triageFindings(snap)

  if (!tri.autoItems.length && !tri.you.length && !tri.later.length) {
    const restoreBtn =
      dismissedCount > 0
        ? `<button type="button" class="btn-link" data-restore-dismissed="1" ${dismissBusy ? 'disabled' : ''}>${escapeHtml(`${dict.dismissedBar(dismissedCount)} · ${dict.restoreDismissedBtn}`)}</button>`
        : ''
    listEl.innerHTML = `
      <div class="nominal-ribbon">
        <span><strong>✦</strong> ${escapeHtml(dict.nominalLine)}</span>
        ${restoreBtn}
      </div>`
    return
  }

  const youHtml = tri.you.length ? `<div class="tier-you">${tri.you.map((g) => renderYouCard(g, snap)).join('')}</div>` : ''
  const showSeparateFooter = !tri.autoItems.length && dismissedCount > 0
  listEl.innerHTML =
    renderAutoTier(tri, dismissedCount) +
    youHtml +
    renderLaterTier(tri, snap) +
    (showSeparateFooter ? renderDismissedFooter(dismissedCount) : '')
}

function renderVitalsBand(snap) {
  const dict = t()
  const mac = snap.vitals?.mac || {}
  const hist = snap.telemetry?.macHistory || []
  const headEl = $('vitalsHeadline')
  const memWrap = $('memoryBarWrap')
  const chartWrap = $('thermalChartWrap')
  const sumLine = $('thermalSummaryTxt')
  const cpuEl = $('cpuHeadline')
  const cnBadge = $('cnBadgeBtn')
  const cnPromo = $('cnPromoBox')

  const tNow = mac.tempNowC
  const tAvg = mac.temp5mAvgC
  const freeStr = typeof mac.freeReclaimableGb === 'number' ? dict.memReclaimable(mac.freeReclaimableGb) : ''
  const tempStr = typeof tNow === 'number' ? `${tNow.toFixed(1)}°C` : ''
  if (headEl) headEl.textContent = dict.vitalsHead(freeStr, tempStr)

  const cnInstalled = mac.cleannestInstalled !== false
  if (cnBadge) {
    cnBadge.textContent = dict.cnPill
    cnBadge.hidden = !cnInstalled
  }
  if (cnPromo) {
    if (!cnInstalled) {
      cnPromo.hidden = false
      cnPromo.innerHTML = `
        <div class="cn-promo-title">${escapeHtml(dict.cnPromoTitle)}</div>
        <div class="cn-promo-desc">${escapeHtml(dict.cnPromoDesc)}</div>
        <div class="cn-promo-actions">
          <button type="button" class="btn btn-primary" data-cn-action="brew">${escapeHtml(dict.cnCopyBrew)}</button>
          <button type="button" class="btn" data-cn-action="repo">${escapeHtml(dict.cnOpenRepo)}</button>
        </div>`
    } else {
      cnPromo.hidden = true
      cnPromo.innerHTML = ''
    }
  }

  let buckets = snap.telemetry?.memoryBuckets || []
  if (!buckets.length && (typeof mac.localModelGb === 'number' || typeof mac.freeReclaimableGb === 'number')) {
    const model = mac.localModelGb || 0
    const free = mac.freeReclaimableGb || 0
    const total = Math.max(1, model + free)
    buckets = [
      ...(model > 0 ? [{ kind: 'localModelRuntime', label: dict.memShortLabels.localModelRuntime, gb: model, share: model / total }] : []),
      ...(free > 0 ? [{ kind: 'freeAndReclaimable', label: dict.memShortLabels.freeAndReclaimable, gb: free, share: free / total }] : []),
    ]
  }

  if (memWrap) {
    if (!buckets.length) {
      memWrap.innerHTML = `<p class="empty-inline">${escapeHtml(dict.memEmpty)}</p>`
    } else {
      const capItems = []
      for (const b of buckets) {
        const shortName = dict.memShortLabels[b.kind] || b.label
        capItems.push(`${shortName} ${Number(b.gb || 0).toFixed(1)}G`)
      }
      const capHtml = `<div class="mem-cap-row mono">${capItems.map((c) => `<span class="mem-cap-item">${escapeHtml(c)}</span>`).join('')}</div>`

      if (currentSkin === 'carbon') {
        const totalTicks = 36
        const tickColors = []
        for (const b of buckets) {
          const count = Math.max(1, Math.round((Number(b.share) || 0) * totalTicks))
          let bg = '#23211d'
          let h = 4
          if (b.kind === 'kernelWiredAndCompressed') { bg = '#5c5850'; h = 5 }
          else if (b.kind === 'localModelRuntime') { bg = 'linear-gradient(180deg,#ece4d6,#b5ab98)'; h = 10 }
          else if (b.kind === 'agentAndMCPStack') { bg = 'linear-gradient(180deg,#fcebc0,#d9a74f 60%,#95671c)'; h = 9 }
          else if (b.kind === 'generalApps') { bg = 'linear-gradient(180deg,#8d8578,#5b554c)'; h = 7 }
          else if (b.kind === 'containersAndVMs') { bg = '#736b5e'; h = 6 }
          for (let i = 0; i < count && tickColors.length < totalTicks; i += 1) {
            tickColors.push({ bg, h, tip: `${b.label} ${Number(b.gb || 0).toFixed(1)} GB (${Math.round((b.share || 0) * 100)}%)` })
          }
        }
        while (tickColors.length < totalTicks) {
          tickColors.push({ bg: '#23211d', h: 4, tip: '' })
        }
        const ticksHtml = tickColors
          .map((tk) => `<i class="gold-mem-tick" style="height:${tk.h}px;background:${tk.bg}" title="${escapeHtml(tk.tip)}"></i>`)
          .join('')
        memWrap.innerHTML = `<div class="gold-mem-ticks" role="img" aria-label="${escapeHtml(dict.vitalsTitle)}">${ticksHtml}</div>${capHtml}`
      } else {
        const segsHtml = buckets
          .map((b) => {
            const pct = Math.max(1, Number(((Number(b.share) || 0) * 100).toFixed(2)))
            const color = MEM_COLORS[b.kind] || 'var(--muted)'
            return `<span class="mem-seg" style="flex:${pct} 0 3px;background:${color}" title="${escapeHtml(b.label)} ${Number(b.gb || 0).toFixed(1)} GB (${Math.round((b.share || 0) * 100)}%)"></span>`
          })
          .join('')
        memWrap.innerHTML = `<div class="mem-spectrum" role="img" aria-label="${escapeHtml(dict.vitalsTitle)}">${segsHtml}</div>${capHtml}`
      }
    }
  }

  const hot = (mac.thermalState && mac.thermalState !== 'nominal' && mac.thermalState !== 'unknown') || (typeof tAvg === 'number' && tAvg >= 75)
  const severe = typeof tAvg === 'number' && tAvg >= 88
  const cpuVal = typeof mac.cpuPercent === 'number' ? `${mac.cpuPercent.toFixed(1)}%` : '--%'
  const avgTxt = typeof tAvg === 'number' ? dict.avg5m(tAvg.toFixed(1)) : dict.avg5mEmpty
  const fanTxt = typeof mac.fanRpm === 'number' ? ` · ${mac.fanRpm} RPM` : ''

  if (sumLine) {
    if (hist.length >= 2) {
      const temps = hist.map((p) => p.tempC).filter((n) => typeof n === 'number')
      if (temps.length) {
        const minT = Math.min(...temps).toFixed(1)
        const maxT = Math.max(...temps).toFixed(1)
        sumLine.textContent = `${avgTxt} · ${minT}–${maxT}°C`
      } else {
        sumLine.textContent = `${avgTxt}${fanTxt}`
      }
    } else {
      sumLine.textContent = `${avgTxt}${fanTxt}`
    }
  }
  if (cpuEl) cpuEl.textContent = dict.cpuOnly(cpuVal) + (hist.length >= 2 ? fanTxt : '')

  if (!chartWrap) return
  if (hist.length < 2) {
    if (typeof tNow !== 'number') {
      const cpuNum = typeof mac.cpuPercent === 'number' ? Math.min(100, Math.max(4, Math.round(mac.cpuPercent))) : null
      chartWrap.innerHTML =
        cpuNum !== null
          ? `<div class="thermo-fallback"><div class="thermo-track"><div class="thermo-fill" style="width:${cpuNum}%"></div></div></div>`
          : `<p class="empty-inline">${escapeHtml(dict.noCleanNestCurve)}</p>`
      return
    }
    const fillPct = Math.min(100, Math.max(4, Math.round(((tNow - 25) / 75) * 100)))
    chartWrap.innerHTML = `<div class="thermo-fallback"><div class="thermo-track"><div class="thermo-fill" style="width:${fillPct}%"></div></div></div>`
    return
  }

  const W = 340
  const H = 52
  const padL = 2
  const padR = 2
  const padT = 6
  const padB = 4
  const plotW = W - padL - padR
  const plotH = H - padT - padB
  const temps = hist.map((p) => p.tempC)
  const yMin = Math.floor(Math.min(35, Math.min(...temps) - 4) / 5) * 5
  const yMax = Math.ceil(Math.max(80, Math.max(...temps) + 5) / 5) * 5
  const spanY = Math.max(10, yMax - yMin)
  const xOf = (idx) => padL + (idx / (hist.length - 1)) * plotW
  const yTempOf = (v) => padT + (1 - (v - yMin) / spanY) * plotH
  const yCpuOf = (c) => padT + (1 - Math.min(100, Math.max(0, c)) / 100) * plotH

  const tempPts = hist.map((p, i) => [Number(xOf(i).toFixed(1)), Number(yTempOf(p.tempC).toFixed(1))])
  const tempPath = tempPts.map((pt, i) => `${i === 0 ? 'M' : 'L'}${pt[0]},${pt[1]}`).join(' ')
  const areaBottom = padT + plotH
  const tempArea = `${tempPath} L${tempPts[tempPts.length - 1][0]},${areaBottom} L${tempPts[0][0]},${areaBottom} Z`

  const cpuPts = hist.map((p, i) => (typeof p.cpuPct === 'number' ? [Number(xOf(i).toFixed(1)), Number(yCpuOf(p.cpuPct).toFixed(1))] : null)).filter(Boolean)
  const cpuPath = cpuPts.length >= 2 ? cpuPts.map((pt, i) => `${i === 0 ? 'M' : 'L'}${pt[0]},${pt[1]}`).join(' ') : ''
  const yThresh = Number(yTempOf(75).toFixed(1))
  const lastPt = tempPts[tempPts.length - 1]
  const strokeColor = severe ? 'var(--err)' : hot ? 'var(--warn)' : 'var(--accent)'
  const cpuColor = currentSkin === 'carbon' ? '#9e9585' : 'var(--accent-2)'
  const gradId = `tempAreaGrad-${currentSkin}`

  chartWrap.innerHTML = `
    <svg class="tele-svg" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="${escapeHtml(dict.vitalsTitle)}">
      <defs>
        <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${strokeColor}" stop-opacity="0.24" />
          <stop offset="100%" stop-color="${strokeColor}" stop-opacity="0.01" />
        </linearGradient>
      </defs>
      <line x1="${padL}" y1="${yThresh}" x2="${padL + plotW}" y2="${yThresh}" stroke="var(--warn)" stroke-width="0.9" stroke-dasharray="2 2" opacity="0.45" />
      ${cpuPath ? `<path d="${cpuPath}" fill="none" stroke="${cpuColor}" stroke-width="1" stroke-dasharray="2.5 2.5" opacity="0.72" />` : ''}
      <path d="${tempArea}" fill="url(#${gradId})" />
      <path d="${tempPath}" fill="none" stroke="${strokeColor}" stroke-width="1.6" stroke-linecap="round" />
      <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="4.5" fill="${strokeColor}" opacity="0.22" />
      <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="2.3" fill="${strokeColor}" />
    </svg>`
}

function switchDeckTab(tab) {
  activeDeckTab = tab === 'bots' || tab === 'cron' ? tab : 'ws'
  const btns = { ws: $('tabBtnWs'), bots: $('tabBtnBots'), cron: $('tabBtnCron') }
  const panes = { ws: $('deckPaneWs'), bots: $('deckPaneBots'), cron: $('deckPaneCron') }
  for (const key of ['ws', 'bots', 'cron']) {
    const active = key === activeDeckTab
    if (btns[key]) {
      btns[key].classList.toggle('is-active', active)
      btns[key].setAttribute('aria-selected', active ? 'true' : 'false')
    }
    if (panes[key]) panes[key].hidden = !active
  }
}

function renderFleetAndWorkspaces(snap) {
  const dict = t()
  const nodesEl = $('fleetNodesWrap')
  const listEl = $('workspacesList')
  if (!nodesEl || !listEl) return

  const nodes = snap.telemetry?.fleetNodes || []
  const appProc = snap.telemetry?.orcaProcess || null
  const workspaces = snap.telemetry?.busiestWorkspaces || []

  if (nodes.length > 1) {
    nodesEl.hidden = false
    nodesEl.innerHTML = nodes
      .map((n) => {
        const cls = n.status === 'offline' ? 'is-offline' : n.status === 'strained' ? 'is-strained' : 'is-online'
        const stTone = n.status === 'offline' ? 'is-err' : n.status === 'strained' ? 'is-warn' : 'is-ok'
        const metricsHtml =
          n.status === 'offline'
            ? `<div class="fleet-last">${escapeHtml(n.lastReadingText || n.note || '--')}</div>`
            : `<div class="fleet-node-metrics">CPU ${n.cpuPercent ?? '--'}% · RAM ${n.memoryUsagePercent ?? '--'}% · ${n.activeWorktrees || 0} WT</div>`
        return `
          <div class="fleet-node-card ${cls}" title="${escapeHtml(n.name)}">
            <div class="fleet-node-head">
              <span class="fleet-node-name"><i class="guard-dot ${stTone}" style="display:inline-block;margin-right:4px"></i>${escapeHtml(n.name)}</span>
              <span class="count-meta">${escapeHtml(dict.fleetStates[n.status] || n.status)}</span>
            </div>
            ${metricsHtml}
          </div>`
      })
      .join('')
  } else {
    nodesEl.hidden = true
    nodesEl.innerHTML = ''
  }

  const rows = workspaces.slice(0, 4).map((w) => {
    const isHot = w.memoryMb >= 2048 || w.cpuPct >= 80
    const dotBg = isHot ? 'var(--warn)' : 'var(--accent)'
    const agentTag = w.topAgent ? `<span class="live-tag">${escapeHtml(w.topAgent)}</span>` : ''
    const cpuTag = w.cpuPct >= 1 ? `${Number(w.cpuPct).toFixed(0)}% · ` : ''
    return `
      <div class="live-row">
        <span class="live-l"><i class="s-dot" style="background:${dotBg};width:5px;height:5px;border-radius:50%;flex:none"></i><span class="live-name">${escapeHtml(w.worktreeName)}</span>${agentTag}</span>
        <span class="live-r mono">${formatMbCompact(w.memoryMb)} · ${cpuTag}${escapeHtml(dict.wsSessLbl(w.sessionCount || 0))}</span>
      </div>`
  })

  if (appProc && appProc.totalMb > 0) {
    const rendHot = appProc.rendererMb >= 2200
    rows.push(`
      <div class="live-row">
        <span class="live-l"><i class="s-dot" style="background:${rendHot ? 'var(--warn)' : 'var(--info)'};width:5px;height:5px;border-radius:50%;flex:none"></i><span class="live-name">${escapeHtml(dict.orcaAppLbl)}</span><span class="live-tag mono">${escapeHtml(dict.orcaProcTag(appProc.mainMb, appProc.rendererMb))}</span></span>
        <span class="live-r mono">${formatMbCompact(appProc.totalMb)}</span>
      </div>`)
  }

  listEl.innerHTML = rows.length ? rows.join('') : `<p class="empty-inline">${escapeHtml(dict.wsEmpty)}</p>`
}

let botSubview = ''

function setBotSubview(view) {
  botSubview = view === 'size' ? 'size' : 'layers'
  if (snapshot) renderBotChatsChart(snapshot)
}

function botsHaveLayerData(snap, bots) {
  if (snap?.telemetry?.tokenLedgerSummary) return true
  return bots.some((b) => b && (b.botId || b.tokenReportKind || b.launchModel || b.modelLabel || b.mismatches))
}

function resolveBotSubview(snap, bots) {
  if (botSubview === 'layers' || botSubview === 'size') return botSubview
  return botsHaveLayerData(snap, bots) ? 'layers' : 'size'
}

function formatTok(n) {
  const v = Math.max(0, Math.round(Number(n) || 0))
  if (v >= 1000000) {
    const m = v / 1000000
    const digits = m >= 10 ? 1 : 2
    return `${m.toFixed(digits).replace(/\.0+$/, '').replace(/(\.\d)0$/, '$1')}M`
  }
  if (v >= 1000) {
    const k = v / 1000
    const digits = k >= 10 ? 0 : 1
    return `${k.toFixed(digits).replace(/\.0$/, '')}k`
  }
  return String(v)
}

function formatLayerMetric(b, dict) {
  const turns = Number(b.turns24h) || 0
  const kind = b.tokenReportKind || (turns > 0 ? 'turns_only' : 'idle')
  if (kind === 'idle' || turns <= 0) return dict.layerIdle
  if (kind === 'turns_only') return dict.layerTurnsOnly(turns)
  return dict.layerTurnsTokens(turns, formatTok(b.contextTokens24h))
}

function sortLayerBots(bots) {
  return bots.slice().sort((a, b) => {
    const am = Array.isArray(a.mismatches) && a.mismatches.length ? 1 : 0
    const bm = Array.isArray(b.mismatches) && b.mismatches.length ? 1 : 0
    if (am !== bm) return bm - am
    const at = Number(a.contextTokens24h) || 0
    const bt = Number(b.contextTokens24h) || 0
    if (at !== bt) return bt - at
    const au = Number(a.turns24h) || 0
    const bu = Number(b.turns24h) || 0
    if (au !== bu) return bu - au
    return String(a.name || '').localeCompare(String(b.name || ''))
  })
}

function poolDisplayName(provider) {
  const raw = String(provider || '').trim()
  if (!raw || raw.includes('@') || raw.includes('/Users/') || raw.includes('\\Users\\')) return ''
  const known = {
    grok: 'Grok',
    codex: 'Codex',
    claude: 'Claude',
    opencode: 'OpenCode',
    'opencode-go': 'OpenCode',
    gemini: 'Gemini',
    antigravity: 'Antigravity',
    deepseek: 'DeepSeek',
  }
  return known[raw.toLowerCase()] || raw.slice(0, 18)
}

function formatPoolPct(value) {
  if (value == null || !Number.isFinite(Number(value))) return null
  const n = Number(value)
  if (Math.abs(n - Math.round(n)) < 0.05) return String(Math.round(n))
  return n.toFixed(1)
}

function renderBotSubviewChrome(dict, view) {
  const layersBtn = $('botViewLayersBtn')
  const sizeBtn = $('botViewSizeBtn')
  if (layersBtn) {
    layersBtn.textContent = dict.botViewLayers
    layersBtn.classList.toggle('is-active', view === 'layers')
    layersBtn.setAttribute('aria-selected', view === 'layers' ? 'true' : 'false')
  }
  if (sizeBtn) {
    sizeBtn.textContent = dict.botViewSize
    sizeBtn.classList.toggle('is-active', view === 'size')
    sizeBtn.setAttribute('aria-selected', view === 'size' ? 'true' : 'false')
  }
}

function renderBotLedger(snap, dict, view) {
  const el = $('botLedgerSummary')
  if (!el) return
  const sum = snap.telemetry?.tokenLedgerSummary
  if (view !== 'layers' || !sum) {
    el.hidden = true
    el.innerHTML = ''
    return
  }
  const turns = (Number(sum.totalBotTurns24h) || 0) + (Number(sum.totalWorkerTurns24h) || 0)
  const tokens = (Number(sum.totalBotContextTokens24h) || 0) + (Number(sum.totalWorkerContextTokens24h) || 0)
  const n = Number(sum.mismatchTotalCount) || 0
  const line = turns <= 0 ? dict.ledgerIdle : tokens <= 0 ? dict.ledgerTurnsOnly(turns) : dict.ledgerLine(turns, formatTok(tokens))
  const pill =
    n > 0
      ? `<span class="mismatch-pill is-hot">${escapeHtml(dict.mismatchHot(n))}</span>`
      : `<span class="mismatch-pill is-ok">${escapeHtml(dict.mismatchClear)}</span>`
  el.hidden = false
  el.title = dict.ledgerTip
  el.innerHTML = `<span class="ledger-line">${escapeHtml(line)}</span>${pill}`
}

function poolBalanceText(value) {
  const text = String(value || '').trim()
  if (!text || text.includes('@') || text.includes('/Users/') || text.includes('\\Users\\')) return ''
  return text.slice(0, 40)
}

function poolHasSignal(p) {
  if (!p || typeof p !== 'object') return false
  if (p.sessionUsedPct != null || p.weeklyUsedPct != null || p.monthlyUsedPct != null) return true
  if (poolBalanceText(p.balanceText)) return true
  return Number(p.accountCount) > 0
}

function formatPoolChip(p) {
  const name = poolDisplayName(p?.provider)
  if (!name || !poolHasSignal(p)) return ''
  const weekly = formatPoolPct(p.weeklyUsedPct)
  const session = formatPoolPct(p.sessionUsedPct)
  const monthly = formatPoolPct(p.monthlyUsedPct)
  const balance = poolBalanceText(p.balanceText)
  let detail = ''
  if (weekly != null) detail = `${weekly}%/w`
  else if (session != null) detail = `${session}%/s`
  else if (monthly != null) detail = `${monthly}%/m`
  else if (balance) detail = balance
  const text = detail ? `${name} ${detail}` : name
  return `<span class="bot-pool-chip">${escapeHtml(text)}</span>`
}

function renderBotPools(snap, view) {
  const el = $('botPoolRow')
  if (!el) return
  const pools = view === 'layers' && Array.isArray(snap.telemetry?.providerPools) ? snap.telemetry.providerPools : []
  const chips = pools.map((p) => formatPoolChip(p)).filter(Boolean)
  el.hidden = chips.length === 0
  el.innerHTML = chips.join('')
}

function renderUnassignedWorkers(snap, dict, view) {
  const el = $('botUnassignedFoot')
  if (!el) return
  const rows = view === 'layers' && Array.isArray(snap.telemetry?.unassignedWorkers24h) ? snap.telemetry.unassignedWorkers24h : []
  const turns = rows.reduce((sum, row) => sum + (Number(row?.turns24h) || 0), 0)
  const tokens = rows.reduce((sum, row) => sum + (Number(row?.contextTokens24h) || 0), 0)
  if (turns <= 0) {
    el.hidden = true
    el.textContent = ''
    return
  }
  const tok = tokens <= 0 ? 'tok N/A' : `${formatTok(tokens)} tok`
  el.hidden = false
  el.textContent = dict.unassignedWorkers(turns, tok)
}

function renderSizeBotRow(b, dict, scaleMax) {
  const fillPct = Math.min(100, Math.max(1.5, Number((((b.kb || 0) / scaleMax) * 100).toFixed(1))))
  const tickPct = Math.min(98, Number((((b.errKb || 900) / scaleMax) * 100).toFixed(1)))
  const forkTag = b.forkCount > 0 ? `<span class="bot-fork-tag">${escapeHtml(dict.botFork(b.forkCount))}</span>` : ''
  const split =
    Number(b.zstdKb) > 0 || Number(b.textBlobKb) > 0
      ? `<div class="bot-split">${escapeHtml(dict.botBlobSplit(Number(b.payloadKb || 0).toFixed(1), Number(b.zstdKb || 0).toFixed(1), Number(b.textBlobKb || 0).toFixed(1)))}</div>`
      : ''
  return `
    <div class="bot-row is-${escapeHtml(b.status)}">
      <div class="bot-row-top">
        <span class="bot-ident">
          <span class="bot-name">${escapeHtml(b.name)}</span>
          <span class="bot-agent-tag">${escapeHtml(b.agent)}</span>
          ${forkTag}
        </span>
        <span class="bot-metric">${escapeHtml(dict.botMetric(Number(b.kb || 0).toFixed(1), b.items))}</span>
      </div>
      ${split}
      <div class="bot-track">
        <div class="bot-fill" style="width:${fillPct}%"></div>
        <div class="bot-thresh-tick" style="left:${tickPct}%" title="${escapeHtml(dict.botLimitTip(b.errKb))}"></div>
      </div>
    </div>`
}

function compactModelId(raw) {
  const text = String(raw || '').trim()
  if (!text || text.includes('@') || text.includes('/Users/') || text.includes('\\Users\\')) return ''
  let concrete = text
  if (text.startsWith('[') && text.endsWith(']')) {
    try {
      const parsed = JSON.parse(text)
      if (Array.isArray(parsed)) {
        for (let i = parsed.length - 1; i >= 0; i -= 1) {
          if (typeof parsed[i] === 'string' && parsed[i].trim()) {
            concrete = parsed[i].trim()
            break
          }
        }
      }
    } catch {
      concrete = text
    }
  }
  if (concrete.includes('@') || concrete.includes('/Users/') || concrete.includes('\\Users\\')) return ''
  const labels = {
    'gemini-pro-orchestrator': 'Orchestrator (Carbon)',
    'gemini-pro-orchestrator-neon': 'Orchestrator (Neon)',
    'gemini-pro-orchestrator-argon': 'Orchestrator (Argon)',
  }
  if (labels[concrete]) return labels[concrete]
  const lowered = concrete.toLowerCase()
  const stem = concrete.replace(/\/+$/, '').split('/').pop() || concrete
  if (lowered.includes('qwen4') && lowered.includes('35b')) return lowered.includes('mtp') ? 'Qwen4-35B-mtp' : stem.slice(0, 24)
  return stem.slice(0, 32)
}

function renderLayerBotRow(b, dict, scaleMax) {
  const mismatches = Array.isArray(b.mismatches) ? b.mismatches : []
  const layers = new Set(mismatches.map((m) => m && m.layer).filter(Boolean))
  const modelHot = layers.has('model') || layers.has('drift')
  const effortHot = layers.has('effort')
  const launchEffort = String(b.launchEffort || '').trim()
  const activeEffort = String(b.activeEffort || '').trim()
  const effortDrifted = effortHot && launchEffort && activeEffort && launchEffort !== activeEffort
  const effort = effortDrifted ? `${launchEffort} -> ${activeEffort}` : activeEffort || launchEffort || dict.layerEffortDefault
  const modelLabel = b.modelLabel || b.launchModel || b.activeModel || dict.layerModelEmpty
  const launchModel = String(b.launchModel || '').trim()
  const activeModel = String(b.activeModel || '').trim()
  const modelDrifted = mismatches.some((m) => m && m.id === 'home_model_drift') && launchModel && activeModel && activeModel !== launchModel
  const activeCompact = modelDrifted ? compactModelId(activeModel) : ''
  const modelText = modelDrifted && activeCompact ? `${modelLabel} -> ${activeCompact}` : modelLabel
  const tipModel = modelDrifted ? `${launchModel} -> ${activeModel}` : launchModel || activeModel || modelLabel
  const metric = formatLayerMetric(b, dict)
  const kind = b.tokenReportKind || 'idle'
  const magnitude = kind === 'turns_only' ? Number(b.turns24h) || 0 : Number(b.contextTokens24h) || 0
  const fillPct = scaleMax > 0 ? Math.min(100, Math.max(magnitude > 0 ? 4 : 0, (magnitude / scaleMax) * 100)) : 0
  const reason = mismatches.length ? dict.layerReasons[mismatches[0].id] || mismatches[0].reason || mismatches[0].id : ''
  const cmd = mismatches.map((m) => m && m.suggestedCommand).find(Boolean) || ''
  const copyBtn = cmd
    ? `<button type="button" class="btn-layer-copy" data-copy-cmd="${escapeHtml(cmd)}">${escapeHtml(dict.layerCopy)}</button>`
    : ''
  return `
    <div class="bot-row is-layer${mismatches.length ? ' is-mismatch' : ''}" data-bot-name="${escapeHtml(b.name)}">
      <div class="bot-row-top">
        <span class="bot-ident">
          <span class="bot-name">${escapeHtml(b.name)}</span>
        </span>
        <span class="bot-metric">${escapeHtml(metric)}</span>
      </div>
      <div class="layer-badges">
        <span class="layer-badge" title="Agent">${escapeHtml(b.agent || 'agent')}</span>
        <span class="layer-badge${modelHot ? ' badge-mismatch' : ''}${modelDrifted && activeCompact ? ' is-drift-badge' : ''}" title="${escapeHtml(tipModel)}">${escapeHtml(modelText)}</span>
        <span class="layer-badge${effortHot ? ' badge-mismatch' : ''}" title="${escapeHtml(effortDrifted ? effort : 'Effort')}">${escapeHtml(effort || dict.layerEffortDefault)}</span>
      </div>
      <div class="bot-track bot-token-track"><div class="bot-fill" style="width:${fillPct}%"></div></div>
      ${reason ? `<div class="layer-reason-row"><span class="layer-reason">${escapeHtml(reason)}</span>${copyBtn}</div>` : ''}
    </div>`
}

function renderBotChatsChart(snap) {
  const dict = t()
  const wk = snap.vitals?.workers || {}
  const bots = snap.telemetry?.botChats || []
  const metaEl = $('botChatsMeta')
  const listEl = $('botChatsList')
  const footEl = $('botChatsFoot')
  const toggleBtn = $('toggleAllBotsBtn')
  if (!metaEl || !listEl || !footEl || !toggleBtn) return

  const view = resolveBotSubview(snap, bots)
  renderBotSubviewChrome(dict, view)
  metaEl.textContent = dict.botChatsMeta(wk.activeWorktreeCount ?? 0, wk.botCount ?? 0)
  renderBotLedger(snap, dict, view)
  renderBotPools(snap, view)
  renderUnassignedWorkers(snap, dict, view)

  if (!bots.length) {
    footEl.hidden = true
    listEl.innerHTML = `<p class="empty-inline">${escapeHtml(dict.botChatsEmpty)}</p>`
    return
  }

  const ordered = view === 'layers' ? sortLayerBots(bots) : bots
  const visible = showAllBots ? ordered : ordered.slice(0, 6)
  if (view === 'layers') {
    const scaleMax = Math.max(1, ...ordered.map((b) => {
      const kind = b.tokenReportKind || 'idle'
      return kind === 'turns_only' ? Number(b.turns24h) || 0 : Number(b.contextTokens24h) || 0
    }))
    listEl.innerHTML = visible.map((b) => renderLayerBotRow(b, dict, scaleMax)).join('')
  } else {
    const maxKb = Math.max(...bots.map((b) => Number(b.kb) || 0))
    const scaleMax = Math.max(960, maxKb * 1.08)
    listEl.innerHTML = visible.map((b) => renderSizeBotRow(b, dict, scaleMax)).join('')
  }

  if (ordered.length > 6) {
    footEl.hidden = false
    toggleBtn.textContent = showAllBots ? dict.showTopBots : dict.showAllBots(ordered.length)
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

function parseJobHours(hourSpec) {
  const raw = String(hourSpec || '').trim()
  if (!raw || raw.includes('*') || raw.includes('/')) return null
  const out = new Set()
  for (const tok of raw.split(',')) {
    const part = tok.trim()
    if (!part) continue
    if (/^\d+$/.test(part)) {
      const h = Number(part)
      if (h >= 0 && h <= 23) out.add(h)
      else return null
    } else if (/^\d+-\d+$/.test(part)) {
      const [aStr, bStr] = part.split('-')
      const a = Number(aStr)
      const b = Number(bStr)
      if (a >= 0 && b <= 23 && a <= b) {
        for (let h = a; h <= b; h += 1) out.add(h)
      } else {
        return null
      }
    } else {
      return null
    }
  }
  return out.size ? Array.from(out).sort((a, b) => a - b) : null
}

function parseJobDayBadge(rrule, dict) {
  const raw = String(rrule || '').trim()
  if (!raw) return ''
  const dl = dict.dayLabels || {}
  if (/FREQ=/i.test(raw)) {
    const m = /BYDAY=([^;]+)/i.exec(raw)
    if (!m) return ''
    const days = m[1]
      .split(',')
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean)
    if (!days.length || days.length === 7) return ''
    const keySet = days.slice().sort().join(',')
    if (keySet === 'FR,MO,TH,TU,WE') return dl.wkdy || 'Wkdy'
    if (keySet === 'SA,SU') return dl.wknd || 'Wknd'
    const mapIcal = { SU: dl.d0, MO: dl.d1, TU: dl.d2, WE: dl.d3, TH: dl.d4, FR: dl.d5, SA: dl.d6 }
    if (days.length === 1 && mapIcal[days[0]]) return mapIcal[days[0]]
    return days.map((d) => mapIcal[d] || d).slice(0, 2).join('/')
  }
  const parts = raw.split(/\s+/)
  if (parts.length !== 5) return ''
  const dow = parts[4].trim().toUpperCase()
  if (!dow || dow === '*') return ''
  if (dow === '1-5' || dow === 'MON-FRI') return dl.wkdy || 'Wkdy'
  if (dow === '0,6' || dow === '6,0' || dow === '6-7' || dow === 'SAT,SUN') return dl.wknd || 'Wknd'
  const mapNum = { 0: dl.d0, 7: dl.d0, 1: dl.d1, 2: dl.d2, 3: dl.d3, 4: dl.d4, 5: dl.d5, 6: dl.d6, SUN: dl.d0, MON: dl.d1, TUE: dl.d2, WED: dl.d3, THU: dl.d4, FRI: dl.d5, SAT: dl.d6 }
  return mapNum[dow] || dow
}

function renderAutomationRuler(snap) {
  const dict = t()
  const auto = snap.telemetry?.automations
  const metaEl = $('autoMeta')
  const wrapEl = $('autoRulerWrap')
  if (!metaEl || !wrapEl) return

  if (!auto) {
    metaEl.textContent = '--'
    wrapEl.innerHTML = `<p class="empty-inline">${escapeHtml(dict.autoEmpty)}</p>`
    return
  }

  metaEl.textContent = dict.autoMeta(auto.enabledCount, auto.cronCount, auto.eventCount, auto.onceCount)
  const W = 340
  const H = 46
  const padL = 10
  const padR = 10
  const rulerW = W - padL - padR
  const baseY = 24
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

  const ticksHtml = [0, 15, 30, 45, 59]
    .map((m) => {
      const x = xOfMin(m)
      return `<line x1="${x}" y1="${baseY}" x2="${x}" y2="${baseY + 5}" stroke="var(--line)" stroke-width="1" /><text class="svg-axis-lbl" x="${x}" y="${H - 3}" text-anchor="middle">:${pad2(m)}</text>`
    })
    .join('')

  const nowHtml =
    nowMin !== null
      ? (() => {
          const nx = xOfMin(nowMin)
          return `<polygon points="${nx - 3},3 ${nx + 3},3 ${nx},7" fill="var(--accent)" /><line x1="${nx}" y1="7" x2="${nx}" y2="${baseY}" stroke="var(--accent)" stroke-width="1" opacity="0.45" />`
        })()
      : ''

  const pinsHtml = pins
    .map(({ job, m, stack }) => {
      const x = xOfMin(m)
      const cy = Math.max(6, baseY - 7 - stack * 6.5)
      const isCollide = collideSet.has(m)
      const color = isCollide ? 'var(--err)' : job.agent === 'pi' ? 'var(--ok)' : 'var(--info)'
      return `<g><title>${escapeHtml(job.name)} (${escapeHtml(job.rrule)})</title><line x1="${x}" y1="${cy}" x2="${x}" y2="${baseY}" stroke="${color}" stroke-width="1" opacity="0.55" /><circle cx="${x}" cy="${cy}" r="2.8" fill="${color}" /></g>`
    })
    .join('')

  const periodsMeta = dict.cronPeriods || [
    { key: 'morning', name: '早', range: '06–12' },
    { key: 'afternoon', name: '中', range: '12–18' },
    { key: 'evening', name: '晚', range: '18–24' },
    { key: 'night', name: '夜', range: '00–06' },
  ]
  const buckets = { morning: [], afternoon: [], evening: [], night: [] }
  const cadenceJobs = []

  for (const job of auto.cronJobs || []) {
    const isCollide = (job.minutes || []).some((m) => collideSet.has(m))
    const hours = job.hourly ? null : parseJobHours(job.hourSpec)
    if (!hours || hours.length > 4) {
      cadenceJobs.push({ job, isCollide, min0: job.minutes?.[0] ?? 0 })
      continue
    }
    const dayBadge = parseJobDayBadge(job.rrule, dict)
    const min0 = job.minutes?.[0] ?? 0
    for (const h of hours) {
      const key = h >= 6 && h < 12 ? 'morning' : h >= 12 && h < 18 ? 'afternoon' : h >= 18 ? 'evening' : 'night'
      buckets[key].push({
        job,
        h,
        m: min0,
        sortKey: h * 60 + min0,
        timeStr: `${pad2(h)}:${pad2(min0)}`,
        dayBadge,
        isCollide,
      })
    }
  }

  for (const k of Object.keys(buckets)) {
    buckets[k].sort((a, b) => a.sortKey - b.sortKey || String(a.job.name).localeCompare(String(b.job.name)))
  }
  cadenceJobs.sort((a, b) => a.min0 - b.min0 || String(a.job.name).localeCompare(String(b.job.name)))

  const counts = periodsMeta.map((p) => buckets[p.key].length)
  const maxCnt = Math.max(0, ...counts)
  const scheduleHtml = (auto.cronJobs || []).length
    ? (() => {
        const heatHtml = periodsMeta
          .map((p, i) => {
            const cnt = counts[i]
            const pct = maxCnt > 0 ? Math.round((cnt / maxCnt) * 100) : 0
            const cls = `${cnt === 0 ? ' is-empty' : ''}${cnt > 0 && cnt === maxCnt ? ' is-peak' : ''}`
            return `<div class="period-heat-cell${cls}" title="${escapeHtml(p.name)} (${escapeHtml(p.range)}): ${cnt}"><span>${escapeHtml(p.name)}</span><span class="period-heat-cnt">${cnt}</span>${cnt > 0 ? `<i class="period-heat-fill" style="width:${pct}%"></i>` : ''}</div>`
          })
          .join('')

        const bandsHtml = periodsMeta
          .map((p) => {
            const list = buckets[p.key]
            const isPeak = list.length > 0 && list.length === maxCnt
            const bandCls = `${list.length === 0 ? ' is-empty' : ''}${isPeak ? ' is-peak' : ''}`
            const rowsHtml = list.length
              ? list
                  .map(
                    (e) =>
                      `<div class="period-job-row" title="${escapeHtml(e.job.name)} · ${escapeHtml(e.job.rrule)}"><i class="cron-dot${e.isCollide ? ' is-collide' : ''}" aria-hidden="true"></i><span class="period-job-time">${escapeHtml(e.timeStr)}</span><span class="period-job-name">${escapeHtml(e.job.name)}</span>${e.dayBadge ? `<span class="period-job-day">${escapeHtml(e.dayBadge)}</span>` : ''}</div>`,
                  )
                  .join('')
              : `<span class="period-empty-txt">${escapeHtml(dict.cronPeriodIdle)}</span>`
            return `<div class="period-band${bandCls}"><div class="period-tag"><span class="period-tag-name">${escapeHtml(p.name)}</span><span class="period-tag-range">${escapeHtml(p.range)}</span></div><div class="period-rows">${rowsHtml}</div></div>`
          })
          .join('')

        const cadenceHtml = cadenceJobs.length
          ? `<div class="period-band"><div class="period-tag"><span class="period-tag-name">${escapeHtml(dict.cronCadenceName)}</span><span class="period-tag-range">${escapeHtml(dict.cronCadenceRange)}</span></div><div class="cadence-chips">${cadenceJobs
              .map(
                ({ job, isCollide }) =>
                  `<span class="cadence-item" title="${escapeHtml(job.name)} · ${escapeHtml(job.rrule)}"><i class="cron-dot${isCollide ? ' is-collide' : ''}" aria-hidden="true"></i><span class="mono">${escapeHtml(formatCronMoment(job))}</span><span class="cadence-name">${escapeHtml(job.name)}</span></span>`,
              )
              .join('')}</div></div>`
          : ''

        return `<div class="period-heat-bar">${heatHtml}</div><div class="period-bands">${bandsHtml}${cadenceHtml}</div>`
      })()
    : ''

  const extraCron = auto.cronCount - (auto.cronJobs || []).length
  const noteHtml = extraCron > 0 ? `<p class="cron-note">${escapeHtml(dict.extraCron(extraCron))}</p>` : ''

  wrapEl.innerHTML = `
    <svg class="tele-svg" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="${escapeHtml(dict.deckTabCron(auto.cronCount))}">
      <line x1="${padL}" y1="${baseY}" x2="${padL + rulerW}" y2="${baseY}" stroke="var(--line)" stroke-width="1.2" />
      ${ticksHtml}
      ${nowHtml}
      ${pinsHtml}
    </svg>
    ${scheduleHtml}
    ${noteHtml}`
}

function renderDeckTabs(snap) {
  const dict = t()
  const workspaces = snap.telemetry?.busiestWorkspaces || []
  const bots = snap.telemetry?.botChats || []
  const auto = snap.telemetry?.automations

  const wsBtn = $('tabBtnWs')
  const botsBtn = $('tabBtnBots')
  const cronBtn = $('tabBtnCron')
  if (wsBtn) wsBtn.textContent = dict.deckTabWs(workspaces.length)
  if (botsBtn) {
    botsBtn.textContent = dict.deckTabBots(bots.length)
    botsBtn.classList.toggle('has-alert', bots.some((b) => b.status === 'warning' || b.status === 'error'))
  }
  if (cronBtn) {
    cronBtn.textContent = dict.deckTabCron(auto?.cronCount ?? 0)
    cronBtn.classList.toggle('has-alert', Boolean(auto?.collidingMinutes?.length))
  }

  renderFleetAndWorkspaces(snap)
  renderBotChatsChart(snap)
  renderAutomationRuler(snap)
  switchDeckTab(activeDeckTab)
}

function renderOptimizerSettings(snap) {
  const dict = t()
  const opt = snap.telemetry?.optimizer
  const checks = Array.isArray(opt?.settingChecks) ? opt.settingChecks : []
  const warnChecks = checks.filter((c) => c.status === 'warn')
  const warnCnt = warnChecks.length
  const okCnt = checks.length - warnCnt

  const summaryTextEl = $('optimizerSettingsSummaryText')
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
          <span class="opt-tune-done" style="color:var(--text-2)">${escapeHtml(dict.settingsManualHint)}</span>
          <button type="button" class="btn" data-copy-settings="1">${escapeHtml(dict.copySettingsBtn)}</button>
        </div>`
    }
  }

  const settingsListEl = $('optimizerSettingsList')
  if (settingsListEl) {
    const warnHtml = warnChecks
      .map(
        (c) => `
          <div class="opt-setting-row is-warn">
            <span class="opt-setting-glyph" aria-hidden="true">!</span>
            <div class="opt-setting-body">
              <div class="opt-setting-top">
                <span>${escapeHtml(c.title)}</span>
                <span class="opt-setting-cur">${escapeHtml(c.current)}</span>
              </div>
              <div class="opt-setting-rec">${escapeHtml(dict.optSettingRec)}: ${escapeHtml(c.recommended)}</div>
              <div class="opt-setting-path">${escapeHtml(c.path)}</div>
            </div>
          </div>`,
      )
      .join('')
    const okNoteHtml =
      okCnt > 0
        ? `<p class="opt-settings-ok-note">${escapeHtml(warnCnt > 0 ? dict.optSettingsOtherOk(okCnt) : dict.optSettingsAllOk(okCnt))}</p>`
        : ''
    const native = opt?.metrics?.nativeDiskCleanup
    const nativeHtml =
      native?.active && native.note
        ? `<p class="opt-settings-ok-note">${escapeHtml(native.note)}</p>`
        : ''
    settingsListEl.innerHTML = nativeHtml + warnHtml + okNoteHtml
  }
}

function renderConsultSection(snap) {
  const dict = t()
  const wk = snap.vitals?.workers || {}
  const botMeta = $('botStateMeta')
  const proposeBtn = $('proposeBotBtn')
  if (!botMeta || !proposeBtn) return

  if (wk.doctorBotExists && wk.doctorBotName) {
    botMeta.className = 'bot-route-pill is-online'
    botMeta.textContent = dict.botOnline(wk.doctorBotName)
    proposeBtn.hidden = true
  } else if (wk.fallbackBotName) {
    botMeta.className = 'bot-route-pill'
    botMeta.textContent = dict.botFallback(wk.fallbackBotName)
    proposeBtn.hidden = false
    proposeBtn.disabled = proposingBot
    proposeBtn.textContent = proposingBot ? dict.proposeBusy : snap.proposeBotRequestedAt ? dict.proposeSent : dict.proposeDefault
  } else {
    botMeta.className = 'bot-route-pill'
    botMeta.textContent = dict.botNone
    proposeBtn.hidden = true
  }
}

function renderDimensions(snap) {
  const dict = t()
  if ($('dimsMeta')) $('dimsMeta').textContent = dict.dimsMeta(snap.summary.passedDimensions, snap.summary.totalDimensions)
  if (!autoOpenedOnLoad) {
    for (const d of snap.dimensions || []) {
      if (d.status !== 'ok') openDimensions.add(d.id)
    }
    autoOpenedOnLoad = true
  }

  const list = $('dimsList')
  if (!list) return
  list.innerHTML = (snap.dimensions || [])
    .map((d) => {
      const isOpen = openDimensions.has(d.id)
      const detailsHtmlList = (d.details || []).map((line) => `<li>${escapeHtml(line)}</li>`).join('')
      return `
        <details class="dim-item" id="dim-${escapeHtml(d.id)}" data-dim="${escapeHtml(d.id)}" data-status="${escapeHtml(d.status)}" ${isOpen ? 'open' : ''}>
          <summary class="dim-summary">
            <span class="dim-glyph is-${escapeHtml(d.status)}" aria-hidden="true">${statusGlyph(d.status)}</span>
            <span class="dim-title-wrap">
              <span class="dim-title">${escapeHtml(d.title)}</span>
              <span class="dim-sub">${escapeHtml(d.summary)}</span>
            </span>
          </summary>
          <ul class="dim-details">${detailsHtmlList || `<li>${escapeHtml(dict.dimNoDetails)}</li>`}</ul>
        </details>`
    })
    .join('')
}

function shortDaemonName(label) {
  const parts = String(label || '').split('.')
  return parts.length >= 3 ? parts.slice(2).join('.') : label
}

function renderGuardsFooter(snap) {
  const dict = t()
  const el = $('runtimeGuardsBar')
  if (!el) return
  const rt = snap.vitals?.runtime || {}
  const mac = snap.vitals?.mac || {}
  const daemons = Array.isArray(rt.daemons) ? rt.daemons : []
  const rtOk = Boolean(rt.appRunning && rt.runtimeReachable && rt.graphReady)
  const badDaemons = daemons.filter((d) => !d.ok)
  const orphans = mac.orphanMcpCount
  const hasOrphans = typeof orphans === 'number' && orphans > 0
  const diskStr = dict.diskFreeLabel(mac.diskFreeGb)

  if (rtOk && badDaemons.length === 0 && !hasOrphans) {
    const tipParts = [
      `Orca ${rt.pid ? `PID ${rt.pid}` : 'OK'}`,
      ...daemons.map((d) => `${shortDaemonName(d.label)}: ok`),
    ]
    el.innerHTML = `
      <span title="${escapeHtml(tipParts.join(' · '))}"><i class="guard-dot" style="display:inline-block;margin-right:5px"></i>${escapeHtml(dict.daemonsOnline(daemons.length, mac.cleannestInstalled !== false ? orphans : null))}</span>
      <span>${escapeHtml(diskStr)}</span>`
    return
  }

  const pills = [
    `<span class="guard-pill"><i class="guard-dot ${rtOk ? '' : 'is-err'}"></i>Orca ${rt.pid ? `PID ${rt.pid}` : dict.orcaOffline}</span>`,
    ...badDaemons.map((d) => `<span class="guard-pill"><i class="guard-dot is-warn"></i>${escapeHtml(shortDaemonName(d.label))}</span>`),
    ...(hasOrphans ? [`<span class="guard-pill"><i class="guard-dot is-warn"></i>${escapeHtml(dict.orphansLabel(orphans))}</span>`] : []),
    `<span class="guard-pill">${escapeHtml(diskStr)}</span>`,
  ]
  el.innerHTML = pills.join('')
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
  if (!switchingSkin && (snap.skin === 'obsidian' || snap.skin === 'carbon')) {
    applySkin(snap.skin)
  }
  applyStaticLabels()
  const verEl = $('versionPill')
  if (verEl) {
    const dict = t()
    const ver = snap.pluginVersion || '1.7.0'
    const isFast = snap.pollMode === 'fast'
    const interval = snap.pollIntervalSeconds || (isFast ? 15 : 60)
    const rateTxt = isFast ? dict.pollLive(interval) : dict.pollBg(interval)
    verEl.textContent = `v${ver}`
    verEl.classList.toggle('is-slow', !isFast)
    verEl.title = `Doctor for Orca v${ver} · ${rateTxt}`
  }

  renderHeaderAndMatrix(snap)
  renderHeroPod(snap)
  renderFindings(snap)
  renderVitalsBand(snap)
  renderDeckTabs(snap)
  renderOptimizerSettings(snap)
  renderWorktreeHygiene(snap)
  renderConsultSection(snap)
  renderDimensions(snap)
  renderGuardsFooter(snap)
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
    // fallback copy
  }
  await copyTextWithFeedback(CLEANNEST_REPO_URL, dict.cnRepoCopied, dict.cnRepoCopied)
}

async function doToggleSkin() {
  if (switchingSkin) return
  const next = currentSkin === 'carbon' ? 'obsidian' : 'carbon'
  applySkin(next)
  applyStaticLabels()
  if (snapshot) {
    renderAll({ ...snapshot, skin: next })
  }
  if (!api?.plugin) return
  switchingSkin = true
  const btn = $('skinBtn')
  if (btn) btn.disabled = true
  try {
    await api.plugin.request('doctor.setSkin', { skin: next })
  } catch {
    // local preference already applied visually
  } finally {
    switchingSkin = false
    if (btn) btn.disabled = false
  }
}

async function doToggleLanguage() {
  if (switchingLang || !api?.plugin) return
  const next = currentLang === 'zh' ? 'en' : 'zh'
  currentLang = next
  applyStaticLabels()
  if (snapshot) renderAll({ ...snapshot, language: next })
  switchingLang = true
  if ($('langBtn')) $('langBtn').disabled = true
  try {
    const updated = await api.plugin.request('doctor.setLanguage', { language: next })
    renderAll(updated)
  } catch (err) {
    showBanner('err', String(err?.message || err))
  } finally {
    switchingLang = false
    if ($('langBtn')) $('langBtn').disabled = false
  }
}

async function doRescan() {
  if (scanning || !api?.plugin) return
  const dict = t()
  scanning = true
  const btn = $('rescanBtn')
  if (btn) {
    btn.disabled = true
    btn.textContent = dict.rescanBusy
  }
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
    if (btn) {
      btn.disabled = false
      btn.textContent = '↻'
    }
  }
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

async function doFix(action) {
  if (!action || fixingActions.has(action) || !api?.plugin) return
  fixingActions.add(action)
  failedFixMessages.delete(action)
  if (snapshot) {
    renderHeaderAndMatrix(snapshot)
    renderFindings(snapshot)
  }
  try {
    const res = await api.plugin.request('doctor.fix', { action })
    if (res?.snapshot) renderAll(res.snapshot)
    const dict = t()
    if (res?.ok) {
      showBanner('ok', res.message || dict.fixOkDefault)
    } else {
      failedFixMessages.set(action, res?.message || dict.fixErrDefault)
      if (snapshot) {
        renderHeaderAndMatrix(snapshot)
        renderFindings(snapshot)
      }
      showBanner('err', res?.message || dict.fixErrDefault)
    }
  } catch (err) {
    const msg = err?.message || String(err)
    failedFixMessages.set(action, msg)
    if (snapshot) {
      renderHeaderAndMatrix(snapshot)
      renderFindings(snapshot)
    }
    showBanner('err', t().fixCallErr(msg))
  } finally {
    fixingActions.delete(action)
    if (snapshot) {
      renderHeaderAndMatrix(snapshot)
      renderFindings(snapshot)
    }
  }
}

async function doFixAll() {
  if (fixingAll || !api?.plugin || !snapshot) return
  const dict = t()
  const tri = triageFindings(snapshot)
  if (!tri.autoItems.length) return
  fixingAll = true
  renderHeaderAndMatrix(snapshot)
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
    // restricted
  }
  showBanner('ok', dict.copyFallback, text)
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
        if (res.snapshot) renderAll(res.snapshot)
        else if (snapshot) {
          snapshot = { ...snapshot, consultedFindings: { ...(snapshot.consultedFindings || {}), [fid]: nextRec } }
          renderFindings(snapshot)
        }
        showBanner('ok', res.message)
      } else {
        const msg = res?.message || t().consultErrDefault
        if (!res?.alreadyDispatched) failedConsultMessages.set(fid, msg)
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
  if (btn) {
    btn.disabled = true
    btn.textContent = dict.consultBusy
  }
  try {
    const res = await api.plugin.request('doctor.consult', { symptom: clean, force })
    if (res?.ok) {
      if ($('symptomInput')) $('symptomInput').value = ''
      showBanner('ok', res.message)
    } else {
      showBanner('err', res?.message || t().consultErrDefault)
    }
  } catch (err) {
    showBanner('err', t().consultCallErr(err?.message || err))
  } finally {
    consultingForm = false
    if (btn) {
      btn.disabled = false
      btn.textContent = t().consultBtn
    }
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
    if (snapshot && res?.requestedAt) snapshot.proposeBotRequestedAt = res.requestedAt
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

$('skinBtn')?.addEventListener('click', () => void doToggleSkin())
$('langBtn')?.addEventListener('click', () => void doToggleLanguage())
$('rescanBtn')?.addEventListener('click', () => void doRescan())

$('heroSmoothSub')?.addEventListener('click', () => {
  const det = $('optimizerSettingsDetails')
  if (det instanceof HTMLDetailsElement) {
    det.open = true
    det.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
})

$('hudStatusMeta')?.addEventListener('click', (e) => {
  const restoreBtn = e.target.closest('[data-restore-dismissed]')
  if (restoreBtn) void doRestoreDismissed()
})

$('deckTabBar')?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-deck-tab]')
  if (btn && btn.dataset.deckTab) switchDeckTab(btn.dataset.deckTab)
})

$('worktreeHygieneDetails')?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-copy-cmd]')
  if (!btn) return
  const cmd = btn.getAttribute('data-copy-cmd') || ''
  if (!cmd || cmd.includes('--force')) return
  void copyTextWithFeedback(cmd, t().cmdCopied, t().copyFallback)
})

$('optimizerSettingsToolbar')?.addEventListener('click', (e) => {
  const copyBtn = e.target.closest('[data-copy-settings]')
  if (copyBtn && snapshot) {
    const checks = (snapshot.telemetry?.optimizer?.settingChecks || []).filter((c) => c.status === 'warn')
    if (checks.length) {
      const lines = checks.map((c, idx) => `${idx + 1}. ${c.title} — ${c.recommended} (${c.path})`)
      void copyTextWithFeedback(lines.join('\n'), t().settingsChecklistCopied, t().copyFallback)
    }
  }
})

$('proposeBotBtn')?.addEventListener('click', () => void doProposeBot())
$('testAlertBtn')?.addEventListener('click', () => void doTestAlert())
$('copyCliBtn')?.addEventListener('click', () => void copyEmergencyCmd())
$('cnBadgeBtn')?.addEventListener('click', () => void openCleanNestRepo())
$('cnPromoBox')?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-cn-action]')
  if (!btn) return
  const act = btn.dataset.cnAction
  const dict = t()
  if (act === 'brew') void copyTextWithFeedback(CLEANNEST_BREW_CMD, dict.cnBrewCopied, dict.cnBrewCopied)
  else if (act === 'repo') void openCleanNestRepo()
})

$('consultForm')?.addEventListener('submit', (e) => {
  e.preventDefault()
  void doConsult($('symptomInput')?.value || '')
})

$('toggleAllBotsBtn')?.addEventListener('click', () => {
  showAllBots = !showAllBots
  if (snapshot) renderBotChatsChart(snapshot)
})

$('botViewLayersBtn')?.addEventListener('click', () => setBotSubview('layers'))
$('botViewSizeBtn')?.addEventListener('click', () => setBotSubview('size'))

$('botChatsList')?.addEventListener('click', (e) => {
  const btn = e.target?.closest?.('[data-copy-cmd]')
  if (!btn) return
  const cmd = btn.getAttribute('data-copy-cmd') || ''
  if (cmd) void copyTextWithFeedback(cmd, t().cmdCopied, t().copyFallback)
})

$('matrixStrip')?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-jump-dim]')
  if (!btn || !snapshot) return
  const dimId = btn.dataset.jumpDim
  if (!dimId) return
  activeInspectorDim = activeInspectorDim === dimId ? '' : dimId
  renderHeaderAndMatrix(snapshot)
})

$('dimInspector')?.addEventListener('click', (e) => {
  const closeBtn = e.target.closest('[data-close-inspector]')
  if (closeBtn) {
    activeInspectorDim = ''
    if (snapshot) renderHeaderAndMatrix(snapshot)
    return
  }
  const fixBtn = e.target.closest('[data-fix]')
  if (fixBtn) {
    void doFix(fixBtn.dataset.fix)
    return
  }
  const locateBtn = e.target.closest('[data-locate-dim]')
  if (locateBtn) {
    const dimId = locateBtn.dataset.locateDim
    const card = [...($('findingsBody')?.querySelectorAll('[data-dim]') || [])].find((el) => el.dataset.dim === dimId)
    activeInspectorDim = ''
    if (snapshot) renderHeaderAndMatrix(snapshot)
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
    const dimsDrawer = $('dimsDetails')
    if (dimsDrawer instanceof HTMLDetailsElement) dimsDrawer.open = true
    if (dimId) {
      openDimensions.add(dimId)
      const target = document.getElementById(`dim-${dimId}`)
      if (target instanceof HTMLDetailsElement) {
        target.open = true
        target.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
      }
    }
  }
})

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && activeInspectorDim) {
    activeInspectorDim = ''
    if (snapshot) renderHeaderAndMatrix(snapshot)
  }
})

$('findingsBody')?.addEventListener('click', (e) => {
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
  const copyCmdBtn = e.target.closest('[data-copy-cmd]')
  if (copyCmdBtn && copyCmdBtn.dataset.copyCmd) {
    void copyQuiet(copyCmdBtn.dataset.copyCmd, t().cmdCopied)
    return
  }
  const copyStepsBtn = e.target.closest('[data-copy-steps]')
  if (copyStepsBtn && snapshot) {
    const g = groupFindings(snapshot.findings).find((x) => x.key === copyStepsBtn.dataset.copySteps)
    if (g) {
      const steps = mergeGroupSteps(g.items)
      const header = g.items.length > 1 ? g.lead.groupTitle || g.lead.title : g.lead.title
      void copyQuiet([header, ...steps.map((s, i) => `${i + 1}. ${s}`)].join('\n'), t().stepsCopied)
    }
    return
  }
  const copyIssueBtn = e.target.closest('[data-copy-issue]')
  if (copyIssueBtn && snapshot) {
    const g = groupFindings(snapshot.findings).find((x) => x.key === copyIssueBtn.dataset.copyIssue)
    const draft = g ? g.items.map((f) => f.issueDraft).find((d) => d && d.title && d.body) : null
    if (draft) void copyQuiet(`${draft.title}\n\n${draft.body}`, t().issueCopied)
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
      const prefix = currentLang === 'en' ? 'Diagnose and propose safest fix:' : '请定位并给出安全处理方案：'
      void doConsult(`${prefix} ${f.title} (${f.evidence})`, f.id, { force: true })
    }
    return
  }
  const consultBtn = e.target.closest('[data-consult-finding]')
  if (consultBtn && snapshot) {
    const f = snapshot.findings.find((x) => x.id === consultBtn.dataset.consultFinding)
    if (f) {
      const prefix = currentLang === 'en' ? 'Diagnose and propose safest fix:' : '请定位并给出安全处理方案：'
      void doConsult(`${prefix} ${f.title} (${f.evidence})`, f.id)
    }
  }
})

$('findingsBody')?.addEventListener(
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

$('dimsList')?.addEventListener(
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
      if ($('findingsBody')) {
        $('findingsBody').innerHTML = `<p class="empty-note">${escapeHtml(t().snapshotErr(err?.message || err))}</p>`
      }
    })
}
