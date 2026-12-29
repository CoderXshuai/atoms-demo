import { test, expect } from '@playwright/test'

test('experience code protects tasks, preserves input and stays out of reads', async ({ page }) => {
  const attempts: string[] = []
  const requests: string[] = []
  let accepted = 'sample-first'
  const id = 'a'.repeat(32)
  const project = { id, title: '测试项目', active: null, version: 0, updated: 1, runs: [], versions: [] }
  await page.context().route('**/api/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (req.method() === 'POST' && ['/api/session', '/api/projects'].includes(path)) {
      const header = req.headers().authorization
      if (path === '/api/projects') {
        attempts.push(header)
        requests.push(req.postDataJSON().request_id)
      }
      if (header !== 'Bearer ' + accepted)
        return route.fulfill({
          status: 401,
          headers: { 'WWW-Authenticate': 'Bearer realm="atoms-demo"' },
          json: { detail: '体验码无效，请重新输入。' },
        })
      return route.fulfill({ json: path === '/api/session' ? { ai: true } : { id } })
    }
    expect(req.headers().authorization).toBeUndefined()
    return route.fulfill({
      json: path === '/api/session' ? { ai: true } : path === '/api/projects' ? [] : project,
    })
  })
  await page.goto('/')
  const text = page.getByLabel('需求描述')
  const send = page.getByLabel('发送需求')
  const submit = async (value: string) => {
    await page.getByLabel('体验码', { exact: true }).fill(value)
    await page.getByRole('button', { name: '验证并继续' }).click()
  }
  await expect(text).toBeVisible()
  await expect(page.locator('.guest')).toContainText('未填写')
  await text.fill('创建阅读清单')
  await send.click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(text).toHaveValue('创建阅读清单')
  await send.click()
  expect(attempts).toEqual([])
  await submit('wrong')
  await expect(page.getByText(/体验码无效/)).toBeVisible()
  await submit(accepted)
  await expect(page).toHaveURL(/\/p\//)
  await page.goto('/')
  const guest = page.getByRole('button', { name: /访客/ })
  await expect(guest).toContainText('有效')
  await expect(guest).toContainText(accepted)
  await guest.click()
  const input = page.getByLabel('体验码', { exact: true })
  await expect(input).toHaveValue(accepted)
  await input.fill('wrong')
  await page.getByText('验证并保存').click()
  await expect(page.getByText(/体验码无效/)).toBeVisible()
  await page.keyboard.press('Escape')
  await page.reload()
  await guest.click()
  accepted = 'sample-second'
  await input.fill(accepted)
  await page.getByText('验证并保存').click()
  await expect(input).toHaveCount(0)
  const other = await page.context().newPage()
  await other.goto('/')
  await expect(other.getByLabel('需求描述')).toBeVisible()
  await other.close()
  accepted = 'sample-rotated'
  await text.fill('第二次需求')
  await send.click()
  await expect(page.getByText(/体验码无效/)).toBeVisible()
  await submit(accepted)
  await expect(page).toHaveURL(/\/p\//)
  expect(requests[1]).toBe(requests[2])
  expect(attempts).toEqual(['Bearer sample-first', 'Bearer sample-second', 'Bearer sample-rotated'])
  accepted = 'new'
  await page.reload()
  await expect(guest).toContainText('无效')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})
