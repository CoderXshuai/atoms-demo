import { test, expect } from '@playwright/test'

test('photography quote C1–C6 and history use the real browser preview', async ({
  page,
  baseURL,
  context,
}, info) => {
  const id = process.env.ATOMS_QUOTE_PROJECT
  const cookie = process.env.ATOMS_QUOTE_SESSION
  test.skip(!id || !cookie || !baseURL, 'Requires an isolated two-version quote fixture')
  await context.addCookies([
    {
      name: 'atoms_session',
      value: cookie!,
      url: baseURL!,
      httpOnly: true,
      secure: true,
      sameSite: 'Strict',
    },
  ])
  await page.goto('/p/' + id)
  const frame = page.frameLocator('iframe')
  const el = (key: string) => frame.locator('[data-test="' + key + '"]')
  const total = el('quote-total')
  await expect(page.getByText('已验收 V2')).toBeVisible({ timeout: 24000 })
  await el('retouch-count').fill('4')
  await expect(total).toHaveText('1000 元')
  await el('rush-toggle').click()
  await expect(total).toHaveText('1200 元')
  await el('reset-quote').click()
  await expect(total).toHaveText('800 元')
  await el('retouch-count').fill('4')
  await el('member-toggle').click()
  await expect(total).toHaveText('980 元')
  await el('rush-toggle').click()
  await expect(total).toHaveText('1180 元')
  await page.screenshot({ path: info.outputPath('quote.png') })
  await el('reset-quote').click()
  await expect(total).toHaveText('800 元')
  await el('retouch-count').fill('4')
  await expect(total).toHaveText('1000 元')
  await page.getByRole('button', { name: '代码', exact: true }).click()
  await page.getByRole('button', { name: '对比上一版' }).click()
  await expect(page.locator('.monaco-diff-editor')).toBeVisible({ timeout: 20000 })
  await page.getByTitle('版本历史').click()
  await page.getByRole('button', { name: /V1 · / }).click()
  await expect(el('retouch-count')).toBeVisible({ timeout: 10000 })
  await expect(el('member-toggle')).toHaveCount(0)
})
