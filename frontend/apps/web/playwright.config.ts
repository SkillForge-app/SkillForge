import { defineConfig, devices } from "@playwright/test";

// Browser smoke tests. They run against the production build (`npm run build` first) and mock
// every /api/v1 call with page.route, so no Backend is needed. Run: npm run test:e2e
const port = Number(process.env.E2E_PORT ?? 3100);

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.e2e.ts",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: process.env.CI ? [["list"], ["github"]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    locale: "ar-EG",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npx next start -H 127.0.0.1 -p ${port}`,
    url: `http://127.0.0.1:${port}/skills/new`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    // No Backend behind the /api rewrite: every API call in a test is mocked in the browser.
    env: { API_INTERNAL_URL: "http://127.0.0.1:9", NEXT_TELEMETRY_DISABLED: "1" },
  },
});
