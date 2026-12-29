import { useRef, useEffect, useMemo, useState } from 'react'
import { Maximize2, Minimize2, Monitor, MousePointer2, RefreshCw, Smartphone, X, Check } from 'lucide-react'
import { api, useApp, type Target, type Snapshot } from '../api'
import { previewDocument, sandbox } from '../../../backend/checks/preview-document.mjs'

export function Preview({
  snap,
  pid,
  selection,
  select,
  setEdit,
  protect,
  locked = false,
}: {
  protect: (number: number) => void
  locked?: boolean
  snap: Snapshot
  pid: string
  selection: Target | null
  select: (t: Target | null) => void
  setEdit: (t: string) => void
}) {
  const frame = useRef<HTMLIFrameElement>(null)
  const [previewSession] = useState(() => {
    const key = 'atoms.preview.' + pid
    const id = sessionStorage.getItem(key) || crypto.randomUUID().replaceAll('-', '')
    sessionStorage.setItem(key, id)
    return id
  })
  const temp = useRef({ rows: [] as unknown[], rev: 0 })
  const deviceKey = 'atoms.device.' + pid
  const [mobile, setMobile] = useState(() => sessionStorage.getItem(deviceKey) === 'phone')
  useEffect(() => {
    sessionStorage.setItem(deviceKey, mobile ? 'phone' : 'desktop')
  }, [deviceKey, mobile])
  const [pick, setPick] = useState(false)
  const [reload, refresh] = useState(0)
  const [painted, markPainted] = useState('')
  const [full, fullscreen] = useState(false)
  const [color, tint] = useState('#6056eb')
  const studio = !!snap.files['project.json']
  const nonce = useMemo(() => snap.number + '-' + reload + '-' + crypto.randomUUID(), [snap.number, reload])
  const doc = useMemo(
    () => previewDocument(snap.html, nonce, studio),
    [snap.html, nonce, studio],
  )
  const warn = useApp((s) => s.warn)
  const loading = painted !== nonce
  useEffect(() => {
    if (!loading) return
    const timer = window.setTimeout(() => markPainted(nonce), 3500)
    function paintedFrame(event: MessageEvent) {
      if (
        event.source === frame.current?.contentWindow &&
        event.origin === 'null' &&
        event.data?.type === 'atoms:painted' &&
        event.data.nonce === nonce
      )
        markPainted(nonce)
    }
    window.addEventListener('message', paintedFrame)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('message', paintedFrame)
    }
  }, [nonce, loading])
  function cancelTrial() {
    setPick(false)
    select(null)
    setEdit('')
  }
  function reset() {
    protect(0)
    refresh((i) => i + 1)
    cancelTrial()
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
      if (data.type === 'atoms:clean' && data.nonce === nonce && !locked) protect(0)
      if (data.type === 'atoms:dirty' && data.nonce === nonce && snap.number > 0 && !locked)
        protect(snap.number)
      if (locked && (data.type === 'atoms:records' || data.type === 'atoms:invoke')) {
        target.postMessage(
          {
            nonce,
            id: data.id,
            type: data.type === 'atoms:invoke' ? 'atoms:http' : 'atoms:reply',
            code: 409,
            error: true,
            data: { detail: '当前页面已保留，切换到最新版本后继续。' },
          },
          '*',
        )
        warn('已保留旧版输入。请切换到新版本再操作。')
        return
      }
      if (
        data.type === 'atoms:invoke' &&
        studio &&
        data.nonce === nonce &&
        typeof data.id === 'string' &&
        data.id.length <= 45
      ) {
        const { path, method, body, token, id } = data
        const batch: { id: string; path: string }[] =
          method === 'GET' && Array.isArray(data.batch) ? data.batch.slice(0, 4) : []
        const reply = { nonce, id, type: 'atoms:http' }
        try {
          const response = await api<{
            code: number
            data: unknown
            reads?: { code: number; data: unknown }[]
          }>('/projects/' + pid + '/versions/' + snap.number + '/invoke', {
            path,
            method,
            body,
            token,
            draft: snap.draft,
            previewRevision: snap.previewRevision,
            previewSession,
            reads: batch.map((item) => item.path),
          })
          target.postMessage({ ...reply, code: response.code, data: response.data }, '*')
          batch.forEach((item, i) =>
            target.postMessage(
              {
                ...reply,
                id: item.id,
                code: response.reads?.[i]?.code || 503,
                data: response.reads?.[i]?.data,
              },
              '*',
            ),
          )
        } catch (error) {
          target.postMessage({ ...reply, code: 503, data: { detail: (error as Error).message } }, '*')
          batch.forEach((item) =>
            target.postMessage(
              { ...reply, id: item.id, code: 503, data: { detail: '读取失败，请重试' } },
              '*',
            ),
          )
        }
        return
      }
      if (data.type === 'atoms:target' && pick && !locked) {
        if (data.nonce !== nonce) return
        if (
          typeof data.target !== 'string' ||
          typeof data.tag !== 'string' ||
          typeof data.label !== 'string' ||
          !Number.isInteger(data.line)
        )
          return
        const file = studio ? 'frontend/' + data.file : 'src/App.tsx'
        const line = data.line > 0 && data.line <= snap.files[file]?.split('\n').length ? data.line : 0
        if (studio && !line) {
          warn('请重新选择有源码标记的元素')
          return
        }
        setEdit('')
        select({
          file,
          count: data.count,
          ui_id: typeof data.ui === 'string' && /^ui-[a-f0-9]{16}$/.test(data.ui) ? data.ui : undefined,
          record_id:
            typeof data.record === 'string' && /^[a-zA-Z0-9_-]{1,64}$/.test(data.record)
              ? data.record
              : undefined,
          all_instances: false,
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
  }, [pick, select, setEdit, pid, snap, warn, nonce, studio, protect, locked, previewSession])
  useEffect(() => {
    if (!loading)
      frame.current?.contentWindow?.postMessage({ type: 'atoms:pick', nonce, enabled: pick }, '*')
  }, [pick, nonce, loading])
  useEffect(() => {
    const { color, font_size, replacement } = selection || {}
    frame.current?.contentWindow?.postMessage(
      { type: selection ? 'atoms:trial' : 'atoms:revert', nonce, color, font_size, replacement },
      '*',
    )
  }, [selection, nonce])
  return (
    <div className={'preview ' + (full ? 'fullscreen' : '')}>
      <div className="bar">
        {snap.number && !locked ? (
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
          aria-pressed={!mobile}
          onClick={() => setMobile(false)}
        >
          <Monitor />
        </button>
        <button
          className={'icon ' + (mobile ? 'selected' : '')}
          title="手机预览"
          aria-pressed={mobile}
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
          aria-busy={loading}
          srcDoc={doc}
          sandbox={sandbox}
          referrerPolicy="no-referrer"
        />
        {loading && (
          <div className="preview-loading" role="status">
            正在加载预览…
          </div>
        )}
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
                  { type: 'atoms:trial', nonce, color: e.target.value },
                  '*',
                )
              }}
            />
            {studio && (
              <>
                <button
                  onClick={() => {
                    const size = Number(prompt('字号（9–120 px）', '24'))
                    if (Number.isInteger(size) && size >= 9 && size <= 120) {
                      select({ ...selection, font_size: size, replacement: undefined, color: undefined })
                      setEdit('把选中元素的字号改为 ' + size + ' px。')
                    }
                  }}
                >
                  字号
                </button>
                <button
                  onClick={() => {
                    const replacement = prompt('替换静态文本，动态计算内容受保护', selection.label)?.trim()
                    if (replacement && replacement.length > 150) return warn('静态文案最多 150 个字符')
                    if (replacement) {
                      select({ ...selection, replacement, font_size: undefined, color: undefined })
                      setEdit('把选中元素的文案改为「' + replacement + '」。')
                    }
                  }}
                >
                  文案
                </button>
              </>
            )}
            <button
              onClick={() => {
                select({ ...selection, color, font_size: undefined, replacement: undefined })
                setEdit('把选中元素的文字颜色改为 ' + color + '，保留原有内容和交互。')
              }}
            >
              <Check />
              写入需求
            </button>
            <button onClick={cancelTrial} title="取消临时修改">
              <X />
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
