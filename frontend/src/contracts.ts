export type Mode = 'build' | 'plan' | 'demo' | 'restore' | 'store'
export type Project = { id: string; title: string; active: string | null; version: number; updated: number }
export type Settings = {
  official?: boolean
  cloud: boolean
  hosted: boolean
  ai: boolean
  database: string
}
export type Notice = { seq: number; actor: string; kind: string; message: string; created: number }
export type Check = {
  title: string
  actual: string
  expected: string
  passed: boolean
  category?: string
  visual?: string
  observations?: string[]
}
export type Report = {
  picture?: string
  attempt: number
  checks: Check[]
  commit?: string
  duration?: number
  testRevision?: string
  executionId?: string
  environment?: { runtime: string; verifier: string }
}
export type Run = {
  id: string
  text: string
  ticket: string
  status: string
  created: number
  repairs: number
  mode: Mode
  base_version: number
  sourceRevision?: number
  events: Notice[]
  assignments?: { key: string; actor: string; status: string; execution: string; candidate?: string }[]
  result: {
    routing?: { intent: string; parts?: { text: string }[] }
    sourceEvidence?: string
    restoredFrom?: number
    buildSeconds?: number
    database?: {
      tables: string[]
      elapsed: number
      revision: number
      preservedRows?: number
      verifiedTables?: string[]
    }
    reproduction?: Check[]
    inconclusive?: Check[]
    draft?: string
    stagePreview?: string
    usage?: {
      input_tokens: number
      output_tokens: number
      calls: number
      tools?: number
      roles?: Record<
        string,
        { seconds: number; model: string; calls: number; input_tokens: number; output_tokens: number }
      >
    }
    retryEvidence?: { run: string; candidate: string; commit: string; suiteId: string }
    toolHistory?: {
      stage?: number
      step: number
      attempt: number
      actions: { tool: string; path: string; ok: boolean }[]
    }[]
    rulesRevision?: string
    preferenceRevision?: string
    stages?: {
      id: number
      title: string
      files: string[]
      interfaceChanges: string[]
      seconds: number
      manifest: string
      checks: Record<string, string>
    }[]
    integrity?: { widths: number[]; links: number; images: number; probes: number; review: string[] }
    engineeringChecks?: Record<string, string>
    suiteId?: string
    ticketUsage?: { calls: number; input_tokens: number; output_tokens: number }
    coverage?: number[][]
    missingEvidence?: number[]
    plan?: {
      design?: { style: string; layout: string } | null
      sources?: string[]
      requirements?: { sources: number[]; proof: string }[]
      goal: string
      tasks: string[]
      acceptance: string[]
      work?: {
        defaults: string[]
        stages: { id: number; title: string; goal: string; depends_on: number[]; rules: number[] }[]
      }
    }
    reports?: Report[]
    qaCorrections?: { title: string; reasons: string[] }[]
    qaRechecks?: { checks: Check[]; before: unknown[]; after: unknown[] }[]
    qaFeedback?: string[]
    files?: string[]
    version?: number
    error?: string
    implementation?: { strategy: 'custom' | 'console' | 'collection' | 'existing'; delivery?: string }
    suite?: {
      kind?: string
      source?: string
      rules?: number[]
      requests?: { method: string; path: string; body: unknown; parallel: boolean; field?: string }[]
      queries?: { table: string; where: Record<string, unknown> }[]
      steps?: { action: string; target: string; value: string }[]
      width?: number
    }[]
  }
}
export type Detail = Project & {
  usage?: { calls: number; writes: number }
  runs: Run[]
  versions: { number: number; commit: string; created: number; run_id: string }[]
}
export type Target = {
  ui_id?: string
  record_id?: string
  file?: string
  color?: string
  replacement?: string
  font_size?: number
  count?: number
  all_instances?: boolean
  version: number
  target: string
  label: string
  line: number
  col: number
  tag: string
}
export type Operation = {
  mode: Mode
  text: string
  rules?: string
  amend?: boolean
  supplement?: boolean
  restore?: number
  selection?: Target
  static?: boolean
}
export type Snapshot = {
  number: number
  draft?: string
  previewRevision?: string
  html: string
  files: Record<string, string>
}
