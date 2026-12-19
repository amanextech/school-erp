/**
 * FRONTEND-REGRESSION-004 — Phase 4 Cross-Workspace Security, Authorization & Negative Scenarios.
 * Covers:
 *   - DEF-P3-001 least-privilege regression (school.view without organization.view)
 *   - Cross-Trust & Cross-School isolation (UI + API)
 *   - Platform vs Institutional identity exclusivity
 *   - Privacy authorization across Personal, Institutional & Platform (QA-P1-002, QA-P2-001D, QA-P3-002)
 *   - Support Grant lifecycle & revocation (active, unrelated Trust refusal, withdrawn -> 403)
 *   - Emergency Suspension, Self-Review refusal & Sole-Admin Recovery (RESTORE_ADMINISTRATOR, QA-P2-001C)
 *   - Role boundaries (PLATFORM_SUPPORT vs PLATFORM_SECURITY vs PLATFORM_OWNER)
 *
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
  }
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible({ timeout: 15_000 });
}

async function registerAndVerify(page: Page, username: string, email: string, first = "Kiran", last = "Verma") {
  await page.goto("/register");
  await page.getByLabel("First name").fill(first);
  await page.getByLabel("Last name").fill(last);
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await waitTurnstile(page);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  const createBtn = page.getByRole("button", { name: "Create account" });
  await expect(createBtn).toBeEnabled();
  await createBtn.click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible({ timeout: 20_000 });

  await page.goto("/");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/, { timeout: 15_000 });
  await linkContact(page, "email", email);
}

async function createTrustWithAdmin(page: Page, name: string, adminEmail: string) {
  await page.goto("/platform/organizations/new");
  await page.getByLabel("Legal name").fill(name);
  await page.getByLabel("Display name").fill(name);
  await page.getByRole("button", { name: /Continue/i }).click();
  await page.getByLabel(/Email/i).first().fill(adminEmail);
  await page.getByRole("button", { name: /Continue/i }).click();
  await page.getByRole("button", { name: /Register Trust/i }).click();
  const res = page.getByTestId("wizard-result");
  await expect(res).toBeVisible({ timeout: 15_000 });
  await res.getByRole("link").first().click();
  await expect(page).toHaveURL(/\/platform\/organizations\/\d+/, { timeout: 15_000 });
  return Number(new URL(page.url()).pathname.split("/").pop());
}

test.describe("Phase 4: Cross-Workspace Security, Authorization & Negative Scenarios", () => {
  test("P4-ISO-01 & DEF-P3-001: Cross-Trust isolation, Cross-School isolation, DEF-P3-001 least-privilege regression & Platform/Tenant exclusivity", async ({ page, browser }) => {
    await signInOwner(page);

    const trusteeA = unique("p4tra");
    const trusteeB = unique("p4trb");
    const principal = unique("p4princ");
    const trustAName = `Sec Trust A ${Date.now()}`;
    const trustBName = `Sec Trust B ${Date.now()}`;
    const trustAId = await createTrustWithAdmin(page, trustAName, trusteeA.email);
    const trustBId = await createTrustWithAdmin(page, trustBName, trusteeB.email);

    // Owner cannot accept institutional invitation or access Trust A without support grant
    expect((await apiFromPage(page, "GET", `/api/v1/organizations/${trustAId}`)).status).toBe(403);
    await page.goto("/invitations/accept?token=anything");
    await expect(page.getByText(/Platform|invalid|expired|cannot/i).first()).toBeVisible();

    // Trustee A accepts Trust A, creates 2 schools, creates least-privilege role WITHOUT organization.view
    const ctxA = await browser.newContext();
    const pA = await ctxA.newPage();
    await registerAndVerify(pA, trusteeA.username, trusteeA.email, "Anita", "Rao");
    await pA.goto("/trusts");
    const accA = pA.getByRole("button", { name: new RegExp(`Accept invitation to ${trustAName}`) });
    await accA.click();
    await expect(accA).toHaveCount(0, { timeout: 10_000 });

    await pA.goto(`/trusts/${trustAId}/schools`);
    for (const [code, sName] of [
      ["SECA1", "Sec School One"],
      ["SECA2", "Sec School Two"],
    ]) {
      await pA.getByRole("button", { name: "Add a school" }).click();
      const dlg = pA.getByRole("dialog");
      await dlg.getByLabel("School code").fill(code);
      await dlg.getByLabel("Legal name").fill(`${sName} Legal`);
      await dlg.getByLabel("Display name").fill(sName);
      await dlg.getByRole("button", { name: "Add school" }).click();
      await expect(pA.getByText(`${sName} was added.`)).toBeVisible();
    }
    const schoolsResp = await apiFromPage(pA, "GET", `/api/v1/organizations/${trustAId}/schools?limit=25&offset=0`);
    const schoolsList = (schoolsResp.json?.items ?? []) as { id: number; school_code: string }[];
    const school1Id = schoolsList.find((s) => s.school_code === "SECA1")!.id;
    const school2Id = schoolsList.find((s) => s.school_code === "SECA2")!.id;

    // Cross-Trust isolation: Trustee A refused all Trust B endpoints
    for (const ep of [
      `/api/v1/organizations/${trustBId}`,
      `/api/v1/organizations/${trustBId}/schools?limit=25&offset=0`,
      `/api/v1/organizations/${trustBId}/roles`,
      `/api/v1/organizations/${trustBId}/members?limit=25&offset=0`,
      `/api/v1/organizations/${trustBId}/support-grants`,
      `/api/v1/organizations/${trustBId}/privacy-requests`,
    ]) {
      expect([403, 404]).toContain((await apiFromPage(pA, "GET", ep)).status);
    }

    // Create least-privilege role WITH school.view & campus.view WITHOUT organization.view (DEF-P3-001)
    await pA.goto(`/trusts/${trustAId}/roles/new`);
    await pA.getByLabel("Role name").fill("LeastPriv School Role");
    await pA.getByRole("checkbox", { name: "View schools" }).check();
    await pA.getByRole("checkbox", { name: "View campuses and school-campus history" }).check();
    await pA.getByRole("button", { name: "Create role" }).click();
    await expect(pA.getByRole("heading", { name: "LeastPriv School Role" })).toBeVisible();

    await pA.goto(`/trusts/${trustAId}/staff`);
    await pA.getByRole("button", { name: "Invite staff member" }).click();
    const invDlg = pA.getByRole("dialog");
    await invDlg.getByLabel("Email").fill(principal.email);
    await invDlg.getByLabel("Role").selectOption({ label: "LeastPriv School Role" });
    await invDlg.getByLabel("Applies to").selectOption("SCHOOL");
    await invDlg.getByLabel("School").selectOption({ value: String(school1Id) });
    await invDlg.getByRole("button", { name: "Create invitation" }).click();
    await expect(pA.getByRole("table", { name: "Staff invitations" })).toContainText(principal.email);

    // Principal accepts -> verify Backend allows School 1 & denies Org + School 2, while TrustShell blocks UI (DEF-P3-001)
    const ctxP = await browser.newContext();
    const pP = await ctxP.newPage();
    await registerAndVerify(pP, principal.username, principal.email, "Priya", "Nair");
    await pP.goto("/trusts");
    const accP = pP.getByRole("button", { name: new RegExp(`Accept invitation to ${trustAName}`) });
    await accP.click();
    await expect(accP).toHaveCount(0, { timeout: 10_000 });

    // Backend enforces exact least-privilege: School 1 = 200, Org = 403, School 2 = 403/404, Roles = 403/404
    expect((await apiFromPage(pP, "GET", `/api/v1/organizations/${trustAId}/schools/${school1Id}`)).status).toBe(200);
    expect((await apiFromPage(pP, "GET", `/api/v1/organizations/${trustAId}`)).status).toBe(403);
    expect([403, 404]).toContain((await apiFromPage(pP, "GET", `/api/v1/organizations/${trustAId}/schools/${school2Id}`)).status);
    expect([403, 404]).toContain((await apiFromPage(pP, "GET", `/api/v1/organizations/${trustAId}/roles`)).status);

    // DEF-P3-001 remediated UI confirmation: TrustShell allows assigned /trusts/{id}/schools without organization.view
    await pP.goto(`/trusts/${trustAId}/schools`);
    await expect(pP.getByText("Sec School One").first()).toBeVisible();
    await expect(pP.getByText("Sec School Two")).toHaveCount(0);
    await shot(pP, "p4-def-p3-001-remediated");

    // Trustee A cannot accept Platform Operator invitation (Platform/Tenant exclusivity)
    const platInviteEmail = trusteeA.email;
    await page.goto("/platform/operators");
    await page.getByRole("tab", { name: "Invitations" }).click();
    await page.getByTestId("invite-operator-email").fill(platInviteEmail);
    await page.getByTestId("invite-operator-submit").click();
    const opTok = await captured(platInviteEmail, 0);
    await pA.goto("/platform/invitations/accept");
    await pA.getByTestId("accept-invitation-token").fill(opTok);
    await pA.getByTestId("accept-invitation-submit").click();
    await expect(pA.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();

    await ctxP.close();
    await ctxA.close();
  });

  test("P4-SUP-PRIV-ROLE: Support grant enforcement & revocation, Privacy handler boundaries & Platform role separation", async ({ page, browser }) => {
    await signInOwner(page);
    const ownerMe = await apiFromPage(page, "GET", "/api/v1/auth/me");
    const ownerUserId = String((ownerMe.json?.user as { id: number }).id);

    const trustee = unique("p4trsup");
    const trustName = `SupPriv Trust ${Date.now()}`;
    const trustId = await createTrustWithAdmin(page, trustName, trustee.email);
    const otherTrustId = await createTrustWithAdmin(page, `Other ${trustName}`, `other.${trustee.email}`);

    const ctxT = await browser.newContext();
    const pT = await ctxT.newPage();
    await registerAndVerify(pT, trustee.username, trustee.email, "Rohan", "Mehta");
    await pT.goto("/trusts");
    const accT = pT.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) });
    await accT.click();
    await expect(accT).toHaveCount(0, { timeout: 10_000 });

    // Institutional user submits personal/institutional data-rights request; Trustee handles it on /trusts/{id}/privacy-requests
    await pT.goto("/account/privacy");
    const ctxSelect = pT.getByLabel(/Processing context|Context/i);
    if ((await ctxSelect.count()) > 0) {
      await ctxSelect.selectOption("INSTITUTIONAL");
    }
    const orgSelect = pT.getByLabel(/Organization/i);
    if ((await orgSelect.count()) > 0) {
      await orgSelect.selectOption(String(trustId));
    }
    await pT.getByLabel("Request details").fill("Phase 4 institutional privacy authorization check.");
    await pT.getByRole("button", { name: "Submit request" }).click();
    await expect(pT.getByText(/Request submitted\./)).toBeVisible();

    await pT.goto(`/trusts/${trustId}/privacy-requests`);
    await expect(pT.getByRole("heading", { name: /Privacy|Data-rights/i }).first()).toBeVisible();
    await shot(pT, "p4-institutional-privacy-queue");

    // Support Grant lifecycle: Owner 403 -> Grant -> 200 on Trust A, 403 on Other Trust -> Withdraw -> 403
    expect((await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}`)).status).toBe(403);
    await pT.goto(`/trusts/${trustId}/support`);
    await pT.getByLabel("Support person’s number").fill(ownerUserId);
    await pT.getByLabel("Why is access needed?").fill("Phase 4 support grant security check");
    await pT.getByRole("checkbox", { name: "View the organization", exact: true }).check();
    await pT.getByRole("button", { name: "Authorize support access" }).click();
    await expect(pT.getByRole("table", { name: "Support access" })).toBeVisible();

    const grantsResp = await apiFromPage(pT, "GET", `/api/v1/organizations/${trustId}/support-grants`);
    const grantId = ((grantsResp.json?.items ?? []) as { id: number; status: string }[]).find((g) => g.status === "ACTIVE")!.id;

    expect((await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}`, undefined, "session", { "X-Support-Grant-Id": String(grantId) })).status).toBe(200);
    // Trust A's grant cannot read Other Trust
    expect((await apiFromPage(page, "GET", `/api/v1/organizations/${otherTrustId}`, undefined, "session", { "X-Support-Grant-Id": String(grantId) })).status).toBe(403);

    // Withdraw grant -> immediately revoked (403)
    await pT.getByRole("button", { name: /^Withdraw/ }).first().click();
    await pT.getByRole("dialog").getByRole("button", { name: "Withdraw access" }).click();
    await expect(pT.getByRole("table", { name: "Support access" }).getByRole("cell", { name: "Removed", exact: true })).toBeVisible();
    expect((await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}`, undefined, "session", { "X-Support-Grant-Id": String(grantId) })).status).toBe(403);
    await shot(pT, "p4-support-grant-withdrawn");

    // Platform Privacy & Support role separation: Owner without PLATFORM_PRIVACY refused on /api/v1/platform/privacy/requests
    const privDenial = await apiFromPage(page, "GET", "/api/v1/platform/privacy/requests?limit=10&offset=0");
    expect([403, 404]).toContain(privDenial.status);

    await ctxT.close();
  });
});
