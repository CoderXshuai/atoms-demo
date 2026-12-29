import { create } from 'zustand'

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
    engineeringChecks?: Record<string, string>
    suiteId?: string
    ticketUsage?: { calls: number; input_tokens: number; output_tokens: number }
    coverage?: number[][]
    missingEvidence?: number[]
    plan?: {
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

export const finalStates = [
  'delivered',
  'failed',
  'cancelled',
  'planned',
  'answered',
  'clarify',
  'blocked',
  'superseded',
]
export const statusText: Record<string, string> = {
  queued: '等待执行',
  waiting: '排队中',
  running: '正在处理你的需求',
  routing: '理解需求',
  planning: '规划中',
  replanning: '调整实现方案',
  developing: '开发中',
  checking: '正在试运行',
  reviewing: '正在准备检查',
  testing: '验收中',
  confirming: '等待视觉确认',
  repairing: '自动修复',
  publishing: '保存版本',
  delivered: '已交付',
  failed: '未通过',
  cancelled: '已停止',
  planned: '计划就绪',
  answered: '已答复',
  clarify: '需要补充',
  blocked: '已暂停',
  superseded: '需求已更新',
}

const storageKey = 'atoms.demoAccess'
type AccessState = {
  code: string
  status: '未填写' | '有效' | '无效' | '待验证'
  editing: boolean
  checking: boolean
  message: string
  resume?: (confirmed: boolean) => void
}
export const useAccess = create<AccessState>(() => ({
  code: '',
  status: '未填写',
  editing: false,
  checking: false,
  message: '',
}))

export async function verifyAccess(code: string, automatic = false) {
  if (useAccess.getState().checking) return
  useAccess.setState({ checking: true, message: '' })
  try {
    const settings = await api<Settings>('/session', {}, 'POST', code)
    if (!automatic) {
      try {
        localStorage.setItem(storageKey, code)
      } catch {
        useApp.getState().warn('浏览器禁止本地存储，本次体验码仅在当前页面有效。')
      }
    }
    useApp.setState({ settings })
    const { resume } = useAccess.getState()
    useAccess.setState({ code, status: '有效', editing: false, resume: undefined })
    resume?.(true)
  } catch (e) {
    const current = useAccess.getState()
    const invalid = e instanceof InvalidCode
    useAccess.setState({
      status: current.code === code ? (invalid ? '无效' : '待验证') : current.status,
      message: invalid ? '体验码无效，请重新输入。' : (e as Error).message,
    })
  } finally {
    useAccess.setState({ checking: false })
  }
}

export async function restoreAccess() {
  try {
    useApp.setState({ settings: await api<Settings>('/session') })
  } catch (e) {
    useApp.getState().warn((e as Error).message)
    return
  }
  try {
    const code = localStorage.getItem(storageKey)
    if (code && !useAccess.getState().editing) {
      useAccess.setState({ code, status: '待验证' })
      await verifyAccess(code, true)
    }
  } catch {
    // Storage may be disabled.
  }
}

export async function taskApi<T>(path: string, body: unknown): Promise<T> {
  for (;;) {
    const { code, status, resume } = useAccess.getState()
    if (!code || status === '无效') {
      if (resume) throw Error('请先完成当前体验码验证。')
      const confirmed = await new Promise<boolean>((resolve) => {
        useAccess.setState({
          editing: true,
          message: code ? '体验码无效，请重新输入。' : '',
          resume: resolve,
        })
      })
      if (!confirmed) throw Error('已取消，未提交任务。')
      continue
    }
    try {
      const result = await api<T>(path, body, 'POST', code)
      if (useAccess.getState().code === code) useAccess.setState({ status: '有效' })
      return result
    } catch (e) {
      if (!(e instanceof InvalidCode)) throw e
      if (useAccess.getState().code === code) useAccess.setState({ status: '无效' })
    }
  }
}

class InvalidCode extends Error {}

export async function api<T>(path: string, body?: unknown, method?: string, code?: string): Promise<T> {
  const send = () =>
    fetch('/api' + path, {
      method: method || (body ? 'POST' : 'GET'),
      headers: {
        'Content-Type': 'application/json',
        'X-Atoms-Client': 'workbench',
        ...(code ? { Authorization: 'Bearer ' + code } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(path.endsWith('/invoke') ? 265000 : 32000),
    })
  const retryable = !body || !!(body as { request_id?: string }).request_id
  let res
  try {
    res = await send()
  } catch (e) {
    if (!retryable) throw e
  }
  if (!res || (res.status >= 500 && retryable)) {
    await new Promise((r) => setTimeout(r, 650))
    res = await send()
  }
  if (!res.ok) {
    if (code && res.status === 401 && res.headers.get('WWW-Authenticate') === 'Bearer realm="atoms-demo"')
      throw new InvalidCode()
    const data = await res.json().catch(() => null)
    throw Error(
      typeof data?.detail === 'string' ? data.detail : '连接失败，请稍后重试（' + res.status + '）',
    )
  }
  return res.json()
}
type State = {
  settings: Settings | null
  projects: Project[]
  project: Detail | null
  busy: boolean
  error: string
  navigate: (id?: string, move?: boolean) => Promise<void>
  refresh: (id: string) => Promise<void>
  submit: (op: Operation) => Promise<void>
  stop: (id: string) => Promise<void>
  warn: (msg: string) => void
}
let nav = 0
let request = 0
export const useApp = create<State>((set, get) => ({
  settings: null,
  projects: [],
  project: null,
  busy: false,
  error: '',
  warn: (error) => set({ error }),
  navigate: async (id, move = true) => {
    const seq = ++nav
    if (move) history.pushState(null, '', id ? '/p/' + id : '/')
    set({ error: '', busy: true })
    try {
      const [projects, project] = await Promise.all([
        api<Project[]>('/projects'),
        id ? api<Detail>('/projects/' + id) : Promise.resolve(null),
      ])
      if (seq === nav) set({ projects, project })
    } catch (e) {
      if (seq === nav) set({ project: null, error: (e as Error).message })
    } finally {
      if (seq === nav) set({ busy: false })
    }
  },
  refresh: async (id) => {
    const n = ++request
    try {
      const project = await api<Detail>('/projects/' + id)
      if (get().project?.id === id && request === n) set({ project })
    } catch (e) {
      get().warn((e as Error).message)
    }
  },
  submit: async (op) => {
    const { busy, project } = get()
    if (busy) return
    set({ busy: true, error: '' })
    try {
      const { id } = await taskApi<{ id: string }>(
        project ? '/projects/' + project.id + '/operations' : '/projects',
        { ...op, request_id: crypto.randomUUID(), base_version: project?.version },
      )
      if (!project) await get().navigate(id)
      else await get().refresh(id)
    } catch (e) {
      get().warn((e as Error).message)
      throw e
    } finally {
      set({ busy: false })
    }
  },
  stop: async (id) => {
    try {
      await api('/runs/' + id + '/cancel', { request_id: crypto.randomUUID() })
      if (get().project) await get().refresh(get().project!.id)
    } catch (e) {
      get().warn((e as Error).message)
    }
  },
}))
