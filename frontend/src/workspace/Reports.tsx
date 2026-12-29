import { ListChecks, ChevronDown, Check, X } from 'lucide-react'
import { useApp, statusText, type Run as Job } from '../api'
import { problem } from './progress'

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

export function Reports({ job }: { job: Job }) {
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
      {proof.integrity && (
        <p>已检查{proof.integrity.widths.join(' 和 ')} 像素宽度下的页面显示、可见图片和导航入口。</p>
      )}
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
