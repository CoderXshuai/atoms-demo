import { useEffect, useState } from 'react'

type Snapshot = { rows: unknown[]; rev: number }
let snapshot: Snapshot = { rows: [], rev: 0 }
let saveChain = Promise.resolve()
let failed = false

async function send(write?: unknown[]) {
  const embedded = parent !== window
  if (!embedded) {
    const response = await fetch(
      '/api/records',
      write
        ? {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ rows: write, rev: snapshot.rev }),
          }
        : {},
    )
    if (!response.ok) throw Error('无法保存数据，请刷新后重试')
    return response.json() as Promise<Snapshot>
  }
  return new Promise<Snapshot>((resolve, reject) => {
    const id = Math.random().toString(36).slice(2)
    const receive = (event: MessageEvent) => {
      if (event.source !== parent || event.data?.type !== 'atoms:reply' || event.data.id !== id) return
      cleanup()
      if (event.data.error) reject(Error('记录未同步，请刷新预览'))
      else resolve(event.data.snapshot)
    }
    const timeout = setTimeout(() => {
      cleanup()
      reject(Error('数据连接超时'))
    }, 18000)
    function cleanup() {
      clearTimeout(timeout)
      window.removeEventListener('message', receive)
    }
    window.addEventListener('message', receive)
    parent.postMessage({ type: 'atoms:records', id, write, rev: snapshot.rev }, '*')
  })
}
export async function start() {
  snapshot = await send()
}
export function useRecords<T>() {
  const [rows, setRows] = useState<T[]>(() => snapshot.rows as T[])
  useEffect(() => {
    if (rows === snapshot.rows) return
    document.documentElement.dataset.sync = 'pending'
    saveChain = saveChain
      .then(async () => {
        if (failed) return
        snapshot = await send(rows)
        document.documentElement.dataset.sync = 'saved'
      })
      .catch(() => {
        failed = true
        document.documentElement.dataset.sync = 'failed'
        const err = document.createElement('div')
        err.style.cssText =
          'position:fixed;z-index:2147483647;top:0;left:0;right:0;padding:12px;color:white;background:#a33440'
        err.textContent = '记录未保存。请刷新预览后重试。'
        document.body.appendChild(err)
      })
  }, [rows])
  return [rows, setRows] as const
}
