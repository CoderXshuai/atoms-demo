import { useRef, useEffect, useMemo, useState } from 'react'
import { Maximize2, Minimize2, Monitor, MousePointer2, RefreshCw, Smartphone, X, Check } from 'lucide-react'
import { api, useApp, type Target, type Snapshot } from './api'

// This script observes the preview. It cannot call platform commands or receive credentials.
const bridge = String.raw`<script>
(()=>{
 let enabled=false,hover,picked,old
 function clear(){if(hover)hover.style.outline=old||'';hover=null}
 addEventListener('message',e=>{
   if(e.source!==parent || !e.data) return
   if(e.data.type==='atoms:pick'){enabled=!!e.data.enabled;clear()}
   if(e.data.type==='atoms:tint'&&picked&&/^#[a-f0-9]{6}$/i.test(e.data.color))picked.style.color=e.data.color
 })
 addEventListener('pointermove',e=>{
  if(!enabled||!(e.target instanceof HTMLElement)||e.target===hover)return
  clear();hover=e.target;old=hover.style.outline;hover.style.outline='2px solid #6651fa'
 },true)
 addEventListener('click',e=>{
   if(!enabled)return
   e.preventDefault();e.stopImmediatePropagation()
   const el=e.target.closest('[data-atom-line],[data-test],button,a,h1,h2,h3,p,label,span,div')
   if(!el)return
   picked=el
   const tag=el.tagName.toLowerCase()
   parent.postMessage({type:'atoms:target',tag,target:(el.getAttribute('data-test')||el.id||el.getAttribute('class')||tag).slice(0,90),
     label:(el.innerText||el.getAttribute('aria-label')||tag).trim().slice(0,140),line:Number(el.dataset.atomLine||0),col:Number(el.dataset.atomCol||0)},'*')
 },true)
})()
</script>`

export function Preview({
  snap,
  pid,
  selection,
  select,
  setEdit,
}: {
  snap: Snapshot
  pid: string
  selection: Target | null
  select: (t: Target | null) => void
  setEdit: (t: string) => void
}) {
  const frame = useRef<HTMLIFrameElement>(null)
  const temp = useRef({ rows: [] as unknown[], rev: 0 })
  const [mobile, setMobile] = useState(false)
  const [pick, setPick] = useState(false)
  const [reload, refresh] = useState(0)
  const [full, fullscreen] = useState(false)
  const [color, tint] = useState('#6056eb')
  const doc = useMemo(() => snap.html.replace('</head>', bridge + '</head>'), [snap.html])
  const warn = useApp((s) => s.warn)
  function reset() {
    refresh((i) => i + 1)
    setPick(false)
    select(null)
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setPick(false)
        fullscreen(false)
      }
    }
    const controller = new AbortController()
    async function receive(event: MessageEvent) {
      const target = frame.current?.contentWindow
      if (!target || event.source !== target || event.origin !== 'null' || !event.data) return
      const data = event.data
      if (data.type === 'atoms:target' && pick) {
        if (
          typeof data.target !== 'string' ||
          typeof data.tag !== 'string' ||
          typeof data.label !== 'string' ||
          !Number.isInteger(data.line)
        )
          return
        const line =
          data.line > 0 && data.line <= snap.files['src/App.tsx'].split('\n').length ? data.line : 0
        select({
          target: data.target.slice(0, 90),
          tag: data.tag.slice(0, 24),
          label: data.label.slice(0, 140),
          version: snap.number,
          line,
          col: Number.isInteger(data.col) ? data.col : 0,
        })
        setPick(false)
        fullscreen(false)
      }
      if (data.type === 'atoms:records' && typeof data.id === 'string' && data.id.length < 42) {
        const response = { id: data.id, type: 'atoms:reply' }
        try {
          if (!snap.number) {
            if (Array.isArray(data.write)) temp.current = { rows: data.write, rev: temp.current.rev + 1 }
            target.postMessage({ ...response, snapshot: temp.current }, '*')
            return
          }
          const path = '/projects/' + pid + '/records?number=' + snap.number
          const snapshot =
            data.write === undefined
              ? await api(path)
              : await api(path, { rows: data.write, rev: data.rev }, 'PUT')
          if (!controller.signal.aborted) target.postMessage({ ...response, snapshot }, '*')
        } catch (err) {
          warn((err as Error).message)
          target.postMessage({ ...response, error: true }, '*')
        }
      }
    }
    window.addEventListener('message', receive)
    window.addEventListener('keydown', onKey)
    return () => {
      controller.abort()
      window.removeEventListener('message', receive)
      window.removeEventListener('keydown', onKey)
    }
  }, [pick, select, pid, snap, warn])
  useEffect(() => {
    frame.current?.contentWindow?.postMessage({ type: 'atoms:pick', enabled: pick }, '*')
  }, [pick])
  return (
    <div className={'preview ' + (full ? 'fullscreen' : '')}>
      <div className="bar">
        {snap.number ? (
          <button className={'select ' + (pick ? 'selected' : '')} onClick={() => setPick(!pick)}>
            <MousePointer2 />
            {pick ? '取消点选' : '点选修改'}
          </button>
        ) : (
          <span className="tag">未验收草稿 · 仅临时数据</span>
        )}
        <div className="grow" />
        <button
          className={'icon ' + (!mobile ? 'selected' : '')}
          title="桌面预览"
          onClick={() => setMobile(false)}
        >
          <Monitor />
        </button>
        <button
          className={'icon ' + (mobile ? 'selected' : '')}
          title="手机预览"
          onClick={() => setMobile(true)}
        >
          <Smartphone />
        </button>
        <span className="divider" />
        <button className="icon" title="刷新预览" onClick={reset}>
          <RefreshCw />
        </button>
        <button className="icon" title="全屏预览" onClick={() => fullscreen(!full)}>
          {full ? <Minimize2 /> : <Maximize2 />}
        </button>
      </div>
      <div className={'screen ' + (mobile ? 'phone' : '') + (pick ? ' picking' : '')}>
        <iframe
          key={reload}
          ref={frame}
          title="应用预览"
          srcDoc={doc}
          sandbox="allow-scripts allow-forms"
          referrerPolicy="no-referrer"
        />
        {selection && (
          <div className="floatbar">
            <span>
              {selection.tag} {selection.line ? ' · L' + selection.line : ''}
            </span>
            <input
              title="试改文字颜色"
              type="color"
              value={color}
              onChange={(e) => {
                tint(e.target.value)
                frame.current?.contentWindow?.postMessage(
                  { type: 'atoms:tint', color: e.target.value },
                  '*',
                )
              }}
            />
            <button onClick={() => setEdit('把选中元素的文字颜色改为 ' + color + '，保留原有内容和交互。')}>
              <Check />
              写入需求
            </button>
            <button onClick={reset} title="取消临时修改">
              <X />
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
