import { createRoot } from 'react-dom/client'
import { useState, useEffect, useRef, type ReactNode } from 'react'
import {
  ArrowUp,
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
import { useApp, type Mode, type Target, type Settings } from './api'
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
  children,
  close,
}: {
  title: string
  children: ReactNode
  close: () => void
}) {
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v) close()
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="shade" />
        <Dialog.Content className="modal" aria-describedby={undefined}>
          <div className="flex items-center justify-between">
            <Dialog.Title>{title}</Dialog.Title>
            <button className="icon" aria-label="关闭" onClick={close}>
              <X />
            </button>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
function Info({ settings, close }: { settings: Settings; close: () => void }) {
  return (
    <Modal close={close} title="运行环境">
      <p>测试空间按浏览器会话保存项目，清除 Cookie 后将无法找回。请勿输入密钥或真实个人数据。</p>
      {[
        ['运行方式', settings.hosted ? '云端工作台 · 本机 Worker' : '本机工作台'],
        ['模型服务', settings.ai ? (settings.hosted ? '由本机 Worker 提供' : '已配置') : '未配置'],
        ['生成环境', settings.cloud ? 'Vercel Sandbox' : '仅运行本地示例'],
        ['工作台数据库', settings.database],
        [
          '测试限额',
          settings.hourly +
            ' 次 / 小时' +
            (settings.hosted ? ' · 全站 ' + settings.daily + ' 次 / 天' : ''),
        ],
        ['QA 自动返修', '每轮最多 2 次'],
      ].map(([name, value]) => (
        <div key={name} className="kv">
          <span>{name}</span>
          <strong>{value}</strong>
        </div>
      ))}
      <p>支持 React 应用和单表数据管理。生成任务需要本机 Worker 在线。示例不调用模型。</p>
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
  const { submit, busy, stop, project } = useApp()
  const [value, setValue] = useState(initial || '')
  const [mode, setMode] = useState<Mode>('build')
  const [options, show] = useState(false)
  const [amend, setAmend] = useState(false)
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (selection) ref.current?.focus()
  }, [selection])
  useEffect(() => {
    if (initial) {
      setValue(initial)
      ref.current?.focus()
    }
  }, [initial])
  async function send() {
    if (!value.trim() || busy) return
    try {
      await submit({
        text: value.trim(),
        mode,
        amend: !!active && amend,
        selection: selection || undefined,
        rules,
        static:
          !!selection &&
          /颜色|背景|字号|字体|文案|改成|边距/.test(value) &&
          !/(逻辑|点击|功能|交互|保存|计算|操作)/.test(value),
      })
      setValue('')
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
            disabled={!value.trim() || busy}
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
  const { projects, navigate, submit, busy } = useApp()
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
            onClick={() => document.getElementById('recent')?.scrollIntoView({ behavior: 'smooth' })}
          >
            <FolderOpen />
            我的项目
          </button>
          <span className="divider" />
          <button className="icon" title="运行环境" aria-label="运行环境" onClick={info}>
            <Settings2 />
          </button>
          <button className="avatar" onClick={info} title="访客空间">
            访
          </button>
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
  const { settings, project, init, warn, error } = useApp()
  const [info, show] = useState(false)
  useEffect(() => {
    void init()
    const f = () => void useApp.getState().navigate(location.pathname.split('/p/')[1], false)
    window.addEventListener('popstate', f)
    return () => window.removeEventListener('popstate', f)
  }, [init])
  return (
    <>
      {project ? (
        <Workspace key={project.id} p={project} info={() => show(true)} />
      ) : (
        <Home info={() => show(true)} />
      )}
      {settings && info && <Info settings={settings} close={() => show(false)} />}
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
createRoot(document.getElementById('root')!).render(<App />)
