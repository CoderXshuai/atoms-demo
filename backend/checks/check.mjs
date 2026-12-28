// Fixed verifier. Neither the expected results nor test data are embedded in the preview.
import { createRequire } from 'node:module'
import { readFileSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { spawnSync } from 'node:child_process'
import { resolve } from 'node:path'
const local = process.argv[2] === 'fixture'
const req = createRequire(local ? resolve('../frontend/package.json') : import.meta.url)
const { chromium } = req('playwright-core')
const { html, cases, channel, python } = JSON.parse(readFileSync(0, 'utf8'))
const options = { headless: true }
// A partial currency match (e.g. 800 inside 1800) is not a passing price check.
function includesExpected(actual, expected) {
  if (!/\d/.test(expected)) return actual.includes(expected)
  let index = actual.indexOf(expected)
  while (index >= 0) {
    const before = actual.slice(0, index)
    const after = actual.slice(index + expected.length)
    const left = /^\d/.test(expected) && /\d[.,]?$/.test(before)
    const right = /\d$/.test(expected) && /^[.,]?\d/.test(after)
    if (!left && !right) return true
    index = actual.indexOf(expected, index + 1)
  }
  return false
}
if (local) {
  if (channel) options.channel = channel
} else {
  // Load the AL2023 libraries included with the pinned Chromium distribution.
  process.env.VERCEL = '1'
  const binary = (await import('@sparticuz/chromium')).default
  options.executablePath = await binary.executablePath()
  options.args = ['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
}
const browser = await chromium.launch(options)
const output = []
try {
  for (const test of cases) {
    const dir = mkdtempSync(resolve(tmpdir(), 'atoms-check-'))
    const context = await browser.newContext({
      viewport: { width: test.width, height: 800 },
      serviceWorkers: 'block',
    })
    const page = await context.newPage()
    const errors = []
    page.on('pageerror', (e) => errors.push(e.message.slice(0, 200)))
    page.on('dialog', (dialog) => dialog.dismiss().catch(() => {}))
    page.setDefaultTimeout(3200)
    const result = { title: test.title, passed: false, expected: test.expected, actual: '' }
    try {
      await context.route('**/*', async (r) => {
        const url = r.request().url()
        if (url === 'https://app.test/')
          return r.fulfill({
            contentType: 'text/html; charset=utf-8',
            body: '<!doctype html><style>*{margin:0;border:0}iframe{display:block;width:100%;height:100vh}</style><iframe sandbox="allow-scripts allow-forms"></iframe>',
          })
        if (url !== 'https://app.test/api/records') return r.abort()
        const proc = spawnSync(
          python,
          [
            '-c',
            'from server import records;import sys,json;print(json.dumps(records(sys.argv[1],json.load(sys.stdin))))',
            resolve(dir, 'qa.db'),
          ],
          {
            cwd: local ? '../template' : '.',
            encoding: 'utf8',
            input: r.request().postData() || 'null',
            timeout: 5000,
          },
        )
        if (proc.status !== 0) throw Error('Isolated API check failed')
        const [status, json] = JSON.parse(proc.stdout)
        await r.fulfill({ status, json })
      })
      const reload = async () => {
        await page.goto('https://app.test/', { waitUntil: 'domcontentloaded' })
        await page.evaluate((doc) => {
          const frame = document.querySelector('iframe')
          window.addEventListener('message', async (e) => {
            if (e.source !== frame.contentWindow || e.origin !== 'null' || e.data?.type !== 'atoms:records')
              return
            const { id, write, rev } = e.data
            const req =
              write === undefined
                ? {}
                : {
                    method: 'PUT',
                    headers: { 'content-type': 'application/json' },
                    body: JSON.stringify({ rows: write, rev }),
                  }
            const res = await fetch('/api/records', req)
            frame.contentWindow.postMessage(
              { type: 'atoms:reply', id, error: !res.ok, snapshot: await res.json() },
              '*',
            )
          })
          frame.srcdoc = doc
        }, html)
        await page.frameLocator('iframe').locator('#root > *').first().waitFor({ state: 'visible' })
      }
      await reload()
      const target = (key) => page.frameLocator('iframe').locator('[data-test="' + key + '"]')
      const synced = () =>
        page.frameLocator('iframe').locator('html:not([data-sync=pending])').waitFor({ state: 'attached' })
      for (const step of test.steps) {
        if (step.action === 'click') await target(step.target).click()
        else if (step.action === 'fill') await target(step.target).fill(step.value)
        else if (step.action === 'reload') {
          await synced()
          await reload()
        } else throw Error('Unknown action')
      }
      const el = test.style
        ? page
            .frameLocator('iframe')
            .locator('[data-atom-line="' + test.style.line + '"][data-atom-col="' + test.style.col + '"]')
            .first()
        : target(test.target)
      await el.waitFor({ state: 'visible' })
      for (let n = 0; n < 12; n++) {
        result.actual = test.style
          ? await el.evaluate((el) => {
              const rgb = getComputedStyle(el).color.match(/\d+/g)
              return (
                '#' +
                rgb
                  .slice(0, 3)
                  .map((v) => Number(v).toString(16).padStart(2, '0'))
                  .join('')
              )
            })
          : (await el.innerText()).trim().slice(0, 320)
        if (includesExpected(result.actual, test.expected)) break
        await page.waitForTimeout(80)
      }
      await synced()
      const root = page.frameLocator('iframe').locator('html')
      if ((await root.getAttribute('data-sync')) === 'failed') result.actual = '数据保存失败'
      else if (await root.evaluate((el) => el.scrollWidth > el.clientWidth + 2)) {
        result.actual = '页面横向溢出'
      } else if (errors.length) result.actual = '页面运行异常 · ' + errors[0]
      else result.passed = includesExpected(result.actual, test.expected)
    } catch (e) {
      result.actual = errors.length ? '页面运行异常 · ' + errors[0] : '无法看到或操作目标控件'
    } finally {
      output.push(result)
      await context.close()
      rmSync(dir, { recursive: true, force: true })
    }
  }
} finally {
  await browser.close()
}
process.stdout.write(JSON.stringify(output))
