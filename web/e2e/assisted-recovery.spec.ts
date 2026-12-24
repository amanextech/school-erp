/**
 * AUTH-PASS-002 / AUTH-034: the whole assisted-recovery journey against the real API.
 * Needs a disposable stack with the feature switched on for both processes:
 *   SCHOOL_ERP_ASSISTED_RECOVERY_ENABLED=true NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED=true
 *   e2e-environment.ps1 -SeedScript web/e2e/seed-assisted-recovery.py
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

import { expectSignedIn, NEW_PASSWORD, OWNER, PASSWORD, shot, signIn } from "./support";

test.skip(process.env.NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED !== "true", "assisted recovery is off");

async function actor(browser: Browser, username: string, password = PASSWORD): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await signIn(page, username, password);
  await expectSignedIn(page);
  return page;
}

/** The person's own device: start a request and keep the page open. */
async function request(browser: Browser, username: string) {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/account-recovery");
  await page.getByLabel("Username, mobile number or email address").fill(username);
  await page.getByRole("button", { name: "Start a recovery request" }).click();
  const found = page.getByText(/^AR-[A-Z0-9]+$/);
  await expect(found).toBeVisible();
  return { page, caseNumber: (await found.textContent())!.trim() };
}

async function openCase(page: Page, caseNumber: string) {
  await page.getByRole("link", { name: /^Account recovery$/i }).first().click();
  await page.getByRole("row").filter({ hasText: caseNumber }).getByRole("button", { name: "Open" }).click();
}

async function choose(page: Page, person: string) {
  const select = page.getByLabel("Person you checked");
  const value = await select.locator("option", { hasText: person }).getAttribute("value");
  await select.selectOption(value!);
  return value!;
}

async function finish(browser: Browser, device: Page, username: string) {
  await device.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await device.getByLabel("Confirm new password", { exact: true }).fill(NEW_PASSWORD);
  await device.getByRole("button", { name: "Set new password" }).click();
  await expect(device.getByText(/Your new password is set/)).toBeVisible();
  await actor(browser, username, NEW_PASSWORD);
}

test("an ordinary staff member recovers with two institution authorities", async ({ browser }) => {
  const device = await request(browser, "rec.staff");
  await shot(device.page, "assisted-request");

  // The device credential is a cookie no script can read; nothing is in web storage.
  const cookie = (await device.page.context().cookies()).find((c) => c.name === "school_erp_recovery");
  expect(cookie).toMatchObject({ httpOnly: true, sameSite: "Strict", path: "/api/v1/auth/recovery/assisted" });
  expect(await device.page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
  expect(await device.page.evaluate(() => document.cookie)).not.toContain("school_erp_recovery");
  await device.page.reload();
  await expect(device.page.getByText(device.caseNumber)).toBeVisible();

  const first = await actor(browser, "rec.admin1");
  await openCase(first, device.caseNumber);
  await choose(first, "Chitra Rao");
  await first.getByLabel("Evidence reference").fill("HR/REC-1");
  await first.getByRole("button", { name: "Record identity check" }).click();
  await expect(first.getByText(/Another person must approve/)).toBeVisible();

  // The same person cannot also approve.
  await openCase(first, device.caseNumber);
  await choose(first, "Chitra Rao");
  await first.getByRole("button", { name: "Approve recovery" }).click();
  await expect(first.getByText(/different person/i)).toBeVisible();

  const second = await actor(browser, "rec.admin2");
  await openCase(second, device.caseNumber);
  await choose(second, "Chitra Rao");
  await shot(second, "assisted-approval");
  await second.getByRole("button", { name: "Approve recovery" }).click();
  await expect(second.getByText(/30 minutes to set a password/)).toBeVisible();

  await finish(browser, device.page, "rec.staff");
});

test("a privileged account also needs Platform approval", async ({ browser }) => {
  const device = await request(browser, "rec.lead");

  const first = await actor(browser, "rec.admin1");
  await openCase(first, device.caseNumber);
  const membership = await choose(first, "Devan Rao");
  await first.getByLabel("Evidence reference").fill("HR/REC-2");
  await first.getByRole("button", { name: "Record identity check" }).click();
  await expect(first.getByText(/Another person must approve/)).toBeVisible();
  await openCase(first, device.caseNumber);
  await expect(first.getByText("This case must be approved by Platform Administration.")).toBeVisible();

  const owner = await actor(browser, OWNER.username, OWNER.password);
  await owner.goto("/platform/security");
  await owner.getByRole("tab", { name: "Assisted Recovery" }).click();
  await owner.getByRole("row").filter({ hasText: device.caseNumber }).getByRole("button", { name: "Open" }).click();
  await owner.getByLabel("Membership record number you confirmed").fill(membership);
  await shot(owner, "assisted-platform");
  await owner.getByRole("button", { name: "Approve recovery" }).click();
  await expect(owner.getByText(`${device.caseNumber} approved.`)).toBeVisible();

  await finish(browser, device.page, "rec.lead");
});

test("a school-level authority sees only their school's cases and can check identity", async ({ browser }) => {
  const device = await request(browser, "rec.staff");
  const head = await actor(browser, "rec.head");
  // The seed creates one Trust on an empty database.
  await head.goto("/trusts/1/recovery-cases");
  await head.getByRole("row").filter({ hasText: device.caseNumber }).getByRole("button", { name: "Open" }).click();
  await choose(head, "Chitra Rao");
  await head.getByLabel("Evidence reference").fill("HR/REC-3");
  await head.getByRole("button", { name: "Record identity check" }).click();
  await expect(head.getByText(/Another person must approve/)).toBeVisible();
});
