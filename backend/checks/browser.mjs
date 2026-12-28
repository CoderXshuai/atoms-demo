// Browser checks run in the QA environment only.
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
    if (tables.length !== 1) return 'Expected one table'
    const visible = (n) => n.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    return JSON.stringify(
      [...tables[0].tBodies]
        .flatMap((b) => [...b.rows])
        .filter(visible)
        .map((r) => [...r.cells].map((cell) => (visible(cell) ? cell.innerText.trim() : null))),
    )
  })
function compare(c, actual) {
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
    const page = await browser.newPage({ viewport: { width: c.width || 1200, height: 830 } })
    page.setDefaultTimeout(4000)
    const runtimeErrors = []
    const steps = [...(c.steps || [])]
    const observations = []
    const inFlight = new Set()
    page.on('request', (req) => {
      if (new URL(req.url()).pathname.startsWith('/api/')) inFlight.add(req)
    })
    page.on('requestfinished', (req) => inFlight.delete(req))
    page.on('requestfailed', (req) => inFlight.delete(req))
    let pending = null
    let inspectButton = false
    let matchingRequests = 0
    let faultObserved = false
    page.on('pageerror', (e) => runtimeErrors.push(e.message.slice(0, 180)))
    let actual = '',
      category = 'business',
      failed = false
    try {
      await page.route('**/*', (route) => {
        const url = new URL(route.request().url())
        if (url.origin !== 'http://127.0.0.1:8080') return route.abort()
        if (data.dist && /^\/assets\/[a-zA-Z0-9_-]+\.(css|js)$/.test(url.pathname)) {
          return route.fulfill({
            contentType: url.pathname.endsWith('.js') ? 'text/javascript' : 'text/css',
            body: data.dist[url.pathname.slice(1)],
          })
        }
        if (url.pathname === '/') return route.fulfill({ contentType: 'text/html', body: html })
        if (/^\/__qa_fonts\/noto-sans-sc-[a-z0-9-]+\.woff2$/.test(url.pathname)) {
          const path = new URL('files/' + url.pathname.split('/').pop(), fonts)
          return route.fulfill({ contentType: 'font/woff2', body: readFileSync(path) })
        }
        if (!url.pathname.startsWith('/api/')) return route.abort()
        const method = route.request().method()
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
              if (!page.isClosed()) await route.fulfill({ response })
            })
            .catch(() => {
              if (!page.isClosed()) return route.abort()
            })
        }
        return route.continue()
      })
      await page.goto('http://127.0.0.1:8080/')
      if (data.smoke) {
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
        rows.push({ passed: true })
        continue
      }
      const find = (t) => page.locator('[data-test="' + (data.bindings?.[t] || t) + '"]')
      const seen = new Set()
      const removed = []
      const visibleValues = (el) =>
        el.evaluateAll((nodes) =>
          nodes
            .filter((n) => n.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
            .map((n) =>
              n.matches('input:not([type=password]), textarea, select') ? n.value : n.innerText,
            ),
        )
      const stillVisible = async (s) => {
        const el = find(s.target)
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
        if (s.action === 'reload') {
          await page.reload()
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
          const hold = { count: 0 }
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
            if (!hold.request) {
              // A normal toggle has no pending write to exercise.
              pending = null
              hold.release()
            }
            if (pending && (await el.isDisabled())) {
              // A real pointer press on the disabled button must not queue up.
              const box = await el.boundingBox()
              if (!box) throw Error('Button unavailable during submission')
              await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
            } else await el.click()
            if (pending && hold.request) {
              clearTimeout(timer)
              await page.waitForTimeout(110)
              const method = hold.request.method()
              const path = new URL(hold.request.url()).pathname
              observations.push(method + ' ' + path + ' · 连续点击 2 次，写请求 ' + hold.count + ' 次')
              if (hold.count !== 1) throw Error('Duplicate writes during pending request')
              const response = page.waitForResponse((r) => r.request() === hold.request)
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
        } else if (s.action === 'wait' || s.action === 'watchRemoval') {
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
                throw Error('Visible ' + s.target + ' expected ' + expected + ', observed ' + observed)
              }
            }
          }
          if (!matched)
            throw Error('Timeout waiting for visible text: ' + s.target + ' ' + s.value.slice(0, 110))
          seen.add(JSON.stringify([s.target, s.value]))
          if (s.action === 'watchRemoval') removed.push(s)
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
      // A text assertion can refer to one row in a repeated list. Keep actions
      // and property checks strict, and never concatenate text across rows.
      const anyRow = c.contains && !c.property && !c.selector && !c.tableSpec
      let el = anyRow ? targets.first() : targets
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
        actual = c.property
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
          return { x: box.x + scrollX, y: box.y + scrollY, width: box.width, height: box.height }
        })
        if (!region) throw Error('Missing screenshot target')
        const clip = {
          x: Math.max(0, region.x - 115),
          y: Math.max(0, region.y - 95),
          width: Math.min(720, region.width + 235),
          height: Math.min(520, region.height + 190),
        }
        const image = await page.screenshot({ clip, type: 'jpeg', quality: 55, timeout: 2500 })
        if (image.length > 130000) throw Error('Screenshot exceeds limit')
        c.evidence = image.toString('base64')
      }
      if (c.fault && !faultObserved) {
        category = 'evidence'
        throw Error('The required HTTP 503 simulation was not triggered')
      }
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
    } catch (e) {
      failed = true
      actual = e.message.split('\n').slice(0, 4).join(' ').slice(0, 240)
      if (/Timeout|strict mode violation|locator\.selectOption/.test(actual)) category = 'locator'
    } finally {
      await page.close()
    }
    const passed = !failed && compare(c, actual)
    rows.push({
      title: c.title,
      expected: c.expected,
      actual,
      passed,
      category: passed ? 'pass' : category,
      observations,
      evidence: c.evidence,
    })
  }
} finally {
  await browser.close()
}
console.log(JSON.stringify(rows))
