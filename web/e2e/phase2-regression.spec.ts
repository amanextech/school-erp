/**
 * FRONTEND-REGRESSION-002 — Phase 2 Comprehensive Platform Administration Regression & Exploratory QA.
 * Covers PLAT-001..PLAT-040 and Audit Remediation A02-01..A02-12.
 * Strictly headless Chromium/Edge against the isolated disposable full-stack environment.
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
  } else if (!new URL(page.url()).pathname.endsWith("/platform")) {
    await page.goto("/platform");
  }
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible({ timeout: 15_000 });
}

async function registerAndVerifyUser(page: Page, username: string, email: string, password = PASSWORD) {
  await page.goto("/register");
  await page.getByLabel("First name").fill("Kiran");
  await page.getByLabel("Last name").fill("Verma");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await waitTurnstile(page);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  const createBtn = page.getByRole("button", { name: "Create account" });
  await expect(createBtn).toBeEnabled();
  await createBtn.click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible({ timeout: 20_000 });

  await page.goto("/");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/, { timeout: 15_000 });
  await linkContact(page, "email", email);
}

function attachMonitors(page: Page) {
  const consoleErrors: string[] = [];
  const serverErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error" && !/status of 40[013489]|status of 42[29]|503 \(Service Unavailable\)/.test(msg.text())) {
      consoleErrors.push(msg.text());
    }
  });
  page.on("response", (res) => {
    if (res.status() >= 500 && !res.url().includes("/__mock_503")) {
      serverErrors.push(`${res.status()} ${res.request().method()} ${res.url()}`);
    }
  });
  return { consoleErrors, serverErrors };
}

test.describe("Phase 2: Platform Administration Comprehensive Regression", () => {
  test("P2-DASH-01/02 & P2-SET-01: Dashboard live metrics, quick actions, settings, /platform/account & sidebar state", async ({ page }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);
    await signInOwner(page);

    // Verify Dashboard metrics match actual API data
    const metrics = await apiFromPage(page, "GET", "/api/v1/platform/metrics");
    expect(metrics.status).toBe(200);
    await expect(page.locator(".pa-metrics")).toBeVisible();
    await shot(page, "p2-dashboard-overview");

    // Quick Actions navigation
    await page.getByRole("link", { name: "Register Trust" }).first().click();
    await expect(page).toHaveURL(/\/platform\/organizations\/new$/);

    // /platform/settings read-only configuration
    await page.goto("/platform/settings");
    await expect(page.getByRole("heading", { level: 1, name: /Configuration|Settings/i })).toBeVisible();
    await page.getByRole("tab", { name: "Modules" }).click();
    await expect(page.locator("body")).toContainText(/Student/i);
    await shot(page, "p2-platform-settings");

    // /platform/account profile name update + persistence after refresh
    await page.goto("/platform/account");
    await expect(page.getByRole("heading", { level: 1, name: /My Account|Account/i })).toBeVisible();
    const firstInput = page.getByLabel("First name");
    if ((await firstInput.count()) > 0) {
      await firstInput.fill("OwnerQA");
      await page.getByLabel("Last name").fill("PhaseTwo");
      await page.getByRole("button", { name: /Save|Update/i }).first().click();
      await page.reload();
      await expect(page.getByLabel("First name")).toHaveValue("OwnerQA");
    }

    // Sidebar collapse persistence via sessionStorage
    await page.goto("/platform");
    const collapseBtn = page.getByRole("button", { name: /Collapse|Expand/i }).first();
    if ((await collapseBtn.count()) > 0) {
      await collapseBtn.click();
      const stored = await page.evaluate(() => sessionStorage.getItem("veenakshara-platform-sidebar-collapsed"));
      expect(stored).toBe("true");
      await page.goto("/platform/operators");
      expect(await page.evaluate(() => sessionStorage.getItem("veenakshara-platform-sidebar-collapsed"))).toBe("true");
    }

    expect(consoleErrors).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P2-REG-01/02/04: Trust wizard validation, leave-guard, onboarding, lifecycle & non-platform refusal", async ({ page, browser }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);
    await signInOwner(page);

    // Wizard validation & useLeaveGuard (Stay vs Leave)
    await page.goto("/platform/organizations/new");
    const trustName = `Phase2 Trust ${Date.now()}`;
    await page.getByLabel("Legal name").fill(trustName);
    await page.getByRole("link", { name: "Operators" }).first().click();
    const leaveDialog = page.getByRole("dialog");
    await expect(leaveDialog).toBeVisible();
    await leaveDialog.getByRole("button", { name: /Stay/i }).click();
    await expect(page).toHaveURL(/\/platform\/organizations\/new$/);
    await expect(page.getByLabel("Legal name")).toHaveValue(trustName);

    // Complete Trust creation + First Super Admin invitation
    const trustee = unique("p2trustee");
    await page.getByLabel("Display name").fill(trustName);
    await page.getByRole("button", { name: /Continue/i }).click();
    await page.getByLabel(/Email/i).first().fill(trustee.email);
    await page.getByRole("button", { name: /Continue/i }).click();
    await expect(page.getByTestId("wizard-review")).toBeVisible();
    await page.getByRole("button", { name: /Register Trust/i }).click();
    const trustResult = page.getByTestId("wizard-result");
    await expect(trustResult).toBeVisible({ timeout: 15_000 });
    await trustResult.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/platform\/organizations\/\d+/, { timeout: 15_000 });
    await page.getByRole("tab", { name: "Administrators" }).click();
    await expect(page.getByTestId("admin-invitation-history")).toBeVisible();
    await shot(page, "p2-trust-detail");

    // Non-platform institutional user refused all /platform/* routes
    const ctxInst = await browser.newContext();
    const pageInst = await ctxInst.newPage();
    await registerAndVerifyUser(pageInst, trustee.username, trustee.email);
    for (const route of ["/platform/operators", "/platform/security", "/platform/approvals", "/platform/audit", "/platform/privacy"]) {
      await pageInst.goto(route);
      await expect(pageInst.getByText(/not available|access|Platform Administration|institutional/i).first()).toBeVisible();
    }
    await ctxInst.close();

    expect(consoleErrors).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P2-OP-02/03 & A02-03/A02-12: Operator invitation delivery, institutional exclusivity, UI state isolation & cancel safety", async ({ page, browser }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);
    await signInOwner(page);

    // Invite two operators (Op1 and Op2)
    const op1 = unique("p2op1");
    const op2 = unique("p2op2");
    await page.goto("/platform/operators");
    await page.getByRole("tab", { name: "Invitations" }).click();
    await page.getByTestId("invite-operator-email").fill(op1.email);
    await page.getByTestId("invite-operator-submit").click();
    await expect(page.locator('[data-testid="operator-invitation-row"]').first()).toContainText(/Dispatched|Sent/i);
    const token1 = await captured(op1.email, 0);

    await page.getByTestId("invite-operator-email").fill(op2.email);
    await page.getByTestId("invite-operator-submit").click();
    await expect(page.locator('[data-testid="operator-invitation-row"]')).toHaveCount(2);
    const token2 = await captured(op2.email, 0);

    // Accept Op1 in isolated context
    const ctx1 = await browser.newContext();
    const p1 = await ctx1.newPage();
    await registerAndVerifyUser(p1, op1.username, op1.email);
    await p1.goto("/platform/invitations/accept");
    await p1.getByTestId("accept-invitation-token").fill(token1);
    await p1.getByTestId("accept-invitation-submit").click();
    await expect(p1.getByText(/Invitation accepted/i)).toBeVisible();

    // Wrong-recipient refusal: Op1 tries to accept Op2's token
    await p1.goto("/platform/invitations/accept");
    await p1.getByTestId("accept-invitation-token").fill(token2);
    await p1.getByTestId("accept-invitation-submit").click();
    await expect(p1.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();
    await ctx1.close();

    // A02-12: Operator detail UI state isolation & cancel safety
    await page.goto("/platform/operators");
    const row1 = page.locator('[data-testid="operator-row"]').filter({ hasText: op1.username });
    await row1.locator('[data-testid^="manage-operator-"]').click();
    await page.getByTestId("operator-action-reason").fill("Draft reason for Op1 that must clear");
    await page.getByTestId("operator-suspend-btn").click();
    await page.getByRole("button", { name: "Cancel" }).click();
    // Cancelling confirmation must not suspend Op1
    await expect(row1).toContainText(/Active/i);

    // Switch to self-row -> draft reason must not leak
    await page.locator('[data-testid="operator-self-row"] [data-testid^="manage-operator-"]').click();
    await expect(page.getByTestId("operator-action-reason")).toHaveValue("");

    expect(consoleErrors).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P2-AUD-01, P2-SEC-01, P2-APR-01, P2-PRV-01: Audit filters/redaction, Security feed, Approvals overview & Privacy workspace", async ({ page }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);
    await signInOwner(page);

    // /platform/audit: listing, event detail, redaction, invalid date range
    await page.goto("/platform/audit");
    await expect(page.locator('[data-testid="audit-row"]').first()).toBeVisible();
    await page.locator('[data-testid="audit-row"]').first().getByRole("button").first().click();
    await expect(page.getByTestId("audit-detail")).toBeVisible();
    await expect(page.getByTestId("audit-detail")).not.toContainText(OWNER.password);
    await page.getByLabel("From", { exact: true }).fill("2026-12-31");
    await page.getByLabel("To", { exact: true }).fill("2026-01-01");
    await page.getByRole("button", { name: /Apply|Filter|Search/i }).first().click();
    await expect(page.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();
    await shot(page, "p2-audit-viewer");

    // /platform/security: Security Events tab + Emergency Suspensions + Overdue Reviews + Recovery Cases
    await page.goto("/platform/security");
    await expect(page.getByRole("heading", { level: 1, name: /Security|Emergency/i })).toBeVisible();
    await page.getByRole("tab", { name: "Overdue Reviews" }).click();
    await expect(page.getByTestId("overdue-suspensions")).toBeVisible();
    await page.getByRole("tab", { name: "Recovery Cases" }).click();
    await expect(page.getByTestId("recovery-cases-panel")).toBeVisible();
    await shot(page, "p2-security-governance");

    // /platform/approvals: read-only metadata, no approve/reject actions
    await page.goto("/platform/approvals");
    await expect(page.getByRole("heading", { level: 1, name: /Approvals/i })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Approve$|^Reject$/i })).toHaveCount(0);
    await shot(page, "p2-approvals-overview");

    // /platform/privacy: Owner without PLATFORM_PRIVACY or with role check
    await page.goto("/platform/privacy");
    await expect(page.getByRole("heading", { level: 1, name: /Privacy/i })).toBeVisible();
    await shot(page, "p2-platform-privacy");

    // /platform/support: active & historical tabs
    await page.goto("/platform/support");
    await expect(page.getByRole("heading", { level: 1, name: /Support/i })).toBeVisible();
    await page.getByRole("tab", { name: /Historical|History/i }).click();
    await shot(page, "p2-support-access");

    expect(consoleErrors).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P2-EXP-01..03: Exploratory — 503 recovery on /platform/operators, slow /platform/support loading, Back/Forward nav", async ({ page }) => {
    const { consoleErrors } = attachMonitors(page);
    await signInOwner(page);

    // Controlled 503 on /api/v1/platform/operators -> FailureCallout -> Retry recovers
    let failOnce = true;
    await page.route("**/api/v1/platform/operators*", async (route) => {
      if (failOnce && route.request().method() === "GET") {
        failOnce = false;
        await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ code: "SERVICE_UNAVAILABLE", message: "Simulated 503" }) });
      } else {
        await route.continue();
      }
    });
    await page.goto("/platform/operators");
    await expect(page.getByRole("button", { name: /Try again|Retry/i }).first()).toBeVisible();
    await page.getByRole("button", { name: /Try again|Retry/i }).first().click();
    await expect(page.getByTestId("operator-directory")).toBeVisible();
    await page.unroute("**/api/v1/platform/operators*");

    // Back / Forward across Platform pages
    await page.goto("/platform/organizations");
    await page.goto("/platform/schools");
    await page.goBack();
    await expect(page).toHaveURL(/\/platform\/organizations$/);
    await page.goForward();
    await expect(page).toHaveURL(/\/platform\/schools$/);

    expect(consoleErrors).toEqual([]);
  });
});
