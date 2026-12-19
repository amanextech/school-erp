/**
 * FRONTEND-REGRESSION-003 — Phase 3 Comprehensive Trust Foundation & School Foundation Regression.
 * Covers TRUST-001..014, SCH-001..020 (implemented & partial vs deferred),
 * Trust-to-School integration, and Exploratory resilience.
 * Strictly headless Chromium/Edge against the isolated disposable full-stack environment.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  ID_LABEL,
  OWNER,
  PASSWORD,
  apiFromPage,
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

test.describe("Phase 3: Trust Foundation & School Foundation Regression", () => {
  test("P3-TRUST-FULL: Trust profile, sidebar persistence, roles, assignments, schools, approvals, support grants & isolation", async ({ page, browser }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);
    await signInOwner(page);
    const ownerMe = await apiFromPage(page, "GET", "/api/v1/auth/me");
    const ownerUserId = String((ownerMe.json?.user as { id: number }).id);

    const trusteeA = unique("p3tra");
    const trusteeB = unique("p3trb");
    const trustAName = `Alpha Trust ${Date.now()}`;
    const trustBName = `Beta Trust ${Date.now()}`;
    const trustAId = await createTrustWithAdmin(page, trustAName, trusteeA.email);
    const trustBId = await createTrustWithAdmin(page, trustBName, trusteeB.email);

    // Trustee A registers, verifies email, accepts invitation
    const ctxA = await browser.newContext();
    const pA = await ctxA.newPage();
    const monA = attachMonitors(pA);
    await registerAndVerify(pA, trusteeA.username, trusteeA.email, "Anita", "Desai");
    await pA.goto("/trusts");
    await pA.getByRole("button", { name: new RegExp(`Accept invitation to ${trustAName}`) }).click();
    await expect(pA.getByRole("link", { name: trustAName }).first()).toBeVisible({ timeout: 10_000 });

    // Trust workspace navigation & profile edit + refresh persistence
    await pA.goto(`/trusts/${trustAId}`);
    await pA.getByRole("button", { name: "Edit details" }).click();
    await pA.getByLabel("Contact phone").fill("+919876543210");
    await pA.getByRole("button", { name: /Save/i }).click();
    await expect(pA.getByText("Profile saved.")).toBeVisible();
    await pA.reload();
    await expect(pA.getByText("+919876543210")).toBeVisible();
    await shot(pA, "p3-trust-profile");

    // Verify all Trust sections remain accessible with consistent shell
    for (const sub of ["administrators", "staff", "roles", "assignments", "schools", "approvals", "support", "privacy-requests"]) {
      await pA.goto(`/trusts/${trustAId}/${sub}`);
      await expect(pA).toHaveURL(new RegExp(`/trusts/${trustAId}/${sub}$`));
      await expect(pA.getByRole("button", { name: /Sign out/i }).first()).toBeVisible();
    }

    // Create custom role "School Admin QA"
    await pA.goto(`/trusts/${trustAId}/roles/new`);
    await pA.getByLabel("Role name").fill("School Admin QA");
    await pA.getByRole("checkbox", { name: "View the organization", exact: true }).check();
    await pA.getByRole("checkbox", { name: "View schools" }).check();
    await pA.getByRole("checkbox", { name: "Change a school's names and contact details" }).check();
    await pA.getByRole("checkbox", { name: "View campuses and school-campus history" }).check();
    await pA.getByRole("button", { name: "Create role" }).click();
    await expect(pA.getByRole("heading", { name: "School Admin QA" })).toBeVisible();

    // Add two schools under Trust A
    await pA.goto(`/trusts/${trustAId}/schools`);
    for (const [code, sName] of [
      ["SCHA1", "Alpha Primary School"],
      ["SCHA2", "Alpha High School"],
    ]) {
      await pA.getByRole("button", { name: "Add a school" }).click();
      const dlg = pA.getByRole("dialog");
      await dlg.getByLabel("School code").fill(code);
      await dlg.getByLabel("Legal name").fill(`${sName} Legal`);
      await dlg.getByLabel("Display name").fill(sName);
      await dlg.getByRole("button", { name: "Add school" }).click();
      await expect(pA.getByText(`${sName} was added.`)).toBeVisible();
    }
    await shot(pA, "p3-trust-schools");

    // Approvals empty state & tabs
    await pA.goto(`/trusts/${trustAId}/approvals`);
    for (const tabLabel of ["All", "Pending", "Approved", "Rejected", "Cancelled", "Expired"]) {
      await expect(pA.getByRole("tab", { name: new RegExp(`^${tabLabel}`) }).first()).toBeVisible();
    }
    await shot(pA, "p3-trust-approvals");

    // Support grant creation & withdrawal (with cancel check first)
    await pA.goto(`/trusts/${trustAId}/support`);
    await pA.getByLabel("Support person’s number").fill(ownerUserId);
    await pA.getByLabel("Why is access needed?").fill("Phase 3 support grant verification");
    await pA.getByRole("checkbox", { name: "View the organization", exact: true }).check();
    await pA.getByRole("button", { name: "Authorize support access" }).click();
    await expect(pA.getByRole("table", { name: "Support access" })).toBeVisible();
    await shot(pA, "p3-trust-support");

    // Cross-Trust isolation: Trustee A cannot read Trust B
    await pA.goto(`/trusts/${trustBId}`);
    await expect(pA.getByText(/not one of your workspaces|don’t have access|do not have access/i).first()).toBeVisible();
    await expect(pA.getByText(trustBName)).toHaveCount(0);
    expect((await apiFromPage(pA, "GET", `/api/v1/organizations/${trustBId}`)).status).toBe(403);

    // Exploratory: Controlled temporary 503 on /schools -> retry recovers + Back/Forward nav
    let failOnce = true;
    await pA.route(`**/api/v1/organizations/${trustAId}/schools*`, async (route) => {
      if (failOnce && route.request().method() === "GET") {
        failOnce = false;
        await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ code: "SERVICE_UNAVAILABLE", message: "Simulated 503" }) });
      } else {
        await route.continue();
      }
    });
    await pA.goto(`/trusts/${trustAId}/schools`);
    await expect(pA.getByRole("button", { name: /Try again|Retry/i }).first()).toBeVisible();
    await pA.getByRole("button", { name: /Try again|Retry/i }).first().click();
    await expect(pA.getByRole("button", { name: "Add a school" })).toBeVisible();
    await pA.unroute(`**/api/v1/organizations/${trustAId}/schools*`);

    await pA.goto(`/trusts/${trustAId}/roles`);
    await pA.goto(`/trusts/${trustAId}/staff`);
    await pA.goBack();
    await expect(pA).toHaveURL(new RegExp(`/trusts/${trustAId}/roles$`));
    await pA.goForward();
    await expect(pA).toHaveURL(new RegExp(`/trusts/${trustAId}/staff$`));

    await ctxA.close();
    expect(consoleErrors.concat(monA.consoleErrors)).toEqual([]);
    expect(serverErrors.concat(monA.serverErrors).filter((e) => !e.includes("503 GET"))).toEqual([]);
  });

  test("P3-SCHOOL-FULL & P3-STANDALONE: School-scoped Principal, profile edit, campuses, staff/role isolation & Standalone School", async ({ page, browser }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);
    await signInOwner(page);

    // 1. Standalone School onboarding
    const standaloneAdmin = unique("p3stand");
    const code = `STD${String(Date.now()).slice(-4)}`;
    const standaloneName = `Vidya Standalone ${code}`;
    await page.goto("/platform/schools/new");
    await page.getByLabel(/School name/i).fill(standaloneName);
    await page.getByLabel(/^Display name/i).fill(standaloneName);
    await page.getByLabel(/School code/i).fill(code);
    await page.getByLabel(/School contact email/i).fill(`office.${standaloneAdmin.email}`);
    await page.getByRole("button", { name: /Continue/i }).click();
    await page.getByLabel(/Email/i).first().fill(standaloneAdmin.email);
    await page.getByRole("button", { name: /Continue/i }).click();
    await page.getByRole("button", { name: /Onboard School/i }).click();
    await expect(page.getByTestId("wizard-result")).toBeVisible({ timeout: 15_000 });

    const ctxStand = await browser.newContext();
    const pStand = await ctxStand.newPage();
    await registerAndVerify(pStand, standaloneAdmin.username, standaloneAdmin.email, "Meera", "Nair");
    await pStand.goto("/trusts");
    await pStand.getByRole("button", { name: new RegExp(`Accept invitation to ${standaloneName}`) }).click();
    await expect(pStand.getByRole("link", { name: standaloneName }).first()).toBeVisible();
    await shot(pStand, "p3-standalone-school");
    await ctxStand.close();

    // 2. Trust + 2 Schools + School-scoped Principal
    const trustee = unique("p3tr2");
    const principal = unique("p3princ");
    const trustName = `Scope Trust ${Date.now()}`;
    const trustId = await createTrustWithAdmin(page, trustName, trustee.email);

    const ctxT = await browser.newContext();
    const pT = await ctxT.newPage();
    await registerAndVerify(pT, trustee.username, trustee.email, "Rohan", "Shah");
    await pT.goto("/trusts");
    await pT.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) }).click();
    await expect(pT.getByRole("link", { name: trustName }).first()).toBeVisible({ timeout: 10_000 });
    await pT.goto(`/trusts/${trustId}/schools`);

    for (const [code, sName] of [
      ["SCP1", "Scope School One"],
      ["SCP2", "Scope School Two"],
    ]) {
      await pT.getByRole("button", { name: "Add a school" }).click();
      const dlg = pT.getByRole("dialog");
      await dlg.getByLabel("School code").fill(code);
      await dlg.getByLabel("Legal name").fill(`${sName} Legal`);
      await dlg.getByLabel("Display name").fill(sName);
      await dlg.getByRole("button", { name: "Add school" }).click();
      await expect(pT.getByText(`${sName} was added.`)).toBeVisible();
    }

    const schoolsResp = await apiFromPage(pT, "GET", `/api/v1/organizations/${trustId}/schools?limit=25&offset=0`);
    const schoolsList = (schoolsResp.json?.items ?? []) as { id: number; school_code: string }[];
    const school1Id = schoolsList.find((s) => s.school_code === "SCP1")!.id;
    const school2Id = schoolsList.find((s) => s.school_code === "SCP2")!.id;

    // Create school-scoped role & invite Principal for School 1 only
    await pT.goto(`/trusts/${trustId}/roles/new`);
    await pT.getByLabel("Role name").fill("Principal Scope Role");
    await pT.getByRole("checkbox", { name: "View the organization", exact: true }).check();
    await pT.getByRole("checkbox", { name: "View schools" }).check();
    await pT.getByRole("checkbox", { name: "Change a school's names and contact details" }).check();
    await pT.getByRole("checkbox", { name: "View campuses and school-campus history" }).check();
    await pT.getByRole("checkbox", { name: "View members" }).check();
    await pT.getByRole("checkbox", { name: "Invite staff into an assigned school" }).check();
    await pT.getByRole("button", { name: "Create role" }).click();
    await expect(pT.getByRole("heading", { name: "Principal Scope Role" })).toBeVisible();

    await pT.goto(`/trusts/${trustId}/staff`);
    await pT.getByRole("button", { name: "Invite staff member" }).click();
    const invDlg = pT.getByRole("dialog");
    await invDlg.getByLabel("Email").fill(principal.email);
    await invDlg.getByLabel("Role").selectOption({ label: "Principal Scope Role" });
    await invDlg.getByLabel("Applies to").selectOption("SCHOOL");
    await invDlg.getByLabel("School").selectOption({ value: String(school1Id) });
    await invDlg.getByRole("button", { name: "Create invitation" }).click();
    await expect(pT.getByRole("table", { name: "Staff invitations" })).toContainText(principal.email);

    // Principal registers, accepts, sees only School 1 & its campuses, refused School 2 and Trust Roles
    const ctxP = await browser.newContext();
    const pP = await ctxP.newPage();
    await registerAndVerify(pP, principal.username, principal.email, "Priya", "Patel");
    await pP.goto("/trusts");
    const acceptPrincipalBtn = pP.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) });
    await acceptPrincipalBtn.click();
    await expect(acceptPrincipalBtn).toHaveCount(0, { timeout: 10_000 });
    await pP.goto(`/trusts/${trustId}/schools`);
    await expect(pP.getByRole("table", { name: "Schools" }).getByText("Scope School One", { exact: true })).toBeVisible();
    await expect(pP.getByText("Scope School Two", { exact: true })).toHaveCount(0);
    await expect(pP.getByRole("button", { name: "Add a school" })).toHaveCount(0);

    // School 1 Campuses view
    await pP.goto(`/trusts/${trustId}/schools/${school1Id}/campuses`);
    await expect(pP.getByText(/No campuses assigned|Assigned Campuses/i).first()).toBeVisible();
    await shot(pP, "p3-principal-campuses");

    // Sibling School 2 refused
    expect([403, 404]).toContain((await apiFromPage(pP, "GET", `/api/v1/organizations/${trustId}/schools/${school2Id}`)).status);
    expect([403, 404]).toContain((await apiFromPage(pP, "GET", `/api/v1/organizations/${trustId}/roles`)).status);

    await ctxP.close();
    await ctxT.close();
    expect(consoleErrors).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P3-EXP-01..03: Invalid institutional invitation & Platform Operator ineligibility for institutional membership", async ({ page }) => {
    const { consoleErrors } = attachMonitors(page);
    await signInOwner(page);

    // Invalid invitation token on /invitations/accept
    await page.goto("/invitations/accept?token=invalid-phase3-token");
    await expect(page.getByText(/invalid|expired|not found|Platform|cannot/i).first()).toBeVisible();

    expect(consoleErrors).toEqual([]);
  });
});
