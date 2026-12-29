import { useState, useEffect, useRef } from 'react'
import { ChevronDown, SquareTerminal, Layers3, FlaskConical, Clock3 } from 'lucide-react'
import {
  useApp,
  taskApi,
  finalStates,
  statusText,
  type Detail,
  type Run as Job,
  type Notice,
} from '../api'
import { Progress } from './progress'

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

export function conversationTurns(runs: Job[]) {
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

export function Feed({ p, turns }: { p: Detail; turns: Job[][] }) {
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
        const entries = r.events.filter((e) => ['Router', 'Leader', 'QA', 'Engineer'].includes(e.actor))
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
              {['Router', 'Leader', 'Engineer', 'QA'].map((actor) => {
                const items = entries.filter((e) => e.actor === actor)
                if (!items.length) return null
                const Icon = actor === 'Engineer' ? SquareTerminal : actor === 'QA' ? FlaskConical : Layers3
                return (
                  <details className="role" key={actor} open={r.id === p.active || r === p.runs.at(-1)}>
                    <summary>
                      <i className={'actor ' + actor}>
                        <Icon />
                      </i>
                      {actor}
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
                    {actor === 'Engineer' &&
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
                    {actor === 'Engineer' && r.result.files && (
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
