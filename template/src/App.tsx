import { useEffect, useState } from 'react'
import { Pause, Play, RotateCcw, Leaf } from 'lucide-react'

const two = (n: number) => String(n).padStart(2, '0')
export default function App() {
  const [minutes, select] = useState(25)
  const [left, setLeft] = useState(25 * 60)
  const [until, run] = useState<number | null>(null)
  function reset(m: number) {
    run(null)
    select(m)
    setLeft(m * 60)
  }
  useEffect(() => {
    if (until === null) return
    const tick = () => {
      const seconds = Math.max(0, Math.ceil((until - Date.now()) / 1000))
      setLeft(seconds)
      if (!seconds) run(null)
    }
    tick()
    const timer = setInterval(tick, 250)
    return () => clearInterval(timer)
  }, [until])
  return (
    <main>
      <header>
        <Leaf size={22} /> Still
      </header>
      <section>
        <div className="modes">
          {[25, 5, 15].map((m, i) => (
            <button data-test={'mode-' + m} key={m} aria-pressed={minutes === m} onClick={() => reset(m)}>
              {['专注', '短休息', '长休息'][i]}
            </button>
          ))}
        </div>
        <div className="clock" data-test="time" role="timer">
          {two(Math.floor(left / 60))}:{two(left % 60)}
        </div>
        <p>
          {!left
            ? '时间到了，起来活动一下吧'
            : until
              ? '保持节奏，享受当下'
              : minutes === 25
                ? '放下杂念，专注眼前这一件事'
                : '休息片刻，给思绪留点空间'}
        </p>
        <div className="actions">
          <button
            className="start"
            data-test="toggle"
            onClick={() => {
              if (until !== null) run(null)
              else {
                const seconds = left || minutes * 60
                setLeft(seconds)
                run(Date.now() + seconds * 1000)
              }
            }}
          >
            {until ? <Pause size={17} /> : <Play size={17} />}{' '}
            {until ? '暂停' : left !== minutes * 60 && left ? '继续' : '开始'}
          </button>
          <button title="重置" data-test="reset" aria-label="重置" onClick={() => reset(minutes)}>
            <RotateCcw size={18} />
          </button>
        </div>
      </section>
    </main>
  )
}
