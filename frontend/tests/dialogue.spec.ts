import { test, expect } from '@playwright/test'

test('conversation, persistent bookshelf, scoped element edit, rules, restore and export', async ({
  page,
}, info) => {
  test.setTimeout(1200000)
  test.skip(!process.env.ATOMS_DIALOG, 'Opt in to live model and sandbox calls')
  const origin = process.env.TEST_URL || 'http://127.0.0.1:5173'
  const project = process.env.ATOMS_PROJECT
  if (project && process.env.ATOMS_SLICE) {
    await page
      .context()
      .addCookies([{ name: 'atoms_session', value: process.env.ATOMS_SLICE, url: origin }])
    await page.goto('/p/' + project)
  } else {
    await page.goto('/')
    await page
      .getByPlaceholder(/描述你的想法/)
      .fill(
        '做一个叫「拾页书架」的中文个人阅读清单，浅米色纸张配墨绿色，细致耐看，适配手机。单用户免登录，初始为空。用 React、FastAPI 和 PostgreSQL。输入书名，点添加，列表显示书名。可切换已读/未读、删除，刷新后保留进度。顶部固定标题“拾页书架”，不随列表变化。不要演示数据。',
      )
    await page.getByRole('button', { name: '发送需求' }).click()
    await page.waitForURL(/\/p\//)
  }
  const base = '/api/projects/' + new URL(page.url()).pathname.split('/').at(-1)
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
        { timeout: 720000, intervals: [1200, 3000, 5500] },
      )
      .toBe(v)
    await expect(page.getByText('已验收 V' + v)).toBeVisible({ timeout: 50000 })
  }
  const firstVersion = Number(process.env.ATOMS_FROM || 1)
  await waitVersion(firstVersion)
  const app = page.frameLocator('iframe[title="应用预览"]')
  const title = app.getByRole('heading', { name: '拾页书架', exact: true }).first()
  const book = '地球的故事'
  const see = async (s: string) =>
    await expect(app.getByText(s, { exact: true }).first()).toBeVisible({ timeout: 120000 })
  await expect(title).toBeVisible({ timeout: 90000 })
  await app.getByRole('textbox').first().fill(book)
  await app.getByRole('button', { name: '添加', exact: true }).click()
  await see(book)
  await app
    .getByRole('button', { name: /标为已读|设为已读/ })
    .first()
    .click()
  await see('已读')
  await page.reload()
  await see(book)
  await see('已读')
  await page.screenshot({ path: info.outputPath('library.png') })
  const version = async (n: number) => (await page.request.get(base + '/versions/' + n)).json()
  const initial = await version(firstVersion)
  await page.getByTitle('项目规则').click()
  const rule = '保留中文书名与阅读状态。'
  const rules = page.locator('textarea.rules')
  await rules.fill((await rules.inputValue()) + '\n' + rule)
  await page.getByRole('button', { name: '应用到下一轮' }).click()
  await page.getByRole('button', { name: '点选修改' }).click()
  await title.click()
  await page.getByRole('button', { name: '写入需求' }).click()
  const operation = page.waitForResponse(
    (r) => r.url().endsWith('/operations') && r.request().method() === 'POST',
    { timeout: 65000 },
  )
  await page.getByRole('button', { name: '发送需求' }).click()
  expect((await operation).ok()).toBeTruthy()
  await waitVersion(firstVersion + 1)
  await expect(title).toHaveCSS('color', 'rgb(96, 86, 235)', { timeout: 60000 })
  await see('已读')
  const selected = await version(firstVersion + 1)
  expect(selected.files['AGENTS.md']).toContain(rule)
  expect(
    (await state()).runs
      .at(-1)
      .result.reports.at(-1)
      .checks.every((check: { passed: boolean }) => check.passed),
  ).toBeTruthy()
  await page.screenshot({ path: info.outputPath('library-edit.png') })
  await page.getByTitle('版本历史').click()
  const restore = page.waitForResponse(
    (r) => r.url().endsWith('/operations') && r.request().method() === 'POST',
  )
  await page.getByRole('button', { name: '恢复', exact: true }).first().click()
  expect((await restore).ok()).toBeTruthy()
  await waitVersion(firstVersion + 2)
  await see(book)
  await see('已读')
  expect((await version(firstVersion + 2)).files).toEqual(initial.files)
  const download = page.waitForEvent('download')
  await page.getByTitle('下载源码').click()
  const archive = await download
  await archive.saveAs(info.outputPath('Bookshelf.zip'))
  expect(await archive.failure()).toBeNull()
  await app.getByRole('button', { name: '删除', exact: true }).first().click()
  await expect(app.getByText(book, { exact: true })).toHaveCount(0, { timeout: 120000 })
  await page.reload()
  await expect(title).toBeVisible({ timeout: 50000 })
  await expect(app.getByText(book, { exact: true })).toHaveCount(0)
})
