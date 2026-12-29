import { expect, test } from '@playwright/test'
import type { Run } from '../src/api'

test('waiting keeps the real stage and the next update clears its reminder', async ({ page }) => {
  const pid = 'f'.repeat(32)
  const now = Date.now()
  await page.clock.install({ time: now })
  const run: Run = {
    id: 'd'.repeat(32),
    ticket: 'task',
    mode: 'build',
    base_version: 0,
    repairs: 0,
    text: '搭建展览网站。包含展期和地点。',
    status: 'queued',
    created: now / 1000,
    events: [{ seq: 1, actor: 'system', kind: 'accepted', message: '已领取', created: now / 1000 }],
    result: {},
  }
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/session')
      return route.fulfill({ json: { hosted: false, cloud: false, ai: true, database: 'PostgreSQL' } })
    if (path === '/api/projects') return route.fulfill({ json: [] })
    if (path === '/api/projects/' + pid)
      return route.fulfill({
        json: { id: pid, title: '展览', version: 0, versions: [], active: run.id, runs: [run] },
      })
    return route.fulfill({ status: 204 })
  })
  await page.goto('/p/' + pid)
  const note = page.locator('.task-note')
  await expect(note).toContainText('正在排队')
  await expect(note.locator('.task-wait')).toHaveCount(0)
  await page.clock.fastForward(21000)
  await expect(note).toContainText('还在排队')
  await expect(note.locator('[aria-current]')).toHaveCount(0)

  // The fallback poll receives a real change of stage. The clock cannot cause one.
  run.status = 'planning'
  run.result.routing = {
    intent: 'create',
    parts: [{ text: '搭建展览网站。' }, { text: '包含展期和地点。' }, { text: '未要求的功能' }],
  }
  run.events.push({
    seq: 2,
    actor: 'Leader',
    kind: 'planning',
    message: 'React / FastAPI',
    created: now / 1000 + 21,
  })
  await page.clock.fastForward(16000)
  await expect(note).toContainText('2 个要点')
  await expect(note).toContainText('包含展期和地点')
  await expect(note).not.toContainText(/未要求的功能|React|FastAPI|已领取/)
  await expect(note.locator('.task-wait')).toHaveCount(0)
  await page.clock.fastForward(6000)
  await expect(note).toContainText('这一步还没有新的结果')
  await expect(note.locator('[aria-current]')).toHaveText('确认需求')
})
