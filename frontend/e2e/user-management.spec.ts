import { expect, test, type TestInfo } from "@playwright/test";
import { expectLoginRejected, login, logout } from "./fixtures/authentication";
import {
  createOperator,
  deleteUser,
  openUserManagement,
} from "./fixtures/userManagement";

const ADMIN_USERNAME = "admin";
const ADMIN_PASSWORD = "admin";

function uniqueUsername(prefix: string, testInfo: TestInfo) {
  return `${prefix}-${testInfo.workerIndex}-${testInfo.retry}-${Date.now()}`;
}

test("admin can create and delete an operator", async ({ page }, testInfo) => {
  const username = uniqueUsername("e2e-created", testInfo);
  const password = "operator-test-password";

  await login(page, ADMIN_USERNAME, ADMIN_PASSWORD);
  await openUserManagement(page);
  await createOperator(page, username, password);
  await deleteUser(page, username);

  await logout(page);
  await expectLoginRejected(page, username, password);
});

test("operator can change their own password", async ({ page }, testInfo) => {
  const username = uniqueUsername("e2e-password", testInfo);
  const oldPassword = "old-test-password";
  const newPassword = "new-test-password";

  await login(page, ADMIN_USERNAME, ADMIN_PASSWORD);
  await openUserManagement(page);
  await createOperator(page, username, oldPassword);
  await logout(page);

  await login(page, username, oldPassword);
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Change password" }).click();

  const dialog = page.getByRole("dialog", { name: "Change password" });
  await dialog.getByLabel("Current password").fill(oldPassword);
  await dialog.getByLabel("New password", { exact: true }).fill(newPassword);
  await dialog.getByLabel("Confirm new password").fill(newPassword);
  await dialog.getByRole("button", { name: "Change password" }).click();

  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Account menu" }),
  ).toBeVisible();
  await logout(page);

  await expectLoginRejected(page, username, oldPassword);
  await login(page, username, newPassword);
  await logout(page);

  await login(page, ADMIN_USERNAME, ADMIN_PASSWORD);
  await openUserManagement(page);
  await deleteUser(page, username);
});

test("the last admin cannot be demoted, disabled, or deleted", async ({
  page,
}) => {
  await login(page, ADMIN_USERNAME, ADMIN_PASSWORD);
  await openUserManagement(page);

  const adminRow = page.getByRole("row").filter({ hasText: ADMIN_USERNAME });
  const roleSelect = adminRow.getByRole("combobox");
  const enabledSwitch = adminRow.getByRole("switch");

  await expect(roleSelect).toHaveText("Administrator");
  await roleSelect.click();
  await page.getByRole("option", { name: "Operator", exact: true }).click();
  await expect(
    page.getByText("Cannot remove the last admin").last(),
  ).toBeVisible();
  await expect(roleSelect).toHaveText("Administrator");

  await expect(enabledSwitch).toBeChecked();
  await enabledSwitch.click();
  await expect(
    page.getByText("Cannot remove the last admin").last(),
  ).toBeVisible();
  await expect(enabledSwitch).toBeChecked();

  await expect(
    adminRow.getByRole("button", { name: `Delete ${ADMIN_USERNAME}` }),
  ).toBeDisabled();
});
