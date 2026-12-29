import { test, expect } from '@playwright/test'

test('scrolls local links inside the preview and respects cancelled clicks', async ({ page }) => {
  const pid = 'e'.repeat(32)
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/session')
      return route.fulfill({ json: { hosted: false, cloud: false, ai: true, database: 'SQLite' } })
    if (path === '/api/projects') return route.fulfill({ json: [] })
    if (path === '/api/projects/' + pid)
      return route.fulfill({
        json: {
          id: pid, title: '预览跳转', version: 1, versions: [], active: null, updated: 1,
          runs: [{
            id: pid, text: '检查跳转', ticket: pid, status: 'delivered', events: [],
            created: 1, mode: 'build', repairs: 0, base_version: 0, result: { version: 1 },
          }],
        },
      })
    if (path.endsWith('/versions/1'))
      return route.fulfill({
        json: {
          number: 1,
          files: { 'project.json': '{}' },
          html: `<html><head></head><body><main id="root">
            <a href="#target" onclick="event.preventDefault()">取消</a>
            <a href="/#target"><span>前往表单</span></a>
            <div style="height:2400px"></div><h2 id="target">登记</h2>
            <a href="#top">回页首</a></main></body></html>`,
        },
      })
    return route.fulfill({ status: 404 })
  })
  await page.goto('/p/' + pid)
  const preview = page.locator('iframe[title="应用预览"]')
  const frame = preview.contentFrame()
  await expect(preview).toHaveAttribute('sandbox', 'allow-scripts allow-forms')
  await frame.getByText('取消').click()
  await expect(frame.getByText('登记')).not.toBeInViewport()
  await frame.getByText('前往表单').click()
  await expect(frame.getByText('登记')).toBeInViewport()
  await frame.getByText('回页首').click()
  await expect(frame.getByText('前往表单')).toBeInViewport()
  await expect(page).toHaveURL('/p/' + pid)
})

test('preserves in-progress input across an SSE version commit and rejects forged selection', async ({
  page,
}) => {
  const pid = 'a'.repeat(32)
  const rid = 'b'.repeat(32)
  const now = Date.now() / 1000
  let done = false
  let signal!: () => void
  const committed = new Promise<void>((res) => {
    signal = res
  })
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/session')
      return route.fulfill({ json: { hosted: false, cloud: false, ai: true, database: 'PostgreSQL' } })
    if (path === '/api/projects') return route.fulfill({ json: [] })
    if (path === '/api/projects/' + pid)
      return route.fulfill({
        json: {
          id: pid,
          title: '版本保护',
          active: done ? null : rid,
          version: done ? 2 : 1,
          versions: [],
          updated: now,
          runs: [
            {
              id: rid,
              text: '调整标题',
              ticket: rid,
              status: done ? 'delivered' : 'testing',
              events: [],
              created: now,
              mode: 'build',
              repairs: 0,
              base_version: 1,
              result: done ? { version: 2 } : {},
            },
          ],
        },
      })
    if (path.includes('/versions/')) {
      const n = Number(path.split('/').pop())
      return route.fulfill({
        json: {
          number: n,
          html:
            '<html><head></head><body><h1>页面 ' + n + '</h1><input aria-label="收货信息"/></body></html>',
          files: { 'src/App.tsx': '<h1 />' },
        },
      })
    }
    if (path.endsWith('/events')) {
      await committed
      await route.fulfill({
        contentType: 'text/event-stream',
        body: 'data: {"status":"delivered","events":[{"seq":1}]}\n\n',
      })
      return
    }
    return route.fulfill({ status: 404 })
  })
  await page.goto('/p/' + pid)
  const frame = page.frameLocator('iframe[title="应用预览"]')
  const field = frame.getByLabel('收货信息')
  await expect(field).toBeVisible()
  await page.getByRole('button', { name: '点选修改' }).click()
  await page.evaluate(() =>
    window.postMessage(
      { type: 'atoms:target', target: 'fake', tag: 'h1', line: 1, label: '伪造的目标' },
      '*',
    ),
  )
  await expect(page.getByText('伪造的目标')).toHaveCount(0)
  await page.keyboard.press('Escape')
  await field.pressSequentially('Keep this')
  await expect(field).toHaveValue('Keep this')
  done = true
  signal()
  await expect(page.getByText('保留 V1', { exact: true })).toBeVisible()
  await expect(field).toHaveValue('Keep this')
  await page.getByRole('button', { name: '切换到 V2' }).click()
  await expect(frame.getByText('页面 2')).toBeVisible()
  await expect(field).toHaveValue('')
})
