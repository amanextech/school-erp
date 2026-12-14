/**
 * PLATFORM-COMPLETION-001 (PLAT-037, PLAT-038, PLAT-039)
 * End-to-end Platform Owner/Operator lifecycle, Trust/Standalone-School onboarding,
 * authorization isolation, and responsive/accessibility acceptance.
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

async function waitTurnstile(page: Page) {
  if (process.env.E2E_TURNSTILE === "1") {
    const botCheck = page.getByTestId("bot-check");
    await expect(botCheck).toBeVisible();
    await expect(botCheck).toContainText("Automated-access check complete.", { timeout: 20_000 });
  }
}

async function signInActivatedOwner(page: Page) {
  await page.goto("/platform");
  await page.getByLabel(ID_LABEL).fill(OWNER.username);
  await page.getByLabel("Password", { exact: true }).fill(OWNER.password);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: /Sign out/i }).first()).toBeVisible({
    timeout: 15_000,
  });
  const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
  if (me.json?.platform_activation_pending) {
    await page.goto("/account/contacts");
    await linkContact(page, "email", OWNER.email);
    await page.goto("/platform");
  } else if (!new URL(page.url()).pathname.endsWith("/platform")) {
    await page.goto("/platform");
  }
  await expect(page.getByRole("heading", { name: "Platform Overview" })).toBeVisible({
    timeout: 15_000,
  });
}

async function registerAndVerifyEmailUser(
  page: Page,
  username: string,
  email: string,
  password: string,
) {
  await page.goto("/register");
  await page.getByLabel("First name").fill("Asha");
  await page.getByLabel("Last name").fill("Verma");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await waitTurnstile(page);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
  await page.getByRole("link", { name: "Go to sign in" }).click();
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/(dashboard|trusts)$/, { timeout: 15_000 });
  await page.goto("/account/contacts");
  await linkContact(page, "email", email);
}

test.describe("PLATFORM-COMPLETION-001 E2E Acceptance", () => {
  test("PLAT-037: Platform Owner & Operator full lifecycle, roles, revocation, recovery & last-owner guard", async ({
    page,
    browser,
  }) => {
    await signInActivatedOwner(page);

    // Issue & resend operator invitation.
    await page.goto("/platform/operators");
    await expect(page.getByTestId("operator-directory")).toBeVisible();
    await page.getByRole("tab", { name: "Invitations" }).click();

    const invitee = unique("platop");
    await page.getByTestId("invite-operator-email").fill(invitee.email);
    await page.getByTestId("invite-operator-submit").click();
    await expect(page.getByText(/48 hours/i)).toBeVisible({ timeout: 10_000 });

    const firstToken = await captured(invitee.email, 0);
    await page.locator('[data-testid^="resend-invitation-"]').first().click();
    await expect(page.getByText(/previous token invalidated/i)).toBeVisible({ timeout: 10_000 });
    const secondToken = await captured(invitee.email, 1);
    expect(secondToken).not.toBe(firstToken);

    // Second browser context: register verified user, accept invitation, sign in at /platform.
    const opContext = await browser.newContext();
    const opPage = await opContext.newPage();
    await registerAndVerifyEmailUser(opPage, invitee.username, invitee.email, PASSWORD);
    await opPage.goto("/platform/invitations/accept");
    await opPage.getByTestId("accept-invitation-token").fill(secondToken);
    await opPage.getByTestId("accept-invitation-submit").click();
    await expect(opPage.getByText(/Invitation accepted/i)).toBeVisible({ timeout: 10_000 });

    // Role-aware navigation: Support operator sees /platform but is refused Owner-only areas.
    await opPage.goto("/platform/operators");
    await expect(opPage.getByText(/visible to the Platform Owner only/i)).toBeVisible();
    const secFeedDenial = await apiFromPage(opPage, "GET", "/api/v1/platform/security-events");
    expect(secFeedDenial.status).toBe(403);

    // Owner reloads /platform/operators and binds to the exact invited operator row.
    await page.reload();
    const opRow = page.locator('[data-testid="operator-row"]').filter({ hasText: invitee.username });
    const opManageBtn = opRow.locator('[data-testid^="manage-operator-"]');
    await expect(opManageBtn).toBeVisible({ timeout: 10_000 });
    await opManageBtn.click();
    await expect(page.getByTestId("operator-manage-panel")).toBeVisible();
    await expect(page.getByTestId("operator-recovery-status")).toBeVisible();

    await page.getByTestId("operator-action-reason").fill("Grant Security role for audit");
    await page.getByTestId("grant-role-select").selectOption("PLATFORM_SECURITY");
    await page.getByTestId("grant-role-btn").click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText(/Operator record updated/i)).toBeVisible({ timeout: 10_000 });
    await expect(opRow).toContainText(/Security/i);

    await page.getByTestId("operator-action-reason").fill("Withdraw Support role");
    await page.getByTestId("revoke-role-PLATFORM_SUPPORT").click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText(/Operator record updated/i)).toBeVisible({ timeout: 10_000 });
    await expect(opRow).not.toContainText(/Support/i);

    // Role revocation ends the first active operator session independently.
    const roleRevokedMe = await apiFromPage(opPage, "GET", "/api/v1/auth/me");
    expect(roleRevokedMe.status).toBe(401);
    await opContext.close();

    // Fresh second operator session to independently prove suspension revokes sessions.
    const opContext2 = await browser.newContext();
    const opPage2 = await opContext2.newPage();
    await opPage2.goto("/platform");
    await opPage2.getByLabel(ID_LABEL).fill(invitee.username);
    await opPage2.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await waitTurnstile(opPage2);
    await opPage2.getByRole("button", { name: "Sign in" }).click();
    await expect(opPage2.getByRole("button", { name: /Sign out/i }).first()).toBeVisible({
      timeout: 15_000,
    });
    const activeMe2 = await apiFromPage(opPage2, "GET", "/api/v1/auth/me");
    expect(activeMe2.status).toBe(200);

    await page.getByTestId("operator-action-reason").fill("Suspend operator for lifecycle check");
    await page.getByTestId("operator-suspend-btn").click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText(/Operator record updated/i)).toBeVisible({ timeout: 10_000 });
    await expect(opRow).toContainText(/Inactive/i);

    // Suspension independently revokes the fresh second operator session.
    const suspendedMe2 = await apiFromPage(opPage2, "GET", "/api/v1/auth/me");
    expect(suspendedMe2.status).toBe(401);
    await opContext2.close();

    // Reactivate operator and run recovery session reset.
    await page.getByTestId("operator-action-reason").fill("Reactivate after review");
    await page.getByTestId("operator-activate-btn").click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText(/Operator record updated/i)).toBeVisible({ timeout: 10_000 });

    await page.getByTestId("operator-action-reason").fill("Recovery session reset drill");
    await page.getByTestId("operator-recovery-reset-btn").click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText(/Operator record updated/i)).toBeVisible({ timeout: 10_000 });

    // Last-effective-owner protection: Owner cannot suspend self.
    await page.locator('[data-testid="operator-self-row"] [data-testid^="manage-operator-"]').click();
    await page.getByTestId("operator-action-reason").fill("Attempt self-suspend");
    await page.getByTestId("operator-suspend-btn").click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText(/without an owner/i)).toBeVisible({ timeout: 10_000 });
    await page.getByRole("button", { name: "Close" }).click();

    // Audit & Security Events (PLAT-032), Emergency & Recovery (PLAT-034), Approvals (PLAT-035).
    await page.goto("/platform/audit");
    await page.getByRole("tab", { name: "Security Events" }).click();
    await expect(page.getByTestId("security-events-feed")).toBeVisible();
    await expect(page.getByTestId("security-event-row").first()).toBeVisible({ timeout: 10_000 });
    await page.goto("/platform/security");
    await expect(page.getByTestId("emergency-suspensions-list")).toBeVisible();
    await page.goto("/platform/approvals");
    await expect(page.getByTestId("approvals-overview")).toBeVisible();
  });

  test("PLAT-038: Trust & Standalone-School onboarding, trustee acceptance & tenant isolation", async ({
    page,
    browser,
  }) => {
    await signInActivatedOwner(page);

    // 1. Trust onboarding & first-administrator invitation history.
    const trustSuffix = unique("tr").username;
    const trustee = unique("tradmin");
    await page.goto("/platform/organizations/new");
    await page.getByLabel(/legal name/i).fill(`E2E Trust ${trustSuffix}`);
    await page.getByLabel(/^Display name/i).fill(`E2E Trust ${trustSuffix}`);
    await page.getByRole("button", { name: /Continue/ }).click();
    await page.getByLabel(/Email address/i).fill(trustee.email);
    await page.getByRole("button", { name: /Continue/ }).click();
    await page.getByRole("button", { name: "Register Trust" }).click();

    const trustResult = page.getByTestId("wizard-result");
    await expect(trustResult).toBeVisible({ timeout: 15_000 });
    await trustResult.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/platform\/organizations\/\d+/, { timeout: 15_000 });
    await page.getByRole("tab", { name: "Administrators" }).click();
    await expect(page.getByTestId("admin-invitation-history")).toBeVisible();
    await expect(page.getByTestId("admin-invitation-row").first()).toBeVisible({ timeout: 10_000 });

    // Trustee registers, verifies email, accepts invitation, accesses Trust, and is refused Platform.
    const tContext = await browser.newContext();
    const tPage = await tContext.newPage();
    await registerAndVerifyEmailUser(tPage, trustee.username, trustee.email, PASSWORD);
    await tPage.goto("/trusts");
    await tPage.getByRole("button", { name: new RegExp(`Accept invitation to E2E Trust ${trustSuffix}`) }).click();
    await expect(tPage.getByRole("link", { name: new RegExp(`E2E Trust ${trustSuffix}`) }).first()).toBeVisible({
      timeout: 10_000,
    });
    const platDenial = await apiFromPage(tPage, "GET", "/api/v1/platform/organizations");
    expect(platDenial.status).toBe(403);
    await tContext.close();

    // 2. Standalone-school onboarding (/platform/schools/new) & principal acceptance.
    const schoolSuffix = unique("sc");
    const principal = unique("princ");
    const code = `E2E${schoolSuffix.username.replace(/[^a-zA-Z0-9]/g, "").slice(-5).toUpperCase()}`;
    await page.goto("/platform/schools/new");
    await page.getByLabel(/School name/i).fill(`E2E Solo School ${code}`);
    await page.getByLabel(/^Display name/i).fill(`Solo ${code}`);
    await page.getByLabel(/School code/i).fill(code);
    await page.getByLabel(/School contact email/i).fill(schoolSuffix.email);
    await page.getByRole("button", { name: /Continue/ }).click();
    await page.getByLabel(/Email address/i).fill(principal.email);
    await page.getByRole("button", { name: /Continue/ }).click();
    await page.getByRole("button", { name: "Onboard School" }).click();
    const schoolResult = page.getByTestId("wizard-result");
    await expect(schoolResult).toBeVisible({ timeout: 15_000 });
    await expect(schoolResult).toContainText(code);

    const sContext = await browser.newContext();
    const sPage = await sContext.newPage();
    await registerAndVerifyEmailUser(sPage, principal.username, principal.email, PASSWORD);
    await sPage.goto("/trusts");
    await sPage.getByRole("button", { name: new RegExp(`Accept invitation to Solo ${code}`) }).click();
    await expect(sPage.getByRole("link", { name: new RegExp(`Solo ${code}`) }).first()).toBeVisible({
      timeout: 10_000,
    });
    const schoolPlatDenial = await apiFromPage(sPage, "GET", "/api/v1/platform/organizations");
    expect(schoolPlatDenial.status).toBe(403);
    await sContext.close();
    await shot(page, "plat-038-standalone-onboarded");
  });

  test("PLAT-039: Responsive layout, keyboard focus and accessibility across Platform pages", async ({
    page,
  }) => {
    await signInActivatedOwner(page);

    const routes = [
      "/platform",
      "/platform/operators",
      "/platform/audit",
      "/platform/security",
      "/platform/approvals",
      "/platform/support",
    ];
    const viewports = [
      { width: 1280, height: 860 }, // Desktop
      { width: 1024, height: 768 }, // Laptop
      { width: 768, height: 1024 }, // Tablet
      { width: 375, height: 812 }, // Mobile
    ];

    for (const vp of viewports) {
      await page.setViewportSize(vp);
      for (const route of routes) {
        await page.goto(route);
        await expect(page.locator("main")).toBeVisible();
        await expect(page.locator("h1").first()).toBeVisible();
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth > window.innerWidth + 1,
        );
        expect(overflow, `Horizontal overflow on ${route} at ${vp.width}x${vp.height}`).toBe(false);
      }
    }

    // Keyboard navigation & accessible table/focus checks on /platform/operators.
    await page.setViewportSize({ width: 1280, height: 860 });
    await page.goto("/platform/operators");
    await expect(page.locator("table.pa-table th[scope='col']").first()).toBeVisible();
    await page.keyboard.press("Tab");
    const firstFocused = await page.evaluate(() => document.activeElement?.tagName ?? "BODY");
    expect(firstFocused).not.toBe("BODY");
    await page.keyboard.press("Tab");
    const secondFocused = await page.evaluate(() => document.activeElement?.tagName ?? "BODY");
    expect(secondFocused).not.toBe("BODY");
    await shot(page, "plat-039-desktop-operators");
  });
});
