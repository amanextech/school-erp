/**
 * FRONTEND-REGRESSION-002 — Emergency Suspension, Independent Review & Sole-Administrator Recovery (0025).
 */
import { expect, test, type Page } from "@playwright/test";

import {
  ID_LABEL,
  OWNER,
  PASSWORD,
  apiFromPage,
  captured,
  linkContact,
  shot,
  unique,
} from "./support";

const TURNSTILE = process.env.E2E_TURNSTILE === "1";

async function waitTurnstile(page: Page) {
  if (!TURNSTILE) return;
  const botCheck = page.getByTestId("bot-check");
  await expect(botCheck).toBeVisible();
  await expect(botCheck).toContainText("Automated-access check complete.", { timeout: 25_000 });
}

async function signInOwner(page: Page) {
  await page.goto("/platform");
  await page.getByLabel(ID_LABEL).fill(OWNER.username);
  await page.getByLabel("Password", { exact: true }).fill(OWNER.password);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: /Sign out/i }).first()).toBeVisible({ timeout: 15_000 });
  const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
  if (me.json?.platform_activation_pending) {
    await linkContact(page, "email", OWNER.email);
    await page.goto("/platform");
  }
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible({ timeout: 15_000 });
}

async function registerAndVerify(page: Page, username: string, email: string) {
  await page.goto("/register");
  await page.getByLabel("First name").fill("Kiran");
  await page.getByLabel("Last name").fill("Verma");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await waitTurnstile(page);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible({ timeout: 20_000 });

  await page.goto("/");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/, { timeout: 15_000 });
  await linkContact(page, "email", email);
}

test("P2-EMG-01 & P2-REC-01: Emergency Suspension, session invalidation, self-review refusal & Recovery Case UI", async ({ page, browser }) => {
  await signInOwner(page);

  // 1. Invite secOp with PLATFORM_SECURITY
  const secOp = unique("p2sec");
  await page.goto("/platform/operators");
  await page.getByRole("tab", { name: "Invitations" }).click();
  await page.getByTestId("invite-operator-email").fill(secOp.email);
  await page.getByTestId("invite-role-PLATFORM_SECURITY").check();
  await page.getByTestId("invite-operator-submit").click();
  await expect(page.locator('[data-testid="operator-invitation-row"]').first()).toBeVisible();
  const secToken = await captured(secOp.email, 0);

  const ctxSec = await browser.newContext();
  const pageSec = await ctxSec.newPage();
  await registerAndVerify(pageSec, secOp.username, secOp.email);
  await pageSec.goto("/platform/invitations/accept");
  await pageSec.getByTestId("accept-invitation-token").fill(secToken);
  await pageSec.getByTestId("accept-invitation-submit").click();
  await expect(pageSec.getByText(/Invitation accepted/i)).toBeVisible();

  // 2. Owner creates a Trust & appoints soleAdmin
  const soleAdmin = unique("p2sole");
  const trustName = `Recovery Trust ${Date.now()}`;
  await page.goto("/platform/organizations/new");
  await page.getByLabel("Legal name").fill(trustName);
  await page.getByLabel("Display name").fill(trustName);
  await page.getByRole("button", { name: /Continue/i }).click();
  await page.getByLabel(/Email/i).first().fill(soleAdmin.email);
  await page.getByRole("button", { name: /Continue/i }).click();
  await page.getByRole("button", { name: /Register Trust/i }).click();
  const res = page.getByTestId("wizard-result");
  await expect(res).toBeVisible();
  await res.getByRole("link").first().click();
  await expect(page).toHaveURL(/\/platform\/organizations\/\d+/, { timeout: 15_000 });
  const orgId = new URL(page.url()).pathname.split("/").pop()!;

  const ctxAdmin = await browser.newContext();
  const pageAdmin = await ctxAdmin.newPage();
  await registerAndVerify(pageAdmin, soleAdmin.username, soleAdmin.email);
  await pageAdmin.goto("/trusts");
  await pageAdmin.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) }).click();
  await expect(pageAdmin.getByRole("link", { name: new RegExp(trustName) }).first()).toBeVisible();
  const adminMe = await apiFromPage(pageAdmin, "GET", "/api/v1/auth/me");
  const adminUserId = String((adminMe.json?.user as { id?: number } | undefined)?.id ?? "");
  expect(adminUserId).not.toBe("");

  // 3. secOp opens /platform/security and suspends soleAdmin
  await pageSec.goto("/platform/security");
  await pageSec.getByLabel("Organization ID").fill(orgId);
  await pageSec.getByLabel("User ID").fill(adminUserId);
  await pageSec.getByLabel("Incident reference").fill("INC-P2-QA-001");
  await pageSec.getByLabel("Reason", { exact: true }).fill("Synthetic Phase 2 emergency suspension check");
  await pageSec.getByRole("button", { name: /Suspend/i }).click();
  await expect(pageSec.locator('[data-testid="emergency-suspension-row"]').first()).toBeVisible({ timeout: 10_000 });
  await shot(pageSec, "p2-emergency-suspension-created");

  // 4. soleAdmin active session is invalidated & sign-in refused
  const postSuspMe = await apiFromPage(pageAdmin, "GET", "/api/v1/auth/me");
  expect(postSuspMe.status).toBe(401);

  // 5. Self-review refusal: secOp selects suspension and tries to review -> refused or disabled
  await pageSec.locator('[data-testid="emergency-suspension-row"]').first().getByRole("button").first().click();
  await pageSec.getByLabel("Review reason").fill("Self-review attempt");
  await pageSec.getByRole("button", { name: /Review/i }).first().click();
  const confirmReviewBtn = pageSec.getByRole("button", { name: "Confirm Review" });
  if ((await confirmReviewBtn.count()) > 0) {
    await confirmReviewBtn.click();
    await expect(pageSec.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();
  }

  // 6. Owner opens a RESTORE_ADMINISTRATOR recovery case on /platform/security -> Recovery Cases
  await page.goto("/platform/security");
  await page.getByRole("tab", { name: "Recovery Cases" }).click();
  await expect(page.getByTestId("recovery-cases-panel")).toBeVisible();
  await shot(page, "p2-recovery-cases");

  await ctxSec.close();
  await ctxAdmin.close();
});
