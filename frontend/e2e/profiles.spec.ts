import { expect, test } from "@playwright/test";
import { login } from "./fixtures/authentication";

test("switch local profiles and reconnect to the configured objective", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await login(page, "admin", "admin");
  async function openProfiles() {
    await page.getByRole("button", { name: "Account menu" }).click();
    await page.getByRole("menuitem", { name: "Microscope profiles" }).click();
  }
  await openProfiles();
  const file = page.locator('input[type="file"]');
  await file.setInputFiles({
    name: "Bench.yaml",
    mimeType: "application/yaml",
    buffer: Buffer.from(
      "newswitch_version: v1.0.2\ndevices:\n  lens:\n    type: objective\n    name: Bench objective\n    magnification: 20\n    na: 0.4\n    wd: 2\n",
    ),
  });
  const row = page.getByRole("listitem").filter({ hasText: "Bench" });
  await row.getByRole("button", { name: "Rename" }).click();
  await page.getByLabel("Profile name").fill("Bench optics");
  await page.getByRole("button", { name: "Save" }).click();
  async function activate(label: string) {
    const target = page.getByRole("listitem").filter({ hasText: label });
    await target.getByRole("button", { name: "Activate" }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Activate" })
      .click();
    await expect(target.getByText("Active", { exact: true })).toBeVisible({
      timeout: 50_000,
    });
  }
  const microscope = await page.context().newPage();
  await microscope.goto("/");
  await microscope.getByRole("button", { name: "Live", exact: true }).click();
  const stop = microscope.getByRole("button", { name: "Stop", exact: true });
  await expect(stop).toBeVisible();
  await row.getByRole("button", { name: "Activate" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Activate" }).click();
  await expect(dialog.getByRole("alert")).toContainText(
    "stop camera acquisition",
  );
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await stop.click();
  await expect(
    microscope.getByRole("button", { name: "Live", exact: true }),
  ).toBeVisible();
  await activate("Bench optics");
  await expect(
    microscope.getByRole("heading", { name: "Bench objective" }),
  ).toBeVisible({ timeout: 25_000 });
  await microscope.close();
  await expect(row.getByRole("button", { name: "Delete" })).toBeDisabled();
  await page.getByRole("link", { name: "Back to microscope" }).click();
  await expect(
    page.getByRole("heading", { name: "Bench objective" }),
  ).toBeVisible();
  await openProfiles();
  await activate("Startup configuration");
  await row.getByRole("button", { name: "Delete" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Delete" })
    .click();
  await expect(row).toHaveCount(0);
});
