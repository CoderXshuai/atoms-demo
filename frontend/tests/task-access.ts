import { test as base, expect } from '@playwright/test'

// Only seed the top-level workbench, never a generated preview or third-party page.
const test = base.extend({
  page: async ({ page, baseURL }, use) => {
    const code = process.env.DEMO_ACCESS_KEY
    if (code && baseURL) {
      await page.addInitScript(
        ({ origin, code }) => {
          if (window === top && location.origin === origin) localStorage.setItem('atoms.demoAccess', code)
        },
        { origin: new URL(baseURL).origin, code },
      )
    }
    await use(page)
  },
})

export { test, expect }
