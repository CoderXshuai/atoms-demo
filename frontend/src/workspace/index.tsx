import { useState, useEffect } from 'react'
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
  ScrollText,
  ChevronRight,
  ArrowUpRight,
  RotateCcw,
  GitBranch,
} from 'lucide-react'
import { useApp, api, statusText, type Detail, type Snapshot, type Target } from '../api'
import { Preview } from './preview'
import { currentStep, problem, progressNote } from './progress'
import { Logo, Guest, Modal } from '../ui/shell'
import { Composer } from '../ui/Composer'
import { Reports } from './Reports'
import { Feed, conversationTurns } from './Feed'
import { Code } from './Code'

const tabs = [
  { title: '预览', icon: Monitor },
  { title: '代码', icon: CodeXml },
  { title: '验收', icon: ListChecks },
]
type WorkspaceProps = { p: Detail; info: () => void }

export function Workspace(props: WorkspaceProps) {
  const { p } = props
  const { navigate, refresh } = useApp()
  if (p.runs.length) return <ProjectWorkspace {...props} />
  return (
    <div className="workspace">
      <header className="top">
        <button className="icon" title="返回首页" onClick={() => void navigate()}>
          <ArrowLeft />
        </button>
        <Logo />
        <span className="divider" />
        {p.title}
        <span className="grow" />
        <Guest />
      </header>
      <div className="reports">
        <p>暂时没有读取到这个项目的任务记录。</p>
        <button className="plain" onClick={() => void refresh(p.id)}>
          重新加载
        </button>
      </div>
    </div>
  )
}

function ProjectWorkspace({ p, info }: WorkspaceProps) {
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
    ? (p.runs.find((r) => r.result.version === history) ?? p.runs.at(-1)!)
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
