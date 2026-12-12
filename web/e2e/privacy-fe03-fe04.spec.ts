import { expect, test, type Page } from "@playwright/test";

import { ID_LABEL, PASSWORD, shot, signOut, unique } from "./support";

const person = unique("privacyuser");

async function noHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

test("FE-03 registration and FE-04 account privacy & data-rights on desktop and mobile", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error" && !/status of 40[13489]/.test(msg.text())) {
      consoleErrors.push(msg.text());
    }
  });

  await page.setViewportSize({ width: 1280, height: 860 });

  // 1. Register a synthetic user on /register
  await page.goto("/register");
  await page.getByLabel("First name").fill("Asha");
  await page.getByLabel("Last name").fill("Patel");
  await page.getByLabel(ID_LABEL).fill(person.username);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByTestId("bot-check")).toContainText("Automated-access check complete.", {
    timeout: 20_000,
  });
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
  await noHorizontalOverflow(page);

  // 2. Sign in and open /account/privacy
  await page.getByRole("link", { name: "Go to sign in" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId("bot-check")).toContainText("Automated-access check complete.", {
    timeout: 20_000,
  });
  await page.getByLabel(ID_LABEL).fill(person.username);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/(dashboard|trusts)$/);
  await page.goto("/account/privacy");
  await expect(page.getByRole("heading", { name: "Legal notices and terms" })).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Processing purposes and consent preferences" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Data-rights and grievance requests" }),
  ).toBeVisible();
  await noHorizontalOverflow(page);
  await shot(page, "fe04-desktop-privacy");

  // 3. Submit a data-rights request, view detail, and withdraw it
  await page
    .getByLabel("Request details")
    .fill("Synthetic E2E access request for personal account data.");
  await page.getByRole("button", { name: "Submit request" }).click();
  await expect(page.getByText(/Request submitted\./)).toBeVisible();
  await expect(page.getByRole("heading", { name: /^Request / })).toBeVisible();

  await page.getByRole("button", { name: "Withdraw request" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Withdraw request" }).click();
  await expect(page.getByText("Withdrawn").first()).toBeVisible();

  // 4. Mobile viewport check (375px)
  await page.setViewportSize({ width: 375, height: 812 });
  await noHorizontalOverflow(page);
  await shot(page, "fe04-mobile-privacy");

  // 5. Unauthorized institutional privacy-requests route is denied
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto("/trusts/99999/privacy-requests");
  await expect(
    page.getByText(/You don.t have access to this|Not found|Not available/i),
  ).toBeVisible();

  await signOut(page);
  expect(consoleErrors).toEqual([]);
});
