import { expect, type Page } from "@playwright/test";

export async function openUserManagement(page: Page) {
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Manage users" }).click();
  await expect(page).toHaveURL("/admin/users");
  await expect(page.getByRole("button", { name: "Add user" })).toBeVisible();
}

export async function createOperator(
  page: Page,
  username: string,
  password: string,
) {
  await page.getByRole("button", { name: "Add user" }).click();
  const dialog = page.getByRole("dialog", { name: "Add user" });
  await dialog.getByLabel("Username").fill(username);
  await dialog.getByLabel("Password").fill(password);
  await dialog.getByRole("button", { name: "Create" }).click();
  await expect(
    page.getByRole("row").filter({ hasText: username }),
  ).toBeVisible();
}

export async function deleteUser(page: Page, username: string) {
  await page.getByRole("button", { name: `Delete ${username}` }).click();
  const dialog = page.getByRole("alertdialog", {
    name: `Delete '${username}'?`,
  });
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByRole("row").filter({ hasText: username })).toHaveCount(
    0,
  );
}
