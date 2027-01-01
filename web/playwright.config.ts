import { defineConfig } from '@playwright/test';

// tests/support/browser_stack.py reads CALCIFY_BROWSER_PORT too.
const baseURL = `http://127.0.0.1:${process.env.CALCIFY_BROWSER_PORT ?? '8100'}`;

export default defineConfig({
  testDir: './browser-tests',
  forbidOnly: !!process.env.CI,
  // The tests share one household, and some change it.
  workers: 1,
  use: {
    baseURL,
    trace: 'retain-on-failure',
    // The iPhone size that every screen is checked at.
    viewport: { width: 393, height: 852 },
  },
  webServer: {
    command: 'npm run serve:browser',
    url: baseURL,
    reuseExistingServer: !process.env.CI && process.env.CALCIFY_BROWSER_REUSE === '1',
    // SIGINT lets the stack stop its servers and remove its files. The default is to kill it.
    gracefulShutdown: { signal: 'SIGINT', timeout: 10_000 },
  },
});
