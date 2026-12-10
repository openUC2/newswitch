import { expect, test, type Page } from "@playwright/test";
import { login, logout } from "./fixtures/authentication";
import {
  createOperator,
  deleteUser,
  openUserManagement,
} from "./fixtures/userManagement";

const openUC2Username = "openuc2-browser-user";

async function signInAtKeycloak(page: Page) {
  await page.locator("#username").fill(openUC2Username);
  await page.locator("#password").fill("keycloak-browser-test-password");
  await page.locator("#kc-login").click();
}

test.skip(
  process.env.NEWSWITCH_E2E_KEYCLOAK !== "1",
  "Start the disposable Keycloak container with NEWSWITCH_E2E_KEYCLOAK=1",
);

test("an operator can link an openUC2 account and sign in with it", async ({
  page,
  browser,
  baseURL,
}, testInfo) => {
  const username = `e2e-link-${testInfo.workerIndex}-${testInfo.retry}`;
  const localPassword = "local-browser-test-password";

  await login(page, "admin", "admin");
  await openUserManagement(page);
  await createOperator(page, username, localPassword);

  try {
    const linkPage = await browser.newPage({ baseURL, locale: "en-US" });
    try {
      await login(linkPage, username, localPassword);
      await linkPage.getByRole("button", { name: "Account menu" }).click();
      await linkPage
        .getByRole("menuitem", { name: "Link an openUC2 account" })
        .click();
      const dialog = linkPage.getByRole("dialog", {
        name: "Link an openUC2 account",
      });
      await dialog.getByLabel("Current password").fill(localPassword);
      await dialog
        .getByRole("button", { name: "Sign in with openUC2" })
        .click();
      await signInAtKeycloak(linkPage);

      await expect(linkPage.getByText(username, { exact: true })).toBeVisible();
      await expect(
        linkPage.getByText(openUC2Username, { exact: true }),
      ).toBeVisible();
      await linkPage.getByRole("button", { name: "Confirm link" }).click();
      await expect(linkPage).toHaveURL("/");
      await logout(linkPage);
    } finally {
      await linkPage.close();
    }

    const signInPage = await browser.newPage({ baseURL, locale: "en-US" });
    try {
      await signInPage.goto("/login");
      await signInPage
        .getByRole("button", { name: "Sign in with openUC2" })
        .click();
      await signInAtKeycloak(signInPage);
      await expect(signInPage).toHaveURL("/");
      await signInPage.getByRole("button", { name: "Account menu" }).click();
      await expect(
        signInPage.getByText(`${username} · Operator`, { exact: true }),
      ).toBeVisible();
    } finally {
      await signInPage.close();
    }
  } finally {
    await deleteUser(page, username);
  }
});
