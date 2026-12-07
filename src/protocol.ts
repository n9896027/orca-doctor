export type FindingSeverity = 'error' | 'warning'
export type DimensionStatus = 'ok' | 'warning' | 'error'
export type OverallStatus = 'healthy' | 'warning' | 'error'
export type DoctorLang = 'zh' | 'en'

export interface DoctorFinding {
  id: string
  dimension: string
  severity: FindingSeverity
  title: string
  evidence: string
  fixable: boolean
  fixAction: string | null
  fixLabel: string | null
}

export interface DoctorDimension {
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
  agent: string
  items: number
  kb: number
  warnKb: number
  errKb: number
  status: DimensionStatus
  forkCount: number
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

export interface DoctorTelemetry {
  macHistory: DoctorMacSample[]
  memoryBuckets: DoctorMemoryBucket[]
  botChats: DoctorBotChatLoad[]
  automations: DoctorAutomationTelemetry
  orcaProcess?: DoctorOrcaProcessVitals | null
  busiestWorkspaces?: DoctorWorkspaceLoad[]
  fleetNodes?: DoctorFleetNode[]
}

export interface DoctorSnapshot {
  schemaVersion: number
  pluginVersion?: string
  language?: DoctorLang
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
  cliCommand?: string
}

export interface DoctorFixResponse {
  ok: boolean
  action: string
  message: string
  snapshot: DoctorSnapshot | null
}

export interface DoctorConsultResponse {
  ok: boolean
  targetBot: string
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

declare module 'orca' {
  interface PluginRequests {
    'doctor.snapshot': { input?: { locale?: string } | null; output: DoctorSnapshot }
    'doctor.rescan': { output: DoctorSnapshot }
    'doctor.heartbeat': { input?: { visible?: boolean } | null; output: { ok: boolean; pollMode: 'fast' | 'slow'; intervalSeconds: number } }
    'doctor.setLanguage': { input: { language: DoctorLang }; output: DoctorSnapshot }
    'doctor.fix': { input: { action: string }; output: DoctorFixResponse }
    'doctor.consult': { input: { symptom: string; findingId?: string }; output: DoctorConsultResponse }
    'doctor.proposeBot': { output: DoctorProposeBotResponse }
    'doctor.testAlert': { output: DoctorTestAlertResponse }
  }
  interface PluginPanelEvents {
    'doctor.updated': { snapshot: DoctorSnapshot }
  }
}
