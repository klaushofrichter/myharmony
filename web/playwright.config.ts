import { defineConfig, devices } from '@playwright/test';
import { BASE, PORT, SECRET } from './e2e/env';

// Requires `npm run build` first. One server for all tests (simulation mode), so tests run
// one at a time: they share the current activity.
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'line' : 'list',
  timeout: 30_000,
  use: { baseURL: BASE, trace: process.env.CI ? 'retain-on-failure' : 'off', colorScheme: 'dark' },
  projects: [
    { name: 'phone', use: { ...devices['Desktop Chrome'], viewport: { width: 390, height: 844 }, hasTouch: true } },
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } } },
  ],
  webServer: {
    command: 'bash e2e/server.sh',
    url: `${BASE}/healthz`,
    reuseExistingServer: false,
    timeout: 60_000,
    env: { E2E_PORT: String(PORT), E2E_SECRET: SECRET },
  },
});
