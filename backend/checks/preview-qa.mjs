import { randomUUID } from 'node:crypto'
import { previewDocument, sandbox } from './preview-document.mjs'

// Keep the workbench's opaque origin and bridge. The disposable QA database
// replaces the hosted version invocation, with no platform account or secrets.
export async function mountPreview(host, html) {
  const nonce = randomUUID()
  await host.evaluate(({ doc, sandbox, nonce }) => {
    const frame = document.createElement('iframe')
    frame.sandbox = sandbox
    frame.referrerPolicy = 'no-referrer'
    frame.style = 'display:block;border:0;width:100vw;height:100vh'
    document.body.replaceChildren(frame)
    const writes = window.previewWrites = { started: 0, pending: 0 }
    const invoke = async ({ id, path }, { method, token, body }) => {
      if (typeof id !== 'string' || id.length > 45) return
      if (method !== 'GET') {
        writes.started++
        writes.pending++
      }
      let code = 503, data = null
      try {
        if (typeof path !== 'string' || !/^[a-zA-Z0-9_-][a-zA-Z0-9_/?=&%.,:+-]{0,600}$/.test(path) ||
            !['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(method) ||
            (body != null && typeof body !== 'object') || (token && token.length > 1024))
          throw Error('Invalid invocation')
        const response = await fetch('/api/' + path, {
          method, redirect: 'error',
          headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) },
          body: body != null ? JSON.stringify(body) : undefined,
        })
        data = response.status === 204 ? null : await response.json()
        code = response.status
      } catch { /* Match a workbench invocation failure. */ }
      if (method !== 'GET') writes.pending--
      frame.contentWindow?.postMessage({ type:'atoms:http', nonce, id, code, data }, '*')
    }
    window.onmessage = ({ source, origin, data, ports }) => {
      if (source !== frame.contentWindow || origin !== 'null') return
      if (data === 'qa:sync' && ports.length === 1) return ports[0].postMessage(true)
      if (data?.nonce !== nonce) return
      if (data.type === 'atoms:painted') frame.dataset.painted = 'yes'
      if (data.type !== 'atoms:invoke') return
      const batch = data.method === 'GET' && Array.isArray(data.batch) ? data.batch.slice(0,4) : []
      for (const item of [data, ...batch]) void invoke(item, data)
    }
    frame.srcdoc = doc
  }, { doc: previewDocument(html, nonce, true), sandbox, nonce })
  const element = await host.waitForSelector('iframe[data-painted=yes]', { timeout: 5300 })
  const frame = await element.contentFrame()
  if (!frame || !frame.url().startsWith('about:srcdoc')) throw Error('应用离开了工作台预览')
  return frame
}

// Wait for messages posted by the click handler before inspecting the parent's
// request counter. The acknowledgement carries no test or application state.
export async function previewWrites(frame) {
  await frame.evaluate(() => new Promise((resolve, reject) => {
    const { port1, port2 } = new MessageChannel()
    const timer = setTimeout(() => reject(Error('Timeout waiting for preview bridge')), 1800)
    port1.onmessage = () => { clearTimeout(timer); port1.close(); resolve() }
    parent.postMessage('qa:sync', '*', [port2])
  }))
  return frame.page().evaluate(() => window.previewWrites)
}

// These are real pointer clicks, separate from model-selected business flows.
// Probe only local destinations. Never submit arbitrary forms or call mutations.
export async function checkEntrances(frame, observations) {
  await frame.waitForFunction(() => {
    const root = document.getElementById('root')
    return root?.innerText.trim() || !!root?.querySelector('input,canvas,svg,video,img')
  })
  const selector = 'a[href]:not([download]),button[aria-controls]:not([disabled])'
  const entries = await frame.locator(selector).evaluateAll((links) => {
    const found = new Set()
    return links.flatMap((link, index) => {
      if (!link.checkVisibility({ opacityProperty: true, visibilityProperty: true }) ||
          !link.getClientRects().length || link.closest('form') ||
          link.matches('[aria-disabled=true],[aria-expanded=true],[aria-selected=true]')) return []
      const href = link.getAttribute('href')?.trim()
      if (href && !['#','/#','./#'].some((prefix) => href.startsWith(prefix))) return []
      const raw = href ? href.slice(href.indexOf('#')+1) : link.getAttribute('aria-controls')
      if (!raw || raw.startsWith('/')) return []
      let id = raw
      try { id = decodeURIComponent(raw) } catch {}
      if (found.has(id)) return []
      // A script can use a fragment as a route, without a scroll destination.
      // Leave it to the business scenario and the Engineer navigation probe.
      if (href && id.toLowerCase() !== 'top' && !document.getElementById(id) &&
          !document.getElementsByName(id).length) return []
      found.add(id)
      return [{ index, id, label: (link.innerText || link.ariaLabel || id).trim().slice(0, 56) }]
    }).slice(0, 8)
  })
  if (!entries.length) observations.push('已显示应用内容，没有需要检查的页内跳转')
  for (const { index, id, label } of entries) {
    const entry = frame.locator(selector).nth(index)
    try {
      await entry.click({ timeout: 2200 })
      await frame.waitForFunction((id) => {
        const dest = document.getElementById(id) || document.getElementsByName(id)[0]
        if (!dest && id.toLowerCase() === 'top') return scrollY < 2
        if (!dest || !dest.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false
        const rect = dest.getBoundingClientRect()
        const x = (Math.max(0, rect.left) + Math.min(rect.right, innerWidth)) / 2
        const y = (Math.max(0, rect.top) + Math.min(rect.bottom, innerHeight)) / 2
        return rect.right > 0 && rect.left < innerWidth && rect.bottom > 0 &&
          rect.top < innerHeight && dest.contains(document.elementFromPoint(x,y))
      }, id, { timeout: 2400 })
      if (!frame.url().startsWith('about:srcdoc')) throw Error()
    } catch {
      throw Error('点击「' + label + '」后，预览中未显示目标区域 #' + id.slice(0, 80))
    }
    observations.push('已点击「' + label + '」，目标区域在预览中可见')
  }
}
