import { test, expect } from '@playwright/test'

// Optional integration against an isolated synthetic project created by the smoke test.
test('real generated task list persists adds, edits and deletes across navigation', async ({
  page,
  baseURL,
  context,
}, info) => {
  const id = process.env.ATOMS_SMOKE_PROJECT
  const cookie = process.env.ATOMS_SMOKE_SESSION
  test.skip(!id || !cookie || !baseURL, 'Requires an isolated test-only project')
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
  const app = page.frameLocator('iframe')
  const el = (key: string) => app.locator('[data-test="' + key + '"]')
  const commit = async () => {
    await expect(app.locator('html')).toHaveAttribute('data-sync', 'saved', { timeout: 14000 })
    await page.reload()
  }
  await expect(el('task-input'))
    .toBeVisible({ timeout: 18000 })
    .catch(async (e) => {
      await page.screenshot({ path: info.outputPath('before.png') })
      throw e
    })
  await el('task-input').fill('核对今日清单')
  await el('add-task').click()
  await commit()
  await expect(el('task-name')).toHaveText('核对今日清单')
  await el('toggle-status').click()
  await commit()
  await expect(el('toggle-status')).toContainText('已完成')
  await page.screenshot({ path: info.outputPath('list.png') })
  await el('delete-task').click()
  await commit()
  await expect(el('empty-state')).toContainText('暂无任务')
})
