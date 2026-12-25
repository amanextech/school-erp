/**
 * RBAC-FE-BATCH-003 — real-backend browser verification of delegation, lifecycle, audit and
 * integration. Runs only on an isolated disposable stack seeded with seed-rbac-fe-batch-003.py.
 * The journeys share state and run in order. Every screenshot is taken after the assertions for
 * the state it shows, so a file named PASS was asserted.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";
import path from "node:path";

import { expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_RBAC_PASSWORD ?? "";
const VIEWPORTS = {
  desktop: { width: 1440, height: 900 },
  tablet: { width: 768, height: 1024 },
  mobile: { width: 390, height: 844 },
} as const;

async function shot(page: Page, folder: string, activity: string, ac: string, user: string, scenario: string) {
  const dir = process.env.E2E_REPORT_DIR;
  if (!dir) return;
  const { width, height } = page.viewportSize()!;
  await page.screenshot({
    path: path.join(dir, "screenshots", folder, `${activity}_${ac}_${user}_${width}x${height}_${scenario}_PASS.png`),
    fullPage: true,
  });
}

/** The same state at the three required widths, checking that the page never scrolls sideways. */
async function shots(page: Page, activity: string, ac: string, user: string, scenario: string) {
  for (const device of ["desktop", "tablet", "mobile"] as const) {
    await page.setViewportSize(VIEWPORTS[device]);
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(extra, `${scenario} scrolls sideways at ${device}`).toBeLessThanOrEqual(1);
    await shot(page, device, activity, ac, user, scenario);
  }
  await page.setViewportSize(VIEWPORTS.desktop);
}

/** A signed-in page of its own, remembering the workspace header the application sends. */
async function open(browser: Browser, username: string) {
  const context = await browser.newContext({ baseURL: process.env.E2E_BASE_URL, viewport: VIEWPORTS.desktop });
  const page = await context.newPage();
  const session = { workspace: "" };
  page.on("request", (r) => {
    const token = r.headers()["x-workspace-context"];
    if (token && /\/api\/v1\/organizations\/\d+/.test(r.url())) session.workspace = token;
  });
  await signIn(page, username, PW);
  await expectSignedIn(page);
  return { page, session, context };
}

/** A direct request, with the same CSRF and workspace headers the application would send. */
async function api(page: Page, workspace: string, method: string, url: string, body?: unknown) {
  return page.evaluate(
    async ({ workspace, method, url, body }) => {
      const headers: Record<string, string> = workspace ? { "X-Workspace-Context": workspace } : {};
      if (method !== "GET") {
        const token = await (await fetch("/api/v1/auth/csrf")).json();
        headers[token.header_name] = token.csrf_token;
        headers["Content-Type"] = "application/json";
      }
      const r = await fetch(`/api/v1${url}`, { method, headers, body: body ? JSON.stringify(body) : undefined });
      return { status: r.status, body: await r.json().catch(() => null) };
    },
    { workspace, method, url, body },
  );
}

const ids = { org: 0, school: 0, schoolB: 0, members: {} as Record<string, number> };
const dialog = (page: Page) => page.getByRole("dialog");
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });
const table = (page: Page, name: string) => page.getByRole("table", { name });
const row = (page: Page, name: string, text: string) => table(page, name).getByRole("row").filter({ hasText: text });
const ALPHA = "RBAC School Alpha";
const day = (offset: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));

async function delegate(page: Page, person: string, code: string, reason: string, extra?: () => Promise<void>) {
  await page.getByRole("button", { name: "Delegate permission" }).click();
  await dialog(page).getByLabel("Colleague").selectOption({ label: person });
  await dialog(page).getByLabel("Responsibility").selectOption(code);
  if (extra) await extra();
  else await dialog(page).getByLabel("Last day").fill(day(3));
  await dialog(page).getByLabel("Reason").fill(reason);
  await dialog(page).getByRole("button", { name: "Delegate", exact: true }).click();
  await expect(dialog(page)).toHaveCount(0);
}

async function end(page: Page, button: RegExp, reason: string) {
  await page.getByRole("button", { name: button }).click();
  await dialog(page).getByLabel("Reason").fill(reason);
  await dialog(page).getByRole("button", { name: "Revoke delegation" }).click();
  await expect(page.getByText("Delegation ended.", { exact: true })).toBeVisible();
}

async function delegationsFor(browser: Browser, school: string) {
  const admin = await open(browser, "rbac.trust1");
  await admin.page.goto(`/trusts/${ids.org}/delegations`);
  await admin.page.getByLabel("School", { exact: true }).selectOption({ label: school });
  return admin;
}

test.describe.serial("RBAC-FE-BATCH-003", () => {
  test.skip(!PW, "E2E_RBAC_PASSWORD is not set");

  test("US-01 US-02 US-03 US-04 US-07 US-10: temporary, continuing, scheduled, expired and revoked", async ({ browser }) => {
    const admin = await open(browser, "rbac.trust1");
    const page = admin.page;
    ids.org = (await api(page, "", "GET", "/auth/me")).body.memberships[0].organization_id;
    await page.goto(`/trusts/${ids.org}/staff`);
    await expect.poll(() => admin.session.workspace).not.toBe("");
    const members = (await api(page, admin.session.workspace, "GET", `/organizations/${ids.org}/members?limit=100`)).body;
    for (const m of members.items) ids.members[String(m.login_email).split("@")[0]] = m.membership_id;
    const schools = (await api(page, admin.session.workspace, "GET", `/organizations/${ids.org}/schools?limit=100`)).body;
    ids.school = schools.items.find((s: { school_code: string }) => s.school_code === "RBAC-A").id;
    ids.schoolB = schools.items.find((s: { school_code: string }) => s.school_code === "RBAC-B").id;

    await page.getByRole("link", { name: "Delegation", exact: true }).first().click();
    await page.getByLabel("School", { exact: true }).selectOption({ label: ALPHA });
    await expect(row(page, "Delegated permissions", "Synthetic cover that has ended")).toContainText("Expired");
    await expect(page.getByRole("button", { name: /^Revoke campus.view/ })).toHaveCount(0);

    // Keyboard only: the dialog opens with Enter, is labelled, and Escape returns focus to its button.
    const opener = page.getByRole("button", { name: "Delegate permission" });
    await opener.focus();
    await page.keyboard.press("Enter");
    await expect(dialog(page)).toHaveAccessibleName("Delegate permission");
    await expect(dialog(page).getByLabel("Colleague").getByRole("option", { name: "TrustOne Admin" })).toHaveCount(0);
    await dialog(page).getByRole("button", { name: "Delegate", exact: true }).click();
    await expect(dialog(page).getByText("Say why this is needed.")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await expect(opener).toBeFocused();

    const teacher = await open(browser, "rbac.classteacher");
    await teacher.page.goto("/dashboard");
    await expect(teacher.page.getByRole("link", { name: "Staff & Invitations" })).toHaveCount(0);

    await delegate(page, "Kavya Classteacher", "membership.view", "Cover for admissions week");
    await expect(page.getByText(/Kavya Classteacher currently holds .* through: 1 delegation\./)).toBeVisible();
    await expect(row(page, "Delegated permissions", "Cover for admissions week")).toContainText("Temporary");
    await expect(row(page, "Delegated permissions", "Cover for admissions week")).toContainText("Active");

    await delegate(page, "Sanjay Subjectteacher", "school.view", "Standing timetable help", async () => {
      await dialog(page).getByLabel("Duration").selectOption("CONTINUING");
      await expect(dialog(page)).toContainText("It is not permanent");
      await expect(dialog(page).getByLabel("Last day")).toHaveCount(0);
    });
    await expect(row(page, "Delegated permissions", "Standing timetable help")).toContainText("no fixed end date");

    await delegate(page, "Kavya Classteacher", "campus.view", "Next week cover", async () => {
      await dialog(page).getByLabel("First day").fill(day(2));
      await dialog(page).getByLabel("Last day").fill(day(4));
    });
    await expect(row(page, "Delegated permissions", "Next week cover")).toContainText("Scheduled");
    await expect(table(page, "Delegated permissions")).not.toContainText(/Member #\d/);
    await shots(page, "RBAC-029", "AC03-AC07", "TRUSTADMIN", "DELEGATIONS-ALL-STATES");

    await page.getByLabel("State").selectOption("SCHEDULED");
    await expect(table(page, "Delegated permissions").getByRole("row")).toHaveCount(2);
    await shot(page, "desktop", "RBAC-018", "AC01-AC05", "TRUSTADMIN", "SCHEDULED-ONLY");
    await end(page, /^Cancel campus.view/, "Plan changed");
    await page.getByLabel("State").selectOption("EXPIRED");
    await expect(table(page, "Delegated permissions")).toContainText("Synthetic cover that has ended");
    await shot(page, "desktop", "RBAC-018", "AC04", "TRUSTADMIN", "EXPIRED-ONLY");
    await page.getByLabel("State").selectOption("");

    // The colleague's open page picks the new authority up, then loses it on revocation.
    await teacher.page.reload();
    await teacher.page.getByRole("link", { name: "Staff & Invitations" }).first().click();
    await expect(teacher.page.getByText("rbac.staff2@synthetic.example")).toBeVisible();
    await end(page, /^Revoke membership.view for Kavya/, "Cover finished");
    await expect(page.getByText(/Kavya Classteacher does not currently hold/)).toBeVisible();
    await shot(page, "desktop", "RBAC-019", "AC01-AC04", "TRUSTADMIN", "REVOKED-NO-LONGER-HELD");
    const stale = await api(teacher.page, teacher.session.workspace, "GET", `/organizations/${ids.org}/members?school_id=${ids.school}`);
    expect([403, 409]).toContain(stale.status);
    await teacher.page.reload();
    await expect(teacher.page.getByText("rbac.staff2@synthetic.example")).toHaveCount(0);
    await shot(teacher.page, "security", "RBAC-022", "AC03-AC06", "CLASSTEACHER", "REVOKED-PAGE-EMPTY");

    // Overlap: the same permission is still held through a role.
    await end(page, /^Revoke school.view for Sanjay/, "Timetable finished");
    await expect(page.getByText(/Sanjay Subjectteacher currently holds .* through: 1 role\./)).toBeVisible();
    await expect(row(page, "Delegated permissions", "Standing timetable help")).toContainText("Revoked");
    await shots(page, "RBAC-019", "AC05-AC06", "TRUSTADMIN", "OVERLAPPING-DELEGATION");
    await admin.context.close();
    await teacher.context.close();
  });

  test("US-05 US-08: acting authority, protected responsibilities and subscription limits", async ({ browser }) => {
    const { page, session, context } = await delegationsFor(browser, ALPHA);
    await tab(page, "Acting authority").click();
    await page.getByRole("button", { name: "Arrange acting authority" }).click();
    await expect(dialog(page)).toContainText("acting for Priya Principal");
    const offered = dialog(page).getByLabel("Responsibility");
    await expect(offered.locator('option[value="school_principal.manage"]')).toHaveCount(0);
    await expect(offered.locator('option[value="role.assign"]')).toHaveCount(0);
    await dialog(page).getByLabel("Colleague").selectOption({ label: "Kavya Classteacher" });
    await offered.selectOption("membership.view");
    await dialog(page).getByLabel("Last day").fill(day(5));
    await dialog(page).getByLabel("Reason").fill("Principal on leave");
    await dialog(page).getByRole("button", { name: "Arrange", exact: true }).click();
    await expect(row(page, "Acting authority", "Principal on leave")).toContainText("Priya Principal");
    await expect(row(page, "Acting authority", "Principal on leave")).toContainText("Active");
    await shots(page, "RBAC-020", "AC01-AC02", "TRUSTADMIN", "ACTING-AUTHORITY");

    await expect.poll(() => session.workspace).not.toBe("");
    const refused = await api(page, session.workspace, "POST", `/organizations/${ids.org}/schools/${ids.school}/acting-authority`, {
      acting_for_membership_id: ids.members["rbac.principal"],
      recipient_membership_id: ids.members["rbac.classteacher"],
      permission_code: "role.assign",
      reason: "Should be refused",
      ends_at: `${day(5)}T23:59:59+05:30`,
    });
    expect(refused.status).toBe(403);
    expect(refused.body.code).toBeTruthy();
    await page.getByRole("button", { name: /^Revoke membership.view for Kavya/ }).click();
    await dialog(page).getByLabel("Reason").fill("Principal returned");
    await dialog(page).getByRole("button", { name: "Revoke delegation" }).click();
    await expect(row(page, "Acting authority", "Principal on leave")).toContainText("Revoked");
    await shot(page, "desktop", "RBAC-020", "AC03-AC06", "TRUSTADMIN", "ACTING-ENDED");

    // Subscription: School Beta has no student module; the same choice is open at School Alpha.
    await tab(page, "Delegated permissions").click();
    await page.getByRole("button", { name: "Delegate permission" }).click();
    await expect(dialog(page).locator('option[value="student.view"]')).not.toHaveText(/module not available/);
    await page.keyboard.press("Escape");
    await page.getByLabel("School", { exact: true }).selectOption({ label: "RBAC School Beta" });
    await page.getByRole("button", { name: "Delegate permission" }).click();
    const unavailable = dialog(page).locator('option[value="student.view"]');
    await expect(unavailable).toHaveText(/module not available in this subscription/);
    await expect(unavailable).toBeDisabled();
    await shot(page, "security", "RBAC-025", "AC01-AC02", "TRUSTADMIN", "MODULE-NOT-SUBSCRIBED");
    await context.close();
  });

  test("US-06 US-09 US-11: leaving a School, history and refusals", async ({ browser }) => {
    const schoolAdmin = await open(browser, "rbac.school_a");
    await schoolAdmin.page.goto("/dashboard");
    await schoolAdmin.page.getByRole("link", { name: "Delegation", exact: true }).first().click();
    await delegate(schoolAdmin.page, "Kavya Classteacher", "membership.view", "Front office help");
    await expect(row(schoolAdmin.page, "Delegated permissions", "Front office help")).toContainText("Active");
    await shots(schoolAdmin.page, "RBAC-030", "AC06", "SCHOOLADMIN", "SCHOOL-DELEGATION");

    const admin = await open(browser, "rbac.trust1");
    const page = admin.page;
    await page.goto(`/trusts/${ids.org}/staff/${ids.members["rbac.school_a"]}`);
    await page.getByRole("button", { name: `Remove from ${ALPHA}` }).click();
    const held = dialog(page).getByRole("list", { name: "Access currently recorded" });
    await expect(held).toContainText("Delegated by them: membership.view");
    await expect(dialog(page)).toContainText("needs new role assignments there");
    await shots(page, "RBAC-021", "AC02-AC03", "TRUSTADMIN", "IMPACT-BEFORE-REMOVAL");
    await dialog(page).getByRole("button", { name: "Remove from School" }).click();
    await expect(page.getByText(`Removed from ${ALPHA}.`, { exact: true })).toBeVisible();
    await shot(page, "desktop", "RBAC-021", "AC04-AC05", "TRUSTADMIN", "REMOVED-HISTORY-KEPT");

    // The former grantor can no longer give anything, and what they gave no longer applies.
    const again = await api(schoolAdmin.page, schoolAdmin.session.workspace, "POST", `/organizations/${ids.org}/delegations`, {
      recipient_membership_id: ids.members["rbac.subjectteacher"],
      permission_code: "membership.view",
      scope_type: "SCHOOL",
      school_id: ids.school,
      reason: "After leaving",
      ends_at: `${day(3)}T23:59:59+05:30`,
    });
    expect([403, 404, 409]).toContain(again.status);
    await page.goto(`/trusts/${ids.org}/delegations`);
    await page.getByLabel("School", { exact: true }).selectOption({ label: ALPHA });
    await expect(row(page, "Delegated permissions", "Front office help")).not.toContainText("Active");
    await shot(page, "security", "RBAC-021", "AC06", "TRUSTADMIN", "FORMER-GRANTOR-LAPSED");

    await page.getByRole("link", { name: "Access History", exact: true }).first().click();
    const history = page.getByRole("list", { name: "Recorded changes" });
    await expect(history).toContainText("Removed from School");
    await page.getByLabel("Record type").selectOption("permission_delegation");
    await expect(history).toContainText("Delegation revoked");
    await expect(history).toContainText("Cover finished");
    await expect(history).toContainText("TrustOne Admin");
    await expect(history).toContainText(ALPHA);
    await expect(history).not.toContainText(/School #\d|membership id/i);
    await expect(history).not.toContainText("Removed from School");
    await page.getByLabel("Person affected").selectOption({ label: "Sanjay Subjectteacher" });
    await expect(history).toContainText("Timetable finished");
    await expect(history).not.toContainText("Cover finished");
    await shots(page, "RBAC-026", "AC02-AC05", "TRUSTADMIN", "ACCESS-HISTORY-FILTERED");
    await page.getByLabel("Person affected").selectOption("");
    await page.getByLabel("Record type").selectOption("");
    const older = page.getByRole("button", { name: "Older" });
    if (await older.isEnabled()) {
      await older.click();
      await expect(page.getByRole("button", { name: "Newer" })).toBeEnabled();
    }

    const staff = await open(browser, "rbac.subjectteacher");
    for (const route of ["delegations", "access-history"]) {
      await staff.page.goto(`/trusts/${ids.org}/${route}`);
      await expect(staff.page.getByText(/Not available|not one of your workspaces/).first()).toBeVisible();
    }
    await expect(staff.page.getByRole("link", { name: "Access History" })).toHaveCount(0);
    await shot(staff.page, "security", "RBAC-026", "AC06", "LIMITEDSTAFF", "HISTORY-REFUSED");
    const org = `/organizations/${ids.org}`;
    for (const url of [`${org}/delegations?school_id=${ids.school}`, `${org}/authorization-audit?school_id=${ids.school}`]) {
      expect((await api(staff.page, staff.session.workspace, "GET", url)).status, url).toBe(403);
    }
    for (const who of ["rbac.school_b", "rbac.trust2"]) {
      const other = await open(browser, who);
      await other.page.goto("/dashboard");
      for (const url of [
        `${org}/delegations?school_id=${ids.school}`,
        `${org}/schools/${ids.school}/acting-authority`,
        `${org}/authorization-audit?school_id=${ids.school}`,
      ]) {
        expect([403, 404], `${who} ${url}`).toContain((await api(other.page, other.session.workspace, "GET", url)).status);
      }
      await other.context.close();
    }
  });
});
