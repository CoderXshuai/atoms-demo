import { useState, lazy, Suspense } from 'react'
import { FileCode2, FileDiff, Braces } from 'lucide-react'
import { type Snapshot, type Target } from '../api'

const Viewer = lazy(() => import('./editor'))

export function Code({
  snap,
  before,
  selection,
}: {
  snap: Snapshot
  before?: Snapshot
  selection: Target | null
}) {
  const [file, set] = useState(
    selection?.file || (snap.files['project.json'] ? 'frontend/src/App.tsx' : 'src/App.tsx'),
  )
  const [diff, toggle] = useState(false)
  return (
    <div className="files">
      <div className="tree">
        <b>工程文件</b>
        {Object.keys(snap.files)
          .sort()
          .map((f) => (
            <button key={f} onClick={() => set(f)} className={file === f ? 'selected' : ''}>
              <FileCode2 />
              {f}
              {before && before.files[f] !== snap.files[f] && <i />}
            </button>
          ))}
      </div>
      <div className="source">
        <div className="bar">
          <Braces />
          {file}
          <span className="grow" />
          {before && (
            <button className={diff ? 'selected' : ''} onClick={() => toggle(!diff)}>
              <FileDiff />
              对比上一版
            </button>
          )}
        </div>
        <Suspense fallback={<div className="empty">正在加载代码查看器…</div>}>
          <Viewer
            file={file}
            value={snap.files[file] || ''}
            before={diff ? before?.files[file] : undefined}
            line={file === selection?.file ? selection?.line || 0 : 0}
          />
        </Suspense>
      </div>
    </div>
  )
}
