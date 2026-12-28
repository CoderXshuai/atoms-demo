import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: 'tests',
  timeout: 120000,
  reporter: 'list',
  use: {
    baseURL: process.env.TEST_URL || 'http://127.0.0.1:5173',
    channel: process.env.BROWSER_CHANNEL || 'msedge',
    viewport: { width: 1360, height: 870 },
  },
})
