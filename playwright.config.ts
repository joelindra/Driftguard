import { defineConfig, devices } from '@playwright/test';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';

const localPython = resolve(
  process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python',
);
const python = existsSync(localPython) ? localPython : 'python';

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 40_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [
    ['list'],
    ['html', { open: 'never' }],
    ['json', { outputFile: 'artifacts/e2e-results.json' }],
  ],
  use: {
    baseURL: 'http://127.0.0.1:8011',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 1000 } },
    },
  ],
  webServer: {
    command: `"${python}" -m backend`,
    url: 'http://127.0.0.1:8011/api/health',
    reuseExistingServer: false,
    timeout: 30_000,
    env: {
      PORT: '8011',
      DRIFTGUARD_HOST: '127.0.0.1',
      DRIFTGUARD_DB: 'artifacts/e2e.sqlite3',
      DRIFTGUARD_STEP_SECONDS: '0.08',
      DRIFTGUARD_ENV: 'development',
      DRIFTGUARD_API_TOKEN: '',
      DRIFTGUARD_ACCOUNTS: '{}',
      DRIFTGUARD_WORKER: 'embedded',
      DRIFTGUARD_INBOX: '',
      DRIFTGUARD_LLAMA_URL: '',
      OPENAI_API_KEY: '',
    },
  },
});
