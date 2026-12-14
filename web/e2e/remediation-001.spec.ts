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

async function turnstileSignIn(page: Page, identifier: string, password: string) {
  const entry =
    identifier === OWNER.username || identifier === OWNER.email ? "/platform" : "/";
  await page.goto(entry);
  await page.getByLabel(ID_LABEL).fill(identifier);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const submit = page.getByRole("button", { name: "Sign in" });
  await expect(submit).toBeEnabled({ timeout: 30_000 });
  await submit.click();
  await expect(page.getByRole("button", { name: /^Sign out$/i }).first()).toBeVisible({ timeout: 15_000 });
}

async function registerUsername(page: Page, username: string, first: string, last: string) {
  await page.goto("/register");
  await page.getByLabel("First name").fill(first);
  await page.getByLabel("Last name").fill(last);
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  const btn = page.getByRole("button", { name: "Create account" });
  await expect(btn).toBeEnabled({ timeout: 30_000 });
  await btn.click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
}

test.describe("FOUNDATION-REGRESSION-REMEDIATION-001 Verification", () => {
  test("REM-01: Empty /dashboard shell (FIX-001), Profile Name (FIX-015) & Mobile .pa-backdrop a11y (FIX-005)", async ({ page }) => {
    const user = unique("remuser");
    await registerUsername(page, user.username, "Aarav", "Nair");
    await turnstileSignIn(page, user.username, PASSWORD);

    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByText("No active institution")).toBeVisible();
    // FIX-001: AppShell/WorkspaceShell header, Sign out, My Account, and legal footer present
    await expect(page.getByTestId("empty-workspace-shell")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Sign out$/i }).first()).toBeVisible();
    await expect(page.getByRole("link", { name: "My Account" }).first()).toBeVisible();
    await expect(page.getByTestId("legal-footer").filter({ visible: true })).toBeVisible();

    // FIX-005: Mobile .pa-backdrop aria-label & aria-hidden toggle
    await page.setViewportSize({ width: 375, height: 812 });
    const backdrop = page.locator("button.pa-backdrop").first();
    await expect(backdrop).toHaveAttribute("aria-hidden", "true");
    await page.getByRole("button", { name: "Open navigation" }).click();
    await expect(backdrop).toHaveAttribute("aria-hidden", "false");
    await expect(backdrop).toHaveAttribute("aria-label", "Close navigation");
    await backdrop.click();
    await expect(backdrop).toHaveAttribute("aria-hidden", "true");
    await page.setViewportSize({ width: 1280, height: 860 });

    // FIX-015: Profile name update in /account
    await page.goto("/account");
    await expect(page.getByTestId("account-profile-name")).toHaveText("Aarav Nair");
    await page.getByRole("button", { name: "Edit name" }).click();
    await page.getByLabel("First name").fill("Vikram");
    await page.getByLabel("Last name").fill("Desai");
    await page.getByRole("button", { name: "Save name" }).click();
    await expect(page.getByText("Your profile name was updated.")).toBeVisible();
    await expect(page.getByTestId("account-profile-name")).toHaveText("Vikram Desai");
    await page.reload();
    await expect(page.getByTestId("account-profile-name")).toHaveText("Vikram Desai");
    await shot(page, "rem-01-profile-updated");

    // Sign out from /dashboard
    await page.goto("/dashboard");
    await page.getByRole("button", { name: /^Sign out$/i }).first().click();
    await expect(page.getByText("You have signed out.").filter({ visible: true })).toBeVisible();
  });

  test("REM-02: Legal publishing (FIX-003) & Context-specific Back CTA / Registration notice (FIX-002)", async ({ page }) => {
    await turnstileSignIn(page, OWNER.username, OWNER.password);
    await expect(page.getByRole("button", { name: /^Sign out$/i }).first()).toBeVisible({ timeout: 15_000 });
    await linkContact(page, "email", OWNER.email);

    // Publish Privacy Policy & wait for POST .../publish 200
    await page.goto("/platform/legal");
    await page.getByRole("button", { name: "New Draft" }).click();
    await page.getByLabel("Version label").fill("1.0-rem");
    await page.getByLabel(/^Text/).fill("## Privacy Notice\n\nSynthetic Remediation Privacy Policy.");
    await page.getByRole("button", { name: "Save draft" }).click();
    const drafts = page.getByTestId("legal-drafts");
    await expect(drafts).toContainText("1.0-rem");
    await drafts.getByRole("button", { name: "Publish", exact: true }).click();
    const pubRes = page.waitForResponse(
      (r) => r.url().includes("/api/v1/platform/legal/versions/") && r.url().endsWith("/publish") && r.request().method() === "POST",
    );
    await page.getByRole("button", { name: "Publish now" }).click();
    expect((await pubRes).status()).toBe(200);

    // Verify footer link on /platform carries ?from=platform
    const footerLink = page.getByTestId("platform-legal-links").getByRole("link", { name: "Privacy Policy" });
    await expect(footerLink).toHaveAttribute("href", "/legal/privacy-policy?from=platform");

    // Open legal page from Platform context -> orange Back CTA -> Back to Platform Administration
    await page.goto("/legal/privacy-policy?from=platform");
    await expect(page.getByText("Synthetic Remediation Privacy Policy.")).toBeVisible();
    const back = page.getByTestId("page-back");
    await expect(back).toBeVisible();
    await expect(back).toHaveAttribute("href", "/platform");
    await expect(back).toHaveAttribute("data-variant", "primary");
    await expect(back).toContainText("Back to Platform Administration");
    await shot(page, "rem-02-legal-back-cta");

    // Same-tab switching in LegalShell preserves ?from=platform
    const shellLink = page.getByTestId("platform-legal-links").getByRole("link", { name: "Terms of Service" });
    await expect(shellLink).toHaveAttribute("href", "/legal/terms-of-service?from=platform");
    expect(await shellLink.getAttribute("target")).toBeNull();

    // Unsafe external ?from= is ignored
    await page.goto("/legal/privacy-policy?from=https%3A%2F%2Fevil.example");
    await expect(page.getByTestId("page-back")).toHaveAttribute("href", "/platform");

    // Create Account collection notice (?context=register) renders NO Back CTA
    await page.goto("/legal/data-collection-notice?context=register");
    await expect(page.getByTestId("legal-page-layout")).toBeVisible();
    await expect(page.getByTestId("page-back")).toHaveCount(0);
  });

  test("REM-03: DEF-P3-001 Least-Privilege TrustShell, FIX-016 School Dropdown & Principal-to-Staff", async ({ page, browser }) => {
    await turnstileSignIn(page, OWNER.username, OWNER.password);
    await expect(page.getByRole("button", { name: /^Sign out$/i }).first()).toBeVisible({ timeout: 15_000 });

    const trustee = unique("remtr");
    const princ = unique("rempr");
    const staff = unique("remst");
    const trustName = `Rem Trust ${Date.now()}`;

    await page.goto("/platform/organizations/new");
    await page.getByLabel("Legal name").fill(trustName);
    await page.getByLabel("Display name").fill(trustName);
    await page.getByRole("button", { name: /Continue/i }).click();
    await page.getByLabel(/Email/i).first().fill(trustee.email);
    await page.getByRole("button", { name: /Continue/i }).click();
    await page.getByRole("button", { name: /Register Trust/i }).click();
    const res = page.getByTestId("wizard-result");
    await expect(res).toBeVisible();
    await res.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/platform\/organizations\/\d+/);
    const trustId = Number(new URL(page.url()).pathname.split("/").pop());

    // Trustee accepts, creates 2 schools, creates least-privilege role (NO organization.view)
    const ctxT = await browser.newContext();
    const pT = await ctxT.newPage();
    await registerUsername(pT, trustee.username, "Rohan", "Shah");
    await turnstileSignIn(pT, trustee.username, PASSWORD);
    await linkContact(pT, "email", trustee.email);
    await pT.goto("/trusts");
    await pT.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) }).click();
    await expect(pT.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) })).toHaveCount(0);

    await pT.goto(`/trusts/${trustId}/schools`);
    for (const [code, sName] of [["RMS1", "Rem School One"], ["RMS2", "Rem School Two"]]) {
      await pT.getByRole("button", { name: "Add a school" }).click();
      const dlg = pT.getByRole("dialog");
      await dlg.getByLabel("School code").fill(code);
      await dlg.getByLabel("Legal name").fill(sName);
      await dlg.getByLabel("Display name").fill(sName);
      await dlg.getByRole("button", { name: "Add school" }).click();
      await expect(pT.getByText(sName).first()).toBeVisible();
    }

    // Create school-scoped role WITHOUT organization.view
    await pT.goto(`/trusts/${trustId}/roles/new`);
    await pT.getByLabel("Role name").fill("Principal LeastPriv");
    for (const perm of [
      "View schools",
      "Change a school's names and contact details",
      "View campuses and school-campus history",
      "View members",
      "Invite staff into an assigned school",
      "View roles and who holds them",
      "Give and withdraw roles, within one's own permissions",
    ]) {
      await pT.getByRole("checkbox", { name: perm }).check();
    }
    await pT.getByRole("button", { name: "Create role" }).click();
    await expect(pT.getByRole("heading", { name: "Principal LeastPriv" })).toBeVisible();

    // FIX-016: Invite Principal using School Select dropdown by name ("Rem School One"), not numeric ID
    await pT.goto(`/trusts/${trustId}/staff`);
    await pT.getByRole("button", { name: "Invite staff member" }).click();
    const invDlg = pT.getByRole("dialog");
    await invDlg.getByLabel("Email").fill(princ.email);
    await invDlg.getByLabel("Role").selectOption({ label: "Principal LeastPriv" });
    await invDlg.getByLabel("Applies to").selectOption("SCHOOL");
    await invDlg.getByLabel("School").selectOption({ label: "Rem School One" });
    await invDlg.getByRole("button", { name: "Create invitation" }).click();
    await expect(pT.getByRole("table", { name: "Staff invitations" })).toContainText(princ.email);
    await ctxT.close();

    // Principal registers, accepts, accesses /trusts/{trustId}/schools WITHOUT organization.view (DEF-P3-001 fixed!)
    const ctxP = await browser.newContext();
    const pP = await ctxP.newPage();
    await registerUsername(pP, princ.username, "Meera", "Iyer");
    await turnstileSignIn(pP, princ.username, PASSWORD);
    await linkContact(pP, "email", princ.email);
    await pP.goto("/trusts");
    await pP.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) }).click();
    await expect(pP.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) })).toHaveCount(0);

    await pP.goto(`/trusts/${trustId}/schools`);
    await expect(pP.getByText("Rem School One").first()).toBeVisible();
    await expect(pP.getByText("Rem School Two")).toHaveCount(0);
    // Confirm Backend organization.view is still strictly 403
    const orgCheck = await apiFromPage(pP, "GET", `/api/v1/organizations/${trustId}`);
    expect(orgCheck.status).toBe(403);
    await shot(pP, "rem-03-def-p3-001-fixed");

    // Principal invites school staff using School dropdown
    await pP.goto(`/trusts/${trustId}/staff`);
    await pP.getByRole("button", { name: "Invite staff member" }).click();
    const pDlg = pP.getByRole("dialog");
    await pDlg.getByLabel("Email").fill(staff.email);
    await pDlg.getByLabel("Role").selectOption({ label: "Principal LeastPriv" });
    await pDlg.getByRole("button", { name: "Create invitation" }).click();
    await expect(pP.getByRole("table", { name: "Staff invitations" })).toContainText(staff.email);
    await ctxP.close();
  });

  test("REM-04: QA-P2-001B Delivery Retry (0025), QA-P2-001D PLATFORM_PRIVACY & QA-P1-006 Dev Launcher Restriction", async ({ page, browser }) => {
    await turnstileSignIn(page, OWNER.username, OWNER.password);
    await expect(page.getByRole("button", { name: /^Sign out$/i }).first()).toBeVisible({ timeout: 15_000 });

    // QA-P1-006: /platform/links restricted in production build
    await page.goto("/platform/links");
    await expect(page.getByText("Development links are restricted to local development environments.")).toBeVisible();

    // QA-P2-001B: Simulate controlled 503 delivery failure on operator invitation, then Retry
    const opFail = unique("remopfail");
    await page.goto("/platform/operators");
    await page.getByRole("tab", { name: "Invitations" }).click();
    let failFirst = true;
    await page.route("**/api/v1/platform/operator-invitations", async (route) => {
      if (route.request().method() === "POST" && failFirst) {
        failFirst = false;
        await route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ code: "SERVICE_UNAVAILABLE", message: "Simulated delivery adapter outage." }),
        });
        return;
      }
      await route.continue();
    });
    await page.getByTestId("invite-operator-email").fill(opFail.email);
    await page.getByTestId("invite-operator-submit").click();
    await expect(page.locator('.pa-callout[role="alert"]').first()).toContainText(/Simulated delivery adapter outage|unavailable/i);
    await page.unroute("**/api/v1/platform/operator-invitations");
    await page.getByTestId("invite-operator-submit").click();
    await expect(page.locator('[data-testid="operator-invitation-row"]').first()).toContainText(/Dispatched|Sent/i);

    // QA-P2-001D: Grant PLATFORM_PRIVACY to a new operator and verify /platform/privacy queue access
    const privOp = unique("remprivop");
    await page.getByTestId("invite-operator-email").fill(privOp.email);
    await page.getByLabel("Privacy").check();
    await page.getByTestId("invite-operator-submit").click();
    const privToken = await captured(privOp.email, 0);

    const ctxPriv = await browser.newContext();
    const pPriv = await ctxPriv.newPage();
    await registerUsername(pPriv, privOp.username, "Priya", "Menon");
    await turnstileSignIn(pPriv, privOp.username, PASSWORD);
    await linkContact(pPriv, "email", privOp.email);
    await pPriv.goto("/platform/invitations/accept");
    await pPriv.getByTestId("accept-invitation-token").fill(privToken);
    await pPriv.getByTestId("accept-invitation-submit").click();
    await expect(pPriv.getByText(/Invitation accepted/i)).toBeVisible();
    await pPriv.goto("/platform/privacy");
    await expect(pPriv.getByRole("heading", { level: 1, name: /Privacy/i })).toBeVisible();
    await ctxPriv.close();
  });
});
