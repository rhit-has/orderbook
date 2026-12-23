import { existsSync } from 'node:fs'
import { defineConfig } from '@playwright/test'

const windows = process.platform === 'win32'
const local = windows ? '..\\.venv\\Scripts\\python.exe' : '../.venv/bin/python'
const python = existsSync(local) ? local : 'python'
const baseURL = 'http://127.0.0.1:8173'

export default defineConfig({
  testDir: './tests',
  timeout: 45000,
  expect: { timeout: 10000 },
  workers: 1, // The server intentionally shares its book across browser sessions.
  reporter: 'list',
  use: {
    baseURL,
    channel: windows && existsSync('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe') ? 'chrome' : undefined,
    viewport: { width: 1440, height: 960 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: {
    command: python+' -m uvicorn api.main:app --app-dir .. --port 8173 --no-access-log',
    url: baseURL+'/api/health',
    timeout: 60000,
    reuseExistingServer: false,
  },
})
