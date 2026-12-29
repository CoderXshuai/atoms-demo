import { useState, useEffect, useRef, lazy, Suspense } from 'react'
import {
  Monitor,
  CodeXml,
  ListChecks,
  Download,
  History,
  ChevronDown,
  ArrowLeft,
  Plus,
  Settings2,
  FileCode2,
  Check,
  X,
  ScrollText,
  ChevronRight,
  FileDiff,
  SquareTerminal,
  Layers3,
  FlaskConical,
  Clock3,
  Braces,
  ArrowUpRight,
  RotateCcw,
  GitBranch,
} from 'lucide-react'
import {
  useApp,
  api,
  taskApi,
  finalStates,
  statusText,
  type Detail,
  type Snapshot,
  type Target,
  type Run as Job,
  type Notice,
} from './api'
import { Logo, Composer, Modal, Guest } from './main'
import { Preview } from './preview'
import { currentStep, problem, Progress, progressNote } from './progress'
const Viewer = lazy(() => import('./editor'))

function RunActions({ job, project }: { job: Job; project: Detail }) {
  const [busy, setBusy] = useState(false)
  const { refresh, warn } = useApp()
  const request = async (approve?: boolean) => {
    if (busy) return
    setBusy(true)
    try {
      const path = '/runs/' + job.id + (approve === undefined ? '/retry' : '/input')
      await taskApi(path, {
        request_id: crypto.randomUUID(),
        base_version: project.version,
        approve,
        ...(approve === undefined ? {} : { candidate: job.result.draft }),
      })
      await refresh(project.id)
    } catch (err) {
      warn((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  if (job.status === 'confirming' && job.id === project.active)
    return (
      <div className="issue">
        <p>功能检查已通过。请确认当前候选的视觉效果。</p>
        <img
          style={{ width: '100%', borderRadius: 8 }}
          alt="等待确认的候选截图"
          src={'/api/runs/' + job.id + '/evidence/' + job.result.draft}
        />
        <button disabled={busy} className="text" onClick={() => void request(true)}>
          确认并交付
        </button>
        <button disabled={busy} className="text" onClick={() => void request(false)}>
          保留原版
        </button>
      </div>
    )
  if (
    !project.active &&
    job === project.runs.at(-1) &&
    job.base_version === project.version &&
    ['failed', 'blocked', 'cancelled'].includes(job.status)
  )
    return (
      <button disabled={busy} className="text" onClick={() => void request()}>
        重新执行任务
      </button>
    )
  return null
}

function conversationTurns(runs: Job[]) {
  const turns: Job[][] = []
  for (const run of runs) {
    const group = turns.at(-1)
    const previous = group?.at(-1)
    if (
      group &&
      previous &&
      previous.ticket === run.ticket &&
      previous.text === run.text &&
      previous.mode === run.mode &&
      previous.base_version === run.base_version &&
      ['failed', 'blocked', 'cancelled'].includes(previous.status)
    ) {
      group.push(run)
    } else {
      turns.push([run])
    }
  }
  return turns
}

function Feed({ p, turns }: { p: Detail; turns: Job[][] }) {
  const refresh = useApp((s) => s.refresh)
  const active = p.runs.find((r) => r.id === p.active)
  const activeId = active?.id
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!activeId) return
    let closed = false,
      stream: EventSource,
      timer: number
    let after =
      useApp
        .getState()
        .project?.runs.find((r) => r.id === activeId)
        ?.events.at(-1)?.seq || 0
    const open = () => {
      if (closed) return
      stream = new EventSource('/api/runs/' + activeId + '/events?after=' + after)
      stream.onmessage = (e) => {
        const data = JSON.parse(e.data) as { events: Notice[]; status: string }
        if (data.events.length || finalStates.includes(data.status)) void refresh(p.id)
        after = data.events.at(-1)?.seq || after
        if (finalStates.includes(data.status)) stream.close()
      }
      stream.onerror = () => {
        stream.close()
        if (!closed) timer = window.setTimeout(open, 2000)
      }
    }
    open()
    const retry = setInterval(() => void refresh(p.id), 16000)
    return () => {
      closed = true
      clearTimeout(timer)
      clearInterval(retry)
      stream?.close()
    }
  }, [activeId, p.id, refresh])
  useEffect(() => {
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [p.runs.length, active?.events.length])
  return (
    <div className="feed" ref={ref}>
      {turns.map((group) => {
        const r = group.at(-1)!
        const entries = r.events.filter((e) => ['Router', 'Leader', 'QA', 'ER'].includes(e.actor))
        return (
          <div className="turn" key={r.id}>
            <div className="bubble">{r.text}</div>
            <Progress run={r} />
            {group.length > 1 && (
              <details className="role">
                <summary>
                  <Clock3 />
                  此前 {group.length - 1} 次执行记录
                  <ChevronDown />
                </summary>
                {group.slice(0, -1).map((old, i) => (
                  <details key={old.id} className="entry">
                    <summary>
                      第 {i + 1} 次 · {statusText[old.status]}
                      <ChevronDown />
                    </summary>
                    {old.events.map((e) => (
                      <p key={e.seq}>
                        <b>{e.actor}</b> · {e.message}
                      </p>
                    ))}
                    {old.result.error && <p>{old.result.error}</p>}
                  </details>
                ))}
              </details>
            )}
            <details className="role task-log">
              <summary>
                查看执行详情
                <ChevronDown />
              </summary>
              {['Router', 'Leader', 'ER', 'QA'].map((actor) => {
                const items = entries.filter((e) => e.actor === actor)
                if (!items.length) return null
                const Icon = actor === 'ER' ? SquareTerminal : actor === 'QA' ? FlaskConical : Layers3
                return (
                  <details className="role" key={actor} open={r.id === p.active || r === p.runs.at(-1)}>
                    <summary>
                      <i className={'actor ' + actor}>
                        <Icon />
                      </i>
                      {actor === 'ER' ? 'Engineer' : actor}
                      <span>
                        {actor === 'Leader'
                          ? '规划'
                          : actor === 'QA'
                            ? '质量验收'
                            : actor === 'Router'
                              ? '需求识别'
                              : '工程开发'}
                      </span>
                      <ChevronDown />
                    </summary>
                    {items.map((e) => (
                      <div className="entry" key={e.seq}>
                        {e.message}
                      </div>
                    ))}
                    {actor === 'Leader' && r.result.plan && (
                      <div className="entry">
                        <b>验收标准</b>
                        {r.result.plan.acceptance.map((s, i) => (
                          <p key={i}>{s}</p>
                        ))}
                      </div>
                    )}
                    {actor === 'Leader' &&
                      r.result.plan?.work?.defaults.map((text, i) => (
                        <p key={i} className="entry">
                          默认设置 · {text}
                        </p>
                      ))}
                    {actor === 'ER' &&
                      r.result.plan?.work?.stages.map((s) => {
                        const proof = r.result.stages?.find((item) => item.id === s.id)
                        return (
                          <details key={s.id} className="entry">
                            <summary>
                              {proof
                                ? '已检查'
                                : s.id === (r.result.stages?.length ?? 0) + 1 && p.active === r.id
                                  ? '进行中'
                                  : '未完成'}{' '}
                              · {s.title}
                            </summary>
                            <p>{s.goal}</p>
                            <p>
                              {s.depends_on.length ? '前置阶段 ' + s.depends_on.join('、') + ' · ' : ''}
                              验收标准 {s.rules.join('、')}
                            </p>
                            {proof && (
                              <>
                                <p>
                                  检查点 {proof.manifest.slice(0, 10)} · {proof.seconds} 秒
                                </p>
                                <div className="paths">
                                  {proof.files.map((f) => (
                                    <span key={f}>{f}</span>
                                  ))}
                                </div>
                                {proof.interfaceChanges.length > 0 && (
                                  <p>接口变化 {proof.interfaceChanges.join('、')}</p>
                                )}
                              </>
                            )}
                          </details>
                        )
                      })}
                    {actor === 'ER' && r.result.files && (
                      <details className="entry">
                        <summary>变更文件 · {r.result.files.length}</summary>
                        <div className="paths">
                          {r.result.files.map((f) => (
                            <span key={f}>{f}</span>
                          ))}
                        </div>
                      </details>
                    )}
                  </details>
                )
              })}
              {['failed', 'blocked'].includes(r.status) && (
                <div className="issue">{r.result.error || r.events.at(-1)?.message}</div>
              )}
            </details>
            {r.status === 'waiting' && (
              <button className="text" onClick={() => void useApp.getState().stop(r.id)}>
                移出队列
              </button>
            )}
            <RunActions job={r} project={p} />
          </div>
        )
      })}
    </div>
  )
}
function observation(value: string) {
  try {
    const rows = JSON.parse(value) as {
      status?: number[]
      table?: string
      count?: number
      field?: string
      value?: unknown
      missing?: boolean
    }[]
    return rows
      .map((row, index) =>
        row.table
          ? row.table + ' 匹配 ' + row.count + ' 条'
          : '请求 ' +
            (index + 1) +
            ' · HTTP ' +
            row.status!.join(' / ') +
            (row.field
              ? ' · ' + row.field + ' = ' + (row.missing ? '字段缺失' : JSON.stringify(row.value))
              : ''),
      )
      .join('；')
  } catch {
    return value
  }
}

const instructions: Record<string, string> = {
  wait: '等待显示',
  watchRemoval: '先显示、操作后消失',
  watchUnchanged: '确认操作前后内容不变',
  placeholder: '核对输入提示',
  heading: '核对区块标题',
  gone: '确认已消失',
  select: '选择',
  fill: '输入',
}

function Reports({ job }: { job: Job }) {
  const count = useApp((s) => s.project?.usage)
  const restored = useApp((s) => s.project?.runs.find((r) => r.id === job.result.sourceEvidence))
  const proof = restored?.result ?? job.result
  const items = proof.reports ?? []
  const latest = items.at(-1)?.checks
  const plan = proof.plan
  const usage = job.result.usage
  const duration = Math.max(0, Math.round((job.events.at(-1)?.created || job.created) - job.created))
  return (
    <div className="reports">
      <h2>验收报告</h2>
      {latest && (
        <p>
          {latest.filter((item) => item.passed).length} / {latest.length} 项检查通过
        </p>
      )}
      {['blocked', 'failed'].includes(job.status) && <p>{problem(job)}</p>}
      {!!proof.qaCorrections?.length && (
        <details>
          <summary>检查方式调整 · {proof.qaCorrections.length} 项</summary>
          {proof.qaCorrections.map((change, i) => (
            <p key={i}>
              {change.title} · {change.reasons.join('、')}
            </p>
          ))}
        </details>
      )}
      {!!proof.qaRechecks?.length && (
        <details>
          <summary>补充核对 · {proof.qaRechecks.length} 次</summary>
          {proof.qaRechecks.map((entry, i) => (
            <p key={i}>
              第 {i + 1} 次 · 调整 {entry.after.length - entry.before.length} 项记录读取方式，保留原有预期
            </p>
          ))}
        </details>
      )}
      {!!proof.qaFeedback?.length && (
        <details>
          <summary>重新核对检查步骤 · {proof.qaFeedback.length} 次</summary>
          {proof.qaFeedback.map((reason, i) => (
            <p key={i}>{reason}</p>
          ))}
        </details>
      )}
      <details className="report-log">
        <summary>查看运行与用量详情</summary>
        {job.result.implementation && (
          <p>
            工程来源 ·{' '}
            {
              {
                custom: '从基础工程编写',
                console: '商品与订单模块',
                collection: '通用清单模块',
                existing: '已有项目',
              }[job.result.implementation.strategy]
            }
          </p>
        )}
        {restored && <p>已恢复 V{job.result.restoredFrom} 的代码和规则，以下是原版本的验收证据。</p>}
        <p>
          {statusText[job.status]} · QA 返修 {job.repairs} / 2 · 耗时 {duration} 秒
        </p>
        {usage && (
          <p>
            模型调用 {usage.calls} 次 · 输入 {usage.input_tokens.toLocaleString()} tokens · 输出{' '}
            {usage.output_tokens.toLocaleString()} tokens
          </p>
        )}
        {usage?.roles && (
          <details>
            <summary>角色用量 · 工具调用 {usage.tools || 0} 次</summary>
            {Object.entries(usage.roles).map(([name, x]) => (
              <p key={name}>
                {name} · {x.model} · {x.calls} 次 · {x.seconds} 秒 · {x.input_tokens + x.output_tokens}{' '}
                tokens
              </p>
            ))}
          </details>
        )}
      </details>
      {!!plan?.requirements?.length && (
        <details open={!!proof.missingEvidence?.length}>
          <summary>逐条核对需求 · {plan.requirements.length} 项标准</summary>
          {plan.requirements.map((link, i) => {
            const ids = proof.coverage?.[i] ?? []
            return (
              <div key={i} className="evidence">
                <b>
                  {i + 1} · {link.sources.map((n) => plan.sources?.[n - 1]).join('，')}
                </b>
                <p>{plan.acceptance[i]}</p>
                {proof.missingEvidence?.includes(i + 1) ? (
                  <p>还没有合适的方法确认这项要求</p>
                ) : !latest || !ids.length ? (
                  <p>待实测</p>
                ) : (
                  ids.map((n) => {
                    const check = latest[n - 1]
                    return (
                      <p key={n}>
                        {!check ? '待实测' : check.passed ? '通过' : '未通过'} · {check?.title}
                      </p>
                    )
                  })
                )}
              </div>
            )
          })}
        </details>
      )}
      {!!job.result.toolHistory?.length && (
        <details>
          <summary>工具执行明细</summary>
          {job.result.toolHistory.map((h, i) => (
            <div key={i}>
              <b>
                {h.attempt ? '返修 ' + h.attempt : '开发'} · 步骤 {h.step}
              </b>
              {h.actions.map((a, j) => (
                <p key={j}>
                  {a.ok ? '通过' : '中断'} · {a.tool} {a.path}
                </p>
              ))}
            </div>
          ))}
        </details>
      )}
      <details className="report-log">
        <summary>查看版本与任务记录</summary>
        {job.result.retryEvidence && (
          <p>
            复验原提交 {job.result.retryEvidence.commit.slice(0, 10)} · 冻结测试集{' '}
            {job.result.retryEvidence.suiteId.slice(0, 10)}
          </p>
        )}
        {job.result.rulesRevision && (
          <p>
            项目规则 {job.result.rulesRevision.slice(0, 10)} · 个人偏好{' '}
            {job.result.preferenceRevision?.slice(0, 10)}
          </p>
        )}
        {job.result.database?.preservedRows != null && !!job.result.database.verifiedTables?.length && (
          <p>迁移核验 · 保留 {job.result.database.preservedRows} 条原记录</p>
        )}
        {job.result.buildSeconds != null && (
          <p>
            工程检查 {job.result.buildSeconds} 秒 · 数据库就绪 {job.result.database?.elapsed ?? '—'} 秒
          </p>
        )}
        {count && (
          <p>
            当前应用累计请求 {count.calls} 次 · 成功写入 {count.writes} 次
          </p>
        )}
        {job.result.engineeringChecks && (
          <p>工程检查 · {Object.keys(job.result.engineeringChecks).join(' · ')}</p>
        )}
        {job.result.ticketUsage && (
          <p>
            本任务累计 {job.result.ticketUsage.calls} 次模型调用 ·{' '}
            {job.result.ticketUsage.input_tokens + job.result.ticketUsage.output_tokens} token
          </p>
        )}
        {job.result.database?.tables.length ? (
          <p>业务表 · {job.result.database.tables.join('、')}</p>
        ) : null}
        {!!job.assignments?.length && (
          <details>
            <summary>
              任务单 {job.ticket.slice(0, 8)} · {job.assignments.length} 次派工
            </summary>
            {job.assignments.map((task) => (
              <p key={task.key}>
                {task.actor} · {task.key} · {task.status === 'done' ? '已完成' : '已派发'} ·{' '}
                {task.execution.slice(0, 8)}
              </p>
            ))}
          </details>
        )}
        {job.result.reproduction?.map((item) => (
          <p key={item.title}>
            复现 · {item.title} · {item.actual}
          </p>
        ))}
      </details>
      {job.status === 'blocked' &&
        job.result.inconclusive
          ?.filter((item) => !item.passed)
          .map((item) => (
            <details key={item.title}>
              <summary>还需确认 · {item.title}</summary>
              <p>{item.actual}</p>
            </details>
          ))}
      {job.mode === 'restore' && job.status === 'delivered' && !restored && (
        <p>已恢复经过验收的版本，原始报告保留在对应的交付轮次中。</p>
      )}
      {!items.length && job.mode !== 'restore' && (
        <div className="empty">
          <ListChecks />
          <b>还没有验收结果</b>
          <p>页面可以试用后，会按你的需求逐项检查。</p>
        </div>
      )}
      {items
        .slice()
        .reverse()
        .map((group) => (
          <section key={group.attempt}>
            <h3>
              {group.attempt ? '第 ' + group.attempt + ' 次修复后复查' : '首次验收'}
              <span>
                {group.checks.filter((c) => c.passed).length} / {group.checks.length} 通过
              </span>
            </h3>
            {group.picture && (
              <img
                style={{ maxWidth: '100%', borderRadius: 8 }}
                loading="lazy"
                alt="当前候选的局部视觉证据"
                src={'/api/runs/' + (restored?.id ?? job.id) + '/evidence/' + group.picture}
              />
            )}
            {(group.commit || group.executionId) && (
              <details>
                <summary>查看本次检查记录</summary>
                {group.commit && (
                  <p>
                    Git {group.commit.slice(0, 10)} · 独立验收 {group.duration} 秒
                  </p>
                )}
                {group.executionId && (
                  <p>
                    执行 {group.executionId.slice(0, 10)} · 测试版本 {group.testRevision?.slice(0, 10)} ·{' '}
                    {group.environment?.runtime}
                  </p>
                )}
              </details>
            )}
            {group.checks.map((c, i) => {
              const test = proof.suite?.[i]
              const backend = test?.kind === 'scenario'
              return (
                <details key={i}>
                  <summary>
                    {c.passed ? <Check className="pass" /> : <X className="bad" />}
                    {c.title === 'FastAPI 与项目数据库' ? '应用与数据服务能正常连接' : c.title}
                    <small>
                      {test?.width
                        ? test.width < 600
                          ? '手机'
                          : test.width < 1024
                            ? '平板'
                            : '电脑'
                        : test?.kind === 'script'
                          ? '业务流程'
                          : '数据服务'}
                    </small>
                    <ChevronDown />
                  </summary>
                  <div className="evidence">
                    {test?.width && <p>屏幕宽度 {test.width} 像素</p>}
                    {!!test?.rules?.length && <p>关联验收标准 {test.rules.join('、')}</p>}
                    {backend ? (
                      <>
                        {test.requests?.map((call, n) => (
                          <p key={n}>
                            请求 {n + 1} · {call.parallel ? '两路并发 · ' : ''}
                            {call.method} /api/{call.path}{' '}
                            {call.body != null && <code>{JSON.stringify(call.body)}</code>}
                          </p>
                        ))}
                        {test.queries?.map((q, n) => (
                          <p key={n}>
                            核对数据表 {q.table} ·{' '}
                            {Object.keys(q.where).length ? JSON.stringify(q.where) : '全部记录'}
                          </p>
                        ))}
                      </>
                    ) : test?.width ? (
                      <p>
                        步骤{' '}
                        {test.steps
                          ?.map((s) =>
                            s.action === 'reload'
                              ? '刷新'
                              : s.action === 'click'
                                ? '点击 ' + s.target
                                : (instructions[s.action] || s.action) + ' ' + s.value + ' → ' + s.target,
                          )
                          .join(' → ') || '打开页面'}
                      </p>
                    ) : null}
                    <p>预期 {backend ? observation(c.expected) : c.expected}</p>
                    <p>实测 {backend ? observation(c.actual) : c.actual || '空内容'}</p>
                    {test?.source && (
                      <details>
                        <summary>查看 QA 测试脚本</summary>
                        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                          {test.source}
                        </pre>
                      </details>
                    )}
                    {!!c.observations?.length && (
                      <details>
                        <summary>执行记录 · {c.observations.length}</summary>
                        {c.observations.map((line, j) => (
                          <p key={j}>{line}</p>
                        ))}
                      </details>
                    )}
                    {c.visual && <p>局部视觉复核 {c.visual}</p>}
                  </div>
                </details>
              )
            })}
          </section>
        ))}
    </div>
  )
}
function Code({
  snap,
  before,
  selection,
}: {
  snap: Snapshot
  before?: Snapshot
  selection: Target | null
}) {
  const [file, set] = useState(
    selection?.file || (snap.files['project.json'] ? 'frontend/src/App.tsx' : 'src/App.tsx'),
  )
  const [diff, toggle] = useState(false)
  return (
    <div className="files">
      <div className="tree">
        <b>工程文件</b>
        {Object.keys(snap.files)
          .sort()
          .map((f) => (
            <button key={f} onClick={() => set(f)} className={file === f ? 'selected' : ''}>
              <FileCode2 />
              {f}
              {before && before.files[f] !== snap.files[f] && <i />}
            </button>
          ))}
      </div>
      <div className="source">
        <div className="bar">
          <Braces />
          {file}
          <span className="grow" />
          {before && (
            <button className={diff ? 'selected' : ''} onClick={() => toggle(!diff)}>
              <FileDiff />
              对比上一版
            </button>
          )}
        </div>
        <Suspense fallback={<div className="empty">正在加载代码查看器…</div>}>
          <Viewer
            file={file}
            value={snap.files[file] || ''}
            before={diff ? before?.files[file] : undefined}
            line={file === selection?.file ? selection?.line || 0 : 0}
          />
        </Suspense>
      </div>
    </div>
  )
}
const tabs = [
  { title: '预览', icon: Monitor },
  { title: '代码', icon: CodeXml },
  { title: '验收', icon: ListChecks },
]
export function Workspace({ p, info }: { p: Detail; info: () => void }) {
  const { warn, navigate, projects, submit } = useApp()
  const turns = conversationTurns(p.runs)
  const [tab, setTab] = useState(0)
  const [panel, open] = useState('')
  const [width, resize] = useState(35)
  const [snap, show] = useState<Snapshot>()
  const [before, compare] = useState<Snapshot>()
  const [history, setHistory] = useState(0)
  const [pinned, protect] = useState(0)
  const hold = !!pinned && pinned !== p.version && !history
  function view(n: number) {
    if (pinned && !confirm('切换会清除当前预览中的输入。确认切换？')) return
    protect(0)
    setHistory(n)
  }
  const [selection, select] = useState<Target | null>(null)
  const [edit, setEdit] = useState('')
  const [rules, setRules] = useState<string>()
  const [draft, write] = useState('')
  const [chat, toggle] = useState(true)
  const [followDraft, follow] = useState(false)
  const path = '/projects/' + p.id + '/versions/'
  const job = history
    ? p.runs.find((r) => r.result.version === history)!
    : p.runs.find((r) => r.id === p.active) || p.runs.at(-1)!
  const readable = !['cancelled', 'superseded'].includes(job.status)
  const runnable = job.result.draft || job.result.stagePreview
  const sourceOnly = !p.version && readable && !runnable && !!job.sourceRevision
  const number =
    history ||
    (hold ? pinned : 0) ||
    (sourceOnly ? -1 : followDraft && p.active && runnable ? 0 : p.version)
  const draftRun = number <= 0 && readable && (sourceOnly || runnable) ? job.id : null
  const revision = sourceOnly ? job.sourceRevision : draftRun ? runnable : null
  useEffect(() => {
    if (!number && !draftRun) {
      show(undefined)
      return
    }
    let stop = false
    api<Snapshot>(
      draftRun ? '/runs/' + draftRun + '/draft' + (sourceOnly ? '?source=true' : '') : path + number,
    )
      .then((data) => {
        if (!stop) {
          show(data)
          select(null)
          setEdit('')
          compare(undefined)
        }
      })
      .catch((e) => warn(e.message))
    return () => {
      stop = true
    }
  }, [number, path, draftRun, revision, warn, sourceOnly])
  useEffect(() => {
    if (!p.active) follow(false)
  }, [p.active])
  useEffect(() => {
    if (tab !== 1 || number < 2) return
    let stopped = false
    api<Snapshot>(path + (number - 1))
      .then((data) => {
        if (!stopped) compare(data)
      })
      .catch((e) => warn(e.message))
    return () => {
      stopped = true
    }
  }, [number, path, tab, warn])
  function move(e: React.PointerEvent<HTMLDivElement>) {
    if (e.currentTarget.hasPointerCapture(e.pointerId))
      resize(Math.max(25, Math.min(58, (e.clientX * 100) / innerWidth)))
  }
  const last = p.runs.at(-1)!
  const working = !!p.active
  return (
    <div className="workspace">
      <header className="top">
        <button className="icon" title="返回首页" onClick={() => void navigate()}>
          <ArrowLeft />
        </button>
        <Logo />
        <span className="divider" />
        <button className="project-name" onClick={() => open('projects')}>
          <span>{p.title}</span>
          <ChevronDown />
        </button>
        <span className="grow" />
        <button className="plain" onClick={() => open('history')} title="版本历史">
          <History />
          {number > 0 ? 'V' + number : '历史'}
        </button>
        <button
          className="icon"
          title="项目规则"
          onClick={() => {
            write((history ? undefined : rules) ?? snap?.files['AGENTS.md'] ?? '')
            open('rules')
          }}
        >
          <ScrollText />
        </button>
        <button className="icon" title="运行环境" onClick={info}>
          <Settings2 />
        </button>
        {number > 0 && (
          <a href={'/api' + path + number + '?download=true'} className="download" title="下载源码">
            <Download />
            <span>导出源码</span>
          </a>
        )}
        <Guest />
      </header>
      <div className="switch">
        <button className={chat ? 'selected' : ''} onClick={() => toggle(true)}>
          对话
        </button>
        <button className={!chat ? 'selected' : ''} onClick={() => toggle(false)}>
          工作区
        </button>
      </div>
      <main className={'workbody ' + (chat ? 'chat' : 'result')}>
        <section className="left-pane" style={{ width: width + '%' }}>
          <div className="pane-head">
            <span className={'dot ' + (working ? 'live' : '')} />
            {working ? '协作中' : '项目对话'}
            <small>{turns.length} 轮</small>
          </div>
          <Feed p={p} turns={turns} />
          <div className="bottom">
            {last.status === 'planned' && !working && (
              <button
                className="link"
                onClick={() =>
                  void submit({ mode: 'build', text: '按上一轮计划开始开发。' }).catch(() => {})
                }
              >
                按计划开始开发 <ArrowUpRight />
              </button>
            )}
            <Composer
              initial={edit}
              selection={selection}
              clear={() => {
                select(null)
                setEdit('')
              }}
              active={p.active}
              rules={rules}
              after={() => setRules(undefined)}
            />
          </div>
        </section>
        <div
          className="resize"
          onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
          onPointerMove={move}
        />
        <section className="right-pane">
          <div className="tabbar">
            {tabs.map(({ title, icon: Icon }, i) => (
              <button key={i} className={tab === i ? 'active' : ''} onClick={() => setTab(i)}>
                <Icon />
                {title}
              </button>
            ))}
            <span className="grow" />
            {!history && working && !!p.version && runnable && (
              <button
                onClick={() => {
                  if (!pinned || confirm('查看候选会清除预览中的输入。确认切换？')) {
                    protect(0)
                    follow(!followDraft)
                  }
                }}
              >
                {followDraft ? '返回稳定版' : '查看候选'}
              </button>
            )}
            <span className="tag">
              {history
                ? '历史版本'
                : hold
                  ? '保留 V' + pinned
                  : sourceOnly
                    ? tab === 1
                      ? '开发草稿'
                      : working
                        ? '正在制作'
                        : '尚未交付'
                    : draftRun
                      ? '未验收'
                      : p.version
                        ? '已验收 V' + p.version
                        : '尚未交付'}
            </span>
          </div>
          {hold && (
            <div className="history-line" role="status">
              已保留当前输入，旧页面暂停写入。
              <button onClick={() => protect(0)}>切换到 V{p.version}</button>
            </div>
          )}
          {history > 0 && (
            <div className="history-line">
              历史快照 · 使用空白数据<button onClick={() => view(0)}>返回当前版本</button>
            </div>
          )}
          {snap && snap.number === number && (!sourceOnly || tab === 1) ? (
            <>
              {!sourceOnly && (
                <div className={'surface ' + (tab ? 'off' : '')}>
                  <Preview
                    key={number}
                    protect={protect}
                    locked={hold}
                    snap={snap}
                    pid={p.id}
                    selection={selection}
                    select={(t) => {
                      select(t)
                      if (t) toggle(true)
                    }}
                    setEdit={setEdit}
                  />
                </div>
              )}
              {tab === 1 && <Code snap={snap} before={before} selection={selection} />}
            </>
          ) : (
            tab !== 2 && (
              <div className="empty">
                <div className="halo">
                  <img className={working ? 'pulse' : ''} src="/atoms.svg" />
                </div>
                <b>
                  {working
                    ? currentStep(p.runs.find((r) => r.id === p.active)!)
                    : number > 0
                      ? '正在载入版本'
                      : statusText[last.status]}
                </b>
                <p>
                  {working
                    ? progressNote(p.runs.find((r) => r.id === p.active) ?? last)
                    : ['failed', 'blocked'].includes(last.status)
                      ? problem(last)
                      : last.result.plan?.goal || '提交开发需求后，可在这里查看运行结果。'}
                </p>
              </div>
            )
          )}
          {tab === 2 && <Reports job={job} />}
        </section>
      </main>
      {panel === 'projects' && (
        <Modal title="我的项目" close={() => open('')}>
          <button className="link" onClick={() => void navigate()}>
            <Plus />
            新建项目
          </button>
          {projects.map((x) => (
            <button
              key={x.id}
              className="row"
              onClick={() => {
                open('')
                void navigate(x.id)
              }}
            >
              {x.title}
              <ChevronRight />
            </button>
          ))}
        </Modal>
      )}
      {panel === 'history' && (
        <Modal title="版本历史" close={() => open('')}>
          {!p.versions.length && <p>首次验收通过后自动保存第一个版本。</p>}
          {p.versions.map((v) => (
            <div className="version" key={v.number}>
              <button
                onClick={() => {
                  view(v.number === p.version ? 0 : v.number)
                  open('')
                  setTab(0)
                }}
              >
                <GitBranch /> V{v.number} · {v.commit.slice(0, 7)}{' '}
                <small>{new Date(v.created * 1000).toLocaleString('zh-CN')}</small>
              </button>
              {v.number !== p.version ? (
                <button
                  disabled={working}
                  className="link"
                  onClick={() => {
                    open('')
                    view(0)
                    void submit({
                      mode: 'restore',
                      restore: v.number,
                      text: '恢复 V' + v.number + ' 的源码，保留当前业务数据。',
                    }).catch(() => {})
                  }}
                >
                  <RotateCcw />
                  恢复
                </button>
              ) : (
                <span className="tag">当前</span>
              )}
            </div>
          ))}
        </Modal>
      )}
      {panel === 'rules' && (
        <Modal title="项目规则 · AGENTS.md" close={() => open('')}>
          <p>
            {history
              ? '当前查看历史版本的项目规则。返回当前版本可编辑。'
              : '随下一次开发需求提交。验收通过后和源码一起保存，项目规则不能变更工具权限。'}
          </p>
          <textarea
            className="rules"
            readOnly={!!history}
            maxLength={4600}
            value={draft}
            onChange={(e) => write(e.target.value)}
          />
          <button
            className="primary"
            disabled={!!history}
            onClick={() => {
              setRules(draft)
              open('')
            }}
          >
            应用到下一轮
          </button>
        </Modal>
      )}
    </div>
  )
}
