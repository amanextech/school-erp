/** AUTH-CLOSURE-003 mobile viewport (Pixel 7 emulation on Edge): layout and core journeys. */
import { expect, test, type Page } from "@playwright/test";

import { ID_LABEL, PASSWORD, shot, signIn, signInRequired, signOut, unique } from "./support";

const person = unique("mobileuser");

async function noHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

test("mobile: register, sign in, account pages and sign out without horizontal overflow", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByLabel(ID_LABEL)).toBeVisible();
  // BRAND-001: full logo above the form, compact identity in the bar, on a phone.
  await expect(page.getByRole("img", { name: "VEENAKSHARA — वीणाक्षर" })).toBeVisible();
  await expect(page.getByTestId("brand-identity")).toHaveText("VEENAKSHARA");
  await noHorizontalOverflow(page);
  await shot(page, "30-mobile-login");

  await page.goto("/register");
  await noHorizontalOverflow(page);
  await page.getByLabel("First name").fill("Neha");
  await page.getByLabel("Last name").fill("Kulkarni");
  await page.getByLabel(ID_LABEL).fill(person.username);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
  await noHorizontalOverflow(page);

  await signIn(page, person.username, PASSWORD);
  await expect(page).toHaveURL(/\/trusts$/);
  await noHorizontalOverflow(page);
  await shot(page, "31-mobile-trusts");
  for (const route of ["/account", "/account/contacts", "/account/security", "/account/sessions"]) {
    await page.goto(route);
    await expect(page).toHaveURL(new RegExp(`${route}$`));
    await noHorizontalOverflow(page);
  }
  await shot(page, "32-mobile-sessions");
  await signOut(page);
  await page.goto("/account");
  await signInRequired(page);
});
