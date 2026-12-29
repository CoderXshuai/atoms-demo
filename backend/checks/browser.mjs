// Run inside a disposable Engineer or QA browser.
import { inspectEntrances } from './integrity.mjs'
import { mountPreview, checkEntrances, previewWrites } from './preview-qa.mjs'
import { chromium } from 'playwright-core'
import { readFileSync } from 'node:fs'
const data = JSON.parse(readFileSync(0, 'utf8'))
// Headless Linux images need a Chinese font even when the host has none.
// Only the verifier serves these pinned fonts. The shared preview keeps its CSP.
const fonts = new URL('node_modules/@fontsource/noto-sans-sc/', import.meta.url)
const chinese = readFileSync(new URL('400.css', fonts), 'utf8').replaceAll('./files/', '/__qa_fonts/')
const html = data.html
  .replace('font-src data:', "font-src data: 'self'")
  .replace('</head>', '<style>' + chinese + '</style></head>')
process.env.VERCEL = '1'
const binary = (await import('@sparticuz/chromium')).default
const browser = await chromium.launch({
  executablePath: await binary.executablePath(),
  args: ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'],
  headless: true,
})
const rows = []
// The application is untrusted. Only expose bounded structural metadata to QA.
const inspectPage = (page) =>
  page.evaluate(() => {
    const visible = (el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    const result = []
    for (const el of document.querySelectorAll('[data-test]')) {
      if (result.length >= 42) break
      const test = el.getAttribute('data-test')
      if (!/^[a-zA-Z0-9_-]{1,72}$/.test(test) || !visible(el)) continue
      const item = { test, tag: el.localName }
      if (el.matches('input,textarea,select')) {
        item.type = el.type
        if (el.type !== 'password') {
          item.empty = el.value === ''
          if (el.placeholder) item.placeholder = el.placeholder.slice(0, 90)
        }
      }
      const region = el.closest('section,fieldset,[role=region]')
      const titles = region ? [...region.querySelectorAll('h1,h2,h3,h4,legend')].filter(visible) : []
      if (titles.length === 1) item.heading = titles[0].innerText.trim().slice(0, 90)
      // A section containing a list is not itself that list. Keep unlabelled
      // wrappers (e.g. tbody) while stopping at the nearest inspected control.
      const row = [...el.querySelectorAll('article,li,tbody tr,[role=row],[role=listitem],[data-test$="-row"],[data-test$="-item"]')]
        .find((n) => n.parentElement.closest('[data-test]') === el && visible(n))
      if (row) item.row = row.getAttribute('data-test') || row.localName
      result.push(item)
    }
    return result
  })

// Keep record boundaries even for cards and lists. A hidden value isn't evidence.
const readRecords = (el, countOnly = false) =>
  el.evaluateAll((nodes, countOnly) => {
    const visible = (n) => n.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    const row = 'tr,li,article,[role=row],[role=listitem],[data-test$="-row"],[data-test$="-item"],[data-test$="_row"],[data-test$="_item"]'
    const roots = nodes.filter(visible)
    let records = roots
    if (roots.length === 1 && !roots[0].matches(row)) {
      const root = roots[0]
      records = [...root.querySelectorAll(row)].filter((n) => !n.querySelector(row) && !n.closest('thead,tfoot'))
      if (!records.length) {
        const children = [...root.children].filter(visible)
        const same = children.length && children.every((n) =>
          n.tagName === children[0].tagName && n.getAttribute('data-test') === children[0].getAttribute('data-test'))
        if (same && children.every((n) => n.childElementCount > 1 || n.hasAttribute('data-test'))) records = children
        else if (/(?:^|[-_])(item|row|card)$/i.test(root.getAttribute('data-test') || '') &&
            !children.some((n) => n.childElementCount > 1))
          records = roots
      }
    }
    return records.filter(visible).slice(0, 60).map((r) => {
      if (countOnly) return r.innerText.trim() ? [r.innerText.trim()] : []
      const cells = [...r.querySelectorAll('*')].filter((n) =>
        !n.childElementCount && !n.matches('input,textarea,select,script,style') && visible(n))
      return cells.map((n) => n.innerText?.trim()).filter(Boolean).slice(0, 24)
    })
  }, countOnly)

const compact = (v) => v.replace(/\s+/g, '')
// Measure what is painted, including gradients, alpha blending and overlays.
// Decode only the current viewport in a blank, isolated verifier page. Nothing
// is sent to a model or saved. Sample flat patches to exclude small text.
async function warmCoverage(page) {
  const bytes = await page.screenshot({ type: 'png', timeout: 4000 })
  const sampler = await browser.newPage()
  try {
    return await sampler.evaluate(async (image) => {
      const frame = new Image()
      frame.src = 'data:image/png;base64,' + image
      await frame.decode()
      const canvas = document.createElement('canvas')
      const w = (canvas.width = frame.width)
      const h = (canvas.height = frame.height)
      const ctx = canvas.getContext('2d')
      ctx.drawImage(frame, 0, 0)
      const pixels = ctx.getImageData(0, 0, w, h).data
      const warm = (x, y) => {
        const i = (y * w + x) * 4
        const r = pixels[i], g = pixels[i + 1], b = pixels[i + 2]
        return r > b + 6 && r >= g && g >= b
      }
      let count = 0, total = 0
      for (let y = 4; y < h - 4; y += 8) {
        for (let x = 4; x < w - 4; x += 8) {
          total++
          if (warm(x, y) && warm(x - 3, y - 3) && warm(x + 3, y + 3)) count++
        }
      }
      return count / total
    }, bytes.toString('base64'))
  } finally {
    await sampler.close()
  }
}

async function measureAppearance(page, options) {
  const painted = options.warm ? await warmCoverage(page.page()).catch(() => null) : 0
  if (painted == null) return { ok: false, uncertain: true, actual: '未能测量屏幕实际配色' }
  return readStyles(page, { ...options, painted })
}

const readStyles = (page, options) => page.evaluate((rules) => {
  const rgb = (s) => /^rgba?\(/.test(s) ? s.match(/[\d.]+/g).map(Number) : []
  const warm = ([r,g,b,a = 1]) => a > 0.8 && r > b + 6 && r >= g && g >= b
  const luminance = (c) => c.slice(0, 3).reduce((sum, channel, i) => {
    const v = channel / 255
    return sum + [0.2126, 0.7152, 0.0722][i] * (v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
  }, 0)
  const visible = (n) => n.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && n.innerText?.trim()
  const background = (n) => {
    for (; n; n = n.parentElement) {
      const style = getComputedStyle(n)
      const color = rgb(style.backgroundColor)
      if (style.backgroundImage !== 'none' || !color.length || (color[3] > 0 && color[3] < 1)) return null
      if (color.length === 3 || color[3] === 1) return color
    }
    return [255,255,255]
  }
  const copy = [...document.querySelectorAll('main p,main li,main address,article p,section p,section li,section address')].filter(visible)
  const samples = copy.length ? copy.slice(0, 60) : [...document.querySelectorAll('p,li,address')].filter(visible).slice(0,60)
  const details = []
  let ok = true
  if (rules.warm) {
    const heads = [...document.querySelectorAll('h1,h2,h3,button,a')].filter(visible)
    const base = rules.painted >= 0.1
    const accent = heads.some((n) => warm(rgb(getComputedStyle(n).color)) || warm(rgb(getComputedStyle(n).backgroundColor)))
    ok = ok && (base || (rules.warm !== 'background' && accent))
    details.push('暖色背景' + (base ? '已检测' : '未检测'), '暖色区域占屏幕 ' + (rules.painted * 100).toFixed(1) + '%',
      '暖色强调' + (accent ? '已检测' : '未检测'))
  }
  if (rules.contrast || 'readable' in rules) {
    if (!samples.length) return { ok: false, uncertain: true, actual: '未找到可测量的正文' }
    if (rules.contrast) {
      let min = Infinity
      for (const el of samples) {
        const bg = background(el)
        const fg = rgb(getComputedStyle(el).color)
        if (!bg || !fg.length || fg[3] < 1)
          return { ok: false, uncertain: true, actual: '文字或背景含图片、渐变或半透明图层，需补充视觉证据' }
        const [a,b] = [luminance(bg), luminance(fg)].sort((x,y) => x-y)
        min = Math.min(min, (b+.05)/(a+.05))
      }
      ok = ok && min >= rules.contrast
      details.push('最低正文对比度 ' + min.toFixed(2) + ' 比 1')
    }
    if ('readable' in rules) {
      const size = Math.min(...samples.map((n) => parseFloat(getComputedStyle(n).fontSize)))
      const clipped = document.documentElement.scrollWidth > innerWidth + 2 || samples.some((n) => {
        const rect = n.getBoundingClientRect()
        return rect.left < -2 || rect.right > innerWidth + 2 ||
          (n.clientWidth && n.scrollWidth > n.clientWidth + 2)
      })
      ok = ok && size >= rules.readable && !clipped
      details.push('最小正文字号 ' + size + 'px', clipped ? '正文溢出' : '正文无横向溢出')
    }
  }
  return { ok, actual: details.join('，') }
}, options)

// A labelled measurement is still one field. Only use it when the brief
// binds the unit and there is no other measurement in that unit in the row.
function matchesMeasurement(record, value, unit) {
  if (!unit) return false
  const full = value.endsWith(unit) ? value : value + unit
  const readings = record.map((cell) =>
    cell.trim().match(/^(?:\p{L}[\p{L} _-]{0,23}[:：]\s*)?(-?\d+(?:\.\d+)?)\s*(\p{L}+|%)$/u)
  ).filter((m) => m && m[2] === unit)
  return readings.length === 1 && readings[0][1] + unit === full ? readings[0][0] : false
}

function matchRecords(records, wanted, units = {}) {
  if (!Array.isArray(wanted) || !wanted.length) return false
  let index = 0
  for (const record of records) {
    const fields = wanted[index]
    if (!Array.isArray(fields) || fields.length < 2) return false
    const values = record.map(compact)
    if (fields.every((field) => {
      const unit = Object.hasOwn(units, field) ? units[field] : ''
      const expected = compact(field)
      let pos = values.findIndex((v) => v === expected || (unit && !expected.endsWith(unit) && v === expected + unit))
      if (pos < 0) {
        const measurement = matchesMeasurement(record, expected, unit)
        if (measurement) pos = values.indexOf(compact(measurement))
      }
      if (pos < 0) return false
      values.splice(pos, 1)
      return true
    })) index++
    if (index === wanted.length) return true
  }
  return false
}

const structured = (value) => /^(ROWS:|MIN_ROWS:|NONEMPTY$)/.test(value)
const readStructured = async (el, value, readAs, before, units) => {
  if (readAs === 'editable') {
    const ok = await el.evaluateAll((nodes) => {
      if (nodes.length !== 1) return false
      const n = nodes[0]
      const r = n.getBoundingClientRect()
      return n.matches('input:not([type=password]):not([type=hidden]),textarea') &&
        !n.matches(':disabled,:read-only') && !n.closest('[inert],[aria-disabled=true]') &&
        n.checkVisibility({ opacityProperty: true, visibilityProperty: true }) &&
        getComputedStyle(n).pointerEvents !== 'none' && r.width > 0 && r.height > 0
    })
    return { ok, actual: ok ? '输入框可见且可填写' : '输入框不可用或不唯一' }
  }
  if (readAs === 'headings') {
    const titles = await el.evaluateAll((nodes) => {
      const visible = (n) => n.checkVisibility({ opacityProperty: true, visibilityProperty: true })
      const roots = nodes.filter(visible)
      if (roots.length !== 1) return []
      return [...roots[0].querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading]')]
        .filter(visible).map((n) => n.innerText.trim()).slice(0, 80)
    })
    const labels = value.trim().split(/\s+/)
    return { ok: labels.every((s) => titles.includes(s)), actual: titles.join(' · ').slice(0, 280) }
  }
  if (readAs === 'validation') {
    const messages = await el.evaluateAll((nodes) => nodes.filter((n) =>
      n.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    ).map((n) => n.innerText.trim()))
    const text = messages[0] || ''
    const invalid = /请输入|请选择|请填写|请检查|不能为空|不得|不能|必须|不允许|无效|不合法|有误|不正确|失败|错误|不支持|超出|invalid|required|must be|please enter|not allowed/i
    const ok = messages.length === 1 && before && !before.includes(text) && invalid.test(text)
    return { ok: !!ok, actual: messages.join(' · ').slice(0, 240) }
  }
  if (value === 'NONEMPTY') {
    const texts = await el.evaluateAll((nodes) => nodes.filter((n) =>
      n.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    ).map((n) => n.matches('input:not([type=password]),textarea,select') ? n.value.trim() : n.innerText.trim()))
    return { ok: texts.length > 0 && texts.every(Boolean), actual: texts.join('\n').slice(0, 240) }
  }
  const records = await readRecords(el, value.startsWith('MIN_ROWS:'))
  if (value.startsWith('MIN_ROWS:')) {
    const count = records.filter((fields) => fields.length).length
    return { ok: count >= Number(value.slice(9)), actual: '可见记录 ' + count + ' 条' }
  }
  return { ok: matchRecords(records, JSON.parse(value.slice(5)), units), actual: JSON.stringify(records).slice(0, 360) }
}
// Match a whole table without concatenating unrelated rows.
function tableSpec(value) {
  if (value.startsWith('TABLE:')) {
    const rows = JSON.parse(value.slice(6))
    if (
      Array.isArray(rows) &&
      rows.length > 0 &&
      rows.length <= 12 &&
      rows.every((r) => Array.isArray(r) && r.length > 0 && r.every((s) => typeof s === 'string'))
    )
      return rows
    throw Error('Invalid TABLE assertion')
  }
  const match = /^仅([一二两三四五六七八九1-9])行[；，](.+)$/.exec(value)
  if (!match) return
  const count = (s) => Number(s) || '零一二三四五六七八九'.indexOf(s.replace('两', '二'))
  const parts = match[2].split(/[；，]/)
  if (parts.length !== count(match[1])) return
  const rows = []
  for (const [i, part] of parts.entries()) {
    const row =
      /^(?:(首|次|第[一二三四五六七八九1-9])行)?([一二两三四五六七八九1-9])列为((?:“[^“”]+”)+)$/.exec(part)
    if (!row) return
    const order = row[1]
    if (order && (order === '首' ? 1 : order === '次' ? 2 : count(order.slice(1))) !== i + 1) return
    const cells = [...row[3].matchAll(/“([^”]+)”/g)].map((m) => m[1].trim())
    if (cells.length !== count(row[2])) return
    rows.push(cells)
  }
  return rows
}
const readTable = (el) =>
  el.evaluate((node) => {
    const tables = node.matches('table') ? [node] : Array.from(node.querySelectorAll('table'))
    const visible = (n) => n.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    if (!tables.length) {
      // A labelled list of records can have exactly the same rows and columns.
      // Account for every visible data row and cell, in order, including extras.
      const named = 'li,[role=row],[role=listitem],[data-test$="-row"],[data-test$="-item"],[data-test$="_row"],[data-test$="_item"]'
      const items = [...node.children].filter(visible).filter((n) =>
        n.matches(named) || (!n.matches('header,h1,h2,h3,h4,[role=heading]') &&
          !n.querySelector('h1,h2,h3,h4,[role=heading]')))
      if (items.length && items.every((item) => item.matches(named) && item.children.length &&
        ![...item.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())))
        return JSON.stringify(items.map((item) => [...item.children].map((cell) => visible(cell) ? cell.innerText.trim() : null)))
    }
    if (tables.length !== 1) return 'Expected one table'
    return JSON.stringify(
      [...tables[0].tBodies]
        .flatMap((b) => [...b.rows])
        .filter(visible)
        .map((r) => [...r.cells].map((cell) => (visible(cell) ? cell.innerText.trim() : null))),
    )
  })
function compare(c, actual) {
  if (c.structured) return c.structured.ok
  if (c.tableSpec) return JSON.stringify(c.tableSpec) === actual
  if (!c.contains) return actual === c.expected
  // Compare explicit table columns as one contiguous row. Never join different rows.
  if (c.expected.includes('｜') && actual.includes('\t')) {
    const wanted = c.expected.split('｜').map((v) => v.replace(/\s+/g, ''))
    if (
      wanted.every(Boolean) &&
      actual.split('\n').some((line) => {
        const cells = line.split('\t').map((v) => v.replace(/\s+/g, ''))
        return cells.some((_, i) => wanted.every((s, j) => cells[i + j] === s))
      })
    )
      return true
  }
  // Preserve a boundary between adjacent numbers, including separate lines of a list.
  const normalize = (value) => value.replace(/(\d)\s+(?=\d)/g, '$1\u0001').replace(/\s+/g, '')
  const text = normalize(actual),
    wanted = normalize(c.expected)
  if (!wanted) return false
  for (let i = text.indexOf(wanted); i >= 0; i = text.indexOf(wanted, i + 1)) {
    if (/^\d/.test(wanted) && /\d[.,]?$/.test(text.slice(0, i))) continue
    if (/\d$/.test(wanted) && /^[.,]?\d/.test(text.slice(i + wanted.length))) continue
    return true
  }
  return false
}
try {
  for (const c of data.cases) {
    const host = await browser.newPage({ viewport: { width: c.width || 1200, height: 830 } })
    let page = host
    host.setDefaultTimeout(4000)
    const runtimeErrors = []
    const steps = [...(c.steps || [])]
    const observations = []
    let diagnostic
    const inFlight = new Set()
    host.on('request', (req) => {
      if (new URL(req.url()).pathname.startsWith('/api/')) inFlight.add(req)
    })
    host.on('requestfinished', (req) => inFlight.delete(req))
    host.on('requestfailed', (req) => inFlight.delete(req))
    let pending = null
    let inspectButton = false
    let inspectingNavigation = false
    let matchingRequests = 0
    let faultObserved = false
    host.on('pageerror', (e) => runtimeErrors.push(e.message.slice(0, 180)))
    let actual = '',
      category = 'business',
      failed = false
    try {
      await host.route('**/*', (route) => {
        const url = new URL(route.request().url())
        if (url.origin !== 'http://127.0.0.1:8080') return route.abort()
        if (data.dist && /^\/assets\/[a-zA-Z0-9_-]+\.(css|js)$/.test(url.pathname)) {
          return route.fulfill({
            contentType: url.pathname.endsWith('.js') ? 'text/javascript' : 'text/css',
            body: data.dist[url.pathname.slice(1)],
          })
        }
        if (!data.smoke && url.pathname === '/p/qa' && route.request().isNavigationRequest() && route.request().frame() === host.mainFrame())
          return route.fulfill({ contentType: 'text/html', body: '<!doctype html><html><body style="margin:0"></body></html>' })
        if (data.smoke && url.pathname === '/') return route.fulfill({ contentType: 'text/html; charset=utf-8', body: html })
        if (/^\/__qa_fonts\/noto-sans-sc-[a-z0-9-]+\.woff2$/.test(url.pathname)) {
          const path = new URL('files/' + url.pathname.split('/').pop(), fonts)
          return route.fulfill({ contentType: 'font/woff2', headers: { 'access-control-allow-origin': '*' }, body: readFileSync(path) })
        }
        if (!url.pathname.startsWith('/api/') || (!data.smoke && route.request().frame() !== host.mainFrame()))
          return route.abort()
        const method = route.request().method()
        if (inspectingNavigation && !['GET','HEAD'].includes(method)) return route.abort()
        if (c.fault && method === c.fault.method && url.pathname === '/api/' + c.fault.path) {
          matchingRequests++
          if (matchingRequests === c.fault.occurrence) {
            faultObserved = true
            observations.push(
              method + ' ' + url.pathname + ' · 模拟第 ' + matchingRequests + ' 次请求返回 HTTP 503',
            )
            return route.fulfill({ status: 503, json: { detail: 'Service unavailable' } })
          }
        }
        if (pending && method !== 'GET') {
          const hold = pending
          hold.count++
          if (hold.count > 1) return route.abort()
          hold.request = route.request()
          hold.started()
          return hold.gate.then(() => route.continue()).catch(() => {})
        }
        if (inspectButton && method !== 'GET') {
          // The last click can assert the transient busy label of this control.
          // Send the real request, then delay only the response in this QA page.
          inspectButton = false
          observations.push(method + ' ' + url.pathname + ' · 延迟返回 600 ms，观察按钮状态')
          return route
            .fetch({ maxRedirects: 0 })
            .then(async (response) => {
              await new Promise((resolve) => setTimeout(resolve, 600))
              if (!host.isClosed()) await route.fulfill({ response })
            })
            .catch(() => {
              if (!host.isClosed()) return route.abort()
            })
        }
        return route.continue()
      })
      if (data.smoke) {
        await page.goto('http://127.0.0.1:8080/')
        await page.waitForFunction(
          () => {
            const root = document.querySelector('#root')
            return root && (root.innerText.trim() || root.querySelector('canvas,svg,img,input,video'))
          },
          null,
          { timeout: 4800 },
        )
        if (runtimeErrors.length) throw Error(runtimeErrors[0])
        actual = 'mounted'
        const dom = await inspectPage(page)
        inspectingNavigation = !!data.integrity
        const integrity = inspectingNavigation ? await inspectEntrances(page) : undefined
        if (runtimeErrors.length) throw Error(runtimeErrors[0])
        rows.push({ passed: true, dom, integrity })
        continue
      }
      await host.goto('http://127.0.0.1:8080/p/qa')
      page = await mountPreview(host, html)
      observations.push('工作台预览 · 隔离画面 ' + (c.width || 1200) + 'px')
      if (c.kind === 'preview') {
        inspectingNavigation = true
        await checkEntrances(page, observations)
        if (runtimeErrors.length) throw Error(runtimeErrors[0])
        rows.push({ title: c.title, passed: true, actual: 'ok', expected: c.expected, category: 'pass', observations })
        continue
      }
      const find = (t) => page.locator('[data-test="' + (data.bindings?.[t] || t) + '"]')
      const seen = new Set()
      const removed = []
      const preserved = []
      const reader = (target, value) => {
        const fields = c.readers?.find((item) => item.target === target && item.value === value)
        return fields ? 'ROWS:' + JSON.stringify(fields.rows) : value
      }
      const diagnose = async (target, value, el) => {
        if (!value || structured(value) || tableSpec(value) || inFlight.size || runtimeErrors.length) return
        const records = await readRecords(el)
        if (records.length && records.length <= 12 && JSON.stringify(records).length < 2400)
          diagnostic = { target, value, records }
      }
      const visibleValues = (el) =>
        el.evaluateAll((nodes) =>
          nodes
            .filter((n) => n.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
            .map((n) =>
              n.matches('input:not([type=password]), textarea, select') ? n.value : n.innerText,
            ),
        )
      // A client-side rejection may use a different notice than a server-side
      // failure. A missing locator can suggest a retry, never pass this run.
      const notices = (button) => button.evaluate((trigger) => {
        const scope = trigger.closest('dialog,main,[role=main],body')
        if (!scope) return []
        const forms = scope.querySelectorAll('form')
        return [...scope.querySelectorAll('[data-test]')].flatMap((node) => {
          const target = node.getAttribute('data-test')
          const form = node.closest('form')
          if (!/error|alert|invalid|validation/i.test(target) ||
              !/^[a-zA-Z0-9_-]{1,72}$/.test(target) ||
              (form && form !== trigger.closest('form')) || (!form && forms.length > 1) ||
              !node.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return []
          const text = node.innerText.trim()
          return text ? [{ target, text: text.slice(0, 240) }] : []
        })
      })
      let submit, previousNotices = []
      const newValidation = async () => {
        if (!submit || inFlight.size || runtimeErrors.length || await submit.count() !== 1) return
        const fresh = (await notices(submit)).filter((m) => !previousNotices.some((p) => p.text === m.text))
        if (fresh.length !== 1) return
        const { target, text } = fresh[0]
        if (!/请输入|请选择|请填写|不能为空|必须|无效|不合法|不正确|invalid input|required|please enter/i.test(text) ||
            /网络|服务|超时|连接|系统|加载|请求失败|network|server|timeout/i.test(text)) return
        if (await find(target).count() === 1) return target
      }
      const validationTargets = [...new Set([...steps, c].filter((s) => s.readAs === 'validation').map((s) => s.target))]
      const beforeSubmit = new Map()
      const stillVisible = async (s) => {
        const el = find(s.target)
        const value = reader(s.target, s.value)
        if (s.reboundFrom && ((await visibleValues(find(s.reboundFrom))).length ||
            await newValidation() !== s.target)) return false
        if (s.readAs || structured(value))
          return (await readStructured(el, value, s.readAs, beforeSubmit.get(s.target), c.rowUnits)).ok
        if (s.action === 'heading' || s.action === 'placeholder') {
          const matches = (await inspectPage(page)).filter((v) => v.test === (data.bindings?.[s.target] || s.target))
          return matches.length === 1 && matches[0][s.action] === s.value &&
            (s.action !== 'placeholder' || matches[0].empty)
        }
        const spec = tableSpec(s.value || '')
        if (spec) {
          if ((await el.count()) !== 1 || !(await el.isVisible())) return false
          return compare({ tableSpec: spec }, await readTable(el))
        }
        return (await visibleValues(el)).some(
          (v) => !s.value || compare({ contains: true, expected: s.value }, v),
        )
      }
      for (let i = 0; i < steps.length; i++) {
        const s = steps[i]
        const el = find(s.target)
        if (s.action === 'click' && validationTargets.length) {
          submit = el
          previousNotices = await notices(el)
          for (const target of validationTargets)
            beforeSubmit.set(target, (await visibleValues(find(target))).map((text) => text.trim()))
        }
        if (s.action === 'reload') {
          if (c.observeBeforeReload && i === steps.length - 1) continue
          page = await mountPreview(host, html)
          if (removed.length) {
            // Do not accept a transient empty state before the page restores its data.
            const until = Date.now() + 4000
            do {
              await page.evaluate(
                () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
              )
            } while (inFlight.size && Date.now() < until)
            if (inFlight.size) throw Error('Timeout waiting for reload data')
          }
        } else if (
          s.action === 'click' &&
          steps[i + 1]?.action === 'wait' &&
          steps[i + 2]?.action === 'click' &&
          steps[i + 1].target === s.target &&
          steps[i + 2].target === s.target
        ) {
          // For click -> pending label -> click, Playwright's normal auto-wait
          // can turn a disabled click into a new submission AFTER completion.
          // Hold the first write briefly and exercise the actual pending state.
          const before = await previewWrites(page)
          const hold = { count: 0 }
          const started = new Promise((resolve) => { hold.started = resolve })
          hold.gate = new Promise((resolve) => {
            hold.release = resolve
          })
          pending = hold
          const timer = setTimeout(() => {
            pending = null
            hold.release()
          }, 1600)
          try {
            await el.click()
            await el.filter({ hasText: steps[i + 1].value }).waitFor()
            const first = await previewWrites(page)
            if (first.pending > before.pending && !hold.request) {
              await Promise.race([started, page.waitForTimeout(800)])
              if (!hold.request) {
                category = 'evidence'
                throw Error('提交尚未到达验收服务，无法确认重复点击结果')
              }
            }
            if (!hold.request) {
              // A normal toggle has no pending write to exercise.
              pending = null
              hold.release()
            } else clearTimeout(timer)
            if (pending && (await el.isDisabled())) {
              // A real pointer press on the disabled button must not queue up.
              const box = await el.boundingBox()
              if (!box) throw Error('Button unavailable during submission')
              await host.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
            } else await el.click()
            if (pending && hold.request) {
              // Include callbacks queued for the next paint, then drain the bridge.
              await page.evaluate(() => new Promise((done) =>
                requestAnimationFrame(() => requestAnimationFrame(() => done()))))
              const writes = (await previewWrites(page)).started - before.started
              const method = hold.request.method()
              const path = new URL(hold.request.url()).pathname
              observations.push(method + ' ' + path + ' · 连续点击 2 次，写请求 ' + writes + ' 次')
              if (hold.count !== 1 || writes !== 1) throw Error('Duplicate writes during pending request')
              const response = host.waitForResponse((r) => r.request() === hold.request)
              hold.release()
              await (await response).finished()
            }
          } finally {
            clearTimeout(timer)
            pending = null
            hold.release()
          }
          i += 2
        } else if (s.action === 'click') {
          inspectButton = i === steps.length - 1 && c.target === s.target && !!c.contains
          await el.click()
          // A successful submit may reset the form after the response. Let that
          // render finish before typing the next record. Keep rapid clicks intact.
          if (['fill', 'select'].includes(steps[i + 1]?.action)) {
            const until = Date.now() + 4000
            do {
              await page.evaluate(
                () =>
                  new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))),
              )
            } while (inFlight.size && Date.now() < until)
          }
        } else if (s.action === 'fill') await el.fill(s.value)
        else if (s.action === 'select') {
          await el.waitFor({ state: 'visible' })
          // Async option lists may be empty between the write and its refresh.
          let option
          for (let j = 0; j < 40 && !option; j++) {
            option = await el.evaluate((node, value) => {
              const items = Array.from(node.options).filter((o) => !o.disabled)
              const numeric = items.filter((o) => o.value === value)
              const labels = items.filter((o) => o.label === value)
              if (numeric.length === 1) return { value }
              if (!numeric.length && labels.length === 1) return { label: value }
              return null
            }, s.value)
            if (!option) await page.waitForTimeout(100)
          }
          if (!option) throw Error('locator.selectOption: no unique enabled option')
          await el.selectOption(option)
        } else if (['wait', 'watchRemoval', 'watchUnchanged', 'heading', 'placeholder'].includes(s.action)) {
          let matched = false
          for (let j = 0; j < 36 && !matched; j++) {
            matched = await stillVisible(s)
            if (!matched) await page.waitForTimeout(100)
          }
          if (!matched && s.action === 'wait' && !inFlight.size && !runtimeErrors.length) {
            // An unambiguous, settled control with the wrong value is a failed
            // assertion. A missing, hidden or ambiguous target still needs evidence.
            const values = await visibleValues(el)
            if (values.length === 1 && (await el.count()) === 1 && !tableSpec(s.value || '')) {
              await page.waitForTimeout(120)
              const current = await visibleValues(el)
              matched = await stillVisible(s)
              if (
                !matched && !inFlight.size && !runtimeErrors.length &&
                current.length === 1 && current[0] === values[0] && (await el.count()) === 1 &&
                await el.evaluate((node) => !node.matches('input[type=password]'))
              ) {
                const expected = JSON.stringify(s.value.slice(0, 110))
                const observed = JSON.stringify(current[0].slice(0, 110))
                await diagnose(s.target, s.value, el)
                throw Error('Visible ' + s.target + ' expected ' + expected + ', observed ' + observed)
              }
            }
          }
          if (!matched) {
            await diagnose(s.target, s.value, el)
            if (s.action === 'wait' && s.readAs === 'validation' && !s.reboundFrom &&
                !(await visibleValues(el)).length) {
              const validationTarget = await newValidation()
              if (validationTarget && validationTarget !== s.target)
                diagnostic = { target: s.target, value: s.value, step: i, validationTarget }
            }
            throw Error('Timeout waiting for visible text: ' + s.target + ' ' + s.value.slice(0, 110))
          }
          if (s.reboundFrom) observations.push(s.reboundFrom + ' → ' + s.target + ' · 已确认提交后新出现的输入错误提示')
          seen.add(JSON.stringify([s.target, s.value]))
          if (s.action === 'watchRemoval') removed.push(s)
          if (s.action === 'watchUnchanged')
            preserved.push({ target: s.target, before: await visibleValues(el) })
        } else if (s.action === 'gone') {
          if (!s.value.trim() || !seen.has(JSON.stringify([s.target, s.value]))) {
            category = 'evidence'
            throw Error('Missing earlier observation for ' + s.target)
          }
          removed.push(s)
        } else throw Error('Unsupported action')
      }
      if (c.contains && !c.property) c.tableSpec = tableSpec(c.expected)
      const targets = c.selector ? page.locator(c.selector).first() : find(c.target)
      const mode = reader(c.target, c.expected)
      const isStructured = c.contains && !c.property && !c.selector && (c.readAs || structured(mode))
      // A text assertion can refer to one row in a repeated list. Keep actions
      // and property checks strict, and never concatenate text across rows.
      const anyRow = c.contains && !c.property && !c.selector && !c.tableSpec && !isStructured
      let el = anyRow || isStructured ? targets.first() : targets
      await el.waitFor({ state: 'visible' })
      if (anyRow) {
        for (let i = 0; i < 28; i++) {
          const texts = await targets.evaluateAll((nodes) =>
            nodes.map((n) =>
              n.checkVisibility({ opacityProperty: true, visibilityProperty: true }) ? n.innerText : null,
            ),
          )
          const index = texts.findIndex((value) => typeof value === 'string' && compare(c, value))
          if (index >= 0) {
            el = targets.nth(index)
            break
          }
          if (i === 27) {
            await diagnose(c.target, c.expected, targets)
            actual = JSON.stringify(texts.slice(0, 5)).slice(0, 320)
            throw Error('No visible row matched. Observed ' + actual)
          }
          await page.waitForTimeout(100)
        }
      }
      await el.scrollIntoViewIfNeeded()
      await page.evaluate(async () => {
        const entries = [...document.querySelectorAll('body,body *')]
          .filter((node) =>
            [...node.childNodes].some((n) => n.nodeType === 3 && /[\u3000-\u9fff]/.test(n.nodeValue)),
          )
          .map((node) => [node, getComputedStyle(node).fontFamily])
        for (const [node, family] of entries) node.style.fontFamily = '"Noto Sans SC", ' + family
        void document.body.offsetHeight
        await document.fonts.ready
      })
      for (let i = 0; i < 28; i++) {
        if (c.appearance) {
          c.structured = await measureAppearance(page, c.appearance)
          if (c.structured.uncertain) category = 'evidence'
          actual = c.structured.actual
          break
        }
        if (isStructured) c.structured = await readStructured(targets, mode, c.readAs, beforeSubmit.get(c.target), c.rowUnits)
        actual = isStructured ? c.structured.actual : c.property
          ? await el.evaluate((n, p) => getComputedStyle(n).getPropertyValue(p), c.property)
          : c.tableSpec
            ? await readTable(el)
            : await el.evaluate((n) =>
                n.matches('input:not([type=password]), textarea, select') ? n.value : n.innerText.trim(),
              )
        if (compare(c, actual)) break
        await page.waitForTimeout(100)
      }
      // Recheck at the final visible state, so a transient empty render cannot prove removal.
      const verifyPreserved = async () => {
        const until = Date.now() + 4000
        do {
          await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))))
        } while (inFlight.size && Date.now() < until)
        if (inFlight.size) throw Error('Timeout waiting for final state')
        for (const { target, before } of preserved) {
          if (!before.length || JSON.stringify(await visibleValues(find(target))) !== JSON.stringify(before))
            throw Error(target + ' 的可见记录发生了变化')
          observations.push(target + ' · 操作前后可见记录一致')
        }
      }
      if (preserved.length) await verifyPreserved()
      for (const step of removed) {
        if (await stillVisible(step)) throw Error(step.target + ' 仍显示旧值 ' + step.value)
        observations.push(step.target + ' · 已先确认显示，操作后不再显示 ' + step.value)
      }
      if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2))
        throw Error('Horizontal overflow')
      if (c.image) {
        await el.evaluate(async (target) => {
          const text = target.textContent?.slice(0, 300)
          if (text && /[\u3000-\u9fff]/.test(text)) {
            const fonts = await document.fonts.load('400 24px "Noto Sans SC"', text)
            if (!fonts.length) throw Error('Chinese font unavailable')
          }
          await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        })
        const region = await el.evaluate((target) => {
          const rect = target.getBoundingClientRect()
          const range = document.createRange()
          range.selectNodeContents(target)
          const content = range.getBoundingClientRect()
          const box = content.width && content.width < rect.width ? content : rect
          return { x: box.x, y: box.y, width: box.width, height: box.height }
        })
        if (!region) throw Error('Missing screenshot target')
        const clip = {
          x: Math.max(0, region.x - 115),
          y: Math.max(0, region.y - 95),
          width: Math.min(720, region.width + 235),
          height: Math.min(520, region.height + 190),
        }
        const image = await host.screenshot({ clip, type: 'jpeg', quality: 55, timeout: 2500 })
        if (image.length > 130000) throw Error('Screenshot exceeds limit')
        c.evidence = image.toString('base64')
      }
      if (c.fault && !faultObserved) {
        category = 'evidence'
        throw Error('The required HTTP 503 simulation was not triggered')
      }
      if (!page.url().startsWith('about:srcdoc')) throw Error('应用离开了工作台预览')
      if (runtimeErrors.length) throw Error('Page error: ' + runtimeErrors[0])
      if (
        compare(c, actual) &&
        !(await el.evaluate((n) => {
          const rect = n.getBoundingClientRect()
          const x = (Math.max(0, rect.left) + Math.min(innerWidth, rect.right)) / 2
          const y = (Math.max(0, rect.top) + Math.min(innerHeight, rect.bottom)) / 2
          const top = document.elementFromPoint(x, y)
          return (
            n.checkVisibility({ opacityProperty: true, visibilityProperty: true }) &&
            (n.contains(top) || (getComputedStyle(n).pointerEvents === 'none' && top?.contains(n)))
          )
        }))
      )
        throw Error('Target is obscured or transparent')
      if (c.observeBeforeReload) {
        if (!preserved.length || steps.at(-1)?.action !== 'reload') throw Error('Invalid reload check')
        page = await mountPreview(host, html)
        await page.waitForLoadState('networkidle', { timeout: 4500 })
        await verifyPreserved()
        if (runtimeErrors.length) throw Error('Page error: ' + runtimeErrors[0])
        observations.push('刷新后已再次核对可见记录')
      }
    } catch (e) {
      failed = true
      actual = e.message.split('\n').slice(0, 4).join(' ').slice(0, 240)
      if (!data.smoke && page !== host && !page.url().startsWith('about:srcdoc')) {
        actual = '操作后应用离开了工作台预览'
        category = 'business'
      } else if (c.kind !== 'preview' && /Timeout|strict mode violation|locator\.selectOption/.test(actual)) category = 'locator'
    } finally {
      await host.close()
    }
    const passed = !failed && compare(c, actual)
    rows.push({
      title: c.title,
      expected: c.expected,
      actual,
      passed,
      category: passed ? 'pass' : category,
      diagnostic,
      observations,
      evidence: c.evidence,
    })
  }
} finally {
  await browser.close()
}
console.log(JSON.stringify(rows))
