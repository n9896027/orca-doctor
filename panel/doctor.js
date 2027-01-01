const api = globalThis.orca
const $ = (id) => document.getElementById(id)

const CLEANNEST_REPO_URL = 'https://github.com/n9896027/CleanNest'
const CLEANNEST_BREW_CMD = 'brew install --cask n9896027/tap/cleannest'
const DOCTOR_REPO_ISSUES_URL = 'https://github.com/n9896027/orca-doctor/issues/new'
const SKIN_STORAGE_KEY = 'orca.doctor.skin'
const FEEDBACK_MAX_CHARS = 600
const SAFE_ERROR_CODE_RE = /^[A-Z0-9_:-]{2,48}$/

let currentTheme = document.documentElement.classList.contains('light') ? 'light' : 'dark'

function syncThemeButton() {
  const skinBtn = $('skinBtn')
  if (!skinBtn) return
  let dict = null
  try {
    dict = typeof t === 'function' ? t() : null
  } catch {
    return
  }
  if (!dict) return
  if (currentTheme === 'light') {
    skinBtn.textContent = dict.skinLight
    skinBtn.title = dict.skinTipLight
    skinBtn.dataset.themeState = 'light'
  } else if (currentSkin === 'carbon') {
    skinBtn.textContent = dict.skinCarbon
    skinBtn.title = dict.skinTipCarbon
    skinBtn.dataset.themeState = 'carbon'
  } else {
    skinBtn.textContent = dict.skinObsidian
    skinBtn.title = dict.skinTipObsidian
    skinBtn.dataset.themeState = 'obsidian'
  }
}

function applyTheme(scheme) {
  const isLight = scheme === 'light' || (scheme !== 'dark' && document.documentElement.classList.contains('light'))
  currentTheme = isLight ? 'light' : 'dark'
  document.documentElement.classList.toggle('light', isLight)
  document.documentElement.dataset.theme = currentTheme
  syncThemeButton()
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
let lastAutoSlimPreview = null
let lastAutoSlimRefreshAt = 0
let gbSmartBusy = false
let gbSmartFeedback = null
let activeBottomDrawer = ''
let rankDetailsExpanded = false
let smartHealing = false
let smartHealProgress = ''
let smartHealReceipt = null
const delegatedAutoActions = new Map()
let lastSafeErrorCode = ''
let feedbackCategory = 'bug'
let lastFeedbackDraft = null

function applySkin(skin) {
  currentSkin = normalizeSkin(skin)
  document.documentElement.dataset.skin = currentSkin
  writeStoredSkin(currentSkin)
}

const I18N = {
  zh: {
    statusLabels: { healthy: '正常', warning: '待处理', error: '故障', neutral: '扫描中' },
    skinObsidian: '☾ 黑曜',
    skinCarbon: '◆ 碳金',
    skinLight: '☀ 浅色',
    skinTip: '切换主题（深色黑曜 ⇄ 深色碳金 ⇄ 浅色）',
    skinTipObsidian: '当前深色黑曜 · 点击切换至深色碳金',
    skinTipCarbon: '当前深色碳金 · 点击切换至浅色模式',
    skinTipLight: '当前浅色模式 · 点击切换至深色黑曜',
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
    dimStatusLabels: { ok: '正常', advisory: '可稍后', warning: '待处理', error: '故障' },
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
    machineTokenLabel: '全机 Token 月均',
    machineTokenLoading: '扫描中…',
    machineTokenEmpty: '暂无本机 Token 记录',
    machineTokenError: 'Token 扫描失败',
    machineTokenPartial: '本次扫描未完成，将自动续扫',
    machineTokenTier: (tier) => tier,
    machineTokenNote: '本机全引擎去重实测 · 按全球 ~2500 万 AI 开发者幂律分布估算',
    machineTokenDays: (days) => `活跃 ${days} 天`,
    machineTokenTotal: (tokens) => `累计 ${tokens} tokens`,
    machineTokenShortSample: '短样本按 3 天折算',
    machineTokenEngineNames: { antigravity: 'Antigravity', codex: 'Codex', claude: 'Claude Code', pi: 'Pi 本地', opencode: 'OpenCode', other: '其他估算' },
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
    consultFinding: '发起深度会诊',
    consultFindingBusy: '发送中…',
    retryConsult: '重试发送',
    consultDispatched: (bot, hhmm) => `✓ 已发送 · ${bot} (${hhmm})`,
    consultDispatchedNoTime: (bot) => `✓ 已发送 · ${bot}`,
    openConsultChatBtn: '打开会诊 ↗',
    openingConsultChatBtn: '打开中…',
    reconsultBtn: '重新发送',
    reconsultConfirmMsg: (bot) => `此前已向 ${bot} 发送，确认再次新建一条深度会诊会话？`,
    reconsultConfirmBtn: '确认新建',
    reconsultCancelBtn: '取消',
    lastConsultFailed: (m) => `上次发送失败：${m}`,
    evidenceTitle: '查看证据',
    copySteps: '复制步骤',
    copyIssue: '复制 Issue 草稿',
    copiedBadge: '已复制 ✓',
    handoffCopied: '已复制交接提示 ✓',
    stepsCopied: '已复制处理步骤 ✓',
    issueCopied: '已复制匿名 Issue 草稿，可提交至 Orca 官方反馈渠道。',
    cmdCopied: '已复制 ✓',
    botBlobSplit: (textKb, zstdKb, plainKb) => `文本 ${textKb} KB · zstd ${zstdKb} KB · 明文工具 ${plainKb} KB`,
    lostReplyLine: (bot, n, kb) => `${bot} · ${n} 条回复未落地 · 摘录 ${kb} KB`,
    copyFallback: '剪贴板不可用，请点击下方文本框全选并手动复制：',
    manualCopyAria: '手动复制文本框',
    openCleanTabOk: '已按相同配置新建对话并收起该提醒。',
    fixFailedHint: (m) => `操作失败：${m}`,
    groupCount: (n) => `${n} 项`,
    groupBloatDeckTitle: (n) => (n > 1 ? `${n} 个群聊快撑爆手机端` : '群聊会话过大'),
    groupBloatDeckCount: (n) => `${n} 个群`,
    groupBloatSubtitle: '别单独移出成员（会卡死手机端），建新群替换即可',
    groupBloatRowNeedMove: (n) => `需先迁 ${n} 个定时，再换新群`,
    groupBloatRowReadyErr: (n) => `${n} 席严重，可直接换新群`,
    groupBloatRowReadyWarn: (n) => `${n} 席偏高，可直接换新群`,
    groupBloatRowSafe: (n) => `${n} 席偏高，可安全刷新或换群`,
    groupBloatSmartMoveCopyBtn: '一键迁定时并复制拉人名单',
    groupBloatSmartMovingBtn: '迁定时中…',
    groupBloatCopySwapBtn: '复制拉人名单',
    groupBloatCopyOneSwapBtn: '复制拉人名单',
    groupBloatHandoffBtn: '交给 Bot 跟进',
    groupBloatHandoffBusyBtn: '发送中…',
    groupBloatHandoffSentBtn: '已交 Bot',
    groupBloatHandoffOpenBtn: '查看跟进 ↗',
    groupBloatDetailsToggle: '查看细节',
    groupBloatDetailsCollapse: '收起细节',
    // v2.0.1 Smart Triage HUD & Drawers & Feedback
    healthTitleHealthy: '一切正常',
    healthTitleWarning: '建议处理',
    healthTitleError: '需关注',
    healthTitleNeutral: '正在扫描',
    healthRankExpand: '算力',
    healthRankCollapse: '收起',
    healthAllClearSub: '各项运行平稳，当前无需处理',
    healthSummaryAuto: (n) => `${n} 项一键修`,
    healthSummaryAi: (n) => `${n} 项交 AI`,
    healthSummaryHuman: (n) => `${n} 项手动`,
    healthSummaryObserved: (n) => `${n} 项轻微观察`,
    stNominalTitle: '一切正常',
    stNominalSub: '所有核心维度平稳运行，暂无需要介入的事项。',
    stNominalNoise: (n) => `另有 ${n} 项轻微观察记录已收纳在「7 维详情」。`,
    stAutoTitle: '一键自动处理',
    stAutoDesc: '低风险可逆操作，修复后自动复检',
    stAutoCount: (n) => `${n} 项`,
    stAutoBtn: (n) => `一键智能修复（${n} 项）`,
    stAutoBusy: (p) => p || '正在智能修复…',
    stAutoStuck: (n) => `取消 ${n} 条停滞的自动化运行`,
    stAutoRerun: (n) => `重跑 ${n} 个失败的自动化`,
    stAutoSchedCalibrate: (n) => `校准 ${n} 项自动化调度规则`,
    stAutoMoveGroup: (n) => `迁走 ${n} 个群内定时任务`,
    stAutoPlugin: (n) => `停用 ${n} 个故障插件`,
    stAutoSoul: (n) => `补齐 ${n} 个 Bot 群聊静默守则`,
    stAutoMcp: (n) => `收紧 ${n} 项高权限全局 MCP`,
    stAutoOptimize: '1 项历史日志归档与在线安全优化',
    stAutoSlim: '1 项无损磁盘安全瘦身',
    stReceiptSummary: (ok, del, fail) => {
      const parts = []
      if (ok > 0) parts.push(`成功 ${ok} 项`)
      if (del > 0) parts.push(`转交 AI 管家 ${del} 项`)
      if (fail > 0) parts.push(`未完成 ${fail} 项`)
      return parts.join(' · ') || '已处理'
    },
    stReceiptDismiss: '收起回执',
    stReceiptDelegatedTag: (bot) => (bot ? `权限受限 · 已自动转交下方 AI 管家（责任 Bot：${bot}）` : '权限受限 · 已自动转交下方 AI 管家'),
    stAiTitle: '交给 AI 管家闭环处理',
    stAiDesc: '需多步交接或跨 Bot 权限，自动整理诊断要点派发',
    stAiCount: (n) => `${n} 项`,
    stAiBtn: (n) => `交给 AI 管家处理（${n} 项）`,
    stAiBusy: '正在整理并派发给 AI 管家…',
    stAiInProgress: (bot) => (bot ? `AI 处理中 · ${bot}` : 'AI 处理中'),
    stAiOpenChat: '打开处理会话 ↗',
    stAiRedispatch: '重新派发',
    stAiAutoClearHint: '下次体检确认问题消失后将自动核销',
    stAiWorkTab: (n) => `${n} 个工作页上下文偏大（先保存交接再开新页）`,
    stAiStaleItems: (n) => `${n} 条滞留任务提醒待核查收口`,
    stAiHomeChat: (n) => `${n} 个 Bot 主聊天偏大，建议安全轮换`,
    stAiLayers: (n) => `${n} 项 Bot 模型与档位配置调优`,
    stAiDelegatedMove: (n, bots) => (bots ? `${n} 个群内定时受权限保护，需由所属 Bot（${bots}）代迁` : `${n} 个群内定时受权限保护，需交由 AI 管家代迁`),
    stAiLostReply: (n) => `${n} 条群聊回复待补发核对`,
    stAiGeneral: (n) => `${n} 项运行态异常需排查定位`,
    stHumanTitle: '仅需你手动处理',
    stHumanDesc: '仅保留需在界面中确认的操作',
    stHumanCount: (n) => `${n} 项`,
    stHumanGroupSubhead: '膨胀群聊替换',
    stHumanGroupIntro: '别单独移出成员，新建群拉同批人后再整组删旧群',
    stHumanRoomMoveFirst: '先迁定时，再建新群替换',
    stHumanRoomSwapNow: '可直接建新群替换',
    stHumanCopyRoster: '复制拉人名单',
    stHumanCacheSubhead: '构建缓存清理',
    stHumanCacheLine: '清理闲置项目构建缓存',
    stHumanOpenCleanNest: '打开 CleanNest',
    stHumanWorktreeLine: '清理已合并的闲置工作区',
    stHumanViewWorktree: '查看回收命令',
    drawerVitals: '系统体征',
    drawerDetails: '7 维详情',
    drawerDetailsMeta: (n) => `${n} 条`,
    detailsReconcile: (total, routed, obs, splitMoves, maint, deduped, totalActions) => {
      const base = obs > 0
        ? `共 ${total} 条原始发现（${routed} 条进首屏 · ${obs} 条低噪留档）`
        : `共 ${total} 条原始发现已全部归入首屏`
      const extras = []
      if (splitMoves > 0) extras.push(`含 ${splitMoves} 项群定时拆出迁移`)
      if (maint > 0) extras.push(`另并入 ${maint} 项系统维护优化`)
      if (deduped > 0) extras.push(`合并 ${deduped} 项重复修复`)
      return extras.length
        ? `${base}；${extras.join('、')}，首屏共 ${totalActions} 项行动`
        : `${base}，首屏共 ${totalActions} 项行动`
    },
    drawerFeedback: '意见反馈',
    drawerFeedbackMeta: '免登录',
    groupBloatMoveCopiedOk: (n) => `已安全迁走 ${n} 个定时，拉人名单已复制 — 建新群拉人后整组删旧群`,
    groupBloatMoveManualCopyOk: (n) => `已安全迁走 ${n} 个定时，请从上方文本框复制拉人名单`,
    groupBloatCopiedSwapHint: '已复制拉人名单 · 建新群后整组删旧群',
    groupBloatCopiedOneHint: (name) => `已复制「${name}」拉人名单`,
    fbTitle: '意见反馈',
    fbSub: '免登录生成脱敏反馈单，绝不上传聊天内容或隐私',
    fbCatLabel: '反馈分类',
    fbCats: { bug: 'Bug 故障', suggestion: '体验建议', false_positive: '误报反馈', other: '其他' },
    fbBodyLabel: '详细描述',
    fbBodyPlaceholder: '简述遇到的问题、预期效果或改进建议（最多 600 字）…',
    fbContactLabel: '联系方式（选填）',
    fbContactPlaceholder: 'X 账号或邮箱，方便回访（留空也可提交）',
    fbPrivacyNote: '仅附带版本、语言、主题、系统平台与非敏感错误码；不截屏，绝不附带任何聊天内容、群名、文件路径或凭据。',
    fbMetaTitle: '将自动附带的脱敏元信息',
    fbMetaVersion: '版本',
    fbMetaLang: '语言',
    fbMetaTheme: '主题',
    fbMetaOs: '平台',
    fbMetaErr: '错误码',
    fbCancel: '取消',
    fbSubmit: '生成并复制脱敏反馈单',
    fbErrEmpty: '请先填写反馈内容（至少 4 个字）。',
    fbReceiptTitle: '✓ 已生成并复制脱敏反馈单，感谢你的反馈！',
    fbReceiptTitleManual: '已生成脱敏反馈单，请复制下方内容后前往提交：',
    fbOpenIssue: '前往 GitHub Issue 提交 ↗',
    fbCopyAgain: '再次复制',
    fbDone: '完成',
    fbCloseAria: '关闭意见反馈弹窗',
    groupBloatSeatErr: (n) => `严重 ${n} 席`,
    groupBloatSeatWarn: (n) => `偏高 ${n} 席`,
    groupBloatScreenLabel: '手机首屏',
    groupBloatScreenOver: (mult) => `超上限 ${mult}×`,
    groupBloatScreenAlreadyOver: '首屏已超限',
    groupBloatScreenNear: '逼近上限',
    groupBloatScreenSafe: '安全线内',
    groupBloatScreen: (cur, proj) => `手机首屏 ${cur} → 移出后约 ${proj}`,
    groupBloatItems: (n) => `${n} 条`,
    groupBloatToolPct: (p) => `工具 ${p}%`,
    groupBloatAutoMineTitle: (n) => `群内定时 · ${n} 条`,
    groupBloatAutoMineHint: () => '删旧群会断流；只改绑新群 7 天后仍复发，请先迁至新会话',
    groupBloatAutoMine: (names) => `群内定时暗雷 ${names} —— 直接删旧群会断流；只改绑新群 7 天后仍会复发，需先迁移`,
    groupBloatAutoNone: '0 群内定时 · 成员直接在群座位执行重工具堆积',
    tierLater: (n) => `可稍后处理（${n}）`,
    fixAllBusy: '自愈中…',
    fixAllDone: (ok, total) => `已自愈 ${ok}/${total} 项`,
    more: '详情',
    dismissBtn: '忽略',
    muteForeverBtn: '永久静默',
    muteRowLabel: (name) => `${name} 由 Codex 桌面端托管，自愈后可能被重建；可永久静默`,
    dismissAllBtn: '全部忽略',
    dismissErr: (e) => `忽略失败：${e}`,
    autoSumStuck: (n) => `取消 ${n} 个停滞的运行`,
    autoSumRerun: (n) => `重跑 ${n} 个失败自动化`,
    rowLimit: (cur, lim) => `${cur} / 上限 ${lim}`,
    rowLater: '可稍后',
    moreRows: (n) => `还有 ${n} 项`,
    openConsultErr: (e) => `打开会诊会话失败：${e}`,
    vitalsTitle: '统一内存 & 热力',
    autoSlimKicker: 'AUTO-SLIM',
    autoSlimTitle: '磁盘自动瘦身',
    autoSlimEnabled: '已启用',
    autoSlimPaused: '已暂停',
    autoSlimLoading: '正在读取磁盘状态…',
    autoSlimEmpty: '暂无磁盘遥测',
    autoSlimFreeLabel: '可用空间',
    autoSlimGreenLabel: '无损可清理缓存',
    autoSlimYellowLabel: '需人工确认预警',
    autoSlimFreeShort: '可用',
    autoSlimGreenShort: '可瘦',
    autoSlimYellowShort: '待确认',
    autoSlimFree: (v) => `可用 ${v}`,
    autoSlimGreen: (v) => `无损可清理缓存 ${v}`,
    autoSlimYellow: (v) => `需人工确认预警 ${v}`,
    autoSlimLedger: '台账保留最近 100 次记录',
    autoSlimApply: '立即无损瘦身',
    autoSlimApplyWithSize: (v) => `立即无损瘦身 · ${v}`,
    autoSlimIdleEnabled: '无需手动 · 自动守护中',
    autoSlimIdlePaused: '当前无可无损清理项',
    autoSlimApplying: '瘦身处理中…',
    autoSlimFailed: (e) => { const reason = String(e || '').trim(); return reason ? `瘦身失败：${reason}` : '瘦身失败' },
    autoSlimDone: '瘦身完成。',
    autoSlimSkipped: (reason) => reason ? `本次未触发瘦身：${reason}` : '本次未触发瘦身。',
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
    botLocalOnly: '仅本地诊断',
    symptomPlaceholder: '描述新异常（如：某 Bot 无响应…）',
    consultBtn: '发起会诊',
    consultBusy: '发送中…',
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
    daemonsOnline: (n) => `运行正常 · ${n} 项守护在线`,
    orphansLabel: (v) => `发现 ${v ?? '--'} 个残留进程`,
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
    consultErrDefault: '发送失败。',
    consultCallErr: (e) => `发送请求异常：${e}`,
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
    skinObsidian: '☾ Obsidian',
    skinCarbon: '◆ Carbon',
    skinLight: '☀ Light',
    skinTip: 'Toggle theme (Obsidian Dark ⇄ Carbon Gold ⇄ Light)',
    skinTipObsidian: 'Obsidian Dark · Click to switch to Carbon Gold',
    skinTipCarbon: 'Carbon Gold · Click to switch to Light mode',
    skinTipLight: 'Light mode · Click to switch to Obsidian Dark',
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
    dimStatusLabels: { ok: 'OK', advisory: 'Advisory', warning: 'Warn', error: 'Error' },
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
    machineTokenLabel: 'Machine-wide Token average',
    machineTokenLoading: 'Scanning…',
    machineTokenEmpty: 'No local Token records',
    machineTokenError: 'Token scan failed',
    machineTokenPartial: 'Scan incomplete, continuing next refresh',
    machineTokenTier: (tier) => tier,
    machineTokenNote: 'Machine-wide deduplicated ledger · Power-law estimate (~25M global\u00a0AI\u00a0devs)',
    machineTokenDays: (days) => `Active ${days} days`,
    machineTokenTotal: (tokens) => `${tokens} tokens total`,
    machineTokenShortSample: 'Short sample normalized to 3 days',
    machineTokenEngineNames: { antigravity: 'Antigravity', codex: 'Codex', claude: 'Claude Code', pi: 'Pi local', opencode: 'OpenCode', other: 'Other estimate' },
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
    copiedBadge: 'Copied ✓',
    handoffCopied: 'Handoff prompt copied ✓',
    stepsCopied: 'Steps copied ✓',
    issueCopied: 'Anonymized issue draft copied.',
    cmdCopied: 'Copied ✓',
    botBlobSplit: (textKb, zstdKb, plainKb) => `text ${textKb} KB · zstd ${zstdKb} KB · plain tools ${plainKb} KB`,
    lostReplyLine: (bot, n, kb) => `${bot} · ${n} unposted · excerpt ${kb} KB`,
    copyFallback: 'Clipboard unavailable; click below to select all and copy:',
    manualCopyAria: 'Manual copy text area',
    openCleanTabOk: 'Opened a clean matching tab and dismissed this alert.',
    fixFailedHint: (m) => `Action failed: ${m}`,
    groupCount: (n) => `${n} items`,
    groupBloatDeckTitle: (n) => (n > 1 ? `${n} group chats risk freezing Mobile` : 'Group chat session too large'),
    groupBloatDeckCount: (n) => `${n} rooms`,
    groupBloatSubtitle: "Don't remove single bots (it freezes Mobile) — create a new group instead.",
    groupBloatRowNeedMove: (n) => (n === 1 ? 'Move 1 schedule first, then swap' : `Move ${n} schedules first, then swap`),
    groupBloatRowReadyErr: (n) => `${n} critical · ready to swap`,
    groupBloatRowReadyWarn: (n) => `${n} bloated · ready to swap`,
    groupBloatRowSafe: (n) => `${n} bloated · safe to reset or swap`,
    groupBloatSmartMoveCopyBtn: 'Move schedules & copy member list',
    groupBloatSmartMovingBtn: 'Moving…',
    groupBloatCopySwapBtn: 'Copy member list',
    groupBloatCopyOneSwapBtn: 'Copy member list',
    groupBloatHandoffBtn: 'Hand off to Bot',
    groupBloatHandoffBusyBtn: 'Sending…',
    groupBloatHandoffSentBtn: 'Handed off',
    groupBloatHandoffOpenBtn: 'Open thread ↗',
    groupBloatDetailsToggle: 'View details',
    groupBloatDetailsCollapse: 'Hide details',
    // v2.0.1 Smart Triage HUD & Drawers & Feedback
    healthTitleHealthy: 'All Clear',
    healthTitleWarning: 'Recommended',
    healthTitleError: 'Needs Attention',
    healthTitleNeutral: 'Scanning',
    healthRankExpand: 'Rank',
    healthRankCollapse: 'Hide',
    healthAllClearSub: 'Everything is running smoothly; nothing to act on',
    healthSummaryAuto: (n) => `${n} auto-heal`,
    healthSummaryAi: (n) => `${n} AI Butler`,
    healthSummaryHuman: (n) => `${n} manual`,
    healthSummaryObserved: (n) => `${n} quiet note(s)`,
    stNominalTitle: 'Everything Looks Good',
    stNominalSub: 'All core checks are steady and no intervention is needed right now.',
    stNominalNoise: (n) => `${n} quiet observation(s) are available inside 7-Dim Details.`,
    stAutoTitle: 'Auto-Heal Queue',
    stAutoDesc: 'Low-risk reversible fixes with automatic re-verification',
    stAutoCount: (n) => `${n}`,
    stAutoBtn: (n) => `Smart Heal All (${n})`,
    stAutoBusy: (p) => p || 'Smart-healing…',
    stAutoStuck: (n) => `Cancel ${n} stuck automation run${n > 1 ? 's' : ''}`,
    stAutoRerun: (n) => `Rerun ${n} failed automation${n > 1 ? 's' : ''}`,
    stAutoSchedCalibrate: (n) => `Calibrate ${n} automation schedule rule${n > 1 ? 's' : ''}`,
    stAutoMoveGroup: (n) => `Move ${n} in-group schedule${n > 1 ? 's' : ''} off room seat`,
    stAutoPlugin: (n) => `Disable ${n} faulty plugin${n > 1 ? 's' : ''}`,
    stAutoSoul: (n) => `Add group silence rule to ${n} bot${n > 1 ? 's' : ''}`,
    stAutoMcp: (n) => `Tighten ${n} high-privilege global MCP${n > 1 ? 's' : ''}`,
    stAutoOptimize: '1 safe online log archive & cleanup',
    stAutoSlim: '1 lossless disk Auto-Slim pass',
    stReceiptSummary: (ok, del, fail) => {
      const parts = []
      if (ok > 0) parts.push(`${ok} succeeded`)
      if (del > 0) parts.push(`${del} routed to AI Butler`)
      if (fail > 0) parts.push(`${fail} failed`)
      return parts.join(' · ') || 'Finished'
    },
    stReceiptDismiss: 'Dismiss',
    stReceiptDelegatedTag: (bot) => (bot ? `Permission boundary · moved to AI Butler queue (owner bot: ${bot})` : 'Permission boundary · moved to AI Butler queue'),
    stAiTitle: 'Delegate to AI Butler',
    stAiDesc: 'Multi-step handoffs or cross-bot permissions compiled into a diagnostic brief',
    stAiCount: (n) => `${n}`,
    stAiBtn: (n) => `Hand Off to AI Butler (${n})`,
    stAiBusy: 'Preparing brief for AI Butler…',
    stAiInProgress: (bot) => (bot ? `AI Handling · ${bot}` : 'AI Handling'),
    stAiOpenChat: 'Open Thread ↗',
    stAiRedispatch: 'Re-send',
    stAiAutoClearHint: 'Clears automatically once the next scan confirms resolution',
    stAiWorkTab: (n) => `${n} oversized work tab${n > 1 ? 's' : ''} (save handoff before rotating)`,
    stAiStaleItems: (n) => `${n} stalled item alert${n > 1 ? 's' : ''} needing triage & closure`,
    stAiHomeChat: (n) => `${n} oversized bot Home Chat${n > 1 ? 's' : ''} to rotate safely`,
    stAiLayers: (n) => `${n} bot model & effort config tuning`,
    stAiDelegatedMove: (n, bots) => (bots ? `${n} in-group schedule${n > 1 ? 's' : ''} require owner bot (${bots}) to migrate` : `${n} in-group schedule${n > 1 ? 's' : ''} require AI Butler migration`),
    stAiLostReply: (n) => `${n} unposted group repl${n > 1 ? 'ies' : 'y'} to verify`,
    stAiGeneral: (n) => `${n} runtime issue${n > 1 ? 's' : ''} needing investigation`,
    stHumanTitle: 'Needs You',
    stHumanDesc: 'Only steps that must be done directly in the UI',
    stHumanCount: (n) => `${n}`,
    stHumanGroupSubhead: 'Oversized Group Replacement',
    stHumanGroupIntro: 'Create a fresh group with the same members, then delete the old group',
    stHumanRoomMoveFirst: 'Move schedule first, then swap group',
    stHumanRoomSwapNow: 'Ready to swap to a new group',
    stHumanCopyRoster: 'Copy member list',
    stHumanCacheSubhead: 'Build Cache Cleanup',
    stHumanCacheLine: 'Clean idle project build caches',
    stHumanOpenCleanNest: 'Open CleanNest',
    stHumanWorktreeLine: 'Reclaim merged idle worktrees',
    stHumanViewWorktree: 'View commands',
    drawerVitals: 'System Vitals',
    drawerDetails: '7-Dim Details',
    drawerDetailsMeta: (n) => `${n}`,
    detailsReconcile: (total, routed, obs, splitMoves, maint, deduped, totalActions) => {
      const base = obs > 0
        ? `${total} raw findings (${routed} routed · ${obs} quiet archived)`
        : `${total} raw findings, all routed`
      const extras = []
      if (splitMoves > 0) extras.push(`+${splitMoves} split schedule move${splitMoves > 1 ? 's' : ''}`)
      if (maint > 0) extras.push(`+${maint} system maintenance`)
      if (deduped > 0) extras.push(`-${deduped} merged duplicate${deduped > 1 ? 's' : ''}`)
      return extras.length
        ? `${base}; ${extras.join(', ')} = ${totalActions} queued actions`
        : `${base} = ${totalActions} queued actions`
    },
    drawerFeedback: 'Feedback',
    drawerFeedbackMeta: 'Local',
    groupBloatMoveCopiedOk: (n) =>
      n === 1
        ? 'Moved 1 schedule and copied member list — create the new group, then delete the old one'
        : `Moved ${n} schedules and copied member list — create the new group, then delete the old one`,
    groupBloatMoveManualCopyOk: (n) =>
      n === 1
        ? 'Moved 1 schedule. Copy the member list from the box above.'
        : `Moved ${n} schedules. Copy the member list from the box above.`,
    groupBloatCopiedSwapHint: 'Copied member list · create new group, then delete old one',
    groupBloatCopiedOneHint: (name) => `Copied member list for "${name}"`,
    fbTitle: 'Send Feedback',
    fbSub: 'No sign-in needed · anonymized local report, never uploads chats or secrets',
    fbCatLabel: 'Category',
    fbCats: { bug: 'Bug Report', suggestion: 'Suggestion', false_positive: 'False Positive', other: 'Other' },
    fbBodyLabel: 'Details',
    fbBodyPlaceholder: 'Describe what happened, expected behavior, or ideas (up to 600 chars)…',
    fbContactLabel: 'Contact (optional)',
    fbContactPlaceholder: 'X handle or email for follow-up (optional)',
    fbPrivacyNote: 'Attaches only version, language, theme, OS, and safe error code. No screenshots, chat contents, group names, file paths, or credentials.',
    fbMetaTitle: 'Anonymized metadata included',
    fbMetaVersion: 'Version',
    fbMetaLang: 'Lang',
    fbMetaTheme: 'Theme',
    fbMetaOs: 'OS',
    fbMetaErr: 'Code',
    fbCancel: 'Cancel',
    fbSubmit: 'Copy Anonymized Report',
    fbErrEmpty: 'Please enter a short description first (at least 4 characters).',
    fbReceiptTitle: '✓ Anonymized report copied to clipboard — thank you!',
    fbReceiptTitleManual: 'Anonymized report ready — copy below to submit:',
    fbOpenIssue: 'Open GitHub Issue ↗',
    fbCopyAgain: 'Copy Again',
    fbDone: 'Done',
    fbCloseAria: 'Close feedback dialog',
    groupBloatSeatErr: (n) => `${n} critical`,
    groupBloatSeatWarn: (n) => `${n} high`,
    groupBloatScreenLabel: 'Mobile screen',
    groupBloatScreenOver: (mult) => `${mult}× limit`,
    groupBloatScreenAlreadyOver: 'already over',
    groupBloatScreenNear: 'near limit',
    groupBloatScreenSafe: 'within limit',
    groupBloatScreen: (cur, proj) => `Mobile first screen ${cur} → about ${proj} after removal`,
    groupBloatItems: (n) => `${n} items`,
    groupBloatToolPct: (p) => `tools ${p}%`,
    groupBloatAutoMineTitle: (n) => (n === 1 ? 'In-group schedule · 1' : `In-group schedules · ${n}`),
    groupBloatAutoMineHint: (n) =>
      n === 1
        ? 'Deleting the old group breaks it; rebinding alone regrows in 7 days — move it first.'
        : 'Deleting the old group breaks them; rebinding alone regrows in 7 days — move them first.',
    groupBloatAutoMine: (names) => `In-group schedules: ${names} — deleting the old group breaks them; rebinding alone regrows in 7 days, move them first`,
    groupBloatAutoNone: '0 in-group schedules · members pile heavy tool work directly in group seats',
    tierLater: (n) => `Can wait (${n})`,
    fixAllBusy: 'Healing…',
    fixAllDone: (ok, total) => `Healed ${ok}/${total}`,
    more: 'Details',
    dismissBtn: 'Mute',
    muteForeverBtn: 'Mute forever',
    muteRowLabel: (name) => `${name} is managed by Codex desktop and may come back after a fix; mute it forever`,
    dismissAllBtn: 'Mute all',
    dismissErr: (e) => `Failed to mute: ${e}`,
    autoSumStuck: (n) => `Clear ${n} stuck run${n > 1 ? 's' : ''}`,
    autoSumRerun: (n) => `Rerun ${n} failed job${n > 1 ? 's' : ''}`,
    rowLimit: (cur, lim) => `${cur} / limit ${lim}`,
    rowLater: 'later',
    moreRows: (n) => `${n} more`,
    openConsultErr: (e) => `Failed to open chat: ${e}`,
    vitalsTitle: 'Memory & Thermal',
    autoSlimKicker: 'AUTO-SLIM',
    autoSlimTitle: 'Auto-Slim',
    autoSlimEnabled: 'Enabled',
    autoSlimPaused: 'Paused',
    autoSlimLoading: 'Reading disk status…',
    autoSlimEmpty: 'No disk telemetry yet',
    autoSlimFreeLabel: 'Free space',
    autoSlimGreenLabel: 'Lossless reclaimable cache',
    autoSlimYellowLabel: 'Items needing review',
    autoSlimFreeShort: 'Free',
    autoSlimGreenShort: 'Slim',
    autoSlimYellowShort: 'Review',
    autoSlimFree: (v) => `Free ${v}`,
    autoSlimGreen: (v) => `Lossless reclaimable cache ${v}`,
    autoSlimYellow: (v) => `Items needing review ${v}`,
    autoSlimLedger: 'Keeps latest 100 runs',
    autoSlimApply: 'Slim safely now',
    autoSlimApplyWithSize: (v) => `Slim now · ${v}`,
    autoSlimIdleEnabled: 'All clear · Auto-slim active',
    autoSlimIdlePaused: 'Nothing to slim right now',
    autoSlimApplying: 'Slimming…',
    autoSlimFailed: (e) => { const reason = String(e || '').trim(); return reason ? `Auto-Slim failed: ${reason}` : 'Auto-Slim failed' },
    autoSlimDone: 'Auto-Slim complete.',
    autoSlimSkipped: (reason) => reason ? `Auto-Slim skipped: ${reason}` : 'Auto-Slim was not triggered.',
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
    botLocalOnly: 'Local only',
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
    daemonsOnline: (n) => `Runtime healthy · ${n} daemons`,
    orphansLabel: (v) => `${v ?? '--'} stray helper(s)`,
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
  model: 'var(--c-model)',
  generalApps: 'var(--c-apps)',
  apps: 'var(--c-apps)',
  agentAndMCPStack: 'var(--c-agent)',
  agent: 'var(--c-agent)',
  kernelWiredAndCompressed: 'var(--c-kern)',
  kernel: 'var(--c-kern)',
  containersAndVMs: 'var(--c-vm)',
  vm: 'var(--c-vm)',
  freeAndReclaimable: 'var(--c-free)',
  free: 'var(--c-free)',
}

function memColorFor(kind, skin) {
  if (skin === 'carbon') {
    if (kind === 'kernelWiredAndCompressed' || kind === 'kernel') return '#6e685e'
    if (kind === 'localModelRuntime' || kind === 'model') return '#e3d9c6'
    if (kind === 'agentAndMCPStack' || kind === 'agent') return '#e4b863'
    if (kind === 'generalApps' || kind === 'apps') return '#8d8578'
    if (kind === 'containersAndVMs' || kind === 'vm') return '#a89878'
    if (kind === 'freeAndReclaimable' || kind === 'free') return '#3b372f'
  }
  return MEM_COLORS[kind] || 'var(--muted)'
}

// Only fixed tag and attribute names are used. Dynamic content goes through
// DOM text nodes and attribute values, including SVG labels and copy commands.
function replaceContent(parent, ...children) {
  const nodes = children.flat(Infinity).filter((child) => child != null && child !== '')
  if (nodes.length === 1 && typeof nodes[0] === 'string') parent.textContent = nodes[0]
  else parent.replaceChildren(...nodes)
}

function makeNode(node, attrs, children) {
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue
    node.setAttribute(key, value === true ? '' : String(value))
  }
  if (children.length) replaceContent(node, ...children)
  return node
}

function element(tag, attrs, ...children) {
  return makeNode(document.createElement(tag), attrs, children)
}

function svgElement(tag, attrs, ...children) {
  return makeNode(document.createElementNS('http://www.w3.org/2000/svg', tag), attrs, children)
}

function showBanner(tone, message, codeText = '') {
  const el = $('feedbackBanner')
  if (!el) return
  if (!message) {
    el.hidden = true
    el.className = 'banner'
    el.replaceChildren()
    return
  }
  el.hidden = false
  el.dataset.tone = tone
  el.className = `banner is-${tone}`
  replaceContent(el, String(message), codeText ? element('code', { class: 'banner-code' }, codeText) : null)
}

function showManualCopyBanner(message, text) {
  const el = $('feedbackBanner')
  if (!el) return
  const dict = t()
  const raw = String(text ?? '')
  el.hidden = false
  el.dataset.tone = 'ok'
  el.className = 'banner is-ok'
  const area = element('textarea', {
    class: 'banner-manual-copy',
    readonly: true,
    rows: raw.length > 90 || raw.includes('\n') ? '3' : '2',
    'aria-label': dict.manualCopyAria,
  }, raw)
  area.value = raw
  const selectAll = () => {
    try {
      area.focus?.()
      area.select?.()
      area.setSelectionRange?.(0, raw.length)
    } catch {
      // ignore selection error
    }
  }
  area.addEventListener('click', selectAll)
  area.addEventListener('focus', selectAll)
  replaceContent(el, String(message || dict.copyFallback), area)
}

function scrollToItem(item) {
  const reduced = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  item.scrollIntoView({ behavior: reduced ? 'instant' : 'smooth', block: 'nearest' })
}

function statusGlyph(status) {
  if (status === 'error') return '✕'
  if (status === 'warning') return '!'
  return '✓'
}

function fmtKb(kb) {
  const n = Number(kb) || 0
  return n >= 1024 ? `${(n / 1024).toFixed(1)} MiB` : `${Math.round(n)} KB`
}

// Mirrors the backend _fmt_group_size_kb: integer KB below 1000 KB, decimal MB with two
// decimals above, so group cards never mix `3500 KB` with `3.4 MiB`.
function fmtGroupKb(kb) {
  const n = Number(kb) || 0
  return n >= 1000 ? `${(n / 1000).toFixed(2)} MB` : `${Math.round(n)} KB`
}

function fmtGroupRatio(kb, limitKb) {
  const cur = Number(kb) || 0
  const lim = Number(limitKb) || 0
  if (lim <= 0) return fmtGroupKb(cur)
  const curMb = cur >= 1000
  const limMb = lim >= 1000
  if (curMb && limMb) return `${(cur / 1000).toFixed(2)} / ${(lim / 1000).toFixed(2)} MB`
  if (!curMb && !limMb) return `${Math.round(cur)} / ${Math.round(lim)} KB`
  return `${fmtGroupKb(cur)} / ${fmtGroupKb(lim)}`
}

function fmtBytes(bytes) {
  const n = Math.max(0, Number(bytes) || 0)
  if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MiB`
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
  return `${Math.round(n)} MiB`
}

function applyStaticLabels() {
  const dict = t()
  if ($('autoSlimKicker')) $('autoSlimKicker').textContent = dict.autoSlimKicker
  if ($('autoSlimTitle')) $('autoSlimTitle').textContent = dict.autoSlimTitle
  if ($('autoSlimToggleText')) {
    const known = lastAutoSlimPreview || snapshot?.vitals?.mac?.autoSlim || snapshot?.telemetry?.optimizer?.autoSlim
    $('autoSlimToggleText').textContent = known ? ($('autoSlimToggle')?.checked ? dict.autoSlimEnabled : dict.autoSlimPaused) : '--'
  }
  if (typeof renderAutoSlim === 'function' && (snapshot || lastAutoSlimPreview)) {
    renderAutoSlim(snapshot)
  }
  document.documentElement.lang = currentLang === 'zh' ? 'zh-CN' : 'en'
  const langBtn = $('langBtn')
  if (langBtn) langBtn.textContent = dict.langSwitchLabel
  syncThemeButton()
  const rescanBtn = $('rescanBtn')
  if (rescanBtn) {
    rescanBtn.textContent = scanning ? dict.rescanBusy : '↻'
    if (!snapshot) rescanBtn.title = dict.rescanTitle
  }
  if ($('heroLeverageKicker')) $('heroLeverageKicker').textContent = dict.heroLeverageKicker
  if ($('machineTokenLabel')) $('machineTokenLabel').textContent = dict.machineTokenLabel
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
  if ($('drawerTabVitalsLbl')) $('drawerTabVitalsLbl').textContent = dict.drawerVitals
  if ($('drawerTabDetailsLbl')) $('drawerTabDetailsLbl').textContent = dict.drawerDetails
  if ($('drawerTabFeedbackLbl')) $('drawerTabFeedbackLbl').textContent = dict.drawerFeedback
  if ($('drawerTabFeedbackMeta')) $('drawerTabFeedbackMeta').textContent = dict.drawerFeedbackMeta
  if ($('rankExpandLabel')) $('rankExpandLabel').textContent = rankDetailsExpanded ? dict.healthRankCollapse : dict.healthRankExpand
  if (typeof renderFeedbackDialogLabels === 'function') renderFeedbackDialogLabels()
  if (!snapshot) {
    if ($('statusBadge')) $('statusBadge').textContent = dict.statusLabels.neutral
    if ($('healthHeadline')) $('healthHeadline').textContent = dict.healthTitleNeutral
    if ($('healthTriageSummary')) $('healthTriageSummary').textContent = dict.loadingFindings
    if ($('machineTokenMain')) $('machineTokenMain').textContent = dict.machineTokenLoading
    if ($('machineTokenTier')) $('machineTokenTier').textContent = ''
    if ($('tabBtnWs')) $('tabBtnWs').textContent = dict.deckTabWs(0)
    if ($('tabBtnBots')) $('tabBtnBots').textContent = dict.deckTabBots(0)
    if ($('tabBtnCron')) $('tabBtnCron').textContent = dict.deckTabCron(0)
  }
}

const ADVISORY_ORPHAN_THRESHOLD = 5
const ADVISORY_EXCLUSIVE_CACHE_BYTES = 4 * 1024 * 1024 * 1024

function isAdvisoryWarningFinding(f, snap) {
  if (!f || f.severity === 'error') return false
  if (f.fixable && f.fixAction) return false
  const id = String(f.id || '')
  if (!id) return false
  if (id.startsWith('trend-')) return true
  if (id.includes('-scan-incomplete') || id === 'work-tab-scan-incomplete') return true
  if (id === 'bot-3layer-mismatch') return true
  if (id === 'squash-merged-idle-worktrees') return true
  if (id === 'idle-worktree-exclusive-cache') {
    const cacheBytes = Number(snap?.telemetry?.worktreeHygiene?.exclusiveBuildCache?.totalExclusiveBytes)
    if (Number.isFinite(cacheBytes) && cacheBytes >= ADVISORY_EXCLUSIVE_CACHE_BYTES) return false
    return true
  }
  if (id === 'mac-orphan-mcp') {
    let orphanCount = Number(snap?.vitals?.mac?.orphanMcpCount)
    if (!Number.isFinite(orphanCount)) {
      const m = String(f.title || '').match(/\b(\d+)\b/)
      orphanCount = m ? Number(m[1]) : 1
    }
    return orphanCount < ADVISORY_ORPHAN_THRESHOLD
  }
  if (id.startsWith('chat-bloat-') || id.startsWith('group-chat-bloat-')) return true
  return false
}

function resolveMatrixCellState(dim, snap) {
  if (!dim) return 'ok'
  const dimFindings = (snap?.findings || []).filter((f) => f && f.dimension === dim.id)
  if (dim.status === 'error' || dimFindings.some((f) => f.severity === 'error')) {
    return 'error'
  }
  if (dimFindings.some((f) => !isAdvisoryWarningFinding(f, snap))) {
    return 'warning'
  }
  if (dimFindings.length > 0) {
    return 'advisory'
  }
  if (dim.homeChatScan === 'incomplete') {
    return 'advisory'
  }
  if (dim.status === 'warning') {
    return 'warning'
  }
  return 'ok'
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
    replaceContent(strip, dims
      .map((d) => {
        const count = dimCounts.get(d.id) || 0
        const shortLbl = dict.dimShort[d.id] || d.title
        const cellState = resolveMatrixCellState(d, snap)
        const stateTag = cellState === 'advisory' ? ` · ${dict.dimStatusLabels.advisory}` : ''
        const titleTxt = count > 0
          ? `${shortLbl}${stateTag} (${count}): ${d.summary}`
          : `${shortLbl}${stateTag}: ${d.summary}`
        const isActive = activeInspectorDim === d.id
        return element('button', {
          type: 'button',
          class: `matrix-cell is-${cellState}${isActive ? ' is-active' : ''}`,
          'data-jump-dim': d.id,
          'data-cell-state': cellState,
          'aria-expanded': isActive ? 'true' : 'false',
          title: titleTxt,
          'aria-label': titleTxt,
        },
          element('i', { class: 'matrix-dot', 'aria-hidden': 'true' }),
          element('span', { class: 'matrix-lbl' }, shortLbl),
        )
      }))
  }

  renderDimInspector(snap)
}

function renderDimInspector(snap) {
  const dict = t()
  const insp = $('dimInspector')
  if (!insp) return
  if (!activeInspectorDim) {
    insp.hidden = true
    insp.replaceChildren()
    return
  }
  const dim = (snap.dimensions || []).find((d) => d.id === activeInspectorDim)
  if (!dim) {
    insp.hidden = true
    insp.replaceChildren()
    return
  }

  const dimState = resolveMatrixCellState(dim, snap)
  const stLbl = dict.dimStatusLabels?.[dimState] || dimState
  const dimFindings = (snap.findings || []).filter((f) => f?.dimension === dim.id)
  let inspectorRows = []
  if (dimFindings.length) {
    inspectorRows = dimFindings
      .slice(0, 3)
      .map((f) => {
        const busyFix = Boolean(f.fixAction && fixingActions.has(f.fixAction))
        const actionBtn =
          f.fixable && f.fixAction
            ? element('button', {
              type: 'button',
              class: 'btn btn-primary btn-compact',
              'data-fix': f.fixAction,
              disabled: busyFix || fixingAll,
            },
              busyFix ? dict.fixing : f.fixLabel || dict.fixDefault,
            )
            : element('button', { type: 'button', class: 'btn btn-ghost btn-compact', 'data-locate-dim': dim.id },
              dict.locateCardBtn,
            )
        return element('li', { class: 'dim-insp-row' },
          element('span', { class: 'dim-insp-row-txt', title: f.title }, f.summary || f.title),
          actionBtn,
        )
      })
  } else if (Array.isArray(dim.details) && dim.details.length) {
    inspectorRows = dim.details
      .slice(0, 3)
      .map((line) => element('li', { class: 'dim-insp-row' }, element('span', { class: 'dim-insp-row-txt', title: line }, line)))
  }

  insp.hidden = false
  replaceContent(insp,
    element('div', { class: 'dim-insp-head' },
      element('div', { class: 'dim-insp-title-group' },
        element('i', { class: `matrix-dot is-${dimState}`, 'aria-hidden': 'true' }),
        element('span', { class: 'dim-insp-title' }, dim.title),
        element('span', { class: `dim-insp-pill is-${dimState}` }, stLbl),
      ),
      element('button', {
        type: 'button',
        class: 'dim-insp-close',
        'data-close-inspector': '1',
        title: dict.closeInspectorTitle,
        'aria-label': dict.closeInspectorTitle,
      },
        '×',
      ),
    ),
    element('div', { class: 'dim-insp-summary' }, dim.summary),
    inspectorRows.length ? element('ul', { class: 'dim-insp-list' }, inspectorRows) : '',
  )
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
    body.replaceChildren()
    return
  }
  const safeRows = rows.filter((row) => {
    const cmd = String(row?.command || '')
    return cmd && !cmd.includes('--force') && cmd.startsWith('orca worktree rm --worktree ') && cmd.endsWith(' --delete-branch')
  })
  const cmdNodes = safeRows
    .slice(0, 8)
    .map((row) => {
      const cmd = String(row.command)
      const label = row.name || row.worktreeId || ''
      return element('div', { class: 'wt-row' },
        element('span', { class: 'wt-row-name' }, label),
        element('span', { class: 'mono wt-row-meta' }, row.mergeKind || ''),
        element('button', { type: 'button', class: 'btn btn-compact', 'data-copy-cmd': cmd }, dict.wtHygieneCopyRm),
      )
    })
  const itemNodes = items
    .slice(0, 8)
    .map((item) => {
      const wsName = String(item?.worktreeName || item?.displayName || item?.name || '').trim()
      const kind = String(item?.kind || '').trim()
      const cacheLabel = wsName && kind ? `${wsName}/${kind}` : wsName || kind || String(item?.path || '')
      return element('div', { class: 'wt-row' },
        element('span', { class: 'wt-row-name' }, cacheLabel),
        element('span', { class: 'mono wt-row-meta' }, fmtBytes(item.exclusiveBytes)),
      )
    })
  const partialNodes = cache.truncated ? element('p', { class: 'wt-note' }, dict.wtHygienePartial) : ''
  const site = String(cache.cleanNest?.site || 'https://cleannest.si')
  replaceContent(body,
    element('p', { class: 'wt-note' }, dict.wtHygieneNoDelete),
    cmdNodes,
    itemNodes,
    partialNodes,
    element('div', { class: 'wt-row' },
      element('button', { type: 'button', class: 'btn btn-compact', 'data-copy-cmd': site },
        dict.wtHygieneCleanNest,
      ),
    ),
  )
}

// Authentic brush calligraphy glyph paths extracted via fontTools from
// Google Fonts "Ma Shan Zheng" (SIL Open Font License 1.1). Offline SVG-only.
const RANK_BRUSH_GLYPHS = {
  S: { w: 64.3, h: 100, d: 'M58.3 2.5Q64.3 9.6 64.3 11Q64.3 12.3 63 14Q56.5 21.3 47.9 28.7Q46 30.3 45 30.3Q43.6 30.3 43.6 28.2Q43.6 26.1 45.5 22.5Q47.3 18.9 47.3 18.4Q47.3 17.8 46.8 17.8Q46.4 17.8 45.5 18.1Q29.8 23.7 23.6 35.8Q22.2 38.5 22.2 40.3Q22.2 43.9 27.7 47.1Q28.5 47.6 35.1 51Q48.4 58.2 51.9 62.6Q57.3 69.4 57.3 76Q57.3 78.6 55.9 81.4Q54.5 84.2 52.3 85.6Q29.1 100 11 100Q1.4 100 1.4 91.2Q1.4 88.3 3.3 85.7Q0 83.4 0 80.7Q0 78.1 3.7 75.3Q12.5 68.7 32 68.7Q34 68.7 36.9 70.2Q39.8 71.6 41.6 73.3Q45 71.3 45 69.8Q45 68.3 43.2 66.8Q40.6 64.9 33.5 61.7Q26.5 58.6 24.6 57.5Q18.8 54.2 15.7 48Q12.6 41.8 12.6 34.9Q12.6 28 16.1 22.3Q19.6 16.6 25.9 12.3Q35.5 5.9 49.9 0.5Q51.9 0 52.9 0Q56.1 0 58.3 2.5ZM32.2 78.5Q30.9 78.2 29.1 78.2Q27.3 78.2 22.2 79.8Q17 81.5 17 83.5Q17 84.4 18 84.4Q21.7 84.4 32.2 78.5Z' },
  A: { w: 81.7, h: 100, d: 'M45.9 51.2Q52.2 22.5 52.2 8.2V4.8Q52.2 2.6 53.3 1.5Q54.4 0.4 55.6 0.2Q56.9 0 60.6 0Q64.2 0 68.3 2.7Q72.4 5.4 72.4 10.1Q72.4 11 71.2 21.4Q70.1 31.7 69.7 47.9Q74.1 46.1 76.7 44.1Q79.4 42.1 80.3 42.1Q81.7 42.1 81.7 44.8Q81.7 47.4 77.7 51.5Q73.7 55.6 69.7 58.2Q69.7 61 69.9 67.2Q70.3 67 71 67Q71.8 67 72.5 67.4Q73.2 67.7 73.8 68.3Q74.4 68.8 75.1 69.8Q75.9 70.7 76.3 71.2Q76.7 71.8 77.3 72.7Q78 73.7 78.1 73.8Q80.4 77.3 80.4 79.3Q80.4 81.3 79.7 83.9Q76.7 91.6 75.6 97.3Q75.1 100 72.5 100Q69.7 100 68.6 98.5Q67.5 97 66.9 96.1Q66.3 95.2 65.9 93.5Q65.4 91.8 65.2 90.9Q64.9 89.9 64.6 87.8Q64.2 85.1 64.1 82.4L64 80.3Q63.5 74.1 62.7 61.4Q59.3 62.6 52.3 62.8Q50.3 72.2 48.1 80Q46 87.8 41.1 92.5Q36.3 97.2 29.3 97.2Q27.2 97.2 24.4 96.5Q7.6 92 1.6 75.4Q0 71.1 0 67.9Q0 60.1 6.5 57.3Q20.5 50.9 33.8 50.9ZM62.2 49.9Q61.7 38.5 61.1 15.2Q60.1 21.1 58 33Q55.8 44.9 54.8 50.9Q59.7 50.4 62.2 49.9ZM42.9 63H34.6Q18.8 63 9.3 65.2Q4 66.2 4 69Q4 71.2 7.5 74.7Q11 78.2 16.6 80.1Q22.2 82 25.9 82Q29.7 82 32.2 80.7Q34.7 79.4 36.2 78Q37.7 76.6 39.1 73.3Q40.9 69.3 42.9 63Z' },
  B: { w: 62.9, h: 100, d: 'M24.4 14.7Q18.3 14.7 13.9 15.2Q9.6 15.7 6.7 17.1Q3.7 18.4 2.9 18.4Q2.1 18.4 1.6 18.1Q1.1 17.7 0.8 16.9Q0.5 16.1 0.3 15.4Q0.1 14.7 0.1 13.5Q0 12.4 0 11.7V8.1Q0 4.8 1.3 4.8Q1.6 4.8 2.1 5.1Q14.5 0 28 0Q46.7 0 53.7 11.7Q57.7 18.5 57.7 24.7Q57.7 30.8 52.1 36.9Q46.4 42.9 35.9 50.3Q58.1 57.1 62.1 72Q62.9 74.5 62.9 77.3Q62.9 93.1 34.5 98.8Q29.2 100 25.9 100Q22.5 100 20 98.5Q17.5 96.9 17.5 94.5Q17.5 92 19.1 88.8Q18.7 84.4 18.7 77.8Q18.7 71.2 20.3 59.6Q18.9 59.5 18.1 58.5Q17.2 57.6 17.2 56.2Q17.2 54.8 17.7 52.3Q18.1 49.7 18.3 48.8Q18.9 43.7 22.3 41.5Q24 19.1 24.4 14.7ZM45.7 20.9Q45.7 19.1 41.1 16.9Q36.5 14.7 26.1 14.7Q30.3 16.9 30.3 22.4V23.5Q29.6 28.5 29.6 31.8Q29.6 35.1 29.7 36.3Q45.7 24.1 45.7 20.9ZM50.5 79.7Q53.3 78.1 53.3 75.8Q53.3 73.5 51.3 70.9Q45.9 64 32.1 59.9Q30.5 59.3 29.7 59.3Q28.8 59.3 28 59.7Q25.7 72.5 25.6 80.1Q26.7 77.3 29.8 74.9Q32.9 72.5 34.9 72.5Q36.9 72.5 36.9 73.2Q36.9 74.1 33.9 75.1Q30.9 76.1 29.1 78.1Q27.3 80 27.3 83.8Q27.3 87.6 30.9 87.6Q37.6 87.6 50.5 79.7Z' },
  C: { w: 43.4, h: 100, d: 'M43.4 66.1Q43.4 83.2 30.2 97.1Q27.4 100 22.6 100Q14.6 100 9.5 96Q0 88.8 0 67Q0 52.6 5.8 36.7Q11.6 20.7 20.6 7.5Q21.9 5.9 22.6 5.9Q23.2 5.9 24.1 6.3Q24.9 6.7 25.9 7.3Q26.9 7.8 27.3 7.9V4Q26.5 2.4 26.5 1.2Q26.5 0 27.6 0Q28.6 0 29.8 0.4Q41.4 4.4 41.4 19.4Q41.4 28 37.1 36.9Q35.9 39.3 35 39.3Q34.3 39.3 33 37.2Q28.8 28.5 27.6 14.6Q25.6 14.6 24.7 16.1Q23.7 17.5 21.5 23.7Q13.2 46.2 13.2 69.8Q13.2 82.8 16.1 92.1Q24.7 84 30.9 72.1Q37.2 60.2 40.2 47.6Q43.4 58 43.4 66.1Z' },
}

const RANK_BRUSH_LAYOUTS = {
  SSS: [
    { ch: 'S', tx: 4, ty: 34, rot: -9.5, sc: 0.51 },
    { ch: 'S', tx: 36, ty: 22, rot: -7.5, sc: 0.59 },
    { ch: 'S', tx: 71, ty: 8, rot: -5.5, sc: 0.68 },
  ],
  SS: [
    { ch: 'S', tx: 14, ty: 25, rot: -8.5, sc: 0.65 },
    { ch: 'S', tx: 52, ty: 10, rot: -6, sc: 0.76 },
  ],
  S: [{ ch: 'S', tx: 35, ty: 10, rot: -7, sc: 0.82 }],
  A: [{ ch: 'A', tx: 27, ty: 11, rot: -6.5, sc: 0.8 }],
  B: [{ ch: 'B', tx: 36, ty: 11, rot: -6.5, sc: 0.8 }],
  C: [{ ch: 'C', tx: 44, ty: 11, rot: -7, sc: 0.8 }],
}

// Offline vermilion noble-title seal chops (帝 / 王 / 公 / 侯 / 伯 / 子) for SSS..C.
// Hand-tuned pure vector paths (no <text>, no external font) for crisp 102x80px legibility.
const RANK_NOBLE_SEALS = {
  SSS: {
    char: '帝',
    strokeWidth: '1.08',
    doubleFrame: true,
    d: 'M9.2 3.1 V4.3 M4.4 5.0 H14.0 M6.8 5.6 L7.4 7.2 M11.6 5.6 L11.0 7.2 M3.8 9.2 V7.9 H14.6 V9.2 M5.6 14.1 V10.7 H12.8 V14.1 M9.2 9.4 V15.3',
  },
  SS: {
    char: '王',
    strokeWidth: '1.28',
    doubleFrame: false,
    d: 'M4.6 4.4 H13.8 M5.4 9.2 H13.0 M3.9 14.2 H14.5 M9.2 4.4 V14.2',
  },
  S: {
    char: '公',
    strokeWidth: '1.22',
    doubleFrame: false,
    d: 'M7.4 4.1 L4.1 8.5 M11.0 4.1 L14.3 8.5 M9.2 7.8 L5.3 13.8 H13.1 M11.6 11.2 L13.8 14.3',
  },
  A: {
    char: '侯',
    strokeWidth: '1.05',
    doubleFrame: false,
    d: 'M5.8 3.6 L3.6 8.0 M4.7 6.8 V14.8 M8.1 4.1 H13.5 L12.9 6.5 M7.1 6.5 H14.6 M8.6 7.4 L7.3 9.4 M8.2 8.9 H13.8 M7.0 11.3 H14.6 M10.9 7.5 V11.2 L7.3 14.8 M11.0 11.4 L14.6 14.8',
  },
  B: {
    char: '伯',
    strokeWidth: '1.16',
    doubleFrame: false,
    d: 'M6.0 3.7 L3.6 8.3 M5.0 7.0 V14.8 M11.2 3.5 L10.2 5.8 M7.8 5.9 H14.0 V14.5 H7.8 Z M7.8 10.1 H14.0',
  },
  C: {
    char: '子',
    strokeWidth: '1.26',
    doubleFrame: false,
    d: 'M5.0 4.4 H13.4 L9.2 7.6 M9.2 7.6 V13.7 Q9.2 14.6 7.7 14.6 H6.8 M3.9 9.6 H14.5',
  },
}

function buildRankBrushSvg(grade) {
  const layout = RANK_BRUSH_LAYOUTS[grade]
  if (!layout) return null
  const gradId = `rankBrushGrad-${grade}`
  const maskId = `rankDryBrushMask-${grade}`
  const glyphNodes = (isShadow) => layout.map((item) => {
    const glyph = RANK_BRUSH_GLYPHS[item.ch]
    const dx = isShadow ? 2.2 : 0
    const dy = isShadow ? 3.2 : 0
    return svgElement('path', {
      d: glyph.d,
      transform: `translate(${item.tx + dx} ${item.ty + dy}) rotate(${item.rot}) scale(${item.sc})`,
      fill: isShadow ? 'var(--rank-shadow)' : `url(#${gradId})`,
      stroke: isShadow ? 'none' : 'var(--rank-stroke)',
      'stroke-width': isShadow ? '0' : '1.05',
      'stroke-linejoin': 'round',
      opacity: isShadow ? '0.84' : '1',
    })
  })
  return svgElement('svg', {
    class: 'rank-brush-svg',
    viewBox: '0 0 132 104',
    width: '102',
    height: '80',
    'aria-hidden': 'true',
  },
    svgElement('defs', {},
      svgElement('linearGradient', { id: gradId, x1: '15%', y1: '0%', x2: '85%', y2: '100%' },
        svgElement('stop', { offset: '0%', 'stop-color': 'var(--rank-s1)' }),
        svgElement('stop', { offset: '48%', 'stop-color': 'var(--rank-s2)' }),
        svgElement('stop', { offset: '100%', 'stop-color': 'var(--rank-s3)' }),
      ),
      svgElement('mask', { id: maskId },
        svgElement('rect', { x: '0', y: '0', width: '132', height: '104', fill: '#ffffff' }),
        // Dry-brush flying-white (feibai) streaks across strokes
        svgElement('path', { d: 'M8 78 Q56 64 114 38', fill: 'none', stroke: '#000000', 'stroke-width': '1.35', 'stroke-opacity': '0.68', 'stroke-dasharray': '14 6 8 10' }),
        svgElement('path', { d: 'M18 46 Q68 35 118 16', fill: 'none', stroke: '#000000', 'stroke-width': '1.05', 'stroke-opacity': '0.58', 'stroke-dasharray': '9 9 12 7' }),
        svgElement('path', { d: 'M24 88 Q74 79 116 62', fill: 'none', stroke: '#000000', 'stroke-width': '0.9', 'stroke-opacity': '0.55', 'stroke-dasharray': '11 8 6 9' }),
      ),
    ),
    // Sweeping dry-ink backdrop slash (non-glow calligraphy momentum)
    svgElement('path', {
      d: 'M6 74 Q42 54 122 25 L126 31 Q54 62 12 84 Z',
      fill: 'var(--rank-trail)',
    }),
    // Crisp dark ink emboss shadow layer
    svgElement('g', { class: 'rank-glyph-shadow' }, ...glyphNodes(true)),
    // Main calligraphy strokes with dry-brush feibai mask
    svgElement('g', { class: 'rank-glyph-main', mask: `url(#${maskId})` }, ...glyphNodes(false)),
    // Subtle ink-splatter droplets near brush exit tips
    svgElement('circle', { cx: '112', cy: '17', r: '1.7', fill: `url(#${gradId})`, opacity: '0.78' }),
    svgElement('ellipse', { cx: '118', cy: '23', rx: '1.1', ry: '0.7', transform: 'rotate(-18 118 23)', fill: `url(#${gradId})`, opacity: '0.62' }),
    svgElement('circle', { cx: '15', cy: '89', r: '1.4', fill: `url(#${gradId})`, opacity: '0.68' }),
    svgElement('ellipse', { cx: '10', cy: '83', rx: '1.3', ry: '0.65', transform: 'rotate(-24 10 83)', fill: `url(#${gradId})`, opacity: '0.52' }),
    // Enlarged high-clarity vermilion noble-title seal chop (帝/王/公/侯/伯/子) at bottom-right corner
    (() => {
      const seal = RANK_NOBLE_SEALS[grade] || RANK_NOBLE_SEALS.C
      return svgElement('g', {
        class: `rank-seal-chop${seal.doubleFrame ? ' is-emperor' : ''}`,
        'data-seal': seal.char,
        'data-grade': grade,
        transform: 'translate(99 71) scale(1.28) rotate(2.2)',
      },
        svgElement('rect', {
          class: 'rank-seal-frame',
          x: '0.6',
          y: '0.6',
          width: '17.2',
          height: '17.2',
          rx: '2.2',
          fill: seal.doubleFrame ? 'var(--seal-emperor-bg, rgba(196, 48, 38, 0.2))' : 'var(--seal-bg, rgba(201, 56, 46, 0.14))',
          stroke: seal.doubleFrame ? 'var(--seal-emperor-border, #d84336)' : 'var(--seal-border, #c9382e)',
          'stroke-width': seal.doubleFrame ? '1.46' : '1.35',
        }),
        seal.doubleFrame
          ? svgElement('rect', {
            class: 'rank-seal-inner-frame',
            x: '2.0',
            y: '2.0',
            width: '14.4',
            height: '14.4',
            rx: '1.3',
            fill: 'none',
            stroke: 'var(--seal-emperor-border, #d84336)',
            'stroke-width': '0.58',
            opacity: '0.64',
          })
          : null,
        svgElement('path', {
          class: 'rank-seal-glyph',
          d: seal.d,
          fill: 'none',
          stroke: seal.doubleFrame ? 'var(--seal-emperor-ink, #e24d40)' : 'var(--seal-ink, #d6453a)',
          'stroke-width': String(Math.max(1.18, Number(seal.strokeWidth) + 0.12)),
          'stroke-linecap': 'round',
          'stroke-linejoin': 'round',
        }),
      )
    })(),
  )
}

function parseMachineTokenTier(rawTier, grade) {
  const full = String(rawTier || '').trim()
  if (!full) return { title: '', percentile: '', full: '' }
  const parts = full.split(/\s*·\s*/)
  let titlePart = parts[0] || ''
  const percentile = parts.slice(1).join(' · ').trim()
  if (grade) {
    const escaped = grade.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    titlePart = titlePart.replace(new RegExp(`^${escaped}(?:级|-Tier)\\s*`, 'i'), '').trim()
  }
  return { title: titlePart || full, percentile, full }
}

function renderMachineTokenUsage(snap) {
  const dict = t()
  const usageBox = $('machineTokenUsage')
  const badgeStage = $('machineTokenBadgeStage')
  const main = $('machineTokenMain')
  const tier = $('machineTokenTier')
  const bars = $('machineTokenBars')
  const note = $('machineTokenNote')
  const status = $('machineTokenStatus')
  const gradeScale = $('machineTokenGradeScale')
  if (!main || !tier || !bars || !note || !status || !gradeScale) return
  const setStagePlaceholder = (label) => {
    if (usageBox) usageBox.dataset.grade = 'none'
    if (badgeStage) {
      badgeStage.dataset.grade = 'none'
      badgeStage.setAttribute('aria-label', label)
      replaceContent(badgeStage, element('span', { class: 'rank-badge-placeholder' }, '--'))
    }
  }
  const usage = snap?.telemetry?.machineTokenUsage
  if (!usage) {
    setStagePlaceholder(dict.machineTokenLoading)
    main.textContent = dict.machineTokenLoading
    tier.textContent = ''
    tier.setAttribute('aria-label', '')
    gradeScale.textContent = ''
    bars.textContent = ''
    note.textContent = ''
    status.textContent = ''
    return
  }
  if (usage.status === 'error') {
    setStagePlaceholder(dict.machineTokenError)
    main.textContent = dict.machineTokenError
    tier.textContent = ''
    tier.setAttribute('aria-label', '')
    gradeScale.textContent = ''
    bars.textContent = ''
    note.textContent = ''
    status.textContent = ''
    return
  }
  if (usage.status === 'empty') {
    setStagePlaceholder(dict.machineTokenEmpty)
    main.textContent = dict.machineTokenEmpty
    tier.textContent = ''
    tier.setAttribute('aria-label', '')
    gradeScale.textContent = ''
    bars.textContent = ''
    note.textContent = usage.note?.[currentLang] || dict.machineTokenNote
    status.textContent = ''
    return
  }
  const monthly = Number(usage.monthlyTokens || 0)
  const value = currentLang === 'zh'
    ? monthly < 1e8 ? `${(monthly / 1e4).toFixed(1)} 万/月` : `${(monthly / 1e8).toFixed(1)} 亿/月`
    : monthly >= 1e9 ? `${(monthly / 1e9).toFixed(1)}B/mo` : `${(monthly / 1e6).toFixed(1)}M/mo`
  const peak = Number(usage.peakDailyTokens || 0)
  const peakDate = usage.peakDailyDate ? String(usage.peakDailyDate) : ''
  let peakText = ''
  if (peak > 0) {
    peakText = currentLang === 'zh'
      ? peak < 1e7 ? `高峰 ${(peak / 1e4).toFixed(0)} 万/天` : `高峰 ${(peak / 1e8).toFixed(1)} 亿/天`
      : peak < 1e8 ? `Peak ${(peak / 1e6).toFixed(0)}M/d` : `Peak ${(peak / 1e9).toFixed(2)}B/d`
  }
  const grade = String(usage.grade || '')
  const rawTier = usage.tier?.[currentLang] || ''
  const parsedTier = parseMachineTokenTier(rawTier, grade)
  const activeGrade = RANK_BRUSH_LAYOUTS[grade] ? grade : 'none'
  if (usageBox) usageBox.dataset.grade = activeGrade
  if (badgeStage) {
    badgeStage.dataset.grade = activeGrade
    badgeStage.setAttribute('aria-label', rawTier ? `${grade} · ${rawTier}` : grade)
    const brushSvg = buildRankBrushSvg(grade)
    replaceContent(badgeStage, brushSvg || element('span', { class: 'rank-badge-placeholder' }, grade || '--'))
  }
  tier.setAttribute('aria-label', parsedTier.full)
  replaceContent(tier,
    element('span', { class: 'rank-title' }, parsedTier.title),
    parsedTier.percentile ? element('span', { class: 'rank-pct' }, parsedTier.percentile) : '',
  )
  replaceContent(main,
    element('span', { class: 'machine-token-monthly' }, value),
    peakText ? element('span', { class: 'machine-token-peak', title: peakDate ? `Peak date ${peakDate}` : '' }, peakText) : '',
  )
  const thresholds = currentLang === 'zh'
    ? { SSS: '≥300亿/月', SS: '80–300亿/月', S: '15–80亿/月', A: '3–15亿/月', B: '0.5–3亿/月', C: '<0.5亿/月' }
    : { SSS: '≥30B/mo', SS: '8B–30B/mo', S: '1.5B–8B/mo', A: '300M–1.5B/mo', B: '50M–300M/mo', C: '<50M/mo' }
  replaceContent(gradeScale, ...(Array.isArray(usage.gradeScale) ? usage.gradeScale : ['SSS', 'SS', 'S', 'A', 'B', 'C']).map((g) =>
    element('span', { class: `machine-token-grade${g === grade ? ' is-active' : ''}`, title: `${g}: ${thresholds[g] || ''}` }, g)))
  const total = Math.max(1, Number(usage.totalTokens || 0))
  const names = dict.machineTokenEngineNames || {}
  replaceContent(bars, ...(Array.isArray(usage.engines) ? usage.engines : []).filter((e) => Number(e.totalTokens) > 0).map((e) => {
    const pct = Math.max(1, Math.round(Number(e.totalTokens) / total * 100))
    return element('span', { class: 'machine-token-bar', title: `${names[e.id] || e.id} ${pct}%` },
      element('i', { style: `width:${pct}%` }), element('b', {}, `${names[e.id] || e.id} ${pct}%`))
  }))
  status.textContent = usage.partial ? dict.machineTokenPartial : `${dict.machineTokenDays(Number(usage.activeSpanDays || 0).toFixed(1))} · ${dict.machineTokenTotal(Number(usage.totalTokens || 0).toLocaleString())}`
  const rawNote = `${usage.note?.[currentLang] || dict.machineTokenNote}${usage.samplePeriodShort ? ` · ${dict.machineTokenShortSample}` : ''}`
  note.textContent = rawNote.replace(/\bglobal AI devs\b/g, 'global\u00a0AI\u00a0devs')
}

function renderHeroPod(snap) {
  const dict = t()
  renderMachineTokenUsage(snap)
  const opt = snap.telemetry?.optimizer
  const us = snap.telemetry?.usageStats
  const trend = snap.telemetry?.trend
  const m = opt?.metrics || {}

  const levEl = $('heroLeverageVal')
  const workSubEl = $('heroWorktimeSub')
  if (levEl && workSubEl) {
    if (us && (Number(us.agentTimeMs) > 0 || Number(us.totalAgentsSpawned) > 0)) {
      const ratio = typeof us.parallelRatio === 'number' && us.parallelRatio > 0 ? us.parallelRatio.toFixed(1) : ''
      replaceContent(levEl, ratio ? [ratio, element('small', {}, '×')] : '--')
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
    replaceContent(scoreEl, String(score), element('small', {}, '/100'))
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
    const tip = us ? dict.heroScaleTip(us.sinceText || '--', hHours, aHours, ratioStr, spawnedStr, prsStr) : null

    if (currentSkin === 'carbon') {
      const humanTicks = agentMs > 0 ? Math.max(1, Math.min(20, Math.round(share * 24))) : 4
      const ticks = Array.from({ length: 24 }, (_, idx) => {
        const cls = idx < humanTicks ? 'is-human' : 'is-ai'
        return element('i', { class: `gold-tick ${cls}` })
      })
      replaceContent(scaleWrap, element('div', { class: 'gold-ruler', title: tip }, ticks))
    } else {
      const knobPct = Math.round(share * 100)
      replaceContent(scaleWrap, element('div', { class: 'pearl-track', title: tip },
        element('div', { class: 'pearl-knob', style: `left:${knobPct}%` }),
      ))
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

function isManualPerItemAction(action) {
  const act = String(action || '')
  return act.startsWith('rerun_automation:') || act.startsWith('open_clean_tab:') || act.startsWith('stop_external_worker:') ||
    act.startsWith('move_automation_runs_in:') || act.startsWith('move_group_automations:')
}

function isBatchAutoFixable(f) {
  return Boolean(f && f.fixable && f.fixAction && !isManualPerItemAction(f.fixAction))
}

function isCodexManagedMcpFinding(f) {
  const act = String(f?.fixAction || '')
  return /^codex-mcp-open-[A-Za-z0-9_-]+$/.test(String(f?.id || '')) && act.startsWith('tighten_codex_global_mcp:') &&
    f.id === `codex-mcp-open-${act.split(':')[1]}`
}

function isDismissibleFinding(f) {
  if (isCodexManagedMcpFinding(f)) return true
  return Boolean(f && f.id && f.id !== 'work-tab-scan-incomplete' && (!f.fixable || isManualPerItemAction(f.fixAction)))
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

function isGroupBloatFreezeRisk(g) {
  return Boolean(g && g.items.length === 1 && g.lead?.groupBloat && g.lead?.freezeCheck?.state === 'unsafe')
}

function triageFindings(snap) {
  const groups = groupFindings(snap.findings)
  const autoItems = []
  const you = []
  const later = []
  const freezeRooms = []
  let freezeInsertAt = -1
  for (const g of groups) {
    if (g.autoBatchable) {
      for (const f of g.items) {
        autoItems.push({
          kind: 'fix',
          label: f.summary || f.title,
          action: f.fixAction,
          ...(f.hint ? { hint: f.hint } : {}),
          ...(isCodexManagedMcpFinding(f) ? { muteId: f.id, muteName: String(f.fixAction).split(':')[1] } : {}),
        })
      }
    } else if (isGroupBloatFreezeRisk(g)) {
      if (freezeInsertAt < 0) freezeInsertAt = you.length
      freezeRooms.push(g)
    } else if (g.severity === 'error') {
      you.push(g)
    } else {
      later.push(g)
    }
  }
  if (freezeRooms.length) {
    freezeRooms.sort((a, b) => {
      const sevDiff = (a.severity === 'error' ? 0 : 1) - (b.severity === 'error' ? 0 : 1)
      if (sevDiff !== 0) return sevDiff
      return (Number(b.lead?.metric?.currentKb) || 0) - (Number(a.lead?.metric?.currentKb) || 0)
    })
    const deck = {
      kind: 'groupBloatDeck',
      key: 'group-chat-bloat-freeze-deck',
      severity: freezeRooms.some((r) => r.severity === 'error') ? 'error' : 'warning',
      items: freezeRooms.flatMap((r) => r.items),
      rooms: freezeRooms,
      lead: freezeRooms[0].lead,
    }
    you.splice(freezeInsertAt >= 0 ? freezeInsertAt : you.length, 0, deck)
  }
  for (const a of snap.telemetry?.optimizer?.autoActions || []) {
    if (a.action === 'run_workspace_cleanup:auto') continue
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

function renderFixButton(f) {
  const dict = t()
  const actionKey = f.fixAction || ''
  if (!f.fixable || !actionKey) return ''
  const isFixing = fixingActions.has(actionKey)
  const failMsg = failedFixMessages.get(actionKey)
  const label = isFixing ? dict.fixing : failMsg ? dict.retryFix : f.fixLabel || dict.fixDefault
  return element('button', { type: 'button', class: 'btn btn-primary', 'data-fix': actionKey, disabled: isFixing }, label)
}

function renderConsultActions(f, snap) {
  const dict = t()
  const isConsultingThis = consultingFindings.has(f.id)
  const consultFailMsg = failedConsultMessages.get(f.id) || ''
  const consulted = getConsultedRecord(snap, f.id)
  const isConfirmingReconsult = confirmReconsultFindingId === f.id
  let actionNodes = ''
  let confirmNodes = ''
  if (isConsultingThis) {
    actionNodes = element('button', { type: 'button', class: 'btn btn-ghost', 'data-consult-finding': f.id, disabled: true },
      dict.consultFindingBusy,
    )
  } else if (consulted) {
    const hhmm = formatClockHHMM(consulted.dispatchedAt)
    const botName = consulted.targetBot || 'bot'
    const badgeText = hhmm ? dict.consultDispatched(botName, hhmm) : dict.consultDispatchedNoTime(botName)
    const isOpeningThis = Boolean(consulted.chatId) && openingConsultChatId === consulted.chatId
    const openBtnNodes = consulted.chatId
      ? element('button', {
        type: 'button',
        class: 'btn',
        'data-open-consult-bot': botName,
        'data-open-consult-chat': consulted.chatId,
        disabled: isOpeningThis,
      },
        isOpeningThis ? dict.openingConsultChatBtn : dict.openConsultChatBtn,
      )
      : ''
    const reconsultArmNodes = isConfirmingReconsult
      ? ''
      : element('button', { type: 'button', class: 'btn btn-ghost', 'data-reconsult-arm': f.id }, dict.reconsultBtn)
    actionNodes = [
      element('span', { class: 'consult-dispatched-badge', title: consulted.subject || badgeText }, badgeText),
      openBtnNodes,
      reconsultArmNodes,
    ]
    if (isConfirmingReconsult) {
      confirmNodes = element('div', { class: 'finding-reconsult-confirm' },
        element('p', {}, dict.reconsultConfirmMsg(botName)),
        element('div', { class: 'opt-tune-actions' },
          element('button', { type: 'button', class: 'btn btn-warn-confirm', 'data-reconsult-confirm': f.id },
            dict.reconsultConfirmBtn,
          ),
          element('button', { type: 'button', class: 'btn btn-ghost', 'data-reconsult-cancel': '1' },
            dict.reconsultCancelBtn,
          ),
        ),
      )
    }
  } else {
    const consultLabel = consultFailMsg ? dict.retryConsult : dict.consultFinding
    actionNodes = element('button', { type: 'button', class: 'btn btn-ghost', 'data-consult-finding': f.id }, consultLabel)
  }
  return { actionNodes, confirmNodes, consultFailMsg }
}

function renderAutoTier(tri, dismissedCount) {
  const dict = t()
  if (!tri.autoItems.length) return ''
  const lines = summarizeAutoItems(tri.autoItems, dict)
  const headline = lines.slice(0, 2).join(' + ') + (lines.length > 2 ? ` (+${lines.length - 2})` : '')
  const revertedNote = tri.autoItems.map((a) => (a.kind === 'fix' && typeof a.hint === 'string' ? a.hint : '')).find(Boolean) || ''
  const muteRows = tri.autoItems.filter((a) => a.kind === 'fix' && typeof a.muteId === 'string')
  const busy = fixingAll || Boolean(optimizingAction) || fixingActions.size > 0
  const btnText = busy
    ? dict.fixAllBusy
    : currentSkin === 'carbon'
      ? dict.healBtnCarbon(tri.autoItems.length)
      : dict.healBtnObsidian(tri.autoItems.length)
  const subNodes =
    dismissedCount > 0
      ? [
        dict.healSubBase || dict.healSub(0),
        ' · ',
        element('button', {
          type: 'button',
          class: 'hud-restore-link',
          'data-restore-dismissed': '1',
          title: dict.restoreTitle,
          disabled: dismissBusy,
        },
          dict.ledIgnored(dismissedCount),
          ' ↺',
        ),
      ]
      : dict.healSub(0)
  return element('div', { class: 'heal-strip' },
    element('div', { class: 'heal-copy' },
      element('div', { class: 'heal-title', title: lines.join(' · ') }, headline),
      element('div', { class: 'heal-sub' }, subNodes),
      revertedNote ? element('p', { class: 'heal-note', title: revertedNote }, revertedNote) : '',
      muteRows.length
        ? element('div', { class: 'heal-mute-list' }, muteRows.map((a) =>
          element('button', {
            type: 'button',
            class: 'heal-mute-btn',
            'data-mute-ids': a.muteId,
            title: dict.muteRowLabel(a.muteName),
            disabled: dismissBusy,
          },
            dict.muteForeverBtn,
          ),
        ))
        : '',
    ),
    element('button', { type: 'button', class: 'btn-heal', 'data-fix-all': '1', disabled: busy }, btnText),
  )
}

const GROUP_MOBILE_LIMIT_KB = 4096

function roomMemberNamesOf(f) {
  const gb = f && f.groupBloat
  if (!gb) return []
  if (Array.isArray(gb.memberNames) && gb.memberNames.length) {
    return gb.memberNames.map((n) => String(n || '').trim()).filter(Boolean)
  }
  const seen = new Set()
  const out = []
  for (const m of gb.members || []) {
    const name = String(m?.botName || '').trim()
    if (name && !seen.has(name)) {
      seen.add(name)
      out.push(name)
    }
  }
  return out
}

function buildGroupSwapListText(rooms, { includeSchedules = true } = {}) {
  const isEn = currentLang === 'en'
  const sep = isEn ? ', ' : '、'
  const blocks = []
  for (const item of rooms || []) {
    const f = item?.lead || item
    const gb = f && f.groupBloat
    if (!gb) continue
    const roomTag = gb.threadName ? `${gb.groupName} / ${gb.threadName}` : String(gb.groupName || '')
    const names = roomMemberNamesOf(f)
    const count = names.length || Number(gb.totalMembers) || 0
    const lines = []
    if (isEn) {
      const botWord = count === 1 ? 'bot' : 'bots'
      lines.push(`[${roomTag}] New group (${count} ${botWord}): ${names.join(sep)}`)
    } else {
      lines.push(`【${roomTag}】新建群拉 ${count} 人：${names.join(sep)}`)
    }
    const autos = Array.isArray(gb.automations) ? gb.automations : []
    if (includeSchedules && autos.length) {
      if (isEn) {
        lines.push(autos.length === 1 ? 'Move schedule first (1):' : `Move schedules first (${autos.length}):`)
        for (const a of autos) {
          lines.push(`  · ${a.name} (${a.shortId}) → orca automations edit ${a.id} --runs-in new`)
        }
      } else {
        lines.push(`需先迁定时（${autos.length}）：`)
        for (const a of autos) {
          lines.push(`  · ${a.name}（${a.shortId}）→ orca automations edit ${a.id} --runs-in new`)
        }
      }
    }
    blocks.push(lines.join('\n'))
  }
  return blocks.join('\n')
}

function collectRoomAutomations(rooms) {
  const seen = new Set()
  const out = []
  for (const r of rooms || []) {
    const f = r?.lead || r
    for (const a of f?.groupBloat?.automations || []) {
      const id = String(a?.id || '').trim()
      if (!id || seen.has(id)) continue
      seen.add(id)
      out.push(a)
    }
  }
  return out
}

function buildMoveAutomationsAction(autos) {
  if (!autos || !autos.length) return ''
  if (autos.length === 1) return `move_automation_runs_in:${autos[0].id}`
  return `move_group_automations:${autos.map((a) => a.id).join(',')}`
}

function groupRoomRowSummaryText(f, dict) {
  const gb = f && f.groupBloat
  if (!gb) return ''
  const autos = Array.isArray(gb.automations) ? gb.automations : []
  if (autos.length) return dict.groupBloatRowNeedMove(autos.length)
  const flagged = Number(gb.flaggedCount) || (Array.isArray(gb.members) ? gb.members.length : 0)
  if (f.freezeCheck?.state === 'safe') return dict.groupBloatRowSafe(flagged)
  if (Number(gb.errorCount) > 0 || f.severity === 'error') return dict.groupBloatRowReadyErr(flagged)
  return dict.groupBloatRowReadyWarn(flagged)
}

function renderGroupBloatScreenBar(f) {
  const dict = t()
  const gb = f && f.groupBloat
  if (!gb) return ''
  const cur = Number(gb.firstKb)
  const proj = Number(gb.projectedKb)
  if (!(cur > 0 && proj > 0)) return ''
  const state = f.freezeCheck?.state || 'unknown'
  const isUnsafe = state === 'unsafe'
  let badgeText = ''
  if (isUnsafe) {
    if (gb.existingOverflow) badgeText = dict.groupBloatScreenAlreadyOver
    else if (proj >= GROUP_MOBILE_LIMIT_KB) badgeText = dict.groupBloatScreenOver((proj / GROUP_MOBILE_LIMIT_KB).toFixed(1))
    else badgeText = dict.groupBloatScreenNear
  } else if (state === 'safe') {
    badgeText = dict.groupBloatScreenSafe
  }
  return element('div', { class: `gb-screen-strip${isUnsafe ? ' is-unsafe' : ' is-safe'}` },
    element('div', { class: 'gb-screen-main' },
      element('span', { class: 'gb-screen-lbl' }, dict.groupBloatScreenLabel),
      element('span', { class: 'gb-screen-val' },
        element('span', { class: 'gb-screen-from' }, fmtGroupKb(cur)),
        element('span', { class: 'gb-screen-arrow', 'aria-hidden': 'true' }, '→'),
        element('strong', { class: 'gb-screen-to' }, fmtGroupKb(proj)),
      ),
    ),
    badgeText ? element('span', { class: 'gb-screen-badge' }, badgeText) : '',
  )
}

function renderGroupBloatDetailRoom(g, snap) {
  const dict = t()
  const f = g.lead
  const gb = f && f.groupBloat
  if (!gb || !Array.isArray(gb.members) || !gb.members.length) return ''
  const isErrRoom = Number(gb.errorCount) > 0 || f.severity === 'error'
  const seatPills = [
    Number(gb.errorCount) > 0
      ? element('span', { class: 'gb-seat-pill is-err' }, dict.groupBloatSeatErr(Number(gb.errorCount)))
      : '',
    Number(gb.warningCount) > 0
      ? element('span', { class: 'gb-seat-pill is-warn' }, dict.groupBloatSeatWarn(Number(gb.warningCount)))
      : '',
  ].filter(Boolean)

  const singleSwapText = buildGroupSwapListText([g], { includeSchedules: true })
  const roomHead = element('div', { class: 'gb-detail-head' },
    element('div', { class: 'gb-room-title-group' },
      element('h4', { class: 'gb-room-name' }, gb.groupName || f.title),
      gb.threadName ? element('span', { class: 'gb-thread-tag' }, `/ ${gb.threadName}`) : '',
      seatPills.length ? element('span', { class: 'gb-seat-pills' }, seatPills) : '',
    ),
    element('div', { class: 'gb-detail-head-actions' },
      element('button', {
        type: 'button',
        class: 'btn btn-compact gb-copy-one-btn',
        'data-gb-copy-one': singleSwapText,
        'data-gb-room-name': gb.groupName || '',
        'data-copy-id': `${f.id}:swap-list`,
      }, dict.groupBloatCopyOneSwapBtn),
      renderDismissButton(g),
    ),
  )

  const screenBar = renderGroupBloatScreenBar(f)

  const members = element('ul', { class: 'gb-members group-bloat-members' },
    gb.members.map((mem) => {
      const isErr = mem.status === 'error'
      const limitKb = isErr ? Number(mem.errKb) : Number(mem.warnKb)
      const pct = Number(mem.blobPct) || 0
      const pctTone = pct >= 50 ? 'is-high' : pct >= 20 ? 'is-mid' : 'is-low'
      const itemsCount = Number(mem.items) || 0
      return element('li', { class: `gb-member-row${isErr ? ' is-err' : ' is-warn'}` },
        element('div', { class: 'gb-mem-ident' },
          element('i', { class: `tri-dot ${isErr ? 'is-err' : 'is-warn'}`, 'aria-hidden': 'true' }),
          element('span', { class: 'gb-mem-name' }, mem.botName),
          mem.agent ? element('span', { class: 'gb-mem-agent mono' }, mem.agent) : '',
        ),
        element('div', { class: 'gb-mem-metrics' },
          element('span', { class: 'gb-mem-size-group' },
            element('span', { class: 'gb-mem-ratio' }, fmtGroupRatio(mem.kb, limitKb)),
            itemsCount > 0 ? element('span', { class: 'gb-mem-items' }, dict.groupBloatItems(itemsCount)) : '',
          ),
          pct > 0
            ? element('span', { class: `gb-mem-pct ${pctTone}` }, dict.groupBloatToolPct(pct))
            : '',
        ),
      )
    }),
  )

  const autos = Array.isArray(gb.automations) ? gb.automations : []
  const scheduleBox = autos.length
    ? element('div', { class: 'gb-schedule-box is-auto-mine' },
      element('div', { class: 'gb-schedule-head' },
        element('i', { class: 'gb-schedule-dot', 'aria-hidden': 'true' }),
        element('span', { class: 'gb-schedule-title' }, dict.groupBloatAutoMineTitle(autos.length)),
      ),
      element('ul', { class: 'gb-schedule-list' },
        autos.map((a) =>
          element('li', { class: 'gb-schedule-item' },
            element('span', { class: 'gb-schedule-name' }, a.name),
            element('code', { class: 'gb-schedule-id mono' }, a.shortId),
          ),
        ),
      ),
      element('p', { class: 'gb-schedule-sub' }, dict.groupBloatAutoMineHint(autos.length)),
    )
    : element('div', { class: 'gb-schedule-box is-zero' },
      element('i', { class: 'gb-schedule-dot', 'aria-hidden': 'true' }),
      element('span', { class: 'gb-schedule-zero-txt' }, dict.groupBloatAutoNone),
    )

  const evidenceFold = f.evidence
    ? element('details', { class: 'finding-evidence-fold gb-evidence-fold' },
      element('summary', {}, dict.evidenceTitle),
      element('p', { class: 'finding-evidence' }, f.evidence),
    )
    : ''

  return element('section', {
    class: `gb-detail-room ${isErrRoom ? 'is-err' : 'is-warn'}`,
    'data-finding-id': f.id || '',
  },
    roomHead,
    screenBar,
    members,
    scheduleBox,
    evidenceFold,
  )
}

function renderGroupBloatHandoffButton(rooms, snap) {
  const dict = t()
  const lead = rooms[0]?.lead
  if (!lead) return ''
  const isConsulting = consultingFindings.has(lead.id)
  const consulted = getConsultedRecord(snap, lead.id)
  if (isConsulting) {
    return element('button', { type: 'button', class: 'btn gb-secondary-btn', disabled: true }, dict.groupBloatHandoffBusyBtn)
  }
  if (consulted && consulted.chatId) {
    const botName = consulted.targetBot || 'bot'
    const isOpening = openingConsultChatId === consulted.chatId
    return element('button', {
      type: 'button',
      class: 'btn gb-secondary-btn',
      'data-open-consult-bot': botName,
      'data-open-consult-chat': consulted.chatId,
      disabled: isOpening,
    }, isOpening ? dict.openingConsultChatBtn : dict.groupBloatHandoffOpenBtn)
  }
  if (consulted) {
    return element('button', {
      type: 'button',
      class: 'btn gb-secondary-btn',
      'data-gb-handoff': lead.id,
      title: consulted.subject || dict.groupBloatHandoffSentBtn,
    }, dict.groupBloatHandoffSentBtn)
  }
  return element('button', {
    type: 'button',
    class: 'btn gb-secondary-btn',
    'data-gb-handoff': lead.id,
  }, dict.groupBloatHandoffBtn)
}

function renderGroupBloatSmartCard(rooms, snap, { key, isUnsafeDeck = true } = {}) {
  const dict = t()
  if (!rooms || !rooms.length) return ''
  const cardKey = key || rooms[0].key || 'group-chat-bloat-freeze-deck'
  const isOpen = openMoreKeys.has(cardKey)
  const allIds = rooms.flatMap((r) => r.items.filter(isDismissibleFinding).map((f) => f.id))
  const allAutos = collectRoomAutomations(rooms)
  const hasSchedules = allAutos.length > 0
  const moveAction = buildMoveAutomationsAction(allAutos)
  const cleanSwapText = buildGroupSwapListText(rooms, { includeSchedules: false })
  const currentSwapText = buildGroupSwapListText(rooms, { includeSchedules: true })
  const isMoving = gbSmartBusy || (moveAction && fixingActions.has(moveAction))

  const head = element('div', { class: 'gb-head' },
    element('h3', { class: 'tri-title gb-title' }, dict.groupBloatDeckTitle(rooms.length)),
    element('div', { class: 'gb-head-right' },
      allIds.length
        ? element('button', {
          type: 'button',
          class: 'btn btn-ghost gb-dismiss-btn',
          'data-dismiss-ids': allIds.join(','),
          disabled: dismissBusy,
        }, rooms.length > 1 ? dict.dismissAllBtn : dict.dismissBtn)
        : '',
    ),
  )

  const subtitleText = isUnsafeDeck
    ? dict.groupBloatSubtitle
    : (rooms[0].lead?.hint || dict.groupBloatSubtitle)
  const subtitle = element('p', { class: 'gb-subtitle' }, subtitleText)

  const summaryList = element('ul', { class: 'gb-summary-list' },
    rooms.map((r) => {
      const f = r.lead
      const gb = f.groupBloat
      const isErr = Number(gb.errorCount) > 0 || f.severity === 'error'
      const hasAuto = Array.isArray(gb.automations) && gb.automations.length > 0
      const label = gb.threadName ? `${gb.groupName} / ${gb.threadName}` : gb.groupName
      return element('li', { class: `gb-summary-row${isErr ? ' is-err' : ' is-warn'}` },
        element('button', {
          type: 'button',
          class: 'gb-summary-btn',
          'data-gb-toggle-details': cardKey,
          'aria-expanded': isOpen ? 'true' : 'false',
        },
          element('span', { class: 'gb-summary-left' },
            element('i', { class: `tri-dot ${isErr ? 'is-err' : 'is-warn'}`, 'aria-hidden': 'true' }),
            element('span', { class: 'gb-summary-name' }, label),
          ),
          element('span', { class: `gb-summary-status${hasAuto ? ' is-mine' : ' is-ready'}` },
            groupRoomRowSummaryText(f, dict),
          ),
        ),
      )
    }),
  )

  const primaryBtn = hasSchedules
    ? element('button', {
      type: 'button',
      class: 'btn btn-primary gb-primary-btn',
      'data-gb-move-copy': moveAction,
      'data-gb-swap-text': cleanSwapText,
      'data-gb-auto-count': String(allAutos.length),
      disabled: isMoving,
    }, isMoving ? dict.groupBloatSmartMovingBtn : dict.groupBloatSmartMoveCopyBtn)
    : element('button', {
      type: 'button',
      class: 'btn btn-primary gb-primary-btn',
      'data-gb-copy-swap': cleanSwapText,
      'data-gb-deck-copy': '1',
    }, dict.groupBloatCopySwapBtn)

  const secondaryBtn = hasSchedules
    ? element('button', {
      type: 'button',
      class: 'btn gb-secondary-btn',
      'data-gb-copy-swap': currentSwapText,
      'data-gb-deck-copy': '1',
    }, dict.groupBloatCopySwapBtn)
    : renderGroupBloatHandoffButton(rooms, snap)

  const detailsBtn = element('button', {
    type: 'button',
    class: 'tri-more-btn is-gb-more',
    'data-gb-toggle-details': cardKey,
    'aria-expanded': isOpen ? 'true' : 'false',
  }, isOpen ? dict.groupBloatDetailsCollapse : dict.groupBloatDetailsToggle)

  const actionBar = element('div', { class: 'gb-action-bar' },
    primaryBtn,
    element('div', { class: 'gb-action-subrow' },
      secondaryBtn,
      detailsBtn,
    ),
  )

  const feedbackNode = gbSmartFeedback && gbSmartFeedback.key === cardKey && gbSmartFeedback.text
    ? element('p', { class: `gb-inline-feedback is-${gbSmartFeedback.tone || 'ok'}`, role: 'status' }, gbSmartFeedback.text)
    : ''

  const drawer = element('details', {
    class: 'gb-details-drawer',
    'data-more-key': cardKey,
    open: isOpen,
  },
    element('summary', { class: 'sr-only' }, dict.groupBloatDetailsToggle),
    element('div', { class: 'gb-detail-rooms' },
      rooms.map((r) => renderGroupBloatDetailRoom(r, snap)),
    ),
  )

  const hasErr = rooms.some((r) => r.severity === 'error' || Number(r.lead?.groupBloat?.errorCount) > 0)
  return element('article', {
    class: `tri-card is-you gb-deck${hasErr ? '' : ' is-warn-deck'}${isUnsafeDeck ? '' : ' is-later-deck'}`,
    'data-dim': rooms[0].lead?.dimension || 'home_chat_bloat',
    'data-gb-state': hasSchedules ? 'move-first' : 'ready-to-swap',
  },
    head,
    subtitle,
    summaryList,
    actionBar,
    feedbackNode,
    drawer,
  )
}

function renderGroupBloatFreezeDeck(deck, snap) {
  return renderGroupBloatSmartCard(deck.rooms || [], snap, { key: deck.key, isUnsafeDeck: true })
}

function renderRows(g, maxRows) {
  const dict = t()
  const rows = g.items.slice(0, maxRows)
  const rest = g.items.length - rows.length
  return element('ul', { class: 'tri-rows' },
    rows.map((f) => {
      const isErr = f.severity === 'error'
      const m = f.metric
      const size = m && Number(m.currentKb) > 0 && Number(m.limitKb) > 0 ? dict.rowLimit(fmtKb(m.currentKb), fmtKb(m.limitKb)) : ''
      return element('li', { class: 'tri-row' },
        element('i', { class: `tri-dot ${isErr ? 'is-err' : 'is-warn'}`, 'aria-hidden': 'true' }),
        element('span', { class: 'tri-row-text' }, f.summary || f.title),
        size ? element('span', { class: 'tri-row-size' }, size) : '',
      )
    }),
    rest > 0 ? element('li', { class: 'tri-row' }, element('span', { class: 'tri-row-text' }, dict.moreRows(rest))) : '',
  )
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

function hasFrontHandoffButtons(g) {
  return g.items.length === 1 && String(g.lead?.fixAction || '').startsWith('open_clean_tab:')
}

function compactCopyLabel(rawLabel) {
  const full = String(rawLabel || '').trim()
  if (!full) return ''
  // Keep compact button copy inside 380px action row while preserving full label in title
  if (/^复制交接提示\s*[（(]HANDOFF\.md[）)]$/i.test(full)) return '复制交接提示'
  if (/^Copy\s+HANDOFF(?:\.md)?\s+Prompt$/i.test(full)) return 'Copy Handoff'
  return full
}

function renderCopyButtons(g, compact = false) {
  const dict = t()
  return copyCommandsOf(g).map((cmd) => {
    const fullLabel = cmd.label || dict.cmdCopied
    const text = compact ? compactCopyLabel(fullLabel) : fullLabel
    const attrs = { type: 'button', class: 'btn', 'data-copy-cmd': cmd.text }
    if (cmd.id) attrs['data-copy-id'] = cmd.id
    if (fullLabel) attrs.title = fullLabel
    return element('button', attrs, text)
  })
}

function renderFixFailHint(f) {
  const actionKey = f?.fixAction || ''
  if (!actionKey) return ''
  const failMsg = failedFixMessages.get(actionKey)
  if (!failMsg) return ''
  return element('span', { class: 'finding-fail-hint' }, t().fixFailedHint(failMsg))
}

function renderQuickHandoffActions(g, isOpen, moreLabel) {
  if (!hasFrontHandoffButtons(g)) return ''
  const combined = [renderFixButton(g.lead), ...renderCopyButtons(g, true)].filter(Boolean)
  if (!combined.length) return ''
  const moreToggle = moreLabel
    ? element('button', {
      type: 'button',
      class: 'tri-more-btn',
      'data-toggle-more': g.key,
      'aria-expanded': isOpen ? 'true' : 'false',
    }, `${moreLabel} ${isOpen ? '▴' : '▾'}`)
    : ''
  return element('div', { class: 'tri-action-row' },
    element('div', { class: 'tri-quick-actions' }, combined),
    moreToggle,
  )
}

function renderDetails(g, snap, label, openByDefault, hasInlineTrigger = false) {
  const dict = t()
  const steps = mergeGroupSteps(g.items)
  const issueDraft = g.items.map((f) => f.issueDraft).find((d) => d && d.title && d.body)
  const consult = renderConsultActions(g.lead, snap)
  const failHint = consult.consultFailMsg
    ? element('span', { class: 'finding-fail-hint' }, dict.lastConsultFailed(consult.consultFailMsg))
    : ''
  const hasFrontCopyButtons = hasFrontHandoffButtons(g) || Boolean(g.lead?.groupBloat)
  const buttons = [
    hasFrontCopyButtons ? [] : renderCopyButtons(g),
    steps.length > 1 ? element('button', { type: 'button', class: 'btn', 'data-copy-steps': g.key }, dict.copySteps) : '',
    issueDraft ? element('button', { type: 'button', class: 'btn', 'data-copy-issue': g.key }, dict.copyIssue) : '',
    consult.actionNodes,
  ].filter(Boolean)
  return element('details', {
    class: `tri-more${hasInlineTrigger ? ' has-inline-trigger' : ''}`,
    'data-more-key': g.key,
    open: openByDefault,
  },
    element('summary', {}, hasInlineTrigger ? label : `${label} ▾`),
    steps.length ? element('ol', { class: 'tri-steps' }, steps.map((s) => element('li', {}, s))) : '',
    element('details', { class: 'finding-evidence-fold' },
      element('summary', {}, dict.evidenceTitle),
      g.items.map((f) => element('p', { class: 'finding-evidence' }, f.evidence)),
    ),
    failHint,
    element('div', { class: 'finding-actions' }, buttons),
    consult.confirmNodes,
  )
}

function groupTitleOf(g) {
  const dict = t()
  if (g.items.length > 1) return `${g.lead.groupTitle || g.lead.title} · ${dict.groupCount(g.items.length)}`
  return g.lead.title
}

function renderDismissButton(g) {
  const dict = t()
  const ids = g.items.filter(isDismissibleFinding).map((f) => f.id)
  if (!ids.length) return ''
  return element('button', { type: 'button', class: 'btn btn-ghost', 'data-dismiss-ids': ids.join(','), disabled: dismissBusy },
    isCodexManagedMcpFinding(g.lead) ? dict.muteForeverBtn : dict.dismissBtn,
  )
}

function renderLostReply(g) {
  const dict = t()
  const lost = g.lead && g.lead.lostReply
  if (!lost || !lost.latest) return ''
  const kb = Number(lost.latest.excerptKb)
  if (!Number.isFinite(kb)) return ''
  const bot = String(lost.latest.botName || g.lead.botName || '')
  const count = Number(lost.missingReplyCount || 1)
  return element('p', { class: 'tri-hint' }, dict.lostReplyLine(bot, count, kb.toFixed(1)))
}

function renderYouCard(g, snap) {
  if (g.kind === 'groupBloatDeck') {
    return renderGroupBloatFreezeDeck(g, snap)
  }
  if (g.items.length === 1 && g.lead?.groupBloat) {
    return renderGroupBloatSmartCard([g], snap, { key: g.key, isUnsafeDeck: g.lead?.freezeCheck?.state === 'unsafe' })
  }
  const dict = t()
  const isOpen = openMoreKeys.has(g.key)
  const m = g.items.length === 1 ? g.lead.metric : null
  const quotaPill =
    m && Number(m.currentKb) > 0 && Number(m.limitKb) > 0
      ? element('div', { class: 'tri-quota-row' },
        element('span', { class: 'tri-quota-pill' }, dict.rowLimit(fmtKb(m.currentKb), fmtKb(m.limitKb))),
      )
      : ''
  const frontHandoff = hasFrontHandoffButtons(g)
  return element('article', { class: 'tri-card is-you', 'data-dim': g.lead.dimension || '' },
    element('div', { class: 'tri-card-top' },
      element('h3', { class: 'tri-title' }, groupTitleOf(g)),
      renderDismissButton(g),
    ),
    quotaPill,
    g.lead.hint ? element('p', { class: 'tri-hint' }, g.lead.hint) : '',
    frontHandoff ? renderQuickHandoffActions(g, isOpen, dict.more) : '',
    renderFixFailHint(g.lead),
    g.items.length === 1 ? renderLostReply(g) : '',
    g.items.length > 1 ? renderRows(g, 4) : '',
    renderDetails(g, snap, dict.more, isOpen, frontHandoff),
  )
}

function renderLaterTier(tri, snap) {
  const dict = t()
  if (!tri.later.length) return ''
  const laterItemCount = tri.later.reduce((sum, g) => sum + g.items.length, 0)
  const defaultOpen = !tri.you.length && !tri.autoItems.length
  const tierOpen = laterTierUserPref !== null ? laterTierUserPref : defaultOpen
  lastRenderedLaterOpen = tierOpen
  const allDismissIds = tri.later.flatMap((g) => g.items.filter(isDismissibleFinding).map((f) => f.id))
  const dismissAllNodes =
    allDismissIds.length > 1
      ? element('button', {
        type: 'button',
        class: 'btn-link tier-dismiss-all',
        'data-dismiss-ids': allDismissIds.join(','),
        disabled: dismissBusy,
      },
        dict.dismissAllBtn,
      )
      : ''
  const items = tri.later
    .map((g) => {
      if (g.items.length === 1 && g.lead?.groupBloat) {
        return element('div', { class: 'tri-later-item is-gb-later', 'data-dim': g.lead.dimension || '' },
          renderGroupBloatSmartCard([g], snap, { key: g.key, isUnsafeDeck: false }),
        )
      }
      const isOpen = openMoreKeys.has(g.key)
      const oneLine = g.lead.hint || g.lead.summary || ''
      const frontHandoff = hasFrontHandoffButtons(g)
      const fixNodes = !frontHandoff && g.items.length === 1 && g.lead.fixable && g.lead.fixAction ? renderFixButton(g.lead) : ''
      return element('div', { class: 'tri-later-item', 'data-dim': g.lead.dimension || '' },
        element('div', { class: 'tri-later-head' },
          element('span', { class: 'tri-later-title' }, groupTitleOf(g)),
          element('span', { class: 'tri-later-actions' }, fixNodes, renderDismissButton(g)),
        ),
        oneLine ? element('p', { class: 'tri-hint is-muted' }, oneLine) : '',
        frontHandoff ? renderQuickHandoffActions(g, isOpen, dict.more) : '',
        renderFixFailHint(g.lead),
        g.items.length === 1 ? renderLostReply(g) : '',
        g.items.length > 1 ? renderRows(g, 4) : '',
        renderDetails(g, snap, dict.more, isOpen, frontHandoff),
      )
    })
  return element('details', { class: 'tier-later', open: tierOpen },
    element('summary', { class: 'tier-later-summary' },
      element('span', {}, dict.tierLater(laterItemCount)),
      dismissAllNodes,
    ),
    element('div', { class: 'tier-later-body' }, items),
  )
}

function renderDismissedFooter(count) {
  const dict = t()
  if (!count) return ''
  return element('div', { class: 'dismissed-bar' },
    element('span', {}, dict.dismissedBar(count)),
    element('button', { type: 'button', class: 'btn-link', 'data-restore-dismissed': '1', disabled: dismissBusy },
      dict.restoreDismissedBtn,
    ),
  )
}

function renderFindings(snap) {
  const dict = t()
  const listEl = $('findingsBody')
  if (!listEl) return
  const batchBar = $('batchOptimizeBar')
  const bentoGrid = $('maintenanceBentoGrid')
  const dismissedCount = Number(snap.dismissedCount) || 0
  const tri = triageFindings(snap)
  // Avoid duplicate legacy "一键自愈 N 项 ✦" strips inside the 7-Dim Details drawer:
  // primary self-heal lives in the Smart Triage hero hub; keep the legacy strip strictly
  // when Codex-managed MCP items require dedicated per-server permanent-mute controls.
  const hasCodexMcp = tri.autoItems.some((item) => item && item.kind === 'fix' && typeof item.muteId === 'string')
  const autoNode = hasCodexMcp ? renderAutoTier(tri, dismissedCount) : ''
  const hasBatch = Boolean(autoNode)

  if (batchBar) {
    batchBar.hidden = !hasBatch
    if (hasBatch) replaceContent(batchBar, autoNode)
    else batchBar.replaceChildren()
  }
  if (bentoGrid) {
    bentoGrid.dataset.paired = hasBatch ? 'true' : 'false'
  }
  if (typeof renderAutoSlim === 'function') {
    renderAutoSlim(snap)
  }

  // When legacy batch strip is hidden, keep auto-fixable findings visible individually in 7-Dim Details
  // so engineers can still inspect evidence or run targeted single-item fixes without duplicate batch counters.
  const rawAutoFindings = !hasCodexMcp
    ? groupFindings((snap.findings || []).filter((f) => f && isBatchAutoFixable(f)))
    : []
  const detailsLater = rawAutoFindings.length ? [...rawAutoFindings, ...tri.later] : tri.later
  const detailsTri = rawAutoFindings.length ? { ...tri, later: detailsLater } : tri

  if (!tri.autoItems.length && !tri.you.length && !detailsLater.length) {
    const partial = snap.dimensions?.find((d) => d.homeChatScan === 'incomplete')
    if (partial) {
      replaceContent(listEl, element('p', { class: 'empty-note' }, partial.summary), renderDismissedFooter(dismissedCount))
      return
    }
    const restoreBtn =
      dismissedCount > 0
        ? element('button', { type: 'button', class: 'btn-link', 'data-restore-dismissed': '1', disabled: dismissBusy },
          `${dict.dismissedBar(dismissedCount)} · ${dict.restoreDismissedBtn}`,
        )
        : ''
    replaceContent(listEl, element('div', { class: 'nominal-ribbon' },
      element('span', {}, element('strong', {}, '✦'), ' ', dict.nominalLine),
      restoreBtn,
    ))
    return
  }

  const youNodes = tri.you.length ? element('div', { class: 'tier-you' }, tri.you.map((g) => renderYouCard(g, snap))) : ''
  const showSeparateFooter = !hasBatch && dismissedCount > 0
  replaceContent(listEl,
    batchBar ? '' : autoNode,
    youNodes,
    renderLaterTier(detailsTri, snap),
    showSeparateFooter ? renderDismissedFooter(dismissedCount) : '',
  )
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
      replaceContent(cnPromo,
        element('div', { class: 'cn-promo-title' }, dict.cnPromoTitle),
        element('div', { class: 'cn-promo-desc' }, dict.cnPromoDesc),
        element('div', { class: 'cn-promo-actions' },
          element('button', { type: 'button', class: 'btn btn-primary', 'data-cn-action': 'brew' },
            dict.cnCopyBrew,
          ),
          element('button', { type: 'button', class: 'btn', 'data-cn-action': 'repo' }, dict.cnOpenRepo),
        ),
      )
    } else {
      cnPromo.hidden = true
      cnPromo.replaceChildren()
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
      replaceContent(memWrap, element('p', { class: 'empty-inline' }, dict.memEmpty))
    } else {
      const capNodes = element('div', { class: 'mem-cap-row mono' },
        buckets.map((b) => {
          const shortName = dict.memShortLabels[b.kind] || b.label
          const dotColor = memColorFor(b.kind, currentSkin)
          return element('span', { class: 'mem-cap-item' },
            element('i', { class: 'mem-cap-dot', style: `background:${dotColor}`, 'aria-hidden': 'true' }),
            `${shortName} ${Number(b.gb || 0).toFixed(1)}G`,
          )
        }),
      )

      if (currentSkin === 'carbon') {
        const totalTicks = 36
        const tickColors = []
        for (const b of buckets) {
          const count = Math.max(1, Math.round((Number(b.share) || 0) * totalTicks))
          let bg = '#23211d'
          let h = 4
          if (b.kind === 'kernelWiredAndCompressed' || b.kind === 'kernel') { bg = '#5c5850'; h = 5 }
          else if (b.kind === 'localModelRuntime' || b.kind === 'model') { bg = 'linear-gradient(180deg,#ece4d6,#b5ab98)'; h = 10 }
          else if (b.kind === 'agentAndMCPStack' || b.kind === 'agent') { bg = 'linear-gradient(180deg,#fcebc0,#d9a74f 60%,#95671c)'; h = 9 }
          else if (b.kind === 'generalApps' || b.kind === 'apps') { bg = 'linear-gradient(180deg,#8d8578,#5b554c)'; h = 7 }
          else if (b.kind === 'containersAndVMs' || b.kind === 'vm') { bg = '#736b5e'; h = 6 }
          for (let i = 0; i < count && tickColors.length < totalTicks; i += 1) {
            tickColors.push({ bg, h, tip: `${b.label} ${Number(b.gb || 0).toFixed(1)} GB (${Math.round((b.share || 0) * 100)}%)` })
          }
        }
        while (tickColors.length < totalTicks) {
          tickColors.push({ bg: '#23211d', h: 4, tip: '' })
        }
        const tickNodes = tickColors
          .map((tk) => element('i', { class: 'gold-mem-tick', style: `height:${tk.h}px;background:${tk.bg}`, title: tk.tip }))
        replaceContent(memWrap,
          element('div', { class: 'gold-mem-ticks', role: 'img', 'aria-label': dict.vitalsTitle }, tickNodes),
          capNodes,
        )
      } else {
        const segmentNodes = buckets
          .map((b) => {
            const pct = Math.max(1, Number(((Number(b.share) || 0) * 100).toFixed(2)))
            const color = MEM_COLORS[b.kind] || 'var(--muted)'
            return element('span', {
              class: 'mem-seg',
              style: `flex:${pct} 0 3px;background:${color}`,
              title: `${b.label} ${Number(b.gb || 0).toFixed(1)} GB (${Math.round((b.share || 0) * 100)}%)`,
            })
          })
        replaceContent(memWrap,
          element('div', { class: 'mem-spectrum', role: 'img', 'aria-label': dict.vitalsTitle }, segmentNodes),
          capNodes,
        )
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
      replaceContent(chartWrap, cpuNum !== null
          ? element('div', { class: 'thermo-fallback' },
            element('div', { class: 'thermo-track' },
              element('div', { class: 'thermo-fill', style: `width:${cpuNum}%` }),
            ),
          )
          : element('p', { class: 'empty-inline' }, dict.noCleanNestCurve))
      return
    }
    const fillPct = Math.min(100, Math.max(4, Math.round(((tNow - 25) / 75) * 100)))
    replaceContent(chartWrap, element('div', { class: 'thermo-fallback' },
      element('div', { class: 'thermo-track' },
        element('div', { class: 'thermo-fill', style: `width:${fillPct}%` }),
      ),
    ))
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

  replaceContent(chartWrap, svgElement('svg', {
    class: 'tele-svg',
    viewBox: `0 0 ${W} ${H}`,
    width: '100%',
    height: H,
    role: 'img',
    'aria-label': dict.vitalsTitle,
  },
    svgElement('defs', {},
      svgElement('linearGradient', { id: gradId, x1: '0', y1: '0', x2: '0', y2: '1' },
        svgElement('stop', { offset: '0%', 'stop-color': strokeColor, 'stop-opacity': '0.24' }),
        svgElement('stop', { offset: '100%', 'stop-color': strokeColor, 'stop-opacity': '0.01' }),
      ),
    ),
    svgElement('line', {
      x1: padL,
      y1: yThresh,
      x2: padL + plotW,
      y2: yThresh,
      stroke: 'var(--warn)',
      'stroke-width': '0.9',
      'stroke-dasharray': '2 2',
      opacity: '0.45',
    }),
    cpuPath ? svgElement('path', {
        d: cpuPath,
        fill: 'none',
        stroke: cpuColor,
        'stroke-width': '1',
        'stroke-dasharray': '2.5 2.5',
        opacity: '0.72',
      }) : '',
    svgElement('path', { d: tempArea, fill: `url(#${gradId})` }),
    svgElement('path', { d: tempPath, fill: 'none', stroke: strokeColor, 'stroke-width': '1.6', 'stroke-linecap': 'round' }),
    svgElement('circle', { cx: lastPt[0], cy: lastPt[1], r: '4.5', fill: strokeColor, opacity: '0.22' }),
    svgElement('circle', { cx: lastPt[0], cy: lastPt[1], r: '2.3', fill: strokeColor }),
  ))
}

function fmtSlimCompactSize(bytes) {
  const n = Math.max(0, Number(bytes) || 0)
  if (n <= 0) return '0G'
  if (n >= 1073741824) return `${(n / 1073741824).toFixed(1)}G`
  if (n >= 1048576) return `${Math.round(n / 1048576)}M`
  return '<1M'
}

function renderAutoSlim(snap, preview = null) {
  const card = $('autoSlimCard')
  if (!card) return
  if (preview) lastAutoSlimPreview = preview
  const snapshotAuto = snap?.vitals?.mac?.autoSlim || snap?.telemetry?.optimizer?.autoSlim
  const mac = lastAutoSlimPreview || (snapshotAuto?.mode === 'inventory' ? null : snapshotAuto)
  const stats = $('autoSlimStats')
  const toggle = $('autoSlimToggle')
  const toggleText = $('autoSlimToggleText')
  const ledger = $('autoSlimLedger')
  const apply = $('autoSlimApply')
  const idleStatus = $('autoSlimIdleStatus')
  const isPaired = $('maintenanceBentoGrid')?.dataset?.paired === 'true'
  const dict = t()
  const lblFree = dict.autoSlimFreeShort
  const lblGreen = dict.autoSlimGreenShort
  const lblYellow = dict.autoSlimYellowShort
  const metricCell = (label, value, extraClass = '', tip = '') =>
    element('div', {
      class: `autoslim-metric${extraClass ? ` ${extraClass}` : ''}`,
      title: tip || `${label} ${value}`,
      'aria-label': tip || `${label} ${value}`,
    },
      element('span', { class: 'autoslim-metric-lbl' }, label),
      element('span', { class: 'autoslim-metric-val mono' }, value),
    )
  if (!mac) {
    card.dataset.state = snap ? 'empty' : 'loading'
    if (toggleText) toggleText.textContent = '--'
    if (stats) replaceContent(stats,
      metricCell(lblFree, '--', '', `${dict.autoSlimFreeLabel}: --`),
      metricCell(lblGreen, '--', '', `${dict.autoSlimGreenLabel}: --`),
      metricCell(lblYellow, '--', '', `${dict.autoSlimYellowLabel}: --`),
    )
    if (ledger) ledger.textContent = dict.autoSlimLedger
    if (apply) {
      apply.hidden = true
      apply.dataset.idle = '1'
      apply.classList.remove('btn-primary')
      apply.classList.add('btn-secondary')
    }
    if (idleStatus) {
      idleStatus.hidden = false
      idleStatus.dataset.mode = 'pending'
      idleStatus.textContent = snap ? dict.autoSlimEmpty : dict.autoSlimLoading
    }
    return
  }
  card.dataset.state = 'ready'
  const enabled = mac.enabled !== false
  if (toggle) toggle.checked = enabled
  if (toggleText) toggleText.textContent = enabled ? dict.autoSlimEnabled : dict.autoSlimPaused
  const free = Number(mac.diskFreeGiB ?? mac.diskFreeBeforeGiB)
  const reclaim = Math.max(0, Number(mac.reclaimableBytes || 0))
  const reclaimGb = reclaim / 1073741824
  const hasReclaim = reclaim > 0
  const warningCount = Number.isFinite(Number(mac.warningCount)) ? Number(mac.warningCount) : (Array.isArray(mac.warnings) ? mac.warnings.length : 0)
  const freeFull = Number.isFinite(free) ? `${free.toFixed(1)} GiB` : '--'
  const freeShort = Number.isFinite(free) ? (free >= 100 ? `${Math.round(free)}G` : `${free.toFixed(1)}G`) : '--'
  const reclaimFull = `${reclaimGb.toFixed(2)} GiB`
  const reclaimCompact = fmtSlimCompactSize(reclaim)
  if (stats) replaceContent(stats,
    metricCell(lblFree, isPaired ? freeShort : freeFull, '', `${dict.autoSlimFreeLabel}: ${freeFull}`),
    metricCell(lblGreen, isPaired ? reclaimCompact : (hasReclaim ? reclaimFull : '0G'), hasReclaim ? 'is-reclaim' : '', `${dict.autoSlimGreenLabel}: ${reclaimFull}`),
    metricCell(lblYellow, String(warningCount), warningCount > 0 ? 'is-warn' : '', `${dict.autoSlimYellowLabel}: ${warningCount}`),
  )
  if (ledger) ledger.textContent = dict.autoSlimLedger
  if (hasReclaim) {
    if (apply) {
      apply.hidden = false
      apply.dataset.idle = '0'
      apply.classList.add('btn-primary')
      apply.classList.remove('btn-secondary')
      if (!apply.disabled) apply.textContent = dict.autoSlimApplyWithSize(reclaimCompact)
    }
    if (idleStatus) {
      idleStatus.hidden = true
      idleStatus.textContent = ''
      delete idleStatus.dataset.mode
    }
  } else {
    if (apply) {
      apply.hidden = true
      apply.dataset.idle = '1'
      apply.classList.remove('btn-primary')
      apply.classList.add('btn-secondary')
    }
    if (idleStatus) {
      idleStatus.hidden = false
      idleStatus.dataset.mode = enabled ? 'active' : 'paused'
      idleStatus.textContent = enabled ? dict.autoSlimIdleEnabled : dict.autoSlimIdlePaused
    }
  }
}

let autoSlimRefreshing = false
async function refreshAutoSlim(force = false) {
  const card = $('autoSlimCard')
  const stats = $('autoSlimStats')
  if (!api?.plugin || autoSlimRefreshing) return
  if (!force && lastAutoSlimPreview && Date.now() - lastAutoSlimRefreshAt < 60000) {
    renderAutoSlim(snapshot, lastAutoSlimPreview)
    return
  }
  autoSlimRefreshing = true
  if (card) card.dataset.state = 'loading'
  if ($('autoSlimApply') && !lastAutoSlimPreview) $('autoSlimApply').hidden = true
  if (stats) stats.textContent = t().autoSlimLoading
  try {
    const res = await api.plugin.request('doctor.autoSlim', { dryRun: true, timeBudgetSec: 9 })
    if (!res?.ok || !res.autoSlim) throw new Error(res?.message || t().autoSlimFailed('preview'))
    lastAutoSlimRefreshAt = Date.now()
    renderAutoSlim(snapshot, res.autoSlim)
    if (snapshot) renderSmartTriage(snapshot)
  } catch (error) {
    if (card) card.dataset.state = 'error'
    if (stats) stats.textContent = t().autoSlimFailed(String(error?.message || '').trim())
  } finally {
    autoSlimRefreshing = false
  }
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
    replaceContent(nodesEl, nodes
      .map((n) => {
        const cls = n.status === 'offline' ? 'is-offline' : n.status === 'strained' ? 'is-strained' : 'is-online'
        const stTone = n.status === 'offline' ? 'is-err' : n.status === 'strained' ? 'is-warn' : 'is-ok'
        const metricsNodes =
          n.status === 'offline'
            ? element('div', { class: 'fleet-last' }, n.lastReadingText || n.note || '--')
            : element('div', { class: 'fleet-node-metrics' },
              'CPU ',
              n.cpuPercent ?? '--',
              '% · RAM ',
              n.memoryUsagePercent ?? '--',
              '% · ',
              element('span', { class: 'nowrap' }, `${n.activeWorktrees || 0}\u00a0WT`),
            )
        return element('div', { class: `fleet-node-card ${cls}`, title: n.name },
          element('div', { class: 'fleet-node-head' },
            element('span', { class: 'fleet-node-name' },
              element('i', { class: `guard-dot ${stTone}`, style: 'display:inline-block;margin-right:4px' }),
              n.name,
            ),
            element('span', { class: 'count-meta' }, dict.fleetStates[n.status] || n.status),
          ),
          metricsNodes,
        )
      }))
  } else {
    nodesEl.hidden = true
    nodesEl.replaceChildren()
  }

  const rows = workspaces.slice(0, 4).map((w) => {
    const isHot = w.memoryMb >= 2048 || w.cpuPct >= 80
    const dotBg = isHot ? 'var(--warn)' : 'var(--accent)'
    const agentTag = w.topAgent ? element('span', { class: 'live-tag' }, w.topAgent) : ''
    const cpuTag = w.cpuPct >= 1 ? `${Number(w.cpuPct).toFixed(0)}% · ` : ''
    return element('div', { class: 'live-row' },
      element('span', { class: 'live-l' },
        element('i', { class: 's-dot', style: `background:${dotBg};width:5px;height:5px;border-radius:50%;flex:none` }),
        element('span', { class: 'live-name' }, w.worktreeName),
        agentTag,
      ),
      element('span', { class: 'live-r mono' },
        formatMbCompact(w.memoryMb),
        ' · ',
        cpuTag,
        dict.wsSessLbl(w.sessionCount || 0),
      ),
    )
  })

  if (appProc && appProc.totalMb > 0) {
    const rendHot = appProc.rendererMb >= 2200
    rows.push(element('div', { class: 'live-row' },
      element('span', { class: 'live-l' },
        element('i', {
          class: 's-dot',
          style: `background:${rendHot ? 'var(--warn)' : 'var(--info)'};width:5px;height:5px;border-radius:50%;flex:none`,
        }),
        element('span', { class: 'live-name' }, dict.orcaAppLbl),
        element('span', { class: 'live-tag mono' }, dict.orcaProcTag(appProc.mainMb, appProc.rendererMb)),
      ),
      element('span', { class: 'live-r mono' }, formatMbCompact(appProc.totalMb)),
    ))
  }

  replaceContent(listEl, rows.length ? rows : element('p', { class: 'empty-inline' }, dict.wsEmpty))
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
    el.replaceChildren()
    return
  }
  const turns = (Number(sum.totalBotTurns24h) || 0) + (Number(sum.totalWorkerTurns24h) || 0)
  const tokens = (Number(sum.totalBotContextTokens24h) || 0) + (Number(sum.totalWorkerContextTokens24h) || 0)
  const n = Number(sum.mismatchTotalCount) || 0
  const line = turns <= 0 ? dict.ledgerIdle : tokens <= 0 ? dict.ledgerTurnsOnly(turns) : dict.ledgerLine(turns, formatTok(tokens))
  const pill =
    n > 0
      ? element('span', { class: 'mismatch-pill is-hot' }, dict.mismatchHot(n))
      : element('span', { class: 'mismatch-pill is-ok' }, dict.mismatchClear)
  el.hidden = false
  el.title = dict.ledgerTip
  replaceContent(el, element('span', { class: 'ledger-line' }, line), pill)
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
  return element('span', { class: 'bot-pool-chip' }, text)
}

function renderBotPools(snap, view) {
  const el = $('botPoolRow')
  if (!el) return
  const pools = view === 'layers' && Array.isArray(snap.telemetry?.providerPools) ? snap.telemetry.providerPools : []
  const chips = pools.map((p) => formatPoolChip(p)).filter(Boolean)
  el.hidden = chips.length === 0
  replaceContent(el, chips)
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
  const forkTag = b.forkCount > 0 ? element('span', { class: 'bot-fork-tag' }, dict.botFork(b.forkCount)) : ''
  const split =
    Number(b.zstdKb) > 0 || Number(b.textBlobKb) > 0
      ? element('div', { class: 'bot-split' },
        dict.botBlobSplit(Number(b.payloadKb || 0).toFixed(1), Number(b.zstdKb || 0).toFixed(1), Number(b.textBlobKb || 0).toFixed(1)),
      )
      : ''
  return element('div', { class: `bot-row is-${b.status}` },
    element('div', { class: 'bot-row-top' },
      element('span', { class: 'bot-ident' },
        element('span', { class: 'bot-name' }, b.name),
        element('span', { class: 'bot-agent-tag' }, b.agent),
        forkTag,
      ),
      element('span', { class: 'bot-metric' }, dict.botMetric(Number(b.kb || 0).toFixed(1), b.items)),
    ),
    split,
    element('div', { class: 'bot-track' },
      element('div', { class: 'bot-fill', style: `width:${fillPct}%` }),
      element('div', { class: 'bot-thresh-tick', style: `left:${tickPct}%`, title: dict.botLimitTip(b.errKb) }),
    ),
  )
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
    ? element('button', { type: 'button', class: 'btn-layer-copy', 'data-copy-cmd': cmd }, dict.layerCopy)
    : ''
  return element('div', { class: `bot-row is-layer${mismatches.length ? ' is-mismatch' : ''}`, 'data-bot-name': b.name },
    element('div', { class: 'bot-row-top' },
      element('span', { class: 'bot-ident' }, element('span', { class: 'bot-name' }, b.name)),
      element('span', { class: 'bot-metric' }, metric),
    ),
    element('div', { class: 'layer-badges' },
      element('span', { class: 'layer-badge', title: 'Agent' }, b.agent || 'agent'),
      element('span', {
        class: `layer-badge${modelHot ? ' badge-mismatch' : ''}${modelDrifted && activeCompact ? ' is-drift-badge' : ''}`,
        title: tipModel,
      },
        modelText,
      ),
      element('span', {
        class: `layer-badge${effortHot ? ' badge-mismatch' : ''}`,
        title: effortDrifted ? effort : 'Effort',
      },
        effort || dict.layerEffortDefault,
      ),
    ),
    element('div', { class: 'bot-track bot-token-track' },
      element('div', { class: 'bot-fill', style: `width:${fillPct}%` }),
    ),
    reason ? element('div', { class: 'layer-reason-row' }, element('span', { class: 'layer-reason' }, reason), copyBtn) : '',
  )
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
    replaceContent(listEl, element('p', { class: 'empty-inline' }, dict.botChatsEmpty))
    return
  }

  const ordered = view === 'layers' ? sortLayerBots(bots) : bots
  const visible = showAllBots ? ordered : ordered.slice(0, 6)
  if (view === 'layers') {
    const scaleMax = Math.max(1, ...ordered.map((b) => {
      const kind = b.tokenReportKind || 'idle'
      return kind === 'turns_only' ? Number(b.turns24h) || 0 : Number(b.contextTokens24h) || 0
    }))
    replaceContent(listEl, visible.map((b) => renderLayerBotRow(b, dict, scaleMax)))
  } else {
    const maxKb = Math.max(...bots.map((b) => Number(b.kb) || 0))
    const scaleMax = Math.max(960, maxKb * 1.08)
    replaceContent(listEl, visible.map((b) => renderSizeBotRow(b, dict, scaleMax)))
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
    const spec = String(job.hourSpec || '').trim()
    if (!spec || spec === '*') return mins
    if (/^hourly$/i.test(spec)) return `hourly ${mins}`
    if (/[a-zA-Z]$/.test(spec)) return `${spec} ${mins}`
    return `${spec}h ${mins}`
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
    replaceContent(wrapEl, element('p', { class: 'empty-inline' }, dict.autoEmpty))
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

  const tickNodes = [0, 15, 30, 45, 59]
    .map((m) => {
      const x = xOfMin(m)
      return [
        svgElement('line', { x1: x, y1: baseY, x2: x, y2: baseY + 5, stroke: 'var(--line)', 'stroke-width': '1' }),
        svgElement('text', { class: 'svg-axis-lbl', x, y: H - 3, 'text-anchor': 'middle' }, ':', pad2(m)),
      ]
    })

  const nowNodes =
    nowMin !== null
      ? (() => {
          const nx = xOfMin(nowMin)
          return [
            svgElement('polygon', { points: `${nx - 3},3 ${nx + 3},3 ${nx},7`, fill: 'var(--accent)' }),
            svgElement('line', {
              x1: nx,
              y1: '7',
              x2: nx,
              y2: baseY,
              stroke: 'var(--accent)',
              'stroke-width': '1',
              opacity: '0.45',
            }),
          ]
        })()
      : ''

  const pinNodes = pins
    .map(({ job, m, stack }) => {
      const x = xOfMin(m)
      const cy = Math.max(6, baseY - 7 - stack * 6.5)
      const isCollide = collideSet.has(m)
      const color = isCollide ? 'var(--err)' : job.agent === 'pi' ? 'var(--ok)' : 'var(--info)'
      return svgElement('g', {},
        svgElement('title', {}, job.name, ' (', job.rrule, ')'),
        svgElement('line', { x1: x, y1: cy, x2: x, y2: baseY, stroke: color, 'stroke-width': '1', opacity: '0.55' }),
        svgElement('circle', { cx: x, cy, r: '2.8', fill: color }),
      )
    })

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
  const scheduleNodes = (auto.cronJobs || []).length
    ? (() => {
        const heatNodes = periodsMeta
          .map((p, i) => {
            const cnt = counts[i]
            const pct = maxCnt > 0 ? Math.round((cnt / maxCnt) * 100) : 0
            const cls = `${cnt === 0 ? ' is-empty' : ''}${cnt > 0 && cnt === maxCnt ? ' is-peak' : ''}`
            return element('div', { class: `period-heat-cell${cls}`, title: `${p.name} (${p.range}): ${cnt}` },
              element('span', {}, p.name),
              element('span', { class: 'period-heat-cnt' }, cnt),
              cnt > 0 ? element('i', { class: 'period-heat-fill', style: `width:${pct}%` }) : '',
            )
          })

        const bandNodes = periodsMeta
          .map((p) => {
            const list = buckets[p.key]
            const isPeak = list.length > 0 && list.length === maxCnt
            const bandCls = `${list.length === 0 ? ' is-empty' : ''}${isPeak ? ' is-peak' : ''}`
            const jobRows = list.length
              ? list
                  .map(
                    (e) =>
                      element('div', { class: 'period-job-row', title: `${e.job.name} · ${e.job.rrule}` },
                        element('i', { class: `cron-dot${e.isCollide ? ' is-collide' : ''}`, 'aria-hidden': 'true' }),
                        element('span', { class: 'period-job-time' }, e.timeStr),
                        element('span', { class: 'period-job-name' }, e.job.name),
                        e.dayBadge ? element('span', { class: 'period-job-day' }, e.dayBadge) : '',
                      ),
                  )
              : element('span', { class: 'period-empty-txt' }, dict.cronPeriodIdle)
            return element('div', { class: `period-band${bandCls}` },
              element('div', { class: 'period-tag' },
                element('span', { class: 'period-tag-name' }, p.name),
                element('span', { class: 'period-tag-range' }, p.range),
              ),
              element('div', { class: 'period-rows' }, jobRows),
            )
          })

        const cadenceNodes = cadenceJobs.length
          ? element('div', { class: 'period-band' },
            element('div', { class: 'period-tag' },
              element('span', { class: 'period-tag-name' }, dict.cronCadenceName),
              element('span', { class: 'period-tag-range' }, dict.cronCadenceRange),
            ),
            element('div', { class: 'cadence-chips' },
              cadenceJobs.map(
                ({ job, isCollide }) =>
                  element('span', { class: 'cadence-item', title: `${job.name} · ${job.rrule}` },
                    element('i', { class: `cron-dot${isCollide ? ' is-collide' : ''}`, 'aria-hidden': 'true' }),
                    element('span', { class: 'mono' }, formatCronMoment(job)),
                    element('span', { class: 'cadence-name' }, job.name),
                  ),
              ),
            ),
          )
          : ''

        return [
          element('div', { class: 'period-heat-bar' }, heatNodes),
          element('div', { class: 'period-bands' }, bandNodes, cadenceNodes),
        ]
      })()
    : ''

  const extraCron = auto.cronCount - (auto.cronJobs || []).length
  const noteNodes = extraCron > 0 ? element('p', { class: 'cron-note' }, dict.extraCron(extraCron)) : ''

  replaceContent(wrapEl,
    svgElement('svg', {
      class: 'tele-svg',
      viewBox: `0 0 ${W} ${H}`,
      width: '100%',
      height: H,
      role: 'img',
      'aria-label': dict.deckTabCron(auto.cronCount),
    },
      svgElement('line', { x1: padL, y1: baseY, x2: padL + rulerW, y2: baseY, stroke: 'var(--line)', 'stroke-width': '1.2' }),
      tickNodes,
      nowNodes,
      pinNodes,
    ),
    scheduleNodes,
    noteNodes,
  )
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
      toolbarEl.replaceChildren()
    } else {
      toolbarEl.hidden = false
      replaceContent(toolbarEl, element('div', { class: 'opt-tune-row' },
        element('span', { class: 'opt-tune-done', style: 'color:var(--text-2)' }, dict.settingsManualHint),
        element('button', { type: 'button', class: 'btn', 'data-copy-settings': '1' }, dict.copySettingsBtn),
      ))
    }
  }

  const settingsListEl = $('optimizerSettingsList')
  if (settingsListEl) {
    const warnNodes = warnChecks
      .map(
        (c) => element('div', { class: 'opt-setting-row is-warn' },
          element('span', { class: 'opt-setting-glyph', 'aria-hidden': 'true' }, '!'),
          element('div', { class: 'opt-setting-body' },
            element('div', { class: 'opt-setting-top' },
              element('span', {}, c.title),
              element('span', { class: 'opt-setting-cur' }, c.current),
            ),
            element('div', { class: 'opt-setting-rec' }, dict.optSettingRec, ': ', c.recommended),
            element('div', { class: 'opt-setting-path' }, c.path),
          ),
        ),
      )
    const okNoteNodes =
      okCnt > 0
        ? element('p', { class: 'opt-settings-ok-note' },
          warnCnt > 0 ? dict.optSettingsOtherOk(okCnt) : dict.optSettingsAllOk(okCnt),
        )
        : ''
    const native = opt?.metrics?.nativeDiskCleanup
    const nativeNodes =
      native?.active && native.note
        ? element('p', { class: 'opt-settings-ok-note' }, native.note)
        : ''
    const manualNodes = (opt?.manualActions || [])
      .map((a) => element('p', { class: 'opt-settings-ok-note' }, a.message))
    replaceContent(settingsListEl, nativeNodes, manualNodes, warnNodes, okNoteNodes)
  }
}

function renderConsultSection(snap) {
  const dict = t()
  const wk = snap.vitals?.workers || {}
  const botMeta = $('botStateMeta')
  const proposeBtn = $('proposeBotBtn')
  if (!botMeta || !proposeBtn) return

  const notice = $('botRouteNotice')
  if (notice) {
    notice.textContent = wk.handoff?.blockedReason || ''
    notice.hidden = !wk.handoff?.blockedReason
  }
  const fallback = wk.handoff?.targetBot ?? wk.fallbackBotName
  if (wk.handoff?.blockedReason) {
    botMeta.className = 'bot-route-pill'
    botMeta.textContent = dict.botLocalOnly
    proposeBtn.hidden = true
  } else if (wk.doctorBotExists && wk.doctorBotName) {
    botMeta.className = 'bot-route-pill is-online'
    botMeta.textContent = dict.botOnline(wk.doctorBotName)
    proposeBtn.hidden = true
  } else if (fallback) {
    botMeta.className = 'bot-route-pill'
    botMeta.textContent = dict.botFallback(fallback)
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
  replaceContent(list, (snap.dimensions || [])
    .map((d) => {
      const isOpen = openDimensions.has(d.id)
      const detailItems = (d.details || []).map((line) => element('li', {}, line))
      return element('details', { class: 'dim-item', id: `dim-${d.id}`, 'data-dim': d.id, 'data-status': d.status, open: isOpen },
        element('summary', { class: 'dim-summary' },
          element('span', { class: `dim-glyph is-${d.status}`, 'aria-hidden': 'true' }, statusGlyph(d.status)),
          element('span', { class: 'dim-title-wrap' },
            element('span', { class: 'dim-title' }, d.title),
            element('span', { class: 'dim-sub' }, d.summary),
          ),
        ),
        element('ul', { class: 'dim-details' },
          detailItems.length ? detailItems : element('li', {}, dict.dimNoDetails),
        ),
      )
    }))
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

  if (rtOk && badDaemons.length === 0 && !hasOrphans) {
    const tipParts = [
      `Orca ${rt.pid ? `PID ${rt.pid}` : 'OK'}`,
      ...daemons.map((d) => `${shortDaemonName(d.label)}: ok`),
    ]
    replaceContent(el,
      element('span', { title: tipParts.join(' · ') },
        element('i', { class: 'guard-dot', style: 'display:inline-block;margin-right:5px' }),
        dict.daemonsOnline(daemons.length),
      ),
    )
    return
  }

  const pills = [
    element('span', { class: 'guard-pill' },
      element('i', { class: `guard-dot ${rtOk ? '' : 'is-err'}` }),
      'Orca ',
      rt.pid ? `PID ${rt.pid}` : dict.orcaOffline,
    ),
    ...badDaemons.map((d) => element('span', { class: 'guard-pill' },
      element('i', { class: 'guard-dot is-warn' }),
      shortDaemonName(d.label),
    )),
    ...(hasOrphans ? [element('span', { class: 'guard-pill' },
      element('i', { class: 'guard-dot is-warn' }),
      dict.orphansLabel(orphans),
    )] : []),
  ]
  replaceContent(el, pills)
}

function shortHashHex(str) {
  let h = 0x811c9dc5
  const s = String(str || '')
  for (let i = 0; i < s.length; i += 1) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return (h >>> 0).toString(16).padStart(8, '0')
}

function recordSafeErrorCode(raw) {
  const code = String(raw || '').trim().toUpperCase()
  if (SAFE_ERROR_CODE_RE.test(code)) {
    lastSafeErrorCode = code
  }
}

function isTransientNoiseFinding(f) {
  if (!f) return false
  const id = String(f.id || '')
  if (id === 'work-tab-scan-incomplete' || id.includes('-scan-incomplete')) return true
  if (f.severity !== 'error' && !f.fixable) {
    if (id === 'mac-thermal-sustained' || id.startsWith('trend-') || id === 'mac-orphan-mcp') return true
  }
  return false
}

function extractLegacyStaleCount(f) {
  const m = String(f?.title || '').match(/\b(\d+)\b/)
  return m ? Math.max(1, Number(m[1])) : 1
}

/**
 * v2.0.1 Smart Triage Engine:
 * Deduplicates and folds raw 7-dimension findings into at most 3 calm action queues:
 *   A. Auto-Heal Queue (low-risk reversible allowlisted actions)
 *   B. Delegate to AI Butler Queue (multi-step / cross-bot / handoff items)
 *   C. Needs You Queue (only UI-required human actions, zero technical jargon)
 */
function buildSmartTriage(snap, slimPreview = lastAutoSlimPreview) {
  const dict = t()
  const findings = Array.isArray(snap?.findings) ? snap.findings : []
  const autoActions = []
  const seenAutoAct = new Set()
  const pushAutoAct = (act) => {
    const clean = String(act || '').trim()
    if (!clean || seenAutoAct.has(clean)) return false
    seenAutoAct.add(clean)
    autoActions.push(clean)
    return true
  }

  // Group A buckets
  let stuckCount = 0
  let rerunCount = 0
  let schedCalibCount = 0
  let moveGroupCount = 0
  let pluginCount = 0
  let soulCount = 0
  let mcpCount = 0
  let dedupedAutoCount = 0
  const activeGroupMoveIds = new Set()

  // Group B buckets
  const aiDelegatedMoves = []
  const aiWorkTabs = []
  const aiStaleItems = []
  let aiStaleTotalCount = 0
  const aiHomeChats = []
  const aiLayers = []
  const aiLostReplies = []
  const aiGeneral = []

  // Group C buckets
  const humanRooms = []
  let humanCacheFinding = null
  let humanWorktreeFinding = null
  let suppressedNoiseCount = 0

  for (const f of findings) {
    if (!f) continue
    const id = String(f.id || '')
    const act = String(f.fixAction || '').trim()

    if (isTransientNoiseFinding(f)) {
      suppressedNoiseCount += 1
      continue
    }

    // Group bloat rooms: move schedules -> Group A (or Group B if permission-delegated), room swap -> Group C
    if (f.groupBloat) {
      const gb = f.groupBloat
      const autos = Array.isArray(gb.automations) ? gb.automations : []
      let roomHasPendingMove = false
      for (const a of autos) {
        const aid = String(a?.id || '').trim()
        if (!aid) continue
        const moveAct = `move_automation_runs_in:${aid}`
        activeGroupMoveIds.add(moveAct)
        const delegatedRec = delegatedAutoActions.get(moveAct)
        if (delegatedRec) {
          aiDelegatedMoves.push({
            id: `delegated-move:${aid}`,
            action: moveAct,
            name: a.name || aid.slice(0, 8),
            shortId: a.shortId || aid.slice(0, 8),
            targetBot: delegatedRec.targetBot || '',
            reason: delegatedRec.reason || '',
          })
          roomHasPendingMove = true
        } else if (pushAutoAct(moveAct)) {
          moveGroupCount += 1
          roomHasPendingMove = true
        }
      }
      humanRooms.push({
        id,
        groupName: gb.groupName || f.title,
        threadName: gb.threadName || null,
        hasPendingMove: roomHasPendingMove,
        swapText: buildGroupSwapListText([f], { includeSchedules: false }),
        finding: f,
      })
      continue
    }

    // Group C non-group human items
    if (id === 'idle-worktree-exclusive-cache') {
      humanCacheFinding = f
      continue
    }
    if (id === 'squash-merged-idle-worktrees') {
      humanWorktreeFinding = f
      continue
    }

    // Group A allowlisted low-risk reversible fixes
    if (f.fixable && act) {
      if (act.startsWith('cancel_stuck_automation_run:')) {
        if (pushAutoAct(act)) stuckCount += 1
        else dedupedAutoCount += 1
        continue
      }
      if (act.startsWith('rerun_automation:')) {
        if (pushAutoAct(act)) rerunCount += 1
        else dedupedAutoCount += 1
        continue
      }
      if (
        act.startsWith('dedupe_automation_triggers:') ||
        act.startsWith('add_once_deadline:') ||
        act.startsWith('stagger_pi_schedule:')
      ) {
        if (pushAutoAct(act)) schedCalibCount += 1
        else dedupedAutoCount += 1
        continue
      }
      if (act.startsWith('disable_faulty_plugin:')) {
        if (pushAutoAct(act)) pluginCount += 1
        else dedupedAutoCount += 1
        continue
      }
      if (act.startsWith('append_soul_no_reply_rule:')) {
        if (pushAutoAct(act)) soulCount += 1
        else dedupedAutoCount += 1
        continue
      }
      if (act.startsWith('tighten_codex_global_mcp:')) {
        if (pushAutoAct(act)) mcpCount += 1
        else dedupedAutoCount += 1
        continue
      }
      if (act.startsWith('open_clean_tab:')) {
        aiWorkTabs.push(f)
        continue
      }
      if (act.startsWith('stop_external_worker:')) {
        aiStaleItems.push(f)
        aiStaleTotalCount += 1
        continue
      }
    }

    // Group B multi-step / judgment / context handoff items
    if (id.startsWith('work-tab-bloat-')) {
      aiWorkTabs.push(f)
    } else if (id === 'item-legacy-stale-summary') {
      aiStaleItems.push(f)
      aiStaleTotalCount += extractLegacyStaleCount(f)
    } else if (
      id.startsWith('item-stale-') ||
      id.startsWith('item-dead-worker-') ||
      id.startsWith('worker-early-crash-') ||
      id.startsWith('external-worker-stuck-')
    ) {
      aiStaleItems.push(f)
      aiStaleTotalCount += 1
    } else if (id.startsWith('chat-bloat-')) {
      aiHomeChats.push(f)
    } else if (id === 'bot-3layer-mismatch') {
      aiLayers.push(f)
    } else if (f.lostReply) {
      aiLostReplies.push(f)
    } else {
      aiGeneral.push(f)
    }
  }

  // Prune stale delegated move entries once resolved by a newer scan
  for (const key of [...delegatedAutoActions.keys()]) {
    if (!activeGroupMoveIds.has(key)) delegatedAutoActions.delete(key)
  }

  const hasSafeOpt = (snap?.telemetry?.optimizer?.autoActions || []).some(
    (a) => a && a.action && a.action !== 'run_workspace_cleanup:auto',
  )
  if (hasSafeOpt) {
    pushAutoAct('optimize_all:safe')
  }
  const hasReclaimSlim = Boolean(slimPreview && Number(slimPreview.reclaimableBytes) > 0)
  if (hasReclaimSlim) {
    pushAutoAct('auto_slim:apply')
  }

  const autoLines = []
  if (stuckCount > 0) autoLines.push(dict.stAutoStuck(stuckCount))
  if (rerunCount > 0) autoLines.push(dict.stAutoRerun(rerunCount))
  if (moveGroupCount > 0) autoLines.push(dict.stAutoMoveGroup(moveGroupCount))
  if (schedCalibCount > 0) autoLines.push(dict.stAutoSchedCalibrate(schedCalibCount))
  if (pluginCount > 0) autoLines.push(dict.stAutoPlugin(pluginCount))
  if (soulCount > 0) autoLines.push(dict.stAutoSoul(soulCount))
  if (mcpCount > 0) autoLines.push(dict.stAutoMcp(mcpCount))
  if (hasSafeOpt) autoLines.push(dict.stAutoOptimize)
  if (hasReclaimSlim) autoLines.push(dict.stAutoSlim)

  const aiLines = []
  const aiSourceItems = []
  if (aiDelegatedMoves.length > 0) {
    const bots = [...new Set(aiDelegatedMoves.map((x) => x.targetBot).filter(Boolean))].join(' / ')
    aiLines.push({ kind: 'delegated-move', text: dict.stAiDelegatedMove(aiDelegatedMoves.length, bots) })
    aiSourceItems.push(...aiDelegatedMoves.map((x) => ({
      id: x.id,
      kind: 'delegated-move',
      title: `Migrate group schedule "${x.name}" (${x.shortId}) to --runs-in new`,
      targetBot: x.targetBot,
      detail: x.reason || 'Protected by group-room edit permission policy',
      action: x.action,
    })))
  }
  if (aiWorkTabs.length > 0) {
    aiLines.push({ kind: 'work-tab', text: dict.stAiWorkTab(aiWorkTabs.length) })
    aiSourceItems.push(...aiWorkTabs.map((f) => ({
      id: f.id,
      kind: 'work-tab',
      title: f.summary || f.title,
      targetBot: f.botName || '',
      detail: f.hint || f.evidence || '',
    })))
  }
  if (aiStaleItems.length > 0) {
    aiLines.push({ kind: 'stale-items', text: dict.stAiStaleItems(aiStaleItems.length) })
    aiSourceItems.push(...aiStaleItems.map((f) => ({
      id: f.id,
      kind: 'stale-items',
      title: f.title,
      targetBot: f.botName || '',
      detail: f.summary || f.hint || '',
    })))
  }
  if (aiHomeChats.length > 0) {
    aiLines.push({ kind: 'home-chat', text: dict.stAiHomeChat(aiHomeChats.length) })
    aiSourceItems.push(...aiHomeChats.map((f) => ({
      id: f.id,
      kind: 'home-chat',
      title: f.title,
      targetBot: f.botName || '',
      detail: f.hint || '',
    })))
  }
  if (aiLayers.length > 0) {
    aiLines.push({ kind: 'layers', text: dict.stAiLayers(aiLayers.length) })
    aiSourceItems.push(...aiLayers.map((f) => ({
      id: f.id,
      kind: 'layers',
      title: f.summary || f.title,
      targetBot: '',
      detail: f.hint || '',
    })))
  }
  if (aiLostReplies.length > 0) {
    aiLines.push({ kind: 'lost-reply', text: dict.stAiLostReply(aiLostReplies.length) })
    aiSourceItems.push(...aiLostReplies.map((f) => ({
      id: f.id,
      kind: 'lost-reply',
      title: f.title,
      targetBot: f.lostReply?.latest?.botName || f.botName || '',
      detail: f.safeSummary || f.hint || '',
    })))
  }
  if (aiGeneral.length > 0) {
    aiLines.push({ kind: 'general', text: dict.stAiGeneral(aiGeneral.length) })
    aiSourceItems.push(...aiGeneral.map((f) => ({
      id: f.id,
      kind: 'general',
      title: f.summary || f.title,
      targetBot: f.botName || '',
      detail: f.hint || '',
    })))
  }

  const aiKeySeed = aiSourceItems.map((x) => x.id).sort().join('|')
  const aiBatchFindingId = aiSourceItems.length ? `smart-triage-ai:${shortHashHex(aiKeySeed)}` : ''

  const humanCount = humanRooms.length + (humanCacheFinding ? 1 : 0) + (humanWorktreeFinding ? 1 : 0)
  const rawFindingsTotal = findings.length
  const routedFindingsCount = Math.max(0, rawFindingsTotal - suppressedNoiseCount)
  const splitScheduleMovesCount = moveGroupCount + aiDelegatedMoves.length
  const maintenanceExtraCount = (hasSafeOpt ? 1 : 0) + (hasReclaimSlim ? 1 : 0)
  const totalQueuedActions = autoActions.length + aiSourceItems.length + humanCount

  return {
    autoActions,
    autoLines,
    autoCount: autoActions.length,
    aiLines,
    aiSourceItems,
    aiCount: aiSourceItems.length,
    aiRawCount: aiSourceItems.length,
    aiBatchFindingId,
    humanRooms,
    humanCacheFinding,
    humanWorktreeFinding,
    humanCount,
    suppressedNoiseCount,
    rawFindingsTotal,
    routedFindingsCount,
    splitScheduleMovesCount,
    maintenanceExtraCount,
    dedupedAutoCount,
    totalQueuedActions,
    isAllClear: autoActions.length === 0 && aiSourceItems.length === 0 && humanCount === 0,
  }
}

function buildAiPrescription(snap, tri, lang) {
  const isEn = lang === 'en'
  const lines = []
  if (isEn) {
    lines.push(`Doctor v${snap?.pluginVersion || '2.0.1'} Diagnostic Brief (${tri.aiSourceItems.length} item(s))`)
    lines.push('Guardrails: Read-only audit first; never write Orca SQLite; never interrupt active worktrees; ask confirmation before risky mutations.')
    lines.push('Items to handle:')
  } else {
    lines.push(`Doctor v${snap?.pluginVersion || '2.0.1'} 智能分诊诊断要点（共 ${tri.aiSourceItems.length} 项）`)
    lines.push('安全边界：先只读核验再处理，严禁写 Orca SQLite，严禁中断进行中的活跃工作区，涉及不可逆改动前先确认。')
    lines.push('待闭环事项：')
  }
  tri.aiSourceItems.slice(0, 12).forEach((item, idx) => {
    const owner = item.targetBot ? (isEn ? ` [owner bot: ${item.targetBot}]` : ` [责任 Bot：${item.targetBot}]`) : ''
    const detail = item.detail ? ` — ${String(item.detail).slice(0, 120)}` : ''
    lines.push(`${idx + 1}. ${item.title}${owner}${detail}`)
  })
  lines.push(
    isEn
      ? 'Acceptance: Re-run read-only audit after handling and confirm all listed findings have cleared.'
      : '验收标准：处理完毕后只读复跑体检，确认上述事项均已消除并回报结论。',
  )
  return lines.join('\n')
}

function renderHealthHead(snap, tri) {
  const dict = t()
  const titleEl = $('healthHeadline')
  const dimEl = $('healthDimSummary')
  const subEl = $('healthTriageSummary')
  const cardEl = $('optimizerSection')
  const expandBtn = $('rankExpandBtn')
  const panelEl = $('rankDetailsPanel')

  const effectiveState = tri.isAllClear
    ? 'healthy'
    : snap.status === 'error'
      ? 'error'
      : 'warning'

  if (cardEl) cardEl.dataset.health = effectiveState
  if (titleEl) {
    titleEl.textContent =
      effectiveState === 'healthy'
        ? dict.healthTitleHealthy
        : effectiveState === 'error'
          ? dict.healthTitleError
          : dict.healthTitleWarning
  }
  if (dimEl) {
    dimEl.textContent = `${snap.summary?.passedDimensions ?? 0}/${snap.summary?.totalDimensions ?? 7}`
  }
  if (subEl) {
    if (tri.isAllClear) {
      subEl.textContent =
        tri.suppressedNoiseCount > 0
          ? `${dict.healthAllClearSub} · ${dict.healthSummaryObserved(tri.suppressedNoiseCount)}`
          : dict.healthAllClearSub
    } else {
      const segs = []
      if (tri.autoCount > 0) segs.push(dict.healthSummaryAuto(tri.autoCount))
      if (tri.aiCount > 0) segs.push(dict.healthSummaryAi(tri.aiCount))
      if (tri.humanCount > 0) segs.push(dict.healthSummaryHuman(tri.humanCount))
      subEl.textContent = segs.join(' · ')
    }
  }
  const reconcileEl = $('detailsReconcileBar')
  if (reconcileEl) {
    if (tri.rawFindingsTotal > 0) {
      reconcileEl.hidden = false
      reconcileEl.textContent = dict.detailsReconcile(
        tri.rawFindingsTotal,
        tri.routedFindingsCount,
        tri.suppressedNoiseCount,
        tri.splitScheduleMovesCount,
        tri.maintenanceExtraCount,
        tri.dedupedAutoCount,
        tri.totalQueuedActions,
      )
    } else {
      reconcileEl.hidden = true
      reconcileEl.textContent = ''
    }
  }
  if (expandBtn) {
    expandBtn.setAttribute('aria-expanded', rankDetailsExpanded ? 'true' : 'false')
    expandBtn.classList.toggle('is-open', rankDetailsExpanded)
  }
  if ($('rankExpandLabel')) {
    $('rankExpandLabel').textContent = rankDetailsExpanded ? dict.healthRankCollapse : dict.healthRankExpand
  }
  if (panelEl) panelEl.hidden = !rankDetailsExpanded
}

function renderSmartHealReceipt() {
  const dict = t()
  if (!smartHealReceipt) return ''
  const r = smartHealReceipt
  const steps = Array.isArray(r.steps) ? r.steps : []
  const tone = r.failedCount > 0 ? 'is-err' : r.delegatedCount > 0 ? 'is-delegated' : 'is-ok'
  return element('div', { class: `st-receipt ${tone}`, role: 'status' },
    element('div', { class: 'st-receipt-head' },
      element('span', { class: 'st-receipt-summary' }, dict.stReceiptSummary(r.succeededCount, r.delegatedCount, r.failedCount)),
      element('button', { type: 'button', class: 'btn-link st-receipt-close', 'data-st-clear-receipt': '1' }, dict.stReceiptDismiss),
    ),
    steps.length
      ? element('ul', { class: 'st-receipt-list' },
        steps.map((s) => {
          const glyph = s.status === 'succeeded' ? '✓' : s.status === 'delegated' ? '🤖' : '✕'
          const subText =
            s.status === 'delegated'
              ? dict.stReceiptDelegatedTag(s.targetBot)
              : s.status === 'failed'
                ? (s.reason || s.message)
                : ''
          return element('li', { class: `st-receipt-row is-${s.status}` },
            element('span', { class: 'st-receipt-glyph', 'aria-hidden': 'true' }, glyph),
            element('div', { class: 'st-receipt-copy' },
              element('span', { class: 'st-receipt-label' }, s.label || s.action),
              subText ? element('span', { class: 'st-receipt-note' }, subText) : '',
            ),
          )
        }),
      )
      : '',
  )
}

function renderSmartTriage(snap) {
  const dict = t()
  const host = $('smartTriageBody')
  if (!host) return
  const tri = buildSmartTriage(snap, lastAutoSlimPreview)
  renderHealthHead(snap, tri)

  const receiptNode = renderSmartHealReceipt()

  if (tri.isAllClear) {
    replaceContent(host,
      receiptNode,
      element('article', { class: 'st-card st-nominal', 'data-st-queue': 'nominal' },
        element('div', { class: 'st-nominal-head' },
          element('span', { class: 'st-nominal-check', 'aria-hidden': 'true' }, '✓'),
          element('h2', { class: 'st-card-title' }, dict.stNominalTitle),
        ),
        element('p', { class: 'st-card-desc' }, dict.stNominalSub),
        tri.suppressedNoiseCount > 0
          ? element('p', { class: 'st-nominal-noise' }, dict.stNominalNoise(tri.suppressedNoiseCount))
          : '',
      ),
    )
    return
  }

  const cards = []

  // Group A: Auto-Heal Queue
  if (tri.autoCount > 0) {
    const busy = smartHealing || fixingAll || Boolean(optimizingAction) || fixingActions.size > 0
    cards.push(
      element('article', { class: 'st-card st-auto', 'data-st-queue': 'auto' },
        element('div', { class: 'st-card-head' },
          element('div', { class: 'st-card-title-group' },
            element('span', { class: 'st-queue-icon', 'aria-hidden': 'true' }, '⚡'),
            element('h2', { class: 'st-card-title' }, dict.stAutoTitle),
          ),
          element('span', { class: 'st-count-pill is-auto mono' }, dict.stAutoCount(tri.autoCount)),
        ),
        element('p', { class: 'st-card-desc' }, dict.stAutoDesc),
        element('ul', { class: 'st-preview-list' },
          tri.autoLines.map((line) =>
            element('li', { class: 'st-preview-row' },
              element('i', { class: 'st-bullet is-auto', 'aria-hidden': 'true' }),
              element('span', { class: 'st-preview-text' }, line),
            ),
          ),
        ),
        element('button', {
          type: 'button',
          class: 'btn btn-primary st-primary-btn',
          'data-st-smart-heal': '1',
          disabled: busy,
        }, busy ? dict.stAutoBusy(smartHealProgress) : dict.stAutoBtn(tri.autoCount)),
        receiptNode,
      ),
    )
  } else if (receiptNode) {
    cards.push(receiptNode)
  }

  // Group B: Delegate to AI Butler Queue
  if (tri.aiCount > 0) {
    const fid = tri.aiBatchFindingId
    const isDispatching = consultingFindings.has(fid)
    const consulted = getConsultedRecord(snap, fid)
    const failMsg = failedConsultMessages.get(fid) || ''
    const botName = consulted?.targetBot || ''
    const isOpening = Boolean(consulted?.chatId) && openingConsultChatId === consulted.chatId

    const actionArea = consulted
      ? element('div', { class: 'st-ai-dispatched' },
        element('div', { class: 'st-ai-status-row' },
          element('span', { class: 'st-ai-badge' }, `🤖 ${dict.stAiInProgress(botName)}`),
          element('span', { class: 'st-ai-clear-hint' }, dict.stAiAutoClearHint),
        ),
        element('div', { class: 'st-ai-dispatched-actions' },
          consulted.chatId
            ? element('button', {
              type: 'button',
              class: 'btn btn-primary st-secondary-primary',
              'data-open-consult-bot': botName,
              'data-open-consult-chat': consulted.chatId,
              disabled: isOpening,
            }, isOpening ? dict.openingConsultChatBtn : dict.stAiOpenChat)
            : '',
          element('button', {
            type: 'button',
            class: 'btn btn-ghost',
            'data-st-delegate-ai': 'force',
            disabled: isDispatching,
          }, dict.stAiRedispatch),
        ),
      )
      : element('button', {
        type: 'button',
        class: 'btn st-ai-btn',
        'data-st-delegate-ai': '1',
        disabled: isDispatching,
      }, isDispatching ? dict.stAiBusy : dict.stAiBtn(tri.aiCount))

    cards.push(
      element('article', {
        class: `st-card st-ai${consulted ? ' is-handling' : ''}`,
        'data-st-queue': 'ai',
      },
        element('div', { class: 'st-card-head' },
          element('div', { class: 'st-card-title-group' },
            element('span', { class: 'st-queue-icon', 'aria-hidden': 'true' }, '🤖'),
            element('h2', { class: 'st-card-title' }, dict.stAiTitle),
          ),
          element('span', { class: `st-count-pill ${consulted ? 'is-handling' : 'is-ai'} mono` },
            consulted ? dict.stAiInProgress('') : dict.stAiCount(tri.aiCount),
          ),
        ),
        element('p', { class: 'st-card-desc' }, dict.stAiDesc),
        element('ul', { class: 'st-preview-list' },
          tri.aiLines.map((item) =>
            element('li', { class: 'st-preview-row' },
              element('i', { class: `st-bullet ${item.kind === 'delegated-move' ? 'is-warn' : 'is-ai'}`, 'aria-hidden': 'true' }),
              element('span', { class: 'st-preview-text' }, item.text),
            ),
          ),
        ),
        actionArea,
        failMsg ? element('p', { class: 'finding-fail-hint' }, dict.lastConsultFailed(failMsg)) : '',
      ),
    )
  }

  // Group C: Needs You Queue (strictly zero technical jargon on main surface)
  if (tri.humanCount > 0) {
    const humanSections = []
    if (tri.humanRooms.length > 0) {
      const roomRows = tri.humanRooms.map((room) => {
        const roomLabel = room.threadName ? `${room.groupName} / ${room.threadName}` : room.groupName
        return element('div', { class: 'st-human-row' },
          element('div', { class: 'st-human-copy' },
            element('span', { class: 'st-human-name' }, roomLabel),
            element('span', { class: 'st-human-sub' },
              room.hasPendingMove ? dict.stHumanRoomMoveFirst : dict.stHumanRoomSwapNow,
            ),
          ),
          element('button', {
            type: 'button',
            class: 'btn st-human-btn',
            'data-st-copy-roster': room.swapText,
            'data-st-room-name': room.groupName,
          }, dict.stHumanCopyRoster),
        )
      })
      humanSections.push(
        element('div', { class: 'st-human-group' },
          element('div', { class: 'st-human-subhead' }, dict.stHumanGroupSubhead),
          element('p', { class: 'st-human-intro' }, dict.stHumanGroupIntro),
          element('div', { class: 'st-human-list' }, roomRows),
        ),
      )
    }
    const extraRows = []
    if (tri.humanCacheFinding) {
      extraRows.push(
        element('div', { class: 'st-human-row' },
          element('div', { class: 'st-human-copy' },
            element('span', { class: 'st-human-name' }, dict.stHumanCacheLine),
          ),
          element('button', {
            type: 'button',
            class: 'btn st-human-btn',
            'data-st-open-cleannest': '1',
          }, dict.stHumanOpenCleanNest),
        ),
      )
    }
    if (tri.humanWorktreeFinding) {
      extraRows.push(
        element('div', { class: 'st-human-row' },
          element('div', { class: 'st-human-copy' },
            element('span', { class: 'st-human-name' }, dict.stHumanWorktreeLine),
          ),
          element('button', {
            type: 'button',
            class: 'btn st-human-btn',
            'data-st-open-worktree': '1',
          }, dict.stHumanViewWorktree),
        ),
      )
    }
    if (extraRows.length > 0) {
      humanSections.push(
        element('div', { class: `st-human-group${tri.humanRooms.length > 0 ? ' is-separated' : ''}` },
          element('div', { class: 'st-human-subhead' }, dict.stHumanCacheSubhead),
          element('div', { class: 'st-human-list' }, extraRows),
        ),
      )
    }
    cards.push(
      element('article', { class: 'st-card st-human', 'data-st-queue': 'human' },
        element('div', { class: 'st-card-head' },
          element('div', { class: 'st-card-title-group' },
            element('span', { class: 'st-queue-icon', 'aria-hidden': 'true' }, '👤'),
            element('h2', { class: 'st-card-title' }, dict.stHumanTitle),
          ),
          element('span', { class: 'st-count-pill is-human mono' }, dict.stHumanCount(tri.humanCount)),
        ),
        element('p', { class: 'st-card-desc' }, dict.stHumanDesc),
        humanSections,
      ),
    )
  }

  replaceContent(host, cards)
}

function renderDrawerDockMeta(snap) {
  const dict = t()
  const mac = snap?.vitals?.mac || {}
  const vitalsMeta = $('drawerTabVitalsMeta')
  if (vitalsMeta) {
    const temp = typeof mac.tempNowC === 'number' ? `${Math.round(mac.tempNowC)}°C` : ''
    const disk = typeof mac.diskFreeGb === 'number' ? `${Math.round(mac.diskFreeGb)}G` : ''
    vitalsMeta.textContent = [temp, disk].filter(Boolean).join(' · ') || '--'
  }
  const detailsMeta = $('drawerTabDetailsMeta')
  if (detailsMeta) {
    const total = Array.isArray(snap?.findings) ? snap.findings.length : 0
    detailsMeta.textContent = dict.drawerDetailsMeta ? dict.drawerDetailsMeta(total) : `${total}`
  }
}

function switchBottomDrawer(drawerId) {
  const next = drawerId === activeBottomDrawer ? '' : (drawerId === 'vitals' || drawerId === 'details' ? drawerId : '')
  activeBottomDrawer = next
  const tabs = { vitals: $('drawerTabVitals'), details: $('drawerTabDetails') }
  const panes = { vitals: $('drawerPaneVitals'), details: $('drawerPaneDetails') }
  for (const key of ['vitals', 'details']) {
    const isOpen = key === activeBottomDrawer
    if (tabs[key]) {
      tabs[key].classList.toggle('is-active', isOpen)
      tabs[key].setAttribute('aria-selected', isOpen ? 'true' : 'false')
    }
    if (panes[key]) panes[key].hidden = !isOpen
  }
}

async function doSmartHeal() {
  if (smartHealing || fixingAll || !api?.plugin || !snapshot) return
  const dict = t()
  const tri = buildSmartTriage(snapshot, lastAutoSlimPreview)
  if (!tri.autoActions.length) return

  smartHealing = true
  smartHealReceipt = null
  smartHealProgress = currentLang === 'en'
    ? `Healing ${tri.autoActions.length} item(s)…`
    : `正在修复 ${tri.autoActions.length} 项…`
  renderSmartTriage(snapshot)

  try {
    let res = null
    try {
      res = await api.plugin.request('doctor.smartHeal', { actions: tri.autoActions })
    } catch {
      res = null
    }
    // Graceful fallback if talking to an older mocked bridge without doctor.smartHeal
    if (!res || !Array.isArray(res.steps)) {
      const steps = []
      let succeededCount = 0
      let delegatedCount = 0
      let failedCount = 0
      let lastSnap = snapshot
      for (let i = 0; i < tri.autoActions.length; i += 1) {
        const act = tri.autoActions[i]
        smartHealProgress = currentLang === 'en'
          ? `Healing (${i + 1}/${tri.autoActions.length})…`
          : `正在修复 (${i + 1}/${tri.autoActions.length})…`
        renderSmartTriage(snapshot)
        let r = null
        try {
          if (act === 'optimize_all:safe') {
            r = await api.plugin.request('doctor.optimize', { action: act })
          } else if (act === 'auto_slim:apply') {
            r = await api.plugin.request('doctor.autoSlim', { action: 'apply' })
          } else {
            r = await api.plugin.request('doctor.fix', { action: act })
          }
        } catch (e) {
          r = { ok: false, message: e?.message || String(e) }
        }
        if (r?.snapshot) lastSnap = r.snapshot
        const delegated = !r?.ok && r?.delegationSuggested === true
        const status = r?.ok ? 'succeeded' : delegated ? 'delegated' : 'failed'
        if (status === 'succeeded') succeededCount += 1
        else if (status === 'delegated') delegatedCount += 1
        else failedCount += 1
        steps.push({
          action: act,
          label: act,
          status,
          message: String(r?.humanMessage || r?.message || ''),
          reason: r?.reason || '',
          errorCode: r?.errorCode || '',
          delegationSuggested: delegated,
          targetBot: r?.targetBot || '',
        })
      }
      res = {
        ok: failedCount === 0,
        action: 'smart_heal_all:safe',
        totalCount: steps.length,
        succeededCount,
        delegatedCount,
        failedCount,
        steps,
        message: dict.stReceiptSummary(succeededCount, delegatedCount, failedCount),
        snapshot: lastSnap,
      }
    }

    for (const step of res.steps || []) {
      if (step.errorCode) recordSafeErrorCode(step.errorCode)
      if (step.status === 'delegated' || step.delegationSuggested) {
        delegatedAutoActions.set(step.action, {
          action: step.action,
          label: step.label || step.action,
          targetBot: step.targetBot || '',
          reason: step.reason || step.message || '',
          errorCode: step.errorCode || '',
        })
      }
    }

    smartHealReceipt = res
    if (res.snapshot) {
      renderAll(res.snapshot)
    } else if (snapshot) {
      renderSmartTriage(snapshot)
    }
    showBanner(res.failedCount > 0 ? 'err' : 'ok', res.message || dict.stReceiptSummary(res.succeededCount, res.delegatedCount, res.failedCount))
  } catch (err) {
    const msg = err?.message || String(err)
    smartHealReceipt = {
      ok: false,
      totalCount: tri.autoActions.length,
      succeededCount: 0,
      delegatedCount: 0,
      failedCount: 1,
      steps: [{ action: 'smart_heal_all:safe', label: dict.stAutoTitle, status: 'failed', message: msg, reason: msg }],
      message: msg,
    }
    if (snapshot) renderSmartTriage(snapshot)
    showBanner('err', t().fixCallErr(msg))
  } finally {
    smartHealing = false
    smartHealProgress = ''
    if (snapshot) renderSmartTriage(snapshot)
  }
}

async function doDelegateAiQueue(force = false) {
  if (!snapshot || !api?.plugin) return
  const tri = buildSmartTriage(snapshot, lastAutoSlimPreview)
  if (!tri.aiCount || !tri.aiBatchFindingId) return
  const prescription = buildAiPrescription(snapshot, tri, currentLang)
  await doConsult(prescription, tri.aiBatchFindingId, { force })
  if (snapshot) renderSmartTriage(snapshot)
}

function detectSafeOsLabel() {
  const ua = String(navigator?.userAgent || navigator?.platform || '').toLowerCase()
  if (ua.includes('mac')) return 'macOS'
  if (ua.includes('win')) return 'Windows'
  if (ua.includes('linux')) return 'Linux'
  return 'Unknown'
}

function collectSanitizedFeedbackMeta() {
  const version = String(snapshot?.pluginVersion || '2.0.1').replace(/[^0-9.a-zA-Z-]/g, '').slice(0, 24) || '2.0.1'
  const lang = currentLang === 'zh' ? 'zh' : 'en'
  const themeMode = document.documentElement.classList.contains('light') ? 'light' : 'dark'
  const skin = currentSkin === 'carbon' ? 'carbon' : 'obsidian'
  const os = detectSafeOsLabel()
  const errorCode = SAFE_ERROR_CODE_RE.test(lastSafeErrorCode) ? lastSafeErrorCode : 'none'
  return { version, lang, theme: `${themeMode}/${skin}`, os, errorCode }
}

function sanitizeFeedbackUserText(raw, maxLen = FEEDBACK_MAX_CHARS) {
  return String(raw || '')
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u2028-\u202e\u2066-\u2069]/g, '')
    .replace(/\b(sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9_]{8,}|Bearer\s+[A-Za-z0-9._+/=-]{8,}|Basic\s+[A-Za-z0-9+/=]{12,})/gi, '<REDACTED>')
    .replace(/(?:\/Users\/|\/home\/|[A-Za-z]:\\Users\\)[^\s"'`<>]+/g, '<local-path>')
    .replace(/\b(?:orca_session_id:[A-Za-z0-9_-]+|task_[0-9a-f]{12})\b/gi, '<redacted-id>')
    .replace(/```/g, "'''")
    .trim()
    .slice(0, maxLen)
}

function buildFeedbackSubmission({ category, body, contact } = {}) {
  const dict = t()
  const validCat = ['bug', 'suggestion', 'false_positive', 'other'].includes(category) ? category : 'bug'
  const cleanBody = sanitizeFeedbackUserText(body, FEEDBACK_MAX_CHARS)
  const cleanContact = sanitizeFeedbackUserText(contact, 80).replace(/[\r\n]+/g, ' ')
  const meta = collectSanitizedFeedbackMeta()
  const catLabelEn = { bug: 'Bug', suggestion: 'Suggestion', false_positive: 'False Positive', other: 'Other' }[validCat]
  const catLabelLocal = dict.fbCats?.[validCat] || catLabelEn
  const firstLine = cleanBody.split(/\r?\n/)[0].slice(0, 60)
  const issueTitle = `[${catLabelEn}] ${firstLine || 'Doctor for Orca feedback'}`
  const mdLines = [
    `### ${catLabelLocal} (${catLabelEn})`,
    '',
    cleanBody,
    '',
    ...(cleanContact ? [`- **Contact**: ${cleanContact}`] : []),
    '',
    '### Anonymized Environment Metadata',
    `- **Doctor Version**: v${meta.version}`,
    `- **Language**: ${meta.lang}`,
    `- **Theme**: ${meta.theme}`,
    `- **OS**: ${meta.os}`,
    `- **Error Code**: ${meta.errorCode}`,
    '- **Privacy**: Generated locally without screenshots, chat contents, room names, file paths, or credentials.',
  ]
  const markdown = mdLines.join('\n')
  const query = [
    `title=${encodeURIComponent(issueTitle)}`,
    `body=${encodeURIComponent(markdown.slice(0, 1800))}`,
    `labels=${encodeURIComponent(validCat === 'bug' ? 'bug' : 'feedback')}`,
  ].join('&')
  return {
    category: validCat,
    meta,
    title: issueTitle,
    markdown,
    issueUrl: `${DOCTOR_REPO_ISSUES_URL}?${query}`,
  }
}

function renderFeedbackDialogLabels() {
  const dict = t()
  if ($('feedbackDialogTitle')) $('feedbackDialogTitle').textContent = dict.fbTitle
  if ($('feedbackDialogSub')) $('feedbackDialogSub').textContent = dict.fbSub
  if ($('feedbackCloseBtn')) $('feedbackCloseBtn').setAttribute('aria-label', dict.fbCloseAria)
  if ($('feedbackCatLabel')) $('feedbackCatLabel').textContent = dict.fbCatLabel
  if ($('feedbackBodyLabel')) $('feedbackBodyLabel').textContent = dict.fbBodyLabel
  if ($('feedbackBodyInput')) $('feedbackBodyInput').placeholder = dict.fbBodyPlaceholder
  if ($('feedbackContactLabel')) $('feedbackContactLabel').textContent = dict.fbContactLabel
  if ($('feedbackContactInput')) $('feedbackContactInput').placeholder = dict.fbContactPlaceholder
  if ($('feedbackPrivacyNote')) $('feedbackPrivacyNote').textContent = dict.fbPrivacyNote
  if ($('feedbackCancelBtn')) $('feedbackCancelBtn').textContent = dict.fbCancel
  if ($('feedbackSubmitBtn')) $('feedbackSubmitBtn').textContent = dict.fbSubmit
  if ($('feedbackOpenIssueBtn')) $('feedbackOpenIssueBtn').textContent = dict.fbOpenIssue
  if ($('feedbackCopyAgainBtn')) $('feedbackCopyAgainBtn').textContent = dict.fbCopyAgain
  if ($('feedbackDoneBtn')) $('feedbackDoneBtn').textContent = dict.fbDone

  const group = $('feedbackCatGroup')
  if (group) {
    for (const btn of group.querySelectorAll?.('[data-fb-cat]') || []) {
      const cat = btn.dataset?.fbCat || btn.getAttribute?.('data-fb-cat')
      if (cat && dict.fbCats?.[cat]) btn.textContent = dict.fbCats[cat]
      const sel = cat === feedbackCategory
      btn.classList?.toggle('is-selected', sel)
      btn.setAttribute?.('aria-checked', sel ? 'true' : 'false')
    }
  }

  const metaBox = $('feedbackMetaPreview')
  if (metaBox) {
    const meta = collectSanitizedFeedbackMeta()
    replaceContent(metaBox,
      element('div', { class: 'fb-meta-title' }, dict.fbMetaTitle),
      element('div', { class: 'fb-meta-chips mono' },
        element('span', { class: 'fb-meta-chip' }, `${dict.fbMetaVersion}: v${meta.version}`),
        element('span', { class: 'fb-meta-chip' }, `${dict.fbMetaLang}: ${meta.lang}`),
        element('span', { class: 'fb-meta-chip' }, `${dict.fbMetaTheme}: ${meta.theme}`),
        element('span', { class: 'fb-meta-chip' }, `${dict.fbMetaOs}: ${meta.os}`),
        element('span', { class: 'fb-meta-chip' }, `${dict.fbMetaErr}: ${meta.errorCode}`),
      ),
    )
  }
}

function updateFeedbackCharCount() {
  const input = $('feedbackBodyInput')
  const counter = $('feedbackCharCounter')
  if (!input || !counter) return
  const len = String(input.value || '').length
  counter.textContent = `${len} / ${FEEDBACK_MAX_CHARS}`
  counter.classList.toggle('is-near-limit', len >= FEEDBACK_MAX_CHARS - 40)
}

function openFeedbackDialog() {
  const dlg = $('feedbackDialog')
  if (!dlg) return
  lastFeedbackDraft = null
  if ($('feedbackForm')) $('feedbackForm').hidden = false
  if ($('feedbackReceipt')) $('feedbackReceipt').hidden = true
  if ($('feedbackErrorNote')) {
    $('feedbackErrorNote').hidden = true
    $('feedbackErrorNote').textContent = ''
  }
  renderFeedbackDialogLabels()
  updateFeedbackCharCount()
  if (typeof dlg.showModal === 'function') {
    if (!dlg.open) dlg.showModal()
  } else {
    dlg.open = true
    dlg.setAttribute?.('open', '')
  }
  $('feedbackBodyInput')?.focus?.()
}

function closeFeedbackDialog() {
  const dlg = $('feedbackDialog')
  if (!dlg) return
  if (typeof dlg.close === 'function') {
    if (dlg.open) dlg.close()
  } else {
    dlg.open = false
    dlg.removeAttribute?.('open')
  }
}

async function submitFeedbackForm() {
  const dict = t()
  const bodyEl = $('feedbackBodyInput')
  const contactEl = $('feedbackContactInput')
  const errEl = $('feedbackErrorNote')
  const rawBody = String(bodyEl?.value || '').trim()
  if (rawBody.length < 4) {
    if (errEl) {
      errEl.textContent = dict.fbErrEmpty
      errEl.hidden = false
    }
    bodyEl?.focus?.()
    return null
  }
  if (errEl) {
    errEl.hidden = true
    errEl.textContent = ''
  }
  const submission = buildFeedbackSubmission({
    category: feedbackCategory,
    body: rawBody,
    contact: contactEl?.value || '',
  })
  lastFeedbackDraft = submission
  const copyRes = await writeClipboardReliable(submission.markdown)
  if ($('feedbackForm')) $('feedbackForm').hidden = true
  if ($('feedbackReceipt')) $('feedbackReceipt').hidden = false
  if ($('feedbackReceiptTitle')) {
    $('feedbackReceiptTitle').textContent = copyRes.ok ? dict.fbReceiptTitle : dict.fbReceiptTitleManual
  }
  if ($('feedbackReceiptPreview')) {
    $('feedbackReceiptPreview').textContent = submission.markdown
  }
  if (bodyEl) bodyEl.value = ''
  updateFeedbackCharCount()
  return { ...submission, copied: copyRes.ok }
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
    const ver = snap.pluginVersion || '2.0.1'
    const isFast = snap.pollMode === 'fast'
    const interval = snap.pollIntervalSeconds || (isFast ? 15 : 60)
    const rateTxt = isFast ? dict.pollLive(interval) : dict.pollBg(interval)
    verEl.textContent = `v${ver}`
    verEl.classList.toggle('is-slow', !isFast)
    verEl.title = `Doctor for Orca v${ver} · ${rateTxt}`
  }

  renderHeaderAndMatrix(snap)
  renderHeroPod(snap)
  renderSmartTriage(snap)
  renderDrawerDockMeta(snap)
  renderFindings(snap)
  renderVitalsBand(snap)
  renderAutoSlim(snap)
  void refreshAutoSlim()
  renderDeckTabs(snap)
  renderOptimizerSettings(snap)
  renderWorktreeHygiene(snap)
  renderConsultSection(snap)
  renderDimensions(snap)
  renderGuardsFooter(snap)
}

const copyButtonTimers = new WeakMap()

function flashCopiedButton(btn) {
  if (!btn) return
  const prevTimer = copyButtonTimers.get(btn)
  if (prevTimer) clearTimeout(prevTimer)
  if (!btn.dataset) btn.dataset = {}
  if (!btn.dataset.origLabel) {
    btn.dataset.origLabel = String(btn.textContent || '')
  }
  btn.textContent = t().copiedBadge
  btn.classList?.add('is-copied')
  const timer = setTimeout(() => {
    if (btn.dataset?.origLabel) btn.textContent = btn.dataset.origLabel
    btn.classList?.remove('is-copied')
    copyButtonTimers.delete(btn)
  }, 1800)
  timer?.unref?.()
  copyButtonTimers.set(btn, timer)
}

function copyViaExecCommand(text) {
  if (!text || typeof document?.execCommand !== 'function') return false
  const mount = document.body || document.documentElement
  if (!mount || typeof mount.appendChild !== 'function') return false
  const prevActive = document.activeElement
  const area = document.createElement('textarea')
  area.setAttribute('readonly', '')
  area.setAttribute('aria-hidden', 'true')
  area.value = text
  area.textContent = text
  if (area.style) {
    area.style.position = 'fixed'
    area.style.left = '-9999px'
    area.style.top = '0'
    area.style.opacity = '0'
  }
  let copyFired = false
  const onCopy = (evt) => {
    copyFired = true
    if (evt?.clipboardData && typeof evt.clipboardData.setData === 'function') {
      try {
        evt.clipboardData.setData('text/plain', text)
        evt.preventDefault?.()
      } catch {
        // ignore restricted clipboardData
      }
    }
  }
  let ok = false
  try {
    document.addEventListener?.('copy', onCopy)
    area.addEventListener?.('copy', onCopy)
    mount.appendChild(area)
    area.focus?.({ preventScroll: true })
    area.select?.()
    area.setSelectionRange?.(0, text.length)
    const activeSupported = typeof document.activeElement !== 'undefined'
    const focusOk = !activeSupported || document.activeElement === area
    const selectionSupported =
      typeof area.selectionStart === 'number' && typeof area.selectionEnd === 'number'
    const selectionOk = !selectionSupported || (area.selectionEnd - area.selectionStart) === text.length
    if (focusOk && selectionOk) {
      const execOk = Boolean(document.execCommand('copy'))
      ok = execOk && copyFired
    }
  } catch {
    ok = false
  } finally {
    try {
      document.removeEventListener?.('copy', onCopy)
      area.removeEventListener?.('copy', onCopy)
    } catch {
      // ignore listener cleanup error
    }
    try {
      if (typeof area.remove === 'function') area.remove()
      else mount.removeChild?.(area)
    } catch {
      // ignore cleanup error
    }
    try {
      prevActive?.focus?.({ preventScroll: true })
    } catch {
      // ignore focus restore error
    }
  }
  return ok
}

async function writeClipboardReliable(text, options = {}) {
  const payload = String(text ?? '')
  const useHandoffTemplate = options.templateId === 'handoff_md'
  if (!payload && !useHandoffTemplate) return { ok: false, method: 'manual' }

  // 1. Prefer native Orca host clipboard API when available
  if (payload && typeof api?.clipboard?.writeText === 'function') {
    try {
      await api.clipboard.writeText(payload)
      return { ok: true, method: 'host' }
    } catch {
      // continue to browser / worker fallbacks
    }
  }

  // 2. Initiate browser Clipboard API synchronously inside the click gesture
  let navPromise = null
  if (payload && typeof navigator !== 'undefined' && typeof navigator?.clipboard?.writeText === 'function') {
    try {
      navPromise = navigator.clipboard.writeText(payload)
    } catch {
      navPromise = null
    }
  }

  if (navPromise) {
    try {
      await navPromise
      return { ok: true, method: 'navigator' }
    } catch {
      // fall through to sandbox-aware worker / execCommand fallbacks
    }
  }

  const tryWorkerCopy = async () => {
    if (typeof api?.plugin?.request !== 'function') return false
    try {
      const req = useHandoffTemplate
        ? { templateId: 'handoff_md', lang: currentLang, ...(payload ? { text: payload } : {}) }
        : { text: payload }
      const res = await api.plugin.request('doctor.copyText', req)
      return Boolean(res?.ok)
    } catch {
      return false
    }
  }

  // In sandboxed opaque-origin frames (origin === 'null'), prefer the trusted-worker OS clipboard
  // helper (verified by real exit code) before execCommand, falling back to execCommand only when
  // the worker lacks a desktop clipboard utility (e.g. headless remote server).
  const isSandboxedFrame =
    typeof globalThis !== 'undefined' &&
    globalThis.origin === 'null' &&
    typeof api?.plugin?.request === 'function'

  if (isSandboxedFrame) {
    if (await tryWorkerCopy()) {
      return { ok: true, method: 'worker' }
    }
    if (payload && copyViaExecCommand(payload)) {
      return { ok: true, method: 'execCommand' }
    }
    return { ok: false, method: 'manual' }
  }

  // 3. Non-sandboxed browser fallback: verified offscreen textarea + document.execCommand('copy')
  if (payload && copyViaExecCommand(payload)) {
    return { ok: true, method: 'execCommand' }
  }

  // 4. Trusted-worker OS clipboard fallback (pbcopy / wl-copy / xclip / clip via stdin)
  if (await tryWorkerCopy()) {
    return { ok: true, method: 'worker' }
  }

  return { ok: false, method: 'manual' }
}

async function copyTextWithFeedback(text, copiedMsg, fallbackMsg, options = {}) {
  const res = await writeClipboardReliable(text, options)
  if (res.ok) {
    flashCopiedButton(options.triggerBtn)
    showBanner('ok', copiedMsg, options.showCode ? text : '')
    return true
  }
  showManualCopyBanner(fallbackMsg || t().copyFallback, text)
  return false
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
  let nextSkin = currentSkin
  let nextTheme = currentTheme
  if (currentTheme === 'light') {
    nextTheme = 'dark'
    nextSkin = 'obsidian'
  } else if (currentSkin === 'obsidian') {
    nextTheme = 'dark'
    nextSkin = 'carbon'
  } else {
    nextTheme = 'light'
    nextSkin = 'obsidian'
  }
  applyTheme(nextTheme)
  applySkin(nextSkin)
  applyStaticLabels()
  if (snapshot) {
    renderAll({ ...snapshot, skin: nextSkin })
  }
  if (!api?.plugin) return
  switchingSkin = true
  const btn = $('skinBtn')
  if (btn) btn.disabled = true
  try {
    await api.plugin.request('doctor.setSkin', { skin: nextSkin })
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
    void refreshAutoSlim(true)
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

function removeFindingByActionLocally(snap, action) {
  if (!snap || !Array.isArray(snap.findings)) return snap
  const beforeByDim = new Map()
  for (const f of snap.findings) {
    if (f?.dimension) beforeByDim.set(f.dimension, (beforeByDim.get(f.dimension) || 0) + 1)
  }
  const kept = snap.findings.filter((f) => f.fixAction !== action)
  if (kept.length === snap.findings.length) return snap
  const removed = snap.findings.length - kept.length
  const sevAfterByDim = new Map()
  for (const f of kept) {
    if (!f?.dimension) continue
    const prev = sevAfterByDim.get(f.dimension)
    if (f.severity === 'error') sevAfterByDim.set(f.dimension, 'error')
    else if (prev !== 'error') sevAfterByDim.set(f.dimension, 'warning')
  }
  let clearedBadDims = 0
  const dimensions = Array.isArray(snap.dimensions)
    ? snap.dimensions.map((d) => {
      if ((beforeByDim.get(d.id) || 0) === 0) return d
      const nextStatus = sevAfterByDim.get(d.id) || (d.homeChatScan === 'incomplete' ? 'warning' : 'ok')
      if (d.status !== 'ok' && nextStatus === 'ok') clearedBadDims += 1
      return d.status === nextStatus ? d : { ...d, status: nextStatus }
    })
    : snap.dimensions
  const errorCount = kept.filter((f) => f.severity === 'error').length
  const warningCount = kept.filter((f) => f.severity === 'warning').length
  const fixableCount = kept.filter((f) => f.fixable).length
  const totalDimensions = Number(snap.summary?.totalDimensions) || (Array.isArray(dimensions) ? dimensions.length : 0)
  const prevPassed = Number(snap.summary?.passedDimensions) || 0
  const passedDimensions = totalDimensions > 0
    ? Math.min(totalDimensions, Math.max(0, prevPassed + clearedBadDims))
    : prevPassed
  const hasIncompleteDim = Array.isArray(dimensions) && dimensions.some((d) => d?.homeChatScan === 'incomplete')
  const status =
    errorCount > 0
      ? 'error'
      : warningCount > 0 || hasIncompleteDim || (totalDimensions > 0 && passedDimensions < totalDimensions)
        ? 'warning'
        : 'healthy'
  return {
    ...snap,
    status,
    dismissedCount: (Number(snap.dismissedCount) || 0) + removed,
    summary: {
      ...(snap.summary || {}),
      ...(totalDimensions > 0 ? { passedDimensions } : {}),
      errorCount,
      warningCount,
      fixableCount,
    },
    ...(dimensions !== undefined ? { dimensions } : {}),
    findings: kept,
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
    const dict = t()
    if (res?.ok) {
      const isCleanTab = action.startsWith('open_clean_tab:')
      let nextSnap = res.snapshot || snapshot
      if (isCleanTab && nextSnap) {
        nextSnap = removeFindingByActionLocally(nextSnap, action)
      }
      if (nextSnap) renderAll(nextSnap)
      showBanner('ok', res.message || (isCleanTab ? dict.openCleanTabOk : dict.fixOkDefault))
    } else {
      if (res?.errorCode) recordSafeErrorCode(res.errorCode)
      if (res?.delegationSuggested === true && action.startsWith('move_automation_runs_in:')) {
        delegatedAutoActions.set(action, {
          action,
          targetBot: res?.targetBot || '',
          reason: res?.reason || res?.humanMessage || res?.message || '',
          errorCode: res?.errorCode || '',
        })
      }
      if (res?.snapshot) renderAll(res.snapshot)
      const shownMsg = res?.humanMessage || res?.message || dict.fixErrDefault
      failedFixMessages.set(action, shownMsg)
      if (snapshot) {
        renderHeaderAndMatrix(snapshot)
        renderSmartTriage(snapshot)
        renderFindings(snapshot)
      }
      showBanner('err', shownMsg)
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

async function copyQuiet(text, okMsg, options = {}) {
  const dict = t()
  const res = await writeClipboardReliable(text, options)
  if (res.ok) {
    flashCopiedButton(options.triggerBtn)
    showBanner('ok', okMsg)
    return true
  }
  showManualCopyBanner(dict.copyFallback, text)
  return false
}

function handoffBlocked() {
  const reason = snapshot?.vitals?.workers?.handoff?.blockedReason
  if (!reason) return false
  showBanner('err', reason)
  return true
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

  if (handoffBlocked()) return
  if (fid) {
    if (consultingFindings.has(fid)) return
    consultingFindings.add(fid)
    failedConsultMessages.delete(fid)
    if (confirmReconsultFindingId === fid) confirmReconsultFindingId = ''
    if (snapshot) {
      renderSmartTriage(snapshot)
      renderFindings(snapshot)
    }
    try {
      const res = await api.plugin.request('doctor.consult', { symptom: clean, findingId: fid, force })
      if (res?.ok) {
        const resolvedId = res.findingId || fid
        const recFromSnap = res.snapshot?.consultedFindings?.[resolvedId]
        const nextRec = recFromSnap || {
          key: `finding:${resolvedId}`,
          findingId: resolvedId,
          targetBot: res.targetBot || '',
          dispatchedAt: res.dispatchedAt || Date.now(),
          chatId: res.chatId ?? null,
          subject: clean.slice(0, 60),
        }
        localConsultedFindings.set(resolvedId, nextRec)
        if (res.snapshot) renderAll(res.snapshot)
        else if (snapshot) {
          snapshot = { ...snapshot, consultedFindings: { ...(snapshot.consultedFindings || {}), [resolvedId]: nextRec } }
          renderSmartTriage(snapshot)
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
      if (snapshot) {
        renderSmartTriage(snapshot)
        renderFindings(snapshot)
      }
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

async function doGroupBloatSmartMoveAndCopy(action, cleanSwapText, autoCount, cardKey, triggerBtn) {
  if (!action || gbSmartBusy || fixingActions.has(action) || !api?.plugin) return
  const dict = t()
  gbSmartBusy = true
  fixingActions.add(action)
  gbSmartFeedback = null
  if (snapshot) renderFindings(snapshot)
  try {
    const res = await api.plugin.request('doctor.fix', { action })
    if (res?.ok) {
      const movedCount = Math.max(1, Number(autoCount) || 1)
      let copied = false
      if (cleanSwapText) {
        copied = await copyQuiet(
          cleanSwapText,
          dict.groupBloatMoveCopiedOk(movedCount),
          { triggerBtn, copyId: `${cardKey}:swap-list` },
        )
      }
      gbSmartFeedback = {
        key: cardKey,
        tone: 'ok',
        text: copied ? dict.groupBloatMoveCopiedOk(movedCount) : dict.groupBloatMoveManualCopyOk(movedCount),
      }
      if (res.snapshot) {
        renderAll(res.snapshot)
      } else if (snapshot) {
        renderFindings(snapshot)
      }
      if (copied) showBanner('ok', gbSmartFeedback.text)
    } else {
      if (res?.errorCode) recordSafeErrorCode(res.errorCode)
      if (res?.delegationSuggested === true) {
        const moveIds = action.startsWith('move_group_automations:')
          ? action.slice('move_group_automations:'.length).split(',').map((s) => s.trim()).filter(Boolean)
          : action.startsWith('move_automation_runs_in:')
            ? [action.slice('move_automation_runs_in:'.length).trim()].filter(Boolean)
            : []
        for (const aid of moveIds) {
          delegatedAutoActions.set(`move_automation_runs_in:${aid}`, {
            action: `move_automation_runs_in:${aid}`,
            targetBot: res?.targetBot || '',
            reason: res?.reason || res?.humanMessage || res?.message || '',
            errorCode: res?.errorCode || '',
          })
        }
      }
      const msg = res?.humanMessage || res?.message || dict.fixErrDefault
      gbSmartFeedback = { key: cardKey, tone: 'err', text: msg }
      if (res?.snapshot) {
        renderAll(res.snapshot)
      } else if (snapshot) {
        renderSmartTriage(snapshot)
        renderFindings(snapshot)
      }
      showBanner('err', msg)
    }
  } catch (err) {
    const msg = err?.message || String(err)
    gbSmartFeedback = { key: cardKey, tone: 'err', text: dict.fixCallErr(msg) }
    if (snapshot) renderFindings(snapshot)
    showBanner('err', dict.fixCallErr(msg))
  } finally {
    gbSmartBusy = false
    fixingActions.delete(action)
    if (snapshot) renderFindings(snapshot)
  }
}

async function doGroupBloatCopySwap(text, cardKey, triggerBtn, okMsg) {
  if (!text) return
  const dict = t()
  const msg = okMsg || dict.groupBloatCopiedSwapHint
  const copied = await copyQuiet(text, msg, { triggerBtn, copyId: `${cardKey}:swap-list` })
  if (copied && cardKey) {
    gbSmartFeedback = { key: cardKey, tone: 'ok', text: msg }
    if (snapshot) renderFindings(snapshot)
  }
}

async function doOpenConsultChat(targetBot, chatId) {
  if (!targetBot || !chatId || openingConsultChatId || !api?.plugin) return
  openingConsultChatId = chatId
  if (snapshot) {
    renderSmartTriage(snapshot)
    renderFindings(snapshot)
  }
  try {
    const res = await api.plugin.request('doctor.openConsultChat', { targetBot, chatId })
    showBanner(res?.ok ? 'ok' : 'err', res?.message || 'OK')
  } catch (err) {
    showBanner('err', t().openConsultErr(err?.message || String(err)))
  } finally {
    openingConsultChatId = ''
    if (snapshot) {
      renderSmartTriage(snapshot)
      renderFindings(snapshot)
    }
  }
}

async function doProposeBot() {
  if (proposingBot || !api?.plugin || handoffBlocked()) return
  proposingBot = true
  if (snapshot) renderConsultSection(snapshot)
  try {
    const res = await api.plugin.request('doctor.proposeBot')
    if (snapshot && res?.ok && res.requestedAt) snapshot.proposeBotRequestedAt = res.requestedAt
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
  await copyTextWithFeedback(cmd, dict.cliCopied, dict.cliFallback, { triggerBtn: $('copyCliBtn'), showCode: true })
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

$('rankExpandBtn')?.addEventListener('click', () => {
  rankDetailsExpanded = !rankDetailsExpanded
  if (snapshot) renderSmartTriage(snapshot)
  else {
    const p = $('rankDetailsPanel')
    if (p) p.hidden = !rankDetailsExpanded
    applyStaticLabels()
  }
})

$('smartTriageBody')?.addEventListener('click', (e) => {
  const healBtn = e.target.closest('[data-st-smart-heal]')
  if (healBtn) {
    void doSmartHeal()
    return
  }
  const clearReceiptBtn = e.target.closest('[data-st-clear-receipt]')
  if (clearReceiptBtn) {
    smartHealReceipt = null
    if (snapshot) renderSmartTriage(snapshot)
    return
  }
  const aiBtn = e.target.closest('[data-st-delegate-ai]')
  if (aiBtn) {
    void doDelegateAiQueue(aiBtn.dataset.stDelegateAi === 'force')
    return
  }
  const openBtn = e.target.closest('[data-open-consult-chat]')
  if (openBtn) {
    void doOpenConsultChat(openBtn.dataset.openConsultBot, openBtn.dataset.openConsultChat)
    return
  }
  const copyRosterBtn = e.target.closest('[data-st-copy-roster]')
  if (copyRosterBtn && copyRosterBtn.dataset.stCopyRoster) {
    const roomName = copyRosterBtn.dataset.stRoomName || ''
    const okMsg = roomName ? t().groupBloatCopiedOneHint(roomName) : t().groupBloatCopiedSwapHint
    void copyQuiet(copyRosterBtn.dataset.stCopyRoster, okMsg, { triggerBtn: copyRosterBtn })
    return
  }
  const openCnBtn = e.target.closest('[data-st-open-cleannest]')
  if (openCnBtn) {
    void openCleanNestRepo()
    return
  }
  const openWtBtn = e.target.closest('[data-st-open-worktree]')
  if (openWtBtn) {
    if (activeBottomDrawer !== 'vitals') switchBottomDrawer('vitals')
    const det = $('worktreeHygieneDetails')
    if (det) {
      det.hidden = false
      det.open = true
      scrollToItem(det)
    }
  }
})

$('drawerTabBar')?.addEventListener('click', (e) => {
  const fbBtn = e.target.closest('[data-open-feedback]')
  if (fbBtn) {
    openFeedbackDialog()
    return
  }
  const tabBtn = e.target.closest('[data-drawer-tab]')
  if (tabBtn && tabBtn.dataset.drawerTab) {
    switchBottomDrawer(tabBtn.dataset.drawerTab)
  }
})

$('feedbackCloseBtn')?.addEventListener('click', () => closeFeedbackDialog())
$('feedbackCancelBtn')?.addEventListener('click', () => closeFeedbackDialog())
$('feedbackDoneBtn')?.addEventListener('click', () => closeFeedbackDialog())

$('feedbackCatGroup')?.addEventListener('click', (e) => {
  const chip = e.target.closest('[data-fb-cat]')
  if (!chip || !chip.dataset.fbCat) return
  feedbackCategory = chip.dataset.fbCat
  renderFeedbackDialogLabels()
})

$('feedbackBodyInput')?.addEventListener('input', () => {
  updateFeedbackCharCount()
  if ($('feedbackErrorNote')) $('feedbackErrorNote').hidden = true
})

// IME-safe shortcut (Cmd/Ctrl+Enter) without hijacking CJK composition confirmation Enter
$('feedbackBodyInput')?.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
    if (e.isComposing || e.keyCode === 229) return
    e.preventDefault()
    void submitFeedbackForm()
  }
})

$('feedbackContactInput')?.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.isComposing || e.keyCode === 229)) {
    e.preventDefault()
  }
})

$('feedbackForm')?.addEventListener('submit', (e) => {
  e.preventDefault()
  void submitFeedbackForm()
})

$('feedbackCopyAgainBtn')?.addEventListener('click', () => {
  if (lastFeedbackDraft?.markdown) {
    void copyTextWithFeedback(lastFeedbackDraft.markdown, t().copiedBadge, t().copyFallback, {
      triggerBtn: $('feedbackCopyAgainBtn'),
    })
  }
})

$('feedbackOpenIssueBtn')?.addEventListener('click', async () => {
  if (!lastFeedbackDraft?.issueUrl) return
  const url = lastFeedbackDraft.issueUrl
  try {
    if (api?.shell?.openExternal) {
      await api.shell.openExternal(url)
      return
    }
  } catch {
    // fallback below
  }
  try {
    globalThis.open?.(url, '_blank', 'noopener,noreferrer')
  } catch {
    await copyTextWithFeedback(url, t().copiedBadge, t().copyFallback, { triggerBtn: $('feedbackOpenIssueBtn') })
  }
})

// Safari / legacy fallback for <dialog closedby="any"> backdrop light-dismiss
const feedbackDialogEl = $('feedbackDialog')
if (feedbackDialogEl && (typeof HTMLDialogElement === 'undefined' || !('closedBy' in HTMLDialogElement.prototype))) {
  feedbackDialogEl.addEventListener('click', (event) => {
    if (event.target !== feedbackDialogEl) return
    const rect = feedbackDialogEl.getBoundingClientRect?.()
    if (!rect) return
    const inside =
      rect.top <= event.clientY &&
      event.clientY <= rect.top + rect.height &&
      rect.left <= event.clientX &&
      event.clientX <= rect.left + rect.width
    if (!inside) closeFeedbackDialog()
  })
}

$('heroSmoothSub')?.addEventListener('click', () => {
  if (activeBottomDrawer !== 'vitals') switchBottomDrawer('vitals')
  const det = $('optimizerSettingsDetails')
  if (det instanceof HTMLDetailsElement) {
    det.open = true
    scrollToItem(det)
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
  void copyTextWithFeedback(cmd, t().cmdCopied, t().copyFallback, { triggerBtn: btn })
})

$('optimizerSettingsToolbar')?.addEventListener('click', (e) => {
  const copyBtn = e.target.closest('[data-copy-settings]')
  if (copyBtn && snapshot) {
    const checks = (snapshot.telemetry?.optimizer?.settingChecks || []).filter((c) => c.status === 'warn')
    if (checks.length) {
      const lines = checks.map((c, idx) => `${idx + 1}. ${c.title} — ${c.recommended} (${c.path})`)
      void copyTextWithFeedback(lines.join('\n'), t().settingsChecklistCopied, t().copyFallback, { triggerBtn: copyBtn })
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
  if (act === 'brew') void copyTextWithFeedback(CLEANNEST_BREW_CMD, dict.cnBrewCopied, dict.copyFallback, { triggerBtn: btn, showCode: true })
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
  if (cmd) void copyTextWithFeedback(cmd, t().cmdCopied, t().copyFallback, { triggerBtn: btn })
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
    if (activeBottomDrawer !== 'details') switchBottomDrawer('details')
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
      scrollToItem(card)
      return
    }
    const dimsDrawer = $('dimsDetails')
    if (dimsDrawer instanceof HTMLDetailsElement) dimsDrawer.open = true
    if (dimId) {
      openDimensions.add(dimId)
      const target = document.getElementById(`dim-${dimId}`)
      if (target instanceof HTMLDetailsElement) {
        target.open = true
        scrollToItem(target)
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

$('batchOptimizeBar')?.addEventListener('click', (e) => {
  const muteBtn = e.target.closest('[data-mute-ids]')
  if (muteBtn) {
    e.preventDefault()
    e.stopPropagation()
    void doDismissFindings([muteBtn.dataset.muteIds || ''])
    return
  }
  const fixAllBtn = e.target.closest('[data-fix-all]')
  if (fixAllBtn) {
    void doFixAll()
    return
  }
  const restoreBtn = e.target.closest('[data-restore-dismissed]')
  if (restoreBtn) {
    void doRestoreDismissed()
  }
})

$('findingsBody')?.addEventListener('click', (e) => {
  const fixAllBtn = e.target.closest('[data-fix-all]')
  if (fixAllBtn) {
    void doFixAll()
    return
  }
  const muteBtn = e.target.closest('[data-mute-ids]')
  if (muteBtn) {
    e.preventDefault()
    e.stopPropagation()
    void doDismissFindings([muteBtn.dataset.muteIds || ''])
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
  const gbToggleBtn = e.target.closest('[data-gb-toggle-details]')
  if (gbToggleBtn && gbToggleBtn.dataset.gbToggleDetails) {
    const key = gbToggleBtn.dataset.gbToggleDetails
    const willOpen = !openMoreKeys.has(key)
    if (willOpen) openMoreKeys.add(key)
    else openMoreKeys.delete(key)
    const dict = t()
    const card = gbToggleBtn.closest('.gb-deck')
    if (card) {
      for (const ctrl of card.querySelectorAll(`[data-gb-toggle-details="${key}"]`)) {
        ctrl.setAttribute('aria-expanded', willOpen ? 'true' : 'false')
        if (ctrl.classList.contains('is-gb-more')) {
          ctrl.textContent = willOpen ? dict.groupBloatDetailsCollapse : dict.groupBloatDetailsToggle
        }
      }
      const drawer = card.querySelector('details.gb-details-drawer')
      if (drawer) drawer.open = willOpen
    }
    return
  }
  const gbMoveBtn = e.target.closest('[data-gb-move-copy]')
  if (gbMoveBtn && gbMoveBtn.dataset.gbMoveCopy) {
    const card = gbMoveBtn.closest('.gb-deck')
    const drawer = card?.querySelector('details.gb-details-drawer')
    const cardKey = drawer?.dataset.moreKey || 'group-chat-bloat-freeze-deck'
    void doGroupBloatSmartMoveAndCopy(
      gbMoveBtn.dataset.gbMoveCopy,
      gbMoveBtn.dataset.gbSwapText || '',
      Number(gbMoveBtn.dataset.gbAutoCount) || 1,
      cardKey,
      gbMoveBtn,
    )
    return
  }
  const gbCopySwapBtn = e.target.closest('[data-gb-copy-swap]')
  if (gbCopySwapBtn && gbCopySwapBtn.dataset.gbCopySwap) {
    const card = gbCopySwapBtn.closest('.gb-deck')
    const drawer = card?.querySelector('details.gb-details-drawer')
    const cardKey = drawer?.dataset.moreKey || 'group-chat-bloat-freeze-deck'
    void doGroupBloatCopySwap(gbCopySwapBtn.dataset.gbCopySwap, cardKey, gbCopySwapBtn)
    return
  }
  const gbCopyOneBtn = e.target.closest('[data-gb-copy-one]')
  if (gbCopyOneBtn && gbCopyOneBtn.dataset.gbCopyOne) {
    const roomName = gbCopyOneBtn.dataset.gbRoomName || ''
    const okMsg = roomName ? t().groupBloatCopiedOneHint(roomName) : t().groupBloatCopiedSwapHint
    void copyQuiet(gbCopyOneBtn.dataset.gbCopyOne, okMsg, {
      triggerBtn: gbCopyOneBtn,
      copyId: gbCopyOneBtn.dataset.copyId || '',
    })
    return
  }
  const gbHandoffBtn = e.target.closest('[data-gb-handoff]')
  if (gbHandoffBtn && gbHandoffBtn.dataset.gbHandoff && snapshot) {
    const fid = gbHandoffBtn.dataset.gbHandoff
    const groupFindingsList = (snapshot.findings || []).filter((x) => x && x.groupBloat)
    const lead = groupFindingsList.find((x) => x.id === fid) || groupFindingsList[0]
    if (lead) {
      const swapSummary = buildGroupSwapListText(groupFindingsList.length > 1 ? groupFindingsList : [lead], { includeSchedules: true })
      const prefix = currentLang === 'en'
        ? 'Help coordinate replacing these oversized group chats (do not remove single bots):'
        : '请协助跟进以下膨胀群聊的新群替换（请勿单独移出成员）：'
      void doConsult(`${prefix}\n${swapSummary}`, lead.id)
    }
    return
  }
  const toggleMoreBtn = e.target.closest('[data-toggle-more]')
  if (toggleMoreBtn && toggleMoreBtn.dataset.toggleMore) {
    const key = toggleMoreBtn.dataset.toggleMore
    const willOpen = !openMoreKeys.has(key)
    if (willOpen) openMoreKeys.add(key)
    else openMoreKeys.delete(key)
    toggleMoreBtn.setAttribute('aria-expanded', willOpen ? 'true' : 'false')
    if (!toggleMoreBtn.classList.contains('is-gb-more')) {
      toggleMoreBtn.textContent = `${t().more} ${willOpen ? '▴' : '▾'}`
    }
    const card = toggleMoreBtn.closest('.gb-room-card, .tri-card, .tri-later-item')
    const details = card?.querySelector('details.tri-more')
    if (details) details.open = willOpen
    return
  }
  const copyCmdBtn = e.target.closest('[data-copy-cmd]')
  if (copyCmdBtn && copyCmdBtn.dataset.copyCmd) {
    const copyId = copyCmdBtn.dataset.copyId || ''
    const isHandoff = copyId === 'copy-handoff-md'
    const okMsg = isHandoff ? t().handoffCopied : t().cmdCopied
    void copyQuiet(copyCmdBtn.dataset.copyCmd, okMsg, {
      triggerBtn: copyCmdBtn,
      copyId,
      ...(isHandoff ? { templateId: 'handoff_md' } : {}),
    })
    return
  }
  const copyStepsBtn = e.target.closest('[data-copy-steps]')
  if (copyStepsBtn && snapshot) {
    const g = groupFindings(snapshot.findings).find((x) => x.key === copyStepsBtn.dataset.copySteps)
    if (g) {
      const steps = mergeGroupSteps(g.items)
      const header = g.items.length > 1 ? g.lead.groupTitle || g.lead.title : g.lead.title
      void copyQuiet([header, ...steps.map((s, i) => `${i + 1}. ${s}`)].join('\n'), t().stepsCopied, { triggerBtn: copyStepsBtn })
    }
    return
  }
  const copyIssueBtn = e.target.closest('[data-copy-issue]')
  if (copyIssueBtn && snapshot) {
    const g = groupFindings(snapshot.findings).find((x) => x.key === copyIssueBtn.dataset.copyIssue)
    const draft = g ? g.items.map((f) => f.issueDraft).find((d) => d && d.title && d.body) : null
    if (draft) void copyQuiet(`${draft.title}\n\n${draft.body}`, t().issueCopied, { triggerBtn: copyIssueBtn })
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

const autoSlimToggle = $('autoSlimToggle')
const autoSlimApply = $('autoSlimApply')
if (autoSlimToggle) {
  autoSlimToggle.addEventListener('change', async () => {
    const previous = !autoSlimToggle.checked
    autoSlimToggle.disabled = true
    try {
      const res = await api?.plugin?.request('doctor.autoSlim', { action: autoSlimToggle.checked ? 'enable' : 'disable' })
      if (!res?.ok) throw new Error(res?.message || t().autoSlimFailed('toggle'))
      if (res?.snapshot) renderAll(res.snapshot)
      void refreshAutoSlim(true)
    } catch (error) {
      autoSlimToggle.checked = previous
      if ($('autoSlimCard')) $('autoSlimCard').dataset.state = 'error'
      showBanner('error', t().autoSlimFailed(String(error?.message || '').trim()))
    } finally { autoSlimToggle.disabled = false; applyStaticLabels() }
  })
}
if (autoSlimApply) {
  autoSlimApply.addEventListener('click', async () => {
    autoSlimApply.disabled = true
    autoSlimApply.textContent = t().autoSlimApplying
    try {
      const res = await api?.plugin?.request('doctor.autoSlim', { action: 'apply' })
      if (!res?.ok) throw new Error(res?.message || t().autoSlimFailed('apply'))
      if (res?.snapshot) renderAll(res.snapshot)
      const skipReason = /disabled/i.test(String(res.skipReason || '')) ? t().autoSlimPaused : ''
      showBanner('ok', res.skipped ? t().autoSlimSkipped(skipReason) : t().autoSlimDone)
      void refreshAutoSlim(true)
    } catch (err) { showBanner('error', t().autoSlimFailed(String(err?.message || '').trim())) }
    finally { autoSlimApply.disabled = false; applyStaticLabels() }
  })
}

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
        replaceContent($('findingsBody'), element('p', { class: 'empty-note' }, t().snapshotErr(err?.message || err)))
      }
    })
}
