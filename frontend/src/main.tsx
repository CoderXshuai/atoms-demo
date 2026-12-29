import { createRoot } from 'react-dom/client'
import { useState, useEffect, useRef, type ReactNode } from 'react'
import {
  ArrowUp,
  ArrowRight,
  Eye,
  EyeOff,
  KeyRound,
  CircleAlert,
  ArrowUpRight,
  Settings2,
  Sparkles,
  BookOpen,
  LayoutGrid,
  PanelsTopLeft,
  ChevronDown,
  Clock3,
  Square,
  X,
  Check,
  LoaderCircle,
  Play,
  FolderOpen,
  Plus,
  SunMedium,
  WandSparkles,
  ListChecks,
  MousePointer2,
} from 'lucide-react'
import * as Dialog from '@radix-ui/react-dialog'
import {
  api,
  useAccess,
  useApp,
  restoreAccess,
  verifyAccess,
  type Mode,
  type Target,
  type Settings,
} from './api'
import { Workspace } from './workspace'
import './style.css'

export function Logo() {
  return (
    <button className="brand" onClick={() => void useApp.getState().navigate()} aria-label="Atoms 首页">
      <img src="/atoms.svg" alt="" />
      Atoms<span>DEMO</span>
    </button>
  )
}
export function Modal({
  title,
  variant,
  children,
  close,
}: {
  title: string
  variant?: 'access'
  children: ReactNode
  close?: () => void
}) {
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v) close?.()
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="shade" />
        <Dialog.Content
          className={variant ? 'modal access-modal' : 'modal'}
          aria-describedby={variant ? 'access-description' : undefined}
          onOpenAutoFocus={(event) => {
            if (variant) {
              event.preventDefault()
              document.getElementById('access-code')?.focus()
            }
          }}
        >
          {variant && (
            <div className="access-brand">
              <img src="/atoms.svg" alt="Atoms" />
            </div>
          )}
          <div className="flex items-center justify-between">
            <Dialog.Title>{title}</Dialog.Title>
            {close && (
              <button className="icon" aria-label="关闭" onClick={close}>
                <X />
              </button>
            )}
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
export function Guest() {
  const { code, status, checking } = useAccess()
  const label = checking ? '验证中' : status
  return (
    <button
      className="guest"
      data-state={label}
      title="查看或修改体验码"
      aria-label={'访客，体验码' + label + '，查看或修改体验码'}
      disabled={checking}
      onClick={() => useAccess.setState({ editing: true, message: '' })}
    >
      <span className="guest-code">{code || '体验码'}</span>
      <span className="guest-status">{label}</span>
      <ChevronDown size={13} />
    </button>
  )
}

function AccessDialog() {
  const { code, editing, message, checking, resume } = useAccess()
  const [visible, reveal] = useState(false)
  if (!editing) return null
  return (
    <Modal
      variant="access"
      title={resume || !code ? '输入体验码' : '修改体验码'}
      close={
        checking
          ? undefined
          : () => {
              reveal(false)
              useAccess.setState({ editing: false, message: '', resume: undefined })
              resume?.(false)
            }
      }
    >
      <p id="access-description">
        {resume ? '验证后继续当前任务，需求已为你保留。' : '验证成功后，此浏览器会记住你的体验码。'}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          const value = new FormData(event.currentTarget).get('code')
          if (typeof value === 'string' && value.trim()) {
            reveal(false)
            void verifyAccess(value.trim())
          }
        }}
      >
        <div className="access-field" data-error={!!message}>
          <KeyRound aria-hidden="true" />
          <input
            id="access-code"
            aria-invalid={!!message}
            aria-describedby={message ? 'access-error' : undefined}
            onChange={() => {
              if (message) useAccess.setState({ message: '' })
            }}
            type={visible ? 'text' : 'password'}
            className="min-w-0 flex-1 px-3 py-2 outline-none"
            aria-label="体验码"
            name="code"
            defaultValue={code}
            placeholder="请输入体验码"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            pattern="[!-~]+"
            title="请输入不含空格的英文、数字或半角符号"
            disabled={checking}
            required
          />
          <button
            type="button"
            className="icon"
            aria-label={visible ? '隐藏体验码' : '显示体验码'}
            onClick={() => reveal(!visible)}
          >
            {visible ? <EyeOff /> : <Eye />}
          </button>
        </div>
        {message && (
          <p role="alert" id="access-error">
            <CircleAlert />
            {message}
          </p>
        )}
        <button className="primary access-submit" type="submit" disabled={checking}>
          {checking ? '正在验证…' : resume ? '验证并继续' : '验证并保存'}
          {checking ? <LoaderCircle className="spin" /> : <ArrowRight />}
        </button>
      </form>
    </Modal>
  )
}

function Info({ settings, close }: { settings: Settings; close: () => void }) {
  const [pref, change] = useState('')
  const [revisions, setRevisions] = useState<{ revision: number; rules: string }[]>([])
  const warn = useApp((s) => s.warn)
  useEffect(() => {
    api<{ revision: number; rules: string }[]>('/preferences/history')
      .then(setRevisions)
      .catch((e) => warn(e.message))
    api<{ rules: string }>('/preferences')
      .then((x) => change(x.rules))
      .catch((e) => warn(e.message))
  }, [warn])
  return (
    <Modal close={close} title="运行环境">
      <p>测试空间按浏览器会话保存项目，清除 Cookie 后将无法找回。请勿输入密钥或真实个人数据。</p>
      {[
        ['运行方式', settings.hosted ? '云端工作台' : '本机工作台'],
        [
          '模型服务',
          settings.ai
            ? settings.hosted && !settings.official
              ? '由本机 Worker 提供'
              : '已配置'
            : '未配置',
        ],
        ['生成环境', settings.hosted ? 'Vercel Sandbox' : 'Linux 隔离环境'],
        ['工作台数据库', settings.database],
        ['任务访问', '体验码验证'],
        ['QA 自动返修', '每轮最多 2 次'],
      ].map(([name, value]) => (
        <div key={name} className="kv">
          <span>{name}</span>
          <strong>{value}</strong>
        </div>
      ))}
      <p>支持 React、FastAPI 和 PostgreSQL。商品订单示例无需模型即可运行。</p>
      <label>
        个人开发偏好
        {revisions.length > 0 && (
          <select
            aria-label="载入历史偏好"
            value=""
            onChange={(e) => {
              const r = revisions.find((x) => x.revision === Number(e.target.value))
              if (r) change(r.rules)
            }}
          >
            <option value="">载入历史偏好，保存后生效</option>
            {revisions.map((r) => (
              <option key={r.revision} value={r.revision}>
                第 {r.revision} 版 · {r.rules.slice(0, 26) || '空白'}
              </option>
            ))}
          </select>
        )}
        <textarea
          className="rules"
          value={pref}
          maxLength={1600}
          onChange={(e) => change(e.target.value)}
          placeholder="仅对当前访客生效，项目规则优先"
        />
      </label>
      <button
        className="text"
        onClick={() =>
          api('/preferences', { rules: pref }, 'PUT')
            .then(close)
            .catch((e) => warn(e.message))
        }
      >
        保存偏好
      </button>
    </Modal>
  )
}
const examples = [
  {
    icon: BookOpen,
    name: '阅读清单',
    text: '做一个有留白的中文阅读清单，可以添加书名、切换已读和未读、删除书籍，刷新后保留数据。',
  },
  {
    icon: LayoutGrid,
    name: '项目看板',
    text: '做一个轻量项目看板，包含待办、进行中和已完成三栏。支持新增、移动和删除卡片，刷新后保存。',
  },
  {
    icon: PanelsTopLeft,
    name: '作品集网站',
    text: '制作一个极简摄影师作品集首页，用 SVG 绘制抽象系列作品，分类切换，可点开看详情。',
  },
  {
    icon: SunMedium,
    name: '习惯打卡',
    text: '做一个清新的习惯打卡页面，支持新增习惯、今日打卡和取消，显示今日完成数，刷新后保留。',
  },
]
type Props = {
  selection?: Target | null
  clear?: () => void
  initial?: string
  active?: string | null
  rules?: string
  after?: () => void
}
export function Composer({ selection, clear, active, initial, rules, after }: Props) {
  const { submit, busy, stop, project, settings } = useApp()
  const [value, setValue] = useState(initial || '')
  const [mode, setMode] = useState<Mode>('build')
  const [options, show] = useState(false)
  const [amend, setAmend] = useState(false)
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (selection) ref.current?.focus()
  }, [selection])
  const suggestion = useRef<{ text: string; draft: string } | null>(null)
  useEffect(() => {
    const previous = suggestion.current
    const current = ref.current?.value || ''
    if (initial) {
      suggestion.current = {
        text: initial,
        draft: current === previous?.text ? previous.draft : current === initial ? '' : current,
      }
      setValue(initial)
      ref.current?.focus()
    } else if (previous) {
      if (current === previous.text) setValue(previous.draft)
      suggestion.current = null
    }
  }, [initial])
  async function send() {
    if (!settings || !value.trim() || busy) return
    if (
      selection &&
      (selection.count || 0) > 1 &&
      !confirm('这处源码由 ' + selection.count + ' 个实例共享，确认修改全部实例？')
    )
      return
    try {
      await submit({
        text: value.trim(),
        mode,
        amend: !!active && amend,
        supplement: project?.runs.at(-1)?.status === 'clarify' && mode === 'build' && !active,
        selection: selection ? { ...selection, all_instances: (selection.count || 0) > 1 } : undefined,
        rules,
        static:
          !!selection &&
          ((value === initial && !!(selection.color || selection.font_size || selection.replacement)) ||
            (/颜色|背景|字号|字体|文案|改成|边距/.test(value) &&
              !/(逻辑|点击|功能|交互|保存|计算|操作)/.test(value))),
      })
      const previous = suggestion.current
      suggestion.current = null
      setValue(previous?.text === value ? previous.draft : '')
      setAmend(false)
      clear?.()
      after?.()
    } catch {
      ref.current?.focus()
    }
  }
  return (
    <>
      <div className={'composer ' + (project ? 'small' : 'large')}>
        {selection && (
          <div className="pill">
            <MousePointer2 />
            {selection.label || selection.target}
            {(selection.count || 0) > 1 && ' · 共享 ' + selection.count + ' 处'}
            <button onClick={clear} title="移除选中元素">
              <X />
            </button>
          </div>
        )}
        {rules !== undefined && <div className="pill">本轮将应用新项目规则</div>}
        <textarea
          ref={ref}
          maxLength={3200}
          autoFocus={!project}
          aria-label="需求描述"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.nativeEvent.isComposing && !e.shiftKey) {
              e.preventDefault()
              void send()
            }
          }}
          placeholder={
            project
              ? selection
                ? '希望如何修改这个元素？'
                : '继续描述想要的修改…'
              : '描述你的想法，例如，做一个能追踪阅读进度的书架…'
          }
        />
        <div className="composer-actions">
          <div className="relative">
            <button className="mode" onClick={() => show(!options)} aria-expanded={options}>
              {mode === 'plan' ? <ListChecks /> : <WandSparkles />}
              {mode === 'plan' ? '仅规划' : '自动开发'}
              <ChevronDown />
            </button>
            {options && (
              <>
                <div className="catch" onClick={() => show(false)} />
                <div className="popover">
                  {(['build', 'plan'] as const).map((m, i) => (
                    <button
                      key={m}
                      onClick={() => {
                        setMode(m)
                        show(false)
                      }}
                    >
                      {i ? '仅规划' : '自动开发'}
                      {mode === m && <Check />}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
          <div className="grow" />
          {active && (
            <>
              <button className="amend" title="切换排队或修订当前任务" onClick={() => setAmend(!amend)}>
                {amend ? '修订当前' : '排队'}
              </button>
              <button
                className="stop"
                onClick={() => void stop(active)}
                aria-label="停止当前任务"
                title="停止当前任务"
              >
                <Square fill="currentColor" />
              </button>
            </>
          )}
          <button
            aria-label="发送需求"
            className="send"
            disabled={!settings || !value.trim() || busy}
            onClick={() => void send()}
          >
            {busy ? <LoaderCircle className="spin" /> : <ArrowUp />}
          </button>
        </div>
      </div>
      {!project && (
        <div className="suggestions">
          {examples.map(({ name, text, icon: Icon }) => (
            <button
              key={name}
              onClick={() => {
                setValue(text)
                ref.current?.focus()
              }}
            >
              <Icon />
              {name}
            </button>
          ))}
        </div>
      )}
    </>
  )
}
function Home({ info }: { info: () => void }) {
  const { projects, navigate, submit, busy: submitting, settings } = useApp()
  // First navigation also establishes the anonymous project owner.
  const busy = submitting || !settings
  const [more, expand] = useState(false)
  const demo = () =>
    void submit({ mode: 'demo', text: '运行内置的 Still 专注计时器，检查构建和交互。' }).catch(() => {})
  return (
    <div className="home">
      <header className="home-head">
        <Logo />
        <nav>
          <button
            className="plain"
            aria-label="我的项目"
            onClick={() => document.getElementById('recent')?.scrollIntoView({ behavior: 'smooth' })}
          >
            <FolderOpen />
            我的项目
          </button>
          <span className="divider" />
          <button className="icon" title="运行环境" aria-label="运行环境" onClick={info}>
            <Settings2 />
          </button>
          <Guest />
        </nav>
      </header>
      <main>
        <div className="aurora" aria-hidden="true">
          <svg viewBox="0 0 1500 390" preserveAspectRatio="none">
            <defs>
              <linearGradient id="mist" x1="0" x2="1">
                <stop stopColor="#81b0fb" />
                <stop offset=".33" stopColor="#cfddff" stopOpacity="0" />
                <stop offset=".6" stopColor="#e2d5ff" stopOpacity="0" />
                <stop offset="1" stopColor="#a993f8" />
              </linearGradient>
            </defs>
            {Array.from({ length: 42 }, (_, i) => (
              <path
                key={i}
                fill="none"
                stroke="url(#mist)"
                strokeWidth=".8"
                opacity={0.14 + i / 270}
                d={
                  'M-100 ' +
                  (230 - i * 3) +
                  ' C 180 ' +
                  (338 - i * 6) +
                  ' 365 ' +
                  (17 + i * 7) +
                  ' 740 195 S 1200 ' +
                  (340 - i * 6) +
                  ' 1600 ' +
                  (60 + i * 6)
                }
              />
            ))}
          </svg>
        </div>
        <section className="hero">
          <div className="eyebrow">
            <Sparkles /> AI 应用工作台
          </div>
          <h1>
            今天，想<span>构建什么</span>？
          </h1>
          <p>说出你的想法，交给 AI 团队规划、开发和验收。</p>
          <Composer />
        </section>
        <section id="recent">
          <div className="recent-heading">
            <h2>
              <Clock3 />
              最近项目
            </h2>
            {projects.length > 3 && (
              <button className="text" onClick={() => expand(!more)}>
                {more ? '收起' : '全部项目'}
                <ChevronDown />
              </button>
            )}
          </div>
          {projects.length ? (
            <div className="cards">
              {projects.slice(0, more ? 80 : 3).map((p, i) => (
                <button className="project-card" key={p.id} onClick={() => void navigate(p.id)}>
                  <span className={'glyph g' + (i % 3)}>
                    <PanelsTopLeft />
                  </span>
                  <div>
                    <b>{p.title}</b>
                    <small>
                      {p.active ? '进行中' : p.version ? '版本 V' + p.version : '暂无版本'} ·{' '}
                      {new Date(p.updated * 1000).toLocaleDateString('zh-CN')}
                    </small>
                  </div>
                  <ArrowUpRight />
                </button>
              ))}
            </div>
          ) : (
            <button disabled={busy} className="example" onClick={demo}>
              <div className="clock-art">
                <div>
                  25<span>:</span>00
                </div>
              </div>
              <div className="example-text">
                <div>
                  <strong>Still 专注计时器</strong>
                  <span>示例项目</span>
                </div>
                <p>体验从构建、交互验收到版本交付的完整流程</p>
              </div>
              <span className="try">
                <Play />
                运行示例
              </span>
            </button>
          )}
          <button
            className="text mt-5"
            disabled={busy}
            onClick={() =>
              void submit({
                mode: 'store',
                text: '创建商品订单管理系统，验收商品、库存、销售额与订单取消。',
              }).catch(() => {})
            }
          >
            <LayoutGrid />
            运行商品订单示例
          </button>
          {projects.length > 0 && (
            <button className="text mt-5" onClick={demo}>
              <Plus />
              运行计时器示例
            </button>
          )}
        </section>
      </main>
    </div>
  )
}
function App() {
  const { settings, project, navigate, warn, error } = useApp()
  const entered = !!settings
  const [info, show] = useState(false)
  useEffect(() => {
    if (!entered) return
    void navigate(location.pathname.split('/p/')[1], false)
    const f = () => void useApp.getState().navigate(location.pathname.split('/p/')[1], false)
    window.addEventListener('popstate', f)
    return () => window.removeEventListener('popstate', f)
  }, [entered, navigate])
  // Browsing is independent of task authorization.
  return (
    <>
      {project ? (
        <Workspace key={project.id} p={project} info={() => show(true)} />
      ) : (
        <Home info={() => show(true)} />
      )}
      {settings && info && <Info settings={settings} close={() => show(false)} />}
      <AccessDialog />
      {error && (
        <div className="toast" role="alert">
          {error}
          <button aria-label="关闭提示" onClick={() => warn('')}>
            <X />
          </button>
        </div>
      )}
    </>
  )
}
restoreAccess()
createRoot(document.getElementById('root')!).render(<App />)
