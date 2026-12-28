import { test, expect } from '@playwright/test'
import { randomUUID } from 'node:crypto'
test('full-stack order, data isolation, revision and recovery', async ({ page, request }, info) => {
  test.setTimeout(1000 * 1200)
  test.skip(!process.env.ATOMS_STORE, 'Requires explicit Linux sandbox execution')
  const failures: string[] = []
  page.on('pageerror', (err) => failures.push(err.message))
  const origin = process.env.TEST_URL || 'http://127.0.0.1:5173'
  const project = process.env.ATOMS_PROJECT
  if (project && process.env.ATOMS_SLICE) {
    await page
      .context()
      .addCookies([{ name: 'atoms_session', value: process.env.ATOMS_SLICE, url: origin }])
    await page.goto('/p/' + project)
  } else {
    await page.goto('/')
    await page.getByText('运行商品订单示例', { exact: true }).click()
    await page.waitForURL(/\/p\//)
  }
  const id = new URL(page.url()).pathname.split('/').at(-1)
  const base = '/api/projects/' + id
  expect([401, 404]).toContain((await request.get(base)).status())
  const state = async () => await (await page.request.get(base)).json()
  const waitVersion = async (v: number) => {
    await expect
      .poll(
        async () => {
          const p = await state()
          if (!p.active && p.version < v)
            throw Error('Stopped at ' + p.runs.at(-1).status + ' ' + p.runs.at(-1).events.at(-1).message)
          return p.version
        },
        { timeout: 580000, intervals: [1600, 2500, 4000] },
      )
      .toBe(v)
    await expect(page.getByText('已验收 V' + v)).toBeVisible({ timeout: 50000 })
  }
  await waitVersion(1)
  await page.reload()
  const iframe = page.frameLocator('iframe[title="应用预览"]')
  const field = (n: string) => iframe.locator('[data-test="' + n + '"]')
  const wait = async (n: string, s: string) => await expect(field(n)).toContainText(s, { timeout: 125000 })
  const click = async (n: string) => await field(n).click({ timeout: 125000 })
  const fill = async (n: string, s: string) => await field(n).fill(s, { timeout: 45000 })
  const password = randomUUID()
  async function sign(name: string) {
    await fill('name', name)
    await fill('password', password)
    await click('enter')
    await wait('role', name === 'manager' ? '管理员' : '客户')
  }
  await wait('gate', '创建管理员账号')
  await page.screenshot({ path: info.outputPath('onboard.png') })
  await sign('manager')
  await click('new')
  await fill('title', '青釉咖啡杯')
  await fill('sku', 'TEA-1')
  await fill('price', '39.95')
  await fill('initial', '12')
  await click('save')
  await wait('stock-0', '库存 12')
  await page.screenshot({ path: info.outputPath('inventory.png') })
  await click('logout')
  await wait('gate', '登录工作台')
  await click('switch')
  await sign('buyer')
  await click('plus-0')
  await click('plus-0')
  await click('checkout')
  await wait('status-0', '已下单')
  await expect(field('orders')).toContainText('79.90')
  await page.screenshot({ path: info.outputPath('checkout.png') })
  await click('cancel-0')
  await wait('status-0', '已取消')
  await click('tab-0')
  await wait('stock-0', '库存 12')
  await click('logout')
  await wait('gate', '登录工作台')
  if (!process.env.ATOMS_SKIP_EDIT) {
    await page.getByRole('button', { name: '点选修改' }).click()
    await field('gate').click()
    await page.getByRole('button', { name: '写入需求' }).click()
    const edit = page.waitForResponse(
      (r) => r.url().endsWith('/operations') && r.request().method() === 'POST',
      { timeout: 65000 },
    )
    await page.getByRole('button', { name: '发送需求' }).click()
    expect((await edit).ok()).toBeTruthy()
    await waitVersion(2)
    await wait('gate', '登录工作台')
    await expect(field('gate')).toHaveCSS('color', 'rgb(96, 86, 235)')
    await page.getByTitle('版本历史').click()
    const restore = page.waitForResponse(
      (r) => r.url().endsWith('/operations') && r.request().method() === 'POST',
      { timeout: 65000 },
    )
    await page.getByRole('button', { name: '恢复', exact: true }).first().click()
    expect((await restore).ok()).toBeTruthy()
    await waitVersion(3)
    await wait('gate', '登录工作台')
    await expect(field('gate')).not.toHaveCSS('color', 'rgb(96, 86, 235)')
  }
  await sign('manager')
  await wait('stock-0', '库存 12')
  await click('tab-1')
  await wait('status-0', '已取消')
  await click('tab-2')
  await wait('total', '0.00')
  await page.screenshot({ path: info.outputPath('sales.png') })
  const p = await state()
  expect((await page.request.get(base + '/versions/' + p.version + '?download=true')).ok()).toBeTruthy()
  expect(p.usage.writes).toBeGreaterThanOrEqual(6)
  expect(failures).toEqual([])
})
