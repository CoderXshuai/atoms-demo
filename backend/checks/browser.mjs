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
function compare(c, actual) {
  if (!c.contains) return actual === c.expected
  const text = actual.replace(/\s+/g, ''),
    wanted = c.expected.replace(/\s+/g, '')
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
        return url.pathname.startsWith('/api/') ? route.continue() : route.abort()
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
      for (const s of c.steps || []) {
        const el = find(s.target)
        if (s.action === 'reload') await page.reload()
        else if (s.action === 'click') await el.click()
        else if (s.action === 'fill') await el.fill(s.value)
        else if (s.action === 'select') {
          await el.waitFor({ state: 'visible' })
          const byValue = await el.evaluate(
            (node, value) => Array.from(node.options).some((option) => option.value === value),
            s.value,
          )
          await el.selectOption(byValue ? s.value : { label: s.value })
        } else if (s.action === 'wait') await el.filter({ hasText: s.value }).first().waitFor()
        else throw Error('Unsupported action')
      }
      const targets = c.selector ? page.locator(c.selector).first() : find(c.target)
      // A text assertion can refer to one row in a repeated list. Keep actions
      // and property checks strict, and never concatenate text across rows.
      const anyRow = c.contains && !c.property && !c.selector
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
          : (await el.innerText()).trim()
        if (compare(c, actual)) break
        await page.waitForTimeout(100)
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
      if (/Timeout|strict mode violation/.test(actual)) category = 'locator'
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
      evidence: c.evidence,
    })
  }
} finally {
  await browser.close()
}
console.log(JSON.stringify(rows))
