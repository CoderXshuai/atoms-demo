import { test, expect } from '@playwright/test'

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
