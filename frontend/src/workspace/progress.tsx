import { useEffect, useState } from 'react'
import { Check, Clock3, CircleAlert, LoaderCircle } from 'lucide-react'
import { finalStates, statusText, type Run } from '../api'

const phases: Record<string, string> = {
  accepted: '已收到需求，正在准备',
  reading: '正在读你的需求',
  intent: '正在整理要做的功能',
  planning: '正在安排制作步骤',
  plan: '已整理好需求，正在准备制作',
  workspace: '正在准备项目',
  design: '正在制作页面并准备检查',
  task: '正在制作页面和功能',
  tools: '正在完善页面和功能',
  checking: '正在检查能否正常运行',
  build: '已完成试运行，正在准备验收',
  stage: '已完成一个步骤，正在继续制作',
  backend_checks: '正在准备功能检查',
  script: '正在准备操作和数据检查',
  test_adjusted: '已按实际页面调整检查方式',
  test_review: '正在按你的要求复核检查步骤',
  freeze: '正在准备独立检查',
  start: '正在试用并逐项检查',
  retry: '正在重新核对检查结果',
  failure: '发现问题，正在准备修复',
  repair: '正在修复检查中发现的问题',
  self_repair: '正在解决试运行中的问题',
  result: '正在汇总检查结果',
}

export function currentStep(run: Run) {
  if (['confirming', 'waiting'].includes(run.status) || finalStates.includes(run.status))
    return statusText[run.status]
  const last = run.events.at(-1)
  if (last?.kind === 'accepted' && run.status === 'queued') return '已收到需求，正在排队'
  if (run.status === 'planning' && last?.kind === 'start') return phases.planning
  if (run.status === 'checking') return '正在试运行'
  if (last?.kind === 'result' && run.result.reports?.at(-1)?.checks.every((c) => c.passed))
    return '检查通过，正在保存版本'
  if (run.repairs && ['developing', 'repairing'].includes(run.status)) return '正在修复发现的问题'
  return phases[last?.kind ?? ''] || statusText[run.status] || '正在处理'
}

export function problem(run: Run) {
  const last = run.events.at(-1)
  if (last?.kind === 'inconclusive' || (!last && run.result.inconclusive?.some((c) => !c.passed)))
    return '有些检查还无法确认结果，暂时没有发布。可以先查看草稿，再重新检查。'
  if (last?.kind === 'stop') return '修复后仍有项目未通过检查。可以查看验收结果，或补充具体要求后再试。'
  if (last?.kind === 'build_failed') return '页面还无法正常运行，已保留制作进度。'
  if (last?.kind === 'limit') return '本轮处理次数已用完，已保留进度。可以继续执行。'
  if (last?.kind === 'missing_checks') return '有些需求还没有对应的检查方法，已暂停发布。'
  if (last?.kind === 'incomplete_plan') return '还有需求没有安排到计划中，可以补充说明后再试。'
  return '这次制作中断了。已保留任务记录，可以查看详情或重新执行。'
}

// Keep internal events and tool output inside the expandable execution log.
function plain(text?: string) {
  return (
    text &&
    text.length <= 110 &&
    !/\b(api|fastapi|git|react|tsx?|sql|python|data-test|vite|npm|qa|engineer|pytest|postgresql|typescript|router|leader)\b|接口|构建|联调|断言|脚手架|代码|工程|数据库|前端|后端|响应式|持久化|组件|密码|密钥|令牌|https?:\/\/|[<>{}\n]/i.test(
      text,
    )
  )
}

export function progressNote(run: Run) {
  const plan = run.result.plan
  const step = plan?.work?.stages[run.result.stages?.length ?? 0]
  const summary = plan?.work && plan.work.stages.length > 1 ? step?.title : plan?.goal
  if (run.status === 'queued' && run.events.at(-1)?.kind === 'accepted')
    return '需求已保存，轮到你时会自动开始。'
  if (run.mode === 'plan') return '计划整理好后，你可以先看看，再决定是否开始制作。'
  if (run.status === 'testing') return '检查通过后，会在这里显示新版本。'
  if (run.repairs) return '正在处理没有通过的项目，完成后会重新检查。'
  if (plain(summary)) return summary
  return '页面准备好后，你就能在这里试用。'
}

function activity(run: Run) {
  const { routing, plan, toolHistory, reports, suite } = run.result
  const kind = run.events.at(-1)?.kind
  if (run.status === 'waiting') return '这条需求已保存，前一个任务结束后会自动开始。'
  if (kind === 'accepted') return '需求已保存。轮到你时会自动开始，无需重复提交。'
  if (kind === 'reading')
    return run.base_version
      ? '我在对照之前的要求，确认这次要改哪些地方。'
      : '我在读你的描述，确认你想做什么、有哪些特别要求。'
  if (kind === 'reproduce') return '我在试着重现你遇到的问题，看看在哪一步出错。'
  if (kind === 'intent' || kind === 'planning' || (kind === 'start' && run.status === 'planning')) {
    const parts = [
      ...new Set(routing?.parts?.map((p) => p.text).filter((text) => text && run.text.includes(text))),
    ]
    const focus = parts.slice(1).find((text) => plain(text) && text.length <= 52)
    const outline =
      parts.length > 1
        ? '我整理出了 ' + parts.length + ' 个要点，正在安排制作顺序。'
        : '我在安排制作顺序，并列出完成后需要检查的内容。'
    return outline + (focus ? '我会把「' + focus.replace(/[。；，]+$/, '') + '」列入检查清单。' : '')
  }
  if (kind === 'retry' || kind === 'test_review' || kind === 'test_adjusted')
    return '我在对照你的原始要求，重新核对检查方法。'
  if (kind === 'result' && reports?.length && reports.at(-1)?.checks.every((c) => c.passed))
    return '检查都通过了，保存好就可以试用。'
  if (kind === 'result' || kind === 'failure') return '我在核对没有通过的项目，确定哪些地方需要修改。'
  if (run.status === 'testing' || kind === 'start' || kind === 'freeze') {
    const phone = suite?.some((c) => c.width && c.width < 600)
    const desktop = suite?.some((c) => c.width && c.width >= 1024)
    return (
      (suite?.length ? '这轮有 ' + suite.length + ' 项检查。' : '') +
      (phone && desktop ? '我会检查页面在手机和电脑上的显示效果。' : '我在按你的要求逐项核对实际效果。')
    )
  }
  if (run.status === 'checking') return '我在试着打开刚做好的页面，确认它能正常运行。'
  if (run.status === 'reviewing' || kind === 'build')
    return '试运行已完成。我在根据实际页面补充检查，看看还有哪些操作需要试一遍。'
  if (run.repairs) {
    const failed = reports?.at(-1)?.checks.filter((c) => !c.passed).length
    return (failed ? '上次有 ' + failed + ' 项检查未通过。' : '') + '修复后会重新检查所有项目。'
  }
  if (kind === 'self_repair') return '试运行时发现了问题，我在处理，之后会再试一次。'
  const layout = plan?.design?.layout
  if (['plan', 'workspace', 'design'].includes(kind ?? '') && plain(layout)) return '页面安排 · ' + layout
  if (kind === 'plan' && plan?.acceptance.length)
    return '我列出了 ' + plan.acceptance.length + ' 项需要检查的内容，做好后会逐项核对。'
  const stage = plan?.work?.stages[run.result.stages?.length ?? 0]
  const task = plain(stage?.title) ? '这一步要完成「' + stage?.title + '」。' : ''
  const actions = toolHistory?.at(-1)?.actions.filter((a) => a.ok) ?? []
  const writes = actions.filter((a) => a.tool === 'write' || a.tool === 'patch')
  if (writes.some((a) => a.path.startsWith('frontend/src/') && /\.(tsx|jsx|css)$/.test(a.path)))
    return task + '页面刚有了新改动，试运行之后就能预览。'
  if (writes.some((a) => a.path.startsWith('backend/app/')))
    return task + '刚更新了数据处理部分，稍后会检查实际结果。'
  if (kind === 'design') return task + '制作页面的同时，我也在整理需要试用的操作。'
  if (actions.some((a) => a.tool === 'read')) return task + '我已查看现有内容，正在按你的要求制作。'
  return task || '下一步有结果时，会在这里自动更新。'
}

function Activity({ run }: { run: Run }) {
  const since = run.events.at(-1)?.created ?? run.created
  const [quiet, setQuiet] = useState(() => Date.now() - since * 1000 >= 20000)
  useEffect(() => {
    const timer = window.setTimeout(() => setQuiet(true), Math.max(0, since * 1000 + 20000 - Date.now()))
    return () => window.clearTimeout(timer)
  }, [since])
  return (
    <div aria-live="polite">
      <p>{activity(run)}</p>
      {quiet && (
        <p className="task-wait">
          {run.status === 'waiting' || run.events.at(-1)?.kind === 'accepted'
            ? '还在排队。'
            : '这一步还没有新的结果。'}
          可以先离开，稍后从「我的项目」查看。
        </p>
      )}
    </div>
  )
}

function duration(seconds: number) {
  return (seconds >= 60 ? Math.floor(seconds / 60) + ' 分 ' : '') + (seconds % 60) + ' 秒'
}

function Elapsed({ start, waiting }: { start: number; waiting: boolean }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const seconds = Math.max(0, Math.floor(now / 1000 - start))
  return (
    <time>
      {waiting ? '已等待' : '已用'} {duration(seconds)}
    </time>
  )
}

export function Progress({ run }: { run: Run }) {
  const last = run.events.at(-1)
  const failed = ['blocked', 'failed'].includes(run.status)
  const active = !finalStates.includes(run.status) && run.status !== 'confirming'
  const done = run.status === 'delivered'
  const report = run.result.reports?.at(-1)
  const total = report?.checks.length
  const checked = report?.checks.filter((c) => c.passed).length
  const Icon = done ? Check : failed ? CircleAlert : active ? LoaderCircle : Clock3
  const stages = run.result.plan?.work?.stages.length || 0
  const completed = run.result.stages?.length || 0
  const userReply = ['answer', 'question'].includes(last?.kind || '')
  const pending = run.status === 'queued' && last?.kind === 'accepted'
  const begun = run.events.find((e) => e.kind === 'reading')?.created
  const queuedSeconds = begun ? Math.round(begun - run.created) : 0
  const phase = pending
    ? -1
    : ['reviewing', 'testing', 'publishing'].includes(run.status)
      ? 2
      : ['developing', 'repairing', 'checking'].includes(run.status)
        ? 1
        : last?.kind === 'freeze' || last?.kind === 'start' || last?.kind === 'result'
          ? 2
          : run.result.plan
            ? 1
            : 0
  const note = failed
    ? problem(run)
    : userReply
      ? last?.message
      : run.status === 'planned'
        ? run.result.plan?.goal
        : done
          ? '可以在预览中试用，选中页面元素或继续对话来修改。'
          : ''
  return (
    <section className={'task-note ' + (done ? 'done' : failed ? 'stalled' : '')}>
      <div className="task-line">
        <Icon className={active ? 'spin' : ''} size={17} />
        <b role="status">
          {currentStep(run)}
          {run.result.version ? ' · V' + run.result.version : ''}
        </b>
        {active && <Elapsed start={begun ?? run.created} waiting={pending || run.status === 'waiting'} />}
      </div>
      {active && run.mode === 'build' && run.status !== 'waiting' && (
        <ol className="task-steps" aria-label="制作进度">
          {['确认需求', '制作页面', '检查效果'].map((label, i) => (
            <li
              key={label}
              aria-current={phase === i ? 'step' : undefined}
              className={i < phase ? 'past' : ''}
            >
              {label}
            </li>
          ))}
        </ol>
      )}
      {active ? <Activity key={last?.seq} run={run} /> : note && <p>{note}</p>}
      <div className="task-facts">
        {active && queuedSeconds >= 10 && <span>此前排队 {duration(queuedSeconds)}</span>}
        {stages > 1 && (
          <span>
            制作步骤 {completed}/{stages}
          </span>
        )}
        {!!total && (
          <span>
            检查通过 {checked}/{total}
          </span>
        )}
        {!!run.repairs && <span>已尝试修复 {run.repairs} 次</span>}
        {(!!run.result.qaCorrections?.length ||
          !!run.result.qaRechecks?.length ||
          !!run.result.qaFeedback?.length) && <span>已复核检查方式</span>}
      </div>
    </section>
  )
}
