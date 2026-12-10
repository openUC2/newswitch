import { defineConfig, devices } from "@playwright/test";
// These tests restart the backend. Always own an isolated virtual stack.
const frontendPort = process.env.FRONTEND_PORT ?? "15473";
const backendPort = process.env.BACKEND_PORT ?? "18069";
const baseURL = `http://127.0.0.1:${frontendPort}`;
const useKeycloak = process.env.NEWSWITCH_E2E_KEYCLOAK === "1";
const keycloakOrigin = "http://127.0.0.1:8189";
const issuer = `${keycloakOrigin}/realms/newswitch-e2e`;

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
    locale: "en-US",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    video: "retain-on-failure",
  },
  webServer: [
    ...(useKeycloak
      ? [
          {
            name: "Keycloak",
            command: [
              "exec docker run --rm --publish 127.0.0.1:8189:8080",
              "--env KC_HOSTNAME --env NEWSWITCH_E2E_ORIGIN",
              '--mount "type=bind,source=$PWD/e2e/fixtures/newswitch-e2e-realm.json,target=/opt/keycloak/data/import/newswitch-e2e-realm.json,readonly"',
              "quay.io/keycloak/keycloak:26.8.2 start-dev --import-realm",
            ].join(" "),
            env: {
              KC_HOSTNAME: keycloakOrigin,
              NEWSWITCH_E2E_ORIGIN: baseURL,
            },
            url: `${issuer}/.well-known/openid-configuration`,
            timeout: 180_000,
            reuseExistingServer: false,
            gracefulShutdown: { signal: "SIGTERM" as const, timeout: 15_000 },
          },
        ]
      : []),
    {
      name: "Newswitch",
      command: "cd .. && just dev-e2e",
      env: {
        FRONTEND_PORT: frontendPort,
        BACKEND_PORT: backendPort,
        NEWSWITCH_OIDC_ISSUER: useKeycloak ? issuer : "",
        NEWSWITCH_PROFILE_SERVICE_URL: useKeycloak
          ? "http://127.0.0.1:18195"
          : "",
        NEWSWITCH_OIDC_CLIENT_ID: "newswitch-e2e",
        NEWSWITCH_OIDC_REDIRECT_URI: useKeycloak
          ? `${baseURL}/login/keycloak/callback`
          : "",
      },
      url: baseURL,
      timeout: 120_000,
      reuseExistingServer: false,
      gracefulShutdown: { signal: "SIGTERM", timeout: 20_000 },
    },
  ],
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  outputDir: "test-results",
});
