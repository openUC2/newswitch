import { expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { login } from "./fixtures/authentication";

test.skip(
  process.env.NEWSWITCH_E2E_KEYCLOAK !== "1",
  "Requires disposable Keycloak",
);
test("download, activate and use a personal profile after the account service goes offline", async ({
  page,
  request,
}) => {
  test.setTimeout(150_000);
  page.setDefaultTimeout(15_000);
  const base = "http://127.0.0.1:18195";
  const dir = await mkdtemp(join(tmpdir(), "newswitch-account-profiles-"));
  const python = fileURLToPath(
    new URL("../../backend/.venv/bin/python", import.meta.url),
  );
  const service = spawn(
    python,
    [
      "-m",
      "uvicorn",
      "newswitch.profile_service:from_env",
      "--factory",
      "--host",
      "127.0.0.1",
      "--port",
      "18195",
    ],
    {
      cwd: dir,
      env: {
        ...process.env,
        PROFILE_OIDC_ISSUER: "http://127.0.0.1:8189/realms/newswitch-e2e",
        PROFILE_DATABASE: join(dir, "profiles.db"),
      },
      stdio: "inherit",
    },
  );
  const exited = once(service, "exit");
  const stop = async () => {
    service.kill("SIGTERM");
    await exited;
  };
  const upload = {
    name: "Online bench.yaml",
    mimeType: "application/yaml",
    buffer: Buffer.from(
      "newswitch_version: v1.0.2\ndevices:\n  lens: {type: objective, name: Online bench lens, magnification: 20, na: 0.4, wd: 2}\n",
    ),
  };
  async function providerLogin() {
    await page.locator("#password").waitFor();
    const username = page.locator("#username");
    if ((await username.isVisible()) && (await username.isEditable()))
      await username.fill("profile-owner");
    await page.locator("#password").fill("keycloak-browser-test-password");
    await page.locator("#kc-login").click();
  }
  try {
    await expect
      .poll(async () =>
        (await request.get(base + "/health").catch(() => null))?.status(),
      )
      .toBe(200);
    expect(service.exitCode).toBeNull();
    await login(page, "admin", "admin");
    await page.getByRole("button", { name: "Account menu" }).click();
    await page
      .getByRole("menuitem", { name: "Link an openUC2 account" })
      .click();
    await page.getByLabel("Current password").fill("admin");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Sign in with openUC2" })
      .click();
    await providerLogin();
    await page.getByRole("button", { name: "Confirm link" }).click();
    await expect(page).toHaveURL("/");
    await page.goto("/admin/profiles");
    await page
      .getByRole("button", { name: "Connect to online profiles" })
      .click();
    await providerLogin();
    await page.getByLabel("Upload YAML to account").setInputFiles(upload);
    const online = page
      .getByRole("listitem")
      .filter({ has: page.getByRole("button", { name: "Save and activate" }) });
    await online.getByRole("button", { name: "View YAML" }).click();
    await expect(page.getByRole("dialog").locator("code")).toContainText(
      "name: Online bench lens",
    );
    await page.keyboard.press("Escape");
    await online.getByRole("button", { name: "Rename" }).click();
    await page.getByLabel("Profile name").fill("Account optics");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Save", exact: true })
      .click();
    await expect(online).toContainText("Account optics");
    await online
      .getByRole("button", { name: "Save on this microscope" })
      .click();
    const local = page
      .getByRole("listitem")
      .filter({ hasText: "Account optics" })
      .filter({
        hasNot: page.getByRole("button", { name: "Save and activate" }),
      });
    await expect(
      local.getByRole("button", { name: "Activate", exact: true }),
    ).toBeVisible();
    await online.getByRole("button", { name: "Save and activate" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Activate", exact: true })
      .click();
    await expect(local.getByText("Active", { exact: true })).toBeVisible({
      timeout: 45_000,
    });
    await online.getByRole("button", { name: "Delete" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Delete" })
      .click();
    await expect(online).toHaveCount(0);
    await stop();
    await page.getByRole("button", { name: "Refresh" }).click();
    await expect(
      page.getByText("Online profiles are unavailable."),
    ).toBeVisible();
    await local.getByRole("button", { name: "View YAML" }).click();
    await expect(page.getByRole("dialog").locator("code")).toContainText(
      "name: Online bench lens",
    );
    await page.keyboard.press("Escape");
    const startup = page
      .getByRole("listitem")
      .filter({ hasText: "Startup configuration" });
    await startup.getByRole("button", { name: "View YAML" }).click();
    const startupYaml = page.getByRole("dialog").locator("code");
    await expect(startupYaml).toContainText("devices:");
    await expect(startupYaml).not.toContainText("Online bench lens");
    await page.keyboard.press("Escape");
    async function activate(row: typeof local) {
      await row.getByRole("button", { name: "Activate", exact: true }).click();
      await page
        .getByRole("dialog")
        .getByRole("button", { name: "Activate", exact: true })
        .click();
      await expect(row.getByText("Active", { exact: true })).toBeVisible({
        timeout: 45_000,
      });
    }
    await activate(startup);
    await activate(local);
    await page.getByRole("link", { name: "Back to microscope" }).click();
    await expect(
      page.getByRole("heading", { name: "Online bench lens" }),
    ).toBeVisible();
    await page.goto("/admin/profiles");
    await activate(startup);
  } finally {
    await stop();
    await rm(dir, { recursive: true, force: true });
  }
});
