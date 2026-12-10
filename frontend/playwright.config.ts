import { defineConfig, devices } from "@playwright/test";
// These tests restart the backend. Always own an isolated virtual stack.
const frontendPort = process.env.FRONTEND_PORT ?? "15473";
const backendPort = process.env.BACKEND_PORT ?? "18069";
const baseURL = `http://127.0.0.1:${frontendPort}`;

export default defineConfig({
  testDir: "./e2e",
  // The current E2E stack intentionally shares one disposable auth database.
  // Keep tests serial until each worker gets its own backend and database.
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  workers: 1,
  reporter: [
    ["list"],
    ["html", { outputFolder: "playwright-report", open: "never" }],
  ],
  use: {
    baseURL,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    video: "retain-on-failure",
  },
  webServer: {
    // The dedicated recipe starts the backend first, uses a disposable account DB,
    // and skips schema codegen so E2E runs cannot dirty committed generated files.
    command: "cd .. && just dev-e2e",
    url: baseURL,
    timeout: 120_000,
    env: { FRONTEND_PORT: frontendPort, BACKEND_PORT: backendPort },
    reuseExistingServer: false,
    gracefulShutdown: { signal: "SIGTERM", timeout: 20_000 },
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  outputDir: "test-results",
});
