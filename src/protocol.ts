export type FindingSeverity = 'error' | 'warning'
export type DimensionStatus = 'ok' | 'warning' | 'error'
export type OverallStatus = 'healthy' | 'warning' | 'error'
export type DoctorLang = 'zh' | 'en'
export type DoctorSkin = 'obsidian' | 'carbon'

export interface DoctorIssueDraft {
  title: string
  body: string
}

export interface DoctorCopyCommand {
  id: string
  label: string
  text: string
}

export interface DoctorGroupBloatMember {
  botName: string
  agent: string
  sessionId: string
  status: 'error' | 'warning'
  kb: number
  items: number
  blobKb: number
  /** Share (0-100) of tool output_blob inside the member session's stored bytes. */
  blobPct: number
  warnKb: number
  errKb: number
}

export interface DoctorGroupBloatSchedule {
  id: string
  shortId: string
  name: string
}

/**
 * Group-chat bloat only: one aggregated card per room (group or thread) with the flagged member
 * rows, in-group schedule dark mines, and the projected Mobile first-screen effect of removal.
 */
export interface DoctorGroupBloat {
  groupName: string
  scope: 'group' | 'thread'
  threadName?: string | null
  flaggedCount: number
  totalMembers: number
  memberNames?: string[]
  errorCount: number
  warningCount: number
  firstKb?: number | null
  projectedKb?: number | null
  existingOverflow?: boolean
  members: DoctorGroupBloatMember[]
  automations: DoctorGroupBloatSchedule[]
}

export interface DoctorFindingMetric {
  currentKb: number
  limitKb: number
}

export interface DoctorFinding {
  id: string
  /** Historical exact key and any collision observed before filtering findings. */
  legacyId?: string
  legacyIdAmbiguous?: boolean
  dimension: string
  severity: FindingSeverity
  title: string
  evidence: string
  fixable: boolean
  fixAction: string | null
  fixLabel: string | null
  /** One-line plain summary shown on the card; evidence stays folded. */
  summary?: string
  /** One-line plain-language "what to do" shown without expanding. */
  hint?: string
  /** Ordered manual steps when Doctor cannot apply the fix itself. */
  steps?: string[]
  /** Findings sharing a groupKey are merged into one card. */
  groupKey?: string
  groupTitle?: string
  metric?: DoctorFindingMetric
  /** Anonymized upstream issue draft for Orca-side bugs. */
  issueDraft?: DoctorIssueDraft | null
  /** Safe one-line summary with no message text. */
  safeSummary?: string
  /** Aggregated per-room group bloat payload (v1.9.1+); members stay fine-grained underneath. */
  groupBloat?: DoctorGroupBloat
  /** Owning bot display name when the finding is about one bot. */
  botName?: string
  /** Commands the sidebar can copy. Text is a command, never message contents. */
  copyCommands?: DoctorCopyCommand[]
  /** Finished member reply with journal text but no posted room reply. No message text. */
  lostReply?: DoctorLostReply
  /**
   * Group member bloat only: projected effect on the room's Mobile first screen if the member
   * were removed (Orca freezes its turn items into group messages). `unsafe` means Doctor will
   * not advise "remove and re-add".
   */
  freezeCheck?: { state: 'safe' | 'unsafe' | 'unknown'; firstKb?: number | null; projectedKb?: number | null }
}

export interface DoctorTrendState {
  ready: boolean
  samples: number
  hoursCollected: number
  windowHours: number
  sessionNowMb: number
  sessionDeltaMb: number
  sessionPerDayMb: number
  rendererNowMb: number
  rendererBaseMb: number
  rendererDeltaMb: number
}

export interface DoctorDimension {
  homeChatScan?: 'complete' | 'incomplete'
  homeChatScanReason?: 'missing_live_work' | 'missing_home_record' | 'backend_incomplete' |
    'work_tabs_incomplete' | 'database_unavailable' | 'unsupported_journal_schema' | 'sqlite_error' | null
  id: string
  title: string
  status: DimensionStatus
  summary: string
  details: string[]
}

export interface DoctorDaemonStatus {
  label: string
  pid: number | null
  status: number | null
  ok: boolean
}

export interface DoctorRuntimeVitals {
  appRunning: boolean
  runtimeReachable: boolean
  graphReady: boolean
  pid: number | null
  daemons?: DoctorDaemonStatus[]
  watchdogLoaded?: boolean
  watchdogStatus?: number | null
  mlxLoaded?: boolean
  mlxStatus?: number | null
  museLoaded?: boolean
  museStatus?: number | null
}

export interface DoctorWorkersVitals {
  botCount: number
  activeWorktreeCount: number
  doctorBotExists: boolean
  doctorBotName: string | null
  fallbackBotName?: string | null
  /** Preview only. The worker resolves settings again before sending. */
  handoff?: { targetBot: string; blockedReason: string }
}

export interface DoctorMacVitals {
  available: boolean
  cleannestInstalled?: boolean
  tempNowC: number | null
  temp5mAvgC: number | null
  temp5mMinC: number | null
  temp5mMaxC: number | null
  thermalState: string
  fanRpm: number | null
  cpuPercent?: number | null
  memoryPressure: string
  localModelGb: number | null
  freeReclaimableGb: number | null
  diskFreeGb: number | null
  diskTotalGb?: number | null
  diskUsedPercent?: number | null
  orphanMcpCount: number | null
}

export interface DoctorMacSample {
  ts: number
  tempC: number
  cpuPct: number | null
}

export interface DoctorMemoryBucket {
  kind: string
  label: string
  gb: number
  share: number
}

export interface DoctorBotChatLoad {
  name: string
  folder?: string
  agent: string
  homeSessionId?: string
  items: number
  kb: number
  /** Plain journal payload, excluding tool blobs. */
  payloadKb?: number
  /** All tool output blobs, compressed and plain. */
  blobKb?: number
  /** zstd-framed tool blobs (0x01 prefix or raw zstd magic). */
  zstdKb?: number
  /** Tool blobs that are not zstd. */
  textBlobKb?: number
  blobShare?: number
  backendDbMb?: number
  idleMinutes?: number
  lastActivityAt?: number
  liveWork?: number | null
  lastState?: string | null
  lastOutcome?: string | null
  isIdle?: boolean
  copyCommand?: string
  warnKb: number
  errKb: number
  status: DimensionStatus
  forkCount: number
  botId?: string
  /** Raw launch model. A JSON provider/model array is kept as stored. */
  launchModel?: string
  /** Compact label for the 366px badge. Full launchModel stays on the tooltip. */
  modelLabel?: string
  launchEffort?: string
  /** Home-session options.model. Empty when the session record has no model. */
  activeModel?: string
  activeEffort?: string
  turns24h?: number
  /** Sum of per-turn context window reads over 24h, not billed tokens. */
  contextTokens24h?: number
  peakContextTokens24h?: number
  tokenReportKind?: 'reported' | 'estimated' | 'turns_only' | 'idle'
  mismatches?: DoctorBotLayerMismatch[]
}

export interface DoctorWorkTabLoad {
  sessionId: string
  label: string
  ownerKind: 'bot_thread' | 'workspace_tab'
  botName?: string | null
  agent: string
  model?: string | null
  items: number
  journalKb: number
  backendDbMb: number
  effectiveMb: number
  idleMinutes: number
  liveWork: number | null
  lastState?: string | null
  isIdle: boolean
  status: DimensionStatus
}

export interface DoctorBotLayerMismatch {
  id: string
  severity: FindingSeverity
  layer: 'model' | 'effort' | 'drift'
  reason?: string
  suggestedCommand?: string | null
}

export interface DoctorUnassignedWorkerLoad {
  provider: string
  sessions24h: number
  turns24h: number
  contextTokens24h: number
  tokenReportKind: 'reported' | 'estimated' | 'turns_only' | 'idle'
}

export interface DoctorTokenLedgerSummary {
  windowHours: number
  totalBotTurns24h: number
  totalBotContextTokens24h: number
  totalWorkerTurns24h: number
  totalWorkerContextTokens24h: number
  mismatchBotCount: number
  mismatchTotalCount: number
}

export interface DoctorProviderPoolSummary {
  provider: string
  planType?: string
  sessionUsedPct?: number | null
  weeklyUsedPct?: number | null
  monthlyUsedPct?: number | null
  accountCount?: number
  activePoolPct?: number | null
  balanceText?: string
  status?: string
}

export interface DoctorLostReplyLatest {
  sessionId: string
  turnId: string
  excerptKb: number
  endedAt: number
  copyCommand?: string
  botName?: string
}

export interface DoctorLostReply {
  groupId: string
  groupName: string
  missingReplyCount: number
  latest: DoctorLostReplyLatest
}

export interface DoctorGroupChatLoad {
  groupId: string
  groupName: string
  botId: string
  botName: string
  agent: string
  sessionId: string
  scope?: 'group' | 'thread'
  threadName?: string | null
  items: number
  kb: number
  blobKb?: number
  warnKb: number
  errKb: number
  status: DimensionStatus
}

export interface DoctorCronJob {
  name: string
  agent: string
  rrule: string
  minutes: number[]
  hourly: boolean
  hourSpec: string
}

export interface DoctorAutomationTelemetry {
  enabledCount: number
  cronCount: number
  eventCount: number
  onceCount: number
  cronJobs: DoctorCronJob[]
  collidingMinutes: number[]
}

export interface DoctorOrcaProcessVitals {
  mainMb: number
  rendererMb: number
  otherMb: number
  totalMb: number
  cpuPct: number
}

export interface DoctorWorkspaceLoad {
  worktreeId: string
  worktreeName: string
  repoName: string
  cpuPct: number
  memoryMb: number
  sessionCount: number
  topAgent: string
}

export interface DoctorFleetNode {
  id: string
  name: string
  isLocal: boolean
  status: 'online' | 'strained' | 'offline'
  cpuPercent: number | null
  memoryUsagePercent: number | null
  usedMemoryGb: number | null
  totalMemoryGb: number | null
  activeWorktrees: number
  orcaAppMb: number | null
  note?: string
  lastReadingText?: string
}

export type DoctorOptimizerLevel = 'smooth' | 'moderate' | 'strained'

export interface DoctorOptimizerAction {
  id: string
  action: string
  title: string
  detail: string
  count: number
  reclaimMb: number
  reversible: boolean
}

export interface DoctorOptimizerSettingCheck {
  id: string
  status: 'ok' | 'warn'
  title: string
  current: string
  recommended: string
  path: string
}

export interface DoctorOptimizerMetrics {
  totalTabs: number
  agentTabs: number
  busiestTabWorkspace: string | null
  busiestTabCount: number
  sessionDbMb: number
  sessionWalMb: number
  aiVaultDbMb: number
  mainMb: number
  rendererMb: number
  idleRepoCount: number
  rotatedLogMb: number
  releasableWorkerCount: number
}

export interface DoctorOptimizerState {
  score: number
  level: DoctorOptimizerLevel
  summary: string
  actionableCount: number
  totalReclaimMb: number
  warnSettingsCount: number
  tunableSettingsCount?: number
  metrics: DoctorOptimizerMetrics
  autoActions: DoctorOptimizerAction[]
  manualActions?: Array<{ id: string; message: string; previewCommand: string; manualCommand: string }>
  settingChecks: DoctorOptimizerSettingCheck[]
}

export interface DoctorOptimizeStep {
  action: string
  ok: boolean
  message: string
  reclaimedMb?: number
}

export interface DoctorOptimizeResponse {
  ok: boolean
  action: string
  message: string
  steps?: DoctorOptimizeStep[]
  totalReclaimedMb?: number
  appliedCount?: number
  snapshot: DoctorSnapshot | null
}

export interface DoctorSquashReclaimableWorktree {
  selector: string
  worktreeId: string
  name: string
  path: string
  mergeKind: 'squash' | 'merged'
  headSha: string
  trunkSha: string
  command: string
}

export interface DoctorExclusiveCacheItem {
  worktreeId: string
  worktreeName: string
  path: string
  kind: string
  exclusiveBytes: number
  fileCount: number
}

export interface DoctorExclusiveBuildCache {
  totalExclusiveBytes: number
  totalExclusiveMb: number
  items: DoctorExclusiveCacheItem[]
  truncated: boolean
  deletesFiles: boolean
  cleanNest: {
    site: string
    deletesFiles: boolean
    guidance: string
  }
}

export interface DoctorWorktreeHygiene {
  readOnly: boolean
  deletesFiles: boolean
  writesSqlite: boolean
  squashReclaimable: DoctorSquashReclaimableWorktree[]
  exclusiveBuildCache: DoctorExclusiveBuildCache
}

export interface DoctorUsageStats {
  firstEventAt: number
  sinceText: string
  humanTimeMs: number
  agentTimeMs: number
  humanDays: number
  agentDays: number
  parallelRatio: number | null
  totalAgentsSpawned: number
  totalPRsCreated: number
}

export interface DoctorMachineTokenEngine {
  id: string
  totalTokens: number
  outputTokens: number
  window30dTokens?: number
  share?: number
  estimatedTokens?: boolean
}

export interface DoctorMachineTokenUsage {
  status: 'ok' | 'empty' | 'partial' | 'error'
  partial: boolean
  totalTokens: number
  outputTokens: number
  window30dTokens?: number
  earliestEventMs?: number
  earliest30dMs?: number
  latestEventMs?: number
  activeSpanDays: number
  samplePeriodShort?: boolean
  monthlyTokens: number
  monthlyYi: number
  monthlyBillions: number
  peakDailyTokens: number
  peakDailyYi: number
  peakDailyBillions: number
  peakDailyDate: string | null
  grade: 'SSS' | 'SS' | 'S' | 'A' | 'B' | 'C'
  gradeScale: Array<'SSS' | 'SS' | 'S' | 'A' | 'B' | 'C'>
  tier: { zh: string; en: string }
  tierZh?: string
  tierEn?: string
  note: { zh: string; en: string }
  engines: DoctorMachineTokenEngine[]
}

export interface DoctorTelemetry {
  macHistory: DoctorMacSample[]
  memoryBuckets: DoctorMemoryBucket[]
  botChats: DoctorBotChatLoad[]
  workTabs?: DoctorWorkTabLoad[]
  groupChats?: DoctorGroupChatLoad[]
  automations: DoctorAutomationTelemetry
  orcaProcess?: DoctorOrcaProcessVitals | null
  busiestWorkspaces?: DoctorWorkspaceLoad[]
  fleetNodes?: DoctorFleetNode[]
  optimizer?: DoctorOptimizerState | null
  trend?: DoctorTrendState | null
  usageStats?: DoctorUsageStats | null
  machineTokenUsage?: DoctorMachineTokenUsage | null
  worktreeHygiene?: DoctorWorktreeHygiene | null
  tokenLedgerSummary?: DoctorTokenLedgerSummary | null
  unassignedWorkers24h?: DoctorUnassignedWorkerLoad[]
  providerPools?: DoctorProviderPoolSummary[]
}

export interface DoctorSnapshot {
  schemaVersion: number
  pluginVersion?: string
  language?: DoctorLang
  skin?: DoctorSkin
  pollMode?: 'fast' | 'slow'
  pollIntervalSeconds?: number
  generatedAt: number
  generatedAtText: string
  status: OverallStatus
  summary: {
    passedDimensions: number
    totalDimensions: number
    errorCount: number
    warningCount: number
    fixableCount: number
  }
  vitals: {
    runtime: DoctorRuntimeVitals
    workers: DoctorWorkersVitals
    mac: DoctorMacVitals
  }
  telemetry?: DoctorTelemetry
  findings: DoctorFinding[]
  dimensions: DoctorDimension[]
  proposeBotRequestedAt?: number | null
  consultedFindings?: Record<string, DoctorConsultRecord>
  dismissedCount?: number
  cliCommand?: string
}

export type DoctorDismissedRecord = {
  ambiguous?: boolean
  dismissedAt: number
  metricKb?: number | null
  reason?: 'dismissed' | 'rotated'
  /** Permanent: never reopens, even after Codex desktop rebuilds the config section. */
  muted?: boolean
  metricBytes?: number | null
  sessionId?: string | null
}

export type DoctorConsultRecord = {
  ambiguous?: boolean
  key: string
  findingId?: string | null
  targetBot: string
  dispatchedAt: number
  chatId?: string | null
  subject: string
}

export interface DoctorFixResponse {
  ok: boolean
  action: string
  message: string
  reason?: string
  errorCode?: string
  failedId?: string
  delegationSuggested?: boolean
  targetBot?: string
  humanMessage?: string
  snapshot: DoctorSnapshot | null
}

export interface DoctorSmartHealStep {
  action: string
  label: string
  status: 'succeeded' | 'delegated' | 'failed'
  message: string
  reason?: string
  errorCode?: string
  delegationSuggested?: boolean
  targetBot?: string
  reclaimedMb?: number
}

export interface DoctorSmartHealResponse {
  ok: boolean
  action: string
  totalCount: number
  succeededCount: number
  delegatedCount: number
  failedCount: number
  totalReclaimedMb?: number
  steps: DoctorSmartHealStep[]
  message: string
  snapshot: DoctorSnapshot | null
}

export interface DoctorAutoSlimResponse {
  ok: boolean
  action: string
  message: string
  snapshot: DoctorSnapshot | null
  autoSlim?: Record<string, unknown>
  skipped?: boolean
  skipReason?: string
}

export interface DoctorConsultResponse {
  ok: boolean
  targetBot: string
  message: string
  alreadyDispatched?: boolean
  findingId?: string | null
  dispatchedAt?: number
  chatId?: string | null
  snapshot?: DoctorSnapshot | null
}

export interface DoctorOpenConsultChatResponse {
  ok: boolean
  targetBot: string
  chatId: string
  message: string
}

export interface DoctorProposeBotResponse {
  ok: boolean
  alreadyRequested?: boolean
  requestedAt: number
  message: string
}

export interface DoctorTestAlertResponse {
  ok: boolean
  delivered: boolean
  message: string
}

export interface DoctorCopyTextResponse {
  ok: boolean
  method?: string
  bytes?: number
  message: string
}

declare module 'orca' {
  interface PluginRequests {
    'doctor.snapshot': { input: { locale?: string } | null | undefined; output: DoctorSnapshot }
    'doctor.rescan': { output: DoctorSnapshot }
    'doctor.heartbeat': { input: { visible?: boolean } | null | undefined; output: { ok: boolean; pollMode: 'fast' | 'slow'; intervalSeconds: number } }
    'doctor.setLanguage': { input: { language: DoctorLang }; output: DoctorSnapshot }
    'doctor.setSkin': { input: { skin: DoctorSkin }; output: { skin: DoctorSkin } }
    'doctor.fix': { input: { action: string }; output: DoctorFixResponse }
    'doctor.smartHeal': {
      input?: { actions?: string[]; includeOptimize?: boolean; includeAutoSlim?: boolean } | null
      output: DoctorSmartHealResponse
    }
    'doctor.autoSlim': { input: { action?: 'enable' | 'disable' | 'apply'; dryRun?: boolean; timeBudgetSec?: number }; output: DoctorAutoSlimResponse }
    'doctor.optimize': { input: { action?: string } | null | undefined; output: DoctorOptimizeResponse }
    'doctor.consult': { input: { symptom: string; findingId?: string; force?: boolean }; output: DoctorConsultResponse }
    'doctor.openConsultChat': { input: { targetBot: string; chatId: string }; output: DoctorOpenConsultChatResponse }
    'doctor.proposeBot': { output: DoctorProposeBotResponse }
    'doctor.testAlert': { output: DoctorTestAlertResponse }
    'doctor.dismissFinding': {
      input: { ids?: string[]; id?: string }
      output: { ok: boolean; dismissedCount: number; snapshot: DoctorSnapshot | null }
    }
    'doctor.restoreDismissed': {
      output: { ok: boolean; dismissedCount: number; snapshot: DoctorSnapshot | null }
    }
    'doctor.copyText': {
      input: { text?: string; templateId?: 'handoff_md'; lang?: DoctorLang }
      output: DoctorCopyTextResponse
    }
  }
  interface PluginPanelEvents {
    'doctor.updated': { snapshot: DoctorSnapshot }
  }
}
