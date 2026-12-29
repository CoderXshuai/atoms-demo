import { useState } from 'react'
import {
  ArrowUpRight,
  Settings2,
  Sparkles,
  LayoutGrid,
  PanelsTopLeft,
  ChevronDown,
  Clock3,
  Play,
  FolderOpen,
  Plus,
} from 'lucide-react'
import { useApp } from './api'
import { Logo, Guest } from './ui/shell'
import { Composer } from './ui/Composer'

export function Home({ info }: { info: () => void }) {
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
