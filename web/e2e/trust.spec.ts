/**
 * OWNER-ACTIVATION-001 and TRUST-ACCEPTANCE-001 through the rendered UI (desktop project).
 * Steps checked through fetch() from inside the signed-in page are marked "[api-layer]"
 * in the step title; everything else is a DOM interaction with an observable UI outcome.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import {
  OWNER,
  apiFromPage,
  captured,
  capturedCount,
  enterCode,
  expectSignedIn,
  linkContact,
  registerContact,
  shot,
  signIn,
  signOut,
  unique,
} from "./support";

test.describe.configure({ mode: "serial" });

/** Refused: 403, or 404 where the server does not disclose that the record exists. */
const DENIED = [403, 404];

const admin = unique("trustadmin");
const staff = unique("schoolstaff");
const otherAdmin = unique("otheradmin");
const state: {
  ownerUserId?: number;
  trustA?: number;
  trustAVersion?: number;
  trustB?: number;
  schoolMain?: number;
  schoolBranch?: number;
} = {};

// The Super Administrator stays signed in across the serial tests in one browser context,
// as a real user would, so the run stays inside the per-IP code-issue limits.
let adminContext: BrowserContext;
let adminPage: Page;

test.afterAll(async () => {
  await adminContext?.close();
});

async function signInWithEmailCode(page: Page, email: string) {
  await page.goto("/");
  await page.getByLabel("Username, email or mobile number").fill(email);
  const before = capturedCount(email);
  const codeBtn = page.getByRole("button", { name: "Email me a sign-in code instead" });
  await expect(codeBtn).toBeEnabled({ timeout: 30_000 });
  await codeBtn.click();
  await enterCode(page, await captured(email, before), "Sign in");
  await expectSignedIn(page);
}

async function ownerSignIn(page: Page) {
  await signIn(page, OWNER.username, OWNER.password);
  await expectSignedIn(page);
}

async function acceptInvitation(page: Page, trustName: string) {
  await page.goto("/trusts");
  await page.getByRole("button", { name: `Accept invitation to ${trustName}` }).click();
  await expect(page.getByRole("link", { name: new RegExp(trustName) }).first()).toBeVisible();
}

test("owner activation: pending until the email is verified, then platform access only", async ({ page }) => {
  expect(OWNER.username, "run through infrastructure/e2e-environment.ps1").not.toBe("");
  await ownerSignIn(page);
  await expect(page).toHaveURL(/\/account\/contacts$/);
  await page.goto("/trusts/platform");
  await expect(page.getByText("Verify your email to activate platform access")).toBeVisible();
  await shot(page, "10-owner-activation-pending");
  await expect(page.getByRole("heading", { name: "Platform administration" })).toHaveCount(0);
  await test.step("[api-layer] pending owner is refused platform actions", async () => {
    const r = await apiFromPage(page, "POST", "/api/v1/organizations", {
      legal_name: "Pending Owner Synthetic Trust",
      display_name: "Pending",
      timezone: "Asia/Kolkata",
    });
    expect(r.status).toBe(403);
  });

  await linkContact(page, "email", OWNER.email);
  await page.goto("/trusts/platform");
  await expect(page.getByRole("heading", { name: "Platform administration" })).toBeVisible();
  await shot(page, "11-owner-platform-active");
  const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
  state.ownerUserId = (me.json?.user as { id: number }).id;
  expect(me.json?.platform_activation_pending).toBe(false);
  expect(me.json?.memberships).toEqual([]);
  // The owner holds no tenant data.
  await page.goto("/trusts");
  await expect(page.getByText("Trust records are private to each Trust")).toBeVisible();
  await signOut(page);
  // After verification the owner signs in with the email and the CLI-set password.
  await signIn(page, OWNER.email, OWNER.password);
  await expect(page).toHaveURL(/\/platform$/);
  await signOut(page);
});

test("owner registers a Trust and appoints its first Super Administrator", async ({ page }) => {
  await ownerSignIn(page);
  await page.goto("/trusts/new");
  await page.getByLabel("Legal name").fill(`Sunrise Synthetic Education Trust ${admin.username}`);
  await page.getByLabel("Display name").fill("Sunrise Trust");
  await page.getByRole("button", { name: "Register Trust" }).click();
  await expect(page.getByRole("heading", { name: "Trust registered" })).toBeVisible();
  const notice = await page.getByText(/Trust ID \d+, record version \d+/).textContent();
  const [, id, version] = /Trust ID (\d+), record version (\d+)/.exec(notice ?? "")!;
  state.trustA = Number(id);
  state.trustAVersion = Number(version);
  await page.getByLabel("First Super Administrator’s email").fill(admin.email);
  await page.getByRole("button", { name: "Appoint Super Administrator" }).click();
  await expect(page.getByText(/invitation to be the first Super Administrator was recorded/)).toBeVisible();
  await shot(page, "12-trust-registered");

  // A second Trust for isolation checks.
  await page.goto("/trusts/new");
  await page.getByLabel("Legal name").fill(`Riverside Synthetic Trust ${admin.username}`);
  await page.getByLabel("Display name").fill("Riverside Trust");
  await page.getByRole("button", { name: "Register Trust" }).click();
  await expect(page.getByRole("heading", { name: "Trust registered" })).toBeVisible();
  const second = await page.getByText(/Trust ID \d+/).textContent();
  state.trustB = Number(/Trust ID (\d+)/.exec(second ?? "")![1]);
  await page.getByLabel("First Super Administrator’s email").fill(otherAdmin.email);
  await page.getByRole("button", { name: "Appoint Super Administrator" }).click();
  await expect(page.getByText(/was recorded/)).toBeVisible();

  // Standalone school onboarding.
  await page.goto("/trusts/onboard-school");
  await page.getByLabel("School code").fill(`VID${String(Date.now()).slice(-5)}`);
  await page.getByLabel("Legal name").fill(`Vidya Synthetic Standalone School ${admin.username}`);
  await page.getByLabel("Display name").fill("Vidya School");
  await page.getByLabel("Contact email").fill(`office.${admin.email}`);
  await page.getByRole("button", { name: "Onboard school" }).click();
  await expect(page.getByRole("heading", { name: "School onboarded" })).toBeVisible();
  await shot(page, "13-standalone-onboarded");
  await signOut(page);
});

test("Super Administrator registers, verifies email, accepts and builds the Trust", async ({ browser }) => {
  adminContext = await browser.newContext();
  adminPage = await adminContext.newPage();
  const page = adminPage;
  await registerContact(page, admin.email, "Anita", "Desai");
  await signInWithEmailCode(page, admin.email);
  await acceptInvitation(page, "Sunrise Trust");
  await shot(page, "14-admin-accepted");

  await page.goto(`/trusts/${state.trustA}/schools`);
  for (const [code, name] of [
    ["MAIN01", "Sunrise Main School"],
    ["BRAN01", "Sunrise Branch School"],
  ]) {
    await page.getByRole("button", { name: "Add a school" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("School code").fill(code);
    await dialog.getByLabel("Legal name").fill(`${name} Synthetic`);
    await dialog.getByLabel("Display name").fill(name);
    await dialog.getByRole("button", { name: "Add school" }).click();
    await expect(page.getByText(`${name} was added.`)).toBeVisible();
  }
  await expect(page.getByRole("table", { name: "Schools" }).getByRole("row")).toHaveCount(3);
  await shot(page, "15-schools");
  await test.step("[api-layer] read school IDs (the UI does not display them yet)", async () => {
    const r = await apiFromPage(page, "GET", `/api/v1/organizations/${state.trustA}/schools?limit=25&offset=0`);
    const items = (r.json?.items ?? []) as { id: number; school_code: string }[];
    state.schoolMain = items.find((s) => s.school_code === "MAIN01")!.id;
    state.schoolBranch = items.find((s) => s.school_code === "BRAN01")!.id;
  });

  await page.goto(`/trusts/${state.trustA}/roles/new`);
  await page.getByLabel("Role name").fill("School Viewer");
  await page.getByRole("checkbox", { name: "View the organization", exact: true }).check();
  await page.getByRole("checkbox", { name: "View schools" }).check();
  await page.getByRole("button", { name: "Create role" }).click();
  await expect(page.getByRole("heading", { name: "School Viewer" })).toBeVisible();

  await page.goto(`/trusts/${state.trustA}/staff`);
  await page.getByRole("button", { name: "Invite staff member" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Email").fill(staff.email);
  await dialog.getByLabel("Role").selectOption({ label: "School Viewer" });
  await dialog.getByLabel("Applies to").selectOption("SCHOOL");
  await dialog.getByLabel("School").selectOption({ value: String(state.schoolMain) });
  await dialog.getByRole("button", { name: "Create invitation" }).click();
  await expect(page.getByRole("table", { name: "Staff invitations" }).getByText(staff.email)).toBeVisible();
  await shot(page, "16-staff-invited");

  await test.step("[api-layer] the Trust A administrator cannot read Trust B", async () => {
    expect((await apiFromPage(page, "GET", `/api/v1/organizations/${state.trustB}`)).status).toBe(403);
  });
  await page.goto(`/trusts/${state.trustB}`);
  await expect(page.getByText(/not one of your workspaces|don’t have access|do not have access/i).first()).toBeVisible();
  await expect(page.getByText("Riverside Trust")).toHaveCount(0);
});

test("school-scoped staff member sees only the assigned school", async ({ page }) => {
  await registerContact(page, staff.email, "Rahul", "Iyer");
  await signInWithEmailCode(page, staff.email);
  await acceptInvitation(page, "Sunrise Trust");
  await page.goto(`/trusts/${state.trustA}/schools`);
  await expect(page.getByText("Sunrise Main School", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Sunrise Branch School", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add a school" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Roles" })).toHaveCount(0);
  await shot(page, "17-staff-school-scope");
  await test.step("[api-layer] denials outside the granted school and permissions", async () => {
    expect(DENIED).toContain((await apiFromPage(page, "GET", `/api/v1/organizations/${state.trustA}/schools/${state.schoolBranch}`)).status);
    expect(DENIED).toContain((await apiFromPage(page, "GET", `/api/v1/organizations/${state.trustA}/roles`)).status);
    expect(DENIED).toContain((await apiFromPage(page, "POST", `/api/v1/organizations/${state.trustA}/schools`, {
      school_code: "ROGUE1", legal_name: "Rogue", display_name: "Rogue",
    })).status);
    expect(DENIED).toContain((await apiFromPage(page, "GET", `/api/v1/organizations/${state.trustB}`)).status);
  });
  await signOut(page);
});

test("support access is enforced: none by default, granted actions only, while active", async ({ browser }) => {
  const ownerContext = await browser.newContext();
  const owner = await ownerContext.newPage();
  await ownerSignIn(owner);
  state.ownerUserId ??= ((await apiFromPage(owner, "GET", "/api/v1/auth/me")).json?.user as { id: number }).id;
  // The operator names the grant on each request (X-Support-Grant-Id). Today only
  // GET /organizations/{id} accepts a grant over HTTP, and there is no operator-side screen
  // for working under one, so these are API-layer checks of that route.
  const trustARecord = `/api/v1/organizations/${state.trustA}`;
  const asSupport = (url: string, grantId: number) =>
    apiFromPage(owner, "GET", url, undefined, "session", { "X-Support-Grant-Id": String(grantId) });
  await test.step("[api-layer] the owner cannot read Trust A without support access", async () => {
    expect(DENIED).toContain((await apiFromPage(owner, "GET", trustARecord)).status);
  });

  // The customer's Super Administrator gives support access through the UI.
  const page = adminPage;
  await page.goto(`/trusts/${state.trustA}/support`);
  await page.getByLabel("Support person’s number").fill(String(state.ownerUserId));
  await page.getByLabel("Why is access needed?").fill("Synthetic acceptance check of support access");
  await page.getByRole("checkbox", { name: "View the organization", exact: true }).check();
  await page.getByRole("button", { name: "Authorize support access" }).click();
  await expect(page.getByRole("table", { name: "Support access" })).toBeVisible();
  await shot(page, "18-support-granted");
  let grantId = 0;
  await test.step("[api-layer] read the grant number shown to support staff", async () => {
    const r = await apiFromPage(page, "GET", `/api/v1/organizations/${state.trustA}/support-grants`);
    const items = (r.json?.items ?? []) as { id: number; status: string }[];
    grantId = items.find((g) => g.status === "ACTIVE")!.id;
  });

  await test.step("[api-layer] granted action allowed under the grant; nothing else", async () => {
    expect(DENIED).toContain((await apiFromPage(owner, "GET", trustARecord)).status); // grant not named
    expect((await asSupport(trustARecord, grantId)).status).toBe(200);
    // The grant belongs to Trust A only.
    expect(DENIED).toContain((await asSupport(`/api/v1/organizations/${state.trustB}`, grantId)).status);
    // A grant number that does not exist is refused.
    expect(DENIED).toContain((await asSupport(trustARecord, grantId + 1000)).status);
  });

  // Withdraw it in the UI; access ends.
  await page.getByRole("button", { name: /^Withdraw/ }).first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Withdraw access" }).click();
  const grants = page.getByRole("table", { name: "Support access" });
  await expect(grants.getByRole("cell", { name: "Removed", exact: true })).toBeVisible();
  await expect(grants.getByRole("button", { name: "Withdraw" })).toHaveCount(0);
  await test.step("[api-layer] access ends after withdrawal", async () => {
    expect(DENIED).toContain((await asSupport(trustARecord, grantId)).status);
  });
  await ownerContext.close();
});

test("approvals screen and Trust lifecycle: deactivation blocks work, reactivation restores", async ({ browser }) => {
  const page = adminPage;
  await page.goto(`/trusts/${state.trustA}/approvals`);
  // No production approval policy is registered yet (engine verified by backend fixtures only):
  // the screen opens and shows no requests.
  await expect(page.getByRole("heading", { name: "Approval requests" })).toBeVisible();
  await expect(page.getByText(/^No (approval )?requests/).first()).toBeVisible();

  await test.step("[api-layer] current record version (shown to the owner only after a change)", async () => {
    const r = await apiFromPage(page, "GET", `/api/v1/organizations/${state.trustA}`);
    state.trustAVersion = r.json?.row_version as number;
  });
  const ownerContext = await browser.newContext();
  const owner = await ownerContext.newPage();
  await ownerSignIn(owner);
  for (const [action, verb] of [
    ["deactivate", "Deactivate"],
    ["activate", "Reactivate"],
  ] as const) {
    await owner.goto("/trusts/platform");
    await owner.getByLabel("Trust ID", { exact: true }).fill(String(state.trustA));
    await owner.getByLabel("Record version").fill(String(state.trustAVersion));
    await owner.getByLabel("Action").selectOption(action);
    await owner.getByLabel("Reason").fill(`Synthetic lifecycle check: ${action}`);
    await owner.getByRole("button", { name: `${verb} Trust…` }).click();
    await owner.getByRole("dialog").getByRole("button", { name: `${verb} Trust` }).click();
    const done = owner.getByText(/is now (active|inactive)\. Its record version is \d+/);
    await expect(done).toContainText(action === "deactivate" ? "is now inactive" : "is now active");
    state.trustAVersion = Number(/record version is (\d+)/.exec((await done.textContent()) ?? "")![1]);

    await page.goto(`/trusts/${state.trustA}/schools`);
    if (action === "deactivate") {
      await expect(page.getByText(/inactive|access|not available/i).first()).toBeVisible();
      await shot(page, "19-trust-inactive");
      await test.step("[api-layer] changes refused while inactive", async () => {
        const r = await apiFromPage(page, "POST", `/api/v1/organizations/${state.trustA}/schools`, {
          school_code: "LATE01", legal_name: "Late Synthetic", display_name: "Late",
        });
        expect(r.status).toBeGreaterThanOrEqual(400);
      });
    } else {
      await expect(page.getByText("Sunrise Main School", { exact: true }).first()).toBeVisible();
    }
  }
  await ownerContext.close();
  await signOut(page);
});
