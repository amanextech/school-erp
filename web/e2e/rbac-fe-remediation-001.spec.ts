/**
 * RBAC-FE-REMEDIATION-001 — real-backend browser verification of the corrected findings. Runs only on an
 * isolated disposable stack seeded with seed-rbac-fe-remediation-001.py. The journeys share state and run
 * in order. Every screenshot is taken after the assertions for the state it shows.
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

async function start(browser: Browser, username: string) {
  const session = await open(browser, username);
  await session.page.goto("/dashboard");
  return session;
}

async function resolve(browser: Browser) {
  if (ids.org) return;
  const admin = await start(browser, "rbac.trust1");
  const page = admin.page;
  ids.org = (await api(page, "", "GET", "/auth/me")).body.memberships[0].organization_id;
  await page.goto(`/trusts/${ids.org}/staff`);
  await expect.poll(() => admin.session.workspace).not.toBe("");
  const get = async (url: string) => (await api(page, admin.session.workspace, "GET", url)).body;
  for (const m of (await get(`/organizations/${ids.org}/members?limit=100`)).items) {
    ids.members[String(m.login_email).split("@")[0]] = m.membership_id;
  }
  const schools = (await get(`/organizations/${ids.org}/schools?limit=100`)).items;
  ids.school = schools.find((s: { school_code: string }) => s.school_code === "RBAC-A").id;
  ids.schoolB = schools.find((s: { school_code: string }) => s.school_code === "RBAC-B").id;
  await admin.context.close();
}

const school = () => `/trusts/${ids.org}/schools/${ids.school}`;
const orgApi = () => `/organizations/${ids.org}`;
const member = (name: string) => `/trusts/${ids.org}/staff/${ids.members[name]}`;

test.describe.serial("RBAC-FE-REMEDIATION-001", () => {
  test.skip(!PW, "E2E_RBAC_PASSWORD is not set");

  test("R1 delegation states, who may revoke, record scope and the approval tab", async ({ browser }) => {
    await resolve(browser);
    const admin = await start(browser, "rbac.trust1");
    const page = admin.page;
    await page.goto(`/trusts/${ids.org}/delegations`);
    await page.getByLabel("School", { exact: true }).selectOption({ label: ALPHA });
    const table_ = "Delegated permissions";
    await expect(row(page, table_, "Synthetic cover in force")).toContainText("Active");
    await expect(row(page, table_, "Synthetic cover not yet started")).toContainText("Scheduled");
    await expect(row(page, table_, "Synthetic cover that has ended")).toContainText("Expired");
    await expect(row(page, table_, "Synthetic cover in force").getByRole("button", { name: /^Revoke / })).toBeVisible();

    // The server, not the screen, decides what each state allows now.
    await expect.poll(() => admin.session.workspace).not.toBe("");
    for (const [code, allowed] of [["campus.view", true], ["academic.view", false]] as const) {
      const answer = await api(page, admin.session.workspace, "GET",
        `${orgApi()}/members/${ids.members["rbac.staff1"]}/effective-access?permission=${code}&school_id=${ids.school}`);
      expect(answer.body.allowed, code).toBe(allowed);
    }

    // Limited to one academic year.
    await page.getByRole("button", { name: "Delegate permission" }).click();
    await dialog(page).getByLabel("Colleague").selectOption({ label: "Kavya Classteacher" });
    await dialog(page).getByLabel("Responsibility").selectOption("academic.view");
    await dialog(page).getByLabel("Applies within").selectOption("ACADEMIC_YEAR");
    await dialog(page).getByLabel("Academic year", { exact: true }).selectOption({ label: "Current Year" });
    await dialog(page).getByLabel("Last day").fill(day(3));
    await dialog(page).getByLabel("Reason").fill("One year only");
    await dialog(page).getByRole("button", { name: "Delegate", exact: true }).click();
    await expect(row(page, table_, "One year only")).toContainText("Academic year: Current Year");
    await shots(page, "US10", "AC01-AC04", "TRUSTADMIN", "RECORD-SCOPED-DELEGATION");
    await page.getByRole("button", { name: /^Revoke academic.view for Kavya/ }).click();
    await dialog(page).getByLabel("Reason").fill("Done");
    await dialog(page).getByRole("button", { name: "Revoke delegation" }).click();
    await expect(row(page, table_, "One year only")).toContainText("Revoked");

    await tab(page, "Approval delegation").click();
    await expect(tab(page, "Approval delegation")).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("tabpanel")).toContainText(/approv/i);
    await shot(page, "desktop", "US02", "APPROVAL-TAB", "TRUSTADMIN", "INTEGRATED-APPROVAL-DELEGATION");

    // A School administrator may view, and is not offered what the server would refuse.
    const local = await start(browser, "rbac.school_a");
    await local.page.getByRole("link", { name: "Delegation", exact: true }).first().click();
    await expect(row(local.page, table_, "Synthetic cover in force")).toContainText("Active");
    await expect(local.page.getByRole("button", { name: /^Revoke campus.view/ })).toHaveCount(0);
    await expect.poll(() => local.session.workspace).not.toBe("");
    const listed = (await api(local.page, local.session.workspace, "GET", `${orgApi()}/delegations?school_id=${ids.school}`)).body;
    const target = listed.items.find((d: { reason: string }) => d.reason === "Synthetic cover in force");
    expect(target.can_revoke).toBe(false);
    const refused = await api(local.page, local.session.workspace, "POST", `${orgApi()}/delegations/${target.id}/revoke`, {
      expected_row_version: target.row_version, reason: "Not mine",
    });
    expect(refused.status).toBe(403);
    await shots(local.page, "US02", "AC01-AC05", "SCHOOLADMIN", "NO-REVOKE-FOR-TRUST-DELEGATION");

    // Duty rules that concern the School, and only those.
    const rules = await api(local.page, local.session.workspace, "GET", `${orgApi()}/sod-rules?school_id=${ids.school}`);
    expect(rules.status).toBe(200);
    expect((await api(local.page, local.session.workspace, "GET", `${orgApi()}/sod-rules`)).status).toBe(403);
    expect((await api(local.page, local.session.workspace, "GET", `${orgApi()}/sod-rules?school_id=${ids.schoolB}`)).status).toBe(403);
    await local.page.goto(`${school()}/dashboard`.replace("/dashboard", ""));
    await local.page.getByRole("link", { name: "Roles" }).first().click();
    await local.page.getByRole("link", { name: "New role" }).click();
    await local.page.getByRole("checkbox", { name: /membership.view/ }).check();
    await local.page.getByRole("checkbox", { name: /student.view$/ }).check();
    await expect(local.page.getByText(/Advisory warning: Staff list and student records/)).toBeVisible();
    await shot(local.page, "desktop", "US04", "AC01-AC04", "SCHOOLADMIN", "SOD-WARNING-IN-SCHOOL");
    await local.context.close();
    await admin.context.close();
  });

  test("R2 institution dates from a New York browser, customised copy, subscription warning and history filters", async ({ browser }) => {
    await resolve(browser);
    const context = await browser.newContext({
      baseURL: process.env.E2E_BASE_URL, viewport: VIEWPORTS.desktop, timezoneId: "America/New_York",
    });
    const page = await context.newPage();
    let workspace = "";
    page.on("request", (r) => {
      const token = r.headers()["x-workspace-context"];
      if (token && /\/api\/v1\/organizations\/\d+/.test(r.url())) workspace = token;
    });
    await signIn(page, "rbac.trust1", PW);
    await expectSignedIn(page);
    await page.goto(member("rbac.staff2"));
    await tab(page, "Additions and restrictions").click();
    await page.getByRole("button", { name: /Add permission/ }).click();
    await dialog(page).getByLabel("Permission", { exact: true }).selectOption("branding.view");
    await dialog(page).getByLabel("First day").fill(day(1));
    await dialog(page).getByLabel("Last day").fill(day(2));
    await dialog(page).getByLabel("Reason").fill("Zone check");
    await dialog(page).getByRole("button", { name: "Grant permission" }).click();
    await expect(dialog(page)).toHaveCount(0);
    const held = (await api(page, workspace, "GET", `${orgApi()}/members/${ids.members["rbac.staff2"]}/permission-overrides`)).body;
    const added = held.items.find((o: { reason: string }) => o.reason === "Zone check");
    const utc = (value: string) => new Date(/[zZ+]/.test(value) ? value : `${value}Z`).toISOString();
    expect(utc(added.starts_at)).toBe(new Date(`${day(1)}T00:00:00+05:30`).toISOString());
    expect(utc(added.ends_at)).toBe(new Date(`${day(2)}T23:59:59+05:30`).toISOString());
    await shot(page, "desktop", "US01", "AC01-AC06", "TRUSTADMIN-NEWYORK", "IST-DAY-BOUNDARIES");

    await page.goto(`/trusts/${ids.org}/roles`);
    await page.getByRole("link", { name: "Trust Audit Viewer" }).click();
    await page.getByRole("button", { name: "Copy role" }).click();
    await page.getByLabel("Custom role name").fill("Audit Viewer Custom");
    await page.getByLabel("Role code").fill("AUDIT_CUSTOM");
    await page.getByRole("checkbox", { name: /membership\.view$/ }).check();
    await expect(page.getByText(/with your changes to its permissions/)).toBeVisible();
    await page.getByRole("button", { name: "Create custom role" }).click();
    await expect(page.getByRole("heading", { name: "Audit Viewer Custom" })).toBeVisible();
    await expect(page.getByText(/Copied from role #/)).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /membership\.view$/ })).toBeChecked();
    await shot(page, "desktop", "US05", "AC01-AC07", "TRUSTADMIN", "CUSTOMISED-COPY-KEEPS-SOURCE");

    await page.goto(member("rbac.staff2"));
    await page.getByRole("button", { name: "Assign role" }).click();
    await dialog(page).getByLabel("Role", { exact: true }).selectOption({ label: "Student Viewer" });
    await dialog(page).getByLabel("Applies to").selectOption("SCHOOL");
    await dialog(page).getByLabel("School", { exact: true }).selectOption({ label: "RBAC School Beta" });
    await expect(dialog(page).getByText(/Module not available in this subscription/)).toBeVisible();
    await shots(page, "US03", "AC01-AC03", "TRUSTADMIN", "UNAVAILABLE-MODULE-WARNING");
    await page.keyboard.press("Escape");

    await page.getByRole("link", { name: "Access History", exact: true }).first().click();
    const history = page.getByRole("list", { name: "Recorded changes" });
    await page.getByLabel("Done by").selectOption({ label: "TrustOne Admin" });
    await page.getByLabel(/From date/).fill(day(0));
    await expect(history).toContainText("Personal permission set");
    await expect(history).toContainText("by TrustOne Admin");
    await shots(page, "US09", "AC01-AC04", "TRUSTADMIN", "ACTOR-AND-DATE-FILTER");
    await page.getByLabel(/From date/).fill("");
    await page.getByLabel(/To date/).fill(day(-1));
    await expect(page.getByText("No recorded changes")).toBeVisible();
    await context.close();
  });

  test("R3 multi-subject class, never-assigned student, work contact and catalogue on mobile", async ({ browser }) => {
    await resolve(browser);
    const admin = await start(browser, "rbac.school_a");
    const a = admin.page;
    await a.goto(`${school()}/teaching`);
    for (const subject of ["Mathematics", "Science"]) {
      await a.getByRole("button", { name: "New assignment" }).click();
      await dialog(a).getByLabel("Staff member").selectOption({ label: "Sanjay Subjectteacher" });
      await dialog(a).getByLabel("Responsibility").selectOption("SUBJECT_TEACHER");
      await dialog(a).getByLabel("Academic year").selectOption({ label: "Current Year" });
      await dialog(a).getByLabel("Class", { exact: true }).selectOption({ label: "Class Seven" });
      await dialog(a).getByLabel(/^Section/).selectOption({ label: "A" });
      await dialog(a).getByLabel("Subject").selectOption({ label: subject });
      await dialog(a).getByLabel("Reason").fill("Timetable");
      await dialog(a).getByRole("button", { name: "Create assignment" }).click();
      await expect(dialog(a)).toHaveCount(0);
    }
    const contact = a.getByRole("button", { name: "Work contact for Sanjay Subjectteacher" }).first();
    await contact.click();
    await dialog(a).getByLabel(/Work email/).fill("sanjay.work@synthetic.example");
    await dialog(a).getByLabel(/Work phone/).fill("+911234567890");
    await dialog(a).getByRole("button", { name: "Save contact" }).click();
    await expect(dialog(a)).toHaveCount(0);
    await contact.click();
    await expect(dialog(a).getByLabel(/Work email/)).toHaveValue("sanjay.work@synthetic.example");
    await expect(dialog(a).getByLabel(/Work phone/)).toHaveValue("+911234567890");
    await shot(a, "desktop", "US07", "AC01-AC04", "SCHOOLADMIN", "WORK-CONTACT-READ-BACK");
    await dialog(a).getByRole("button", { name: "Cancel" }).click();

    const teacher = await start(browser, "rbac.subjectteacher");
    const t = teacher.page;
    await t.goto(`${school()}/my-classes`);
    await expect(t.getByRole("button", { name: /View students of/ }).first()).toBeVisible();
    await expect(t.getByText("Mathematics").first()).toBeVisible();
    await expect(t.getByText("Science").first()).toBeVisible();
    await shots(t, "BROWSER", "MULTI-SUBJECT", "SUBJECTTEACHER", "CLASS-ACCESS");

    // Bina sits in section B, which this teacher never taught.
    await a.goto(`${school()}/students`);
    const href = await a.getByRole("link", { name: "Bina Synthetic" }).first().getAttribute("href");
    await t.goto(`${school()}/my-classes/${href!.split("/").pop()}`);
    await expect(t.getByRole("status")).toHaveCount(0);
    await expect(t.getByRole("alert").first()).toBeVisible();
    await expect(t.getByRole("heading", { name: "Bina Synthetic" })).toHaveCount(0);
    await shot(t, "security", "BROWSER", "NEVER-ASSIGNED", "SUBJECTTEACHER", "DIRECT-LINK-REFUSED");

    await a.goto(`${school()}/students`);
    await a.getByRole("link", { name: "Asha Synthetic" }).first().click();
    await tab(a, "Guardians").click();
    await expect(a.getByText("Mother of Asha Synthetic")).toBeVisible();
    await shots(a, "US11", "AC06", "SCHOOLADMIN", "GUARDIAN-CARDS");
    await teacher.context.close();
    await admin.context.close();
  });

  test("R4 suspension, restoration, leaving the School, removal preview and lost access", async ({ browser }) => {
    await resolve(browser);
    const teacher = await start(browser, "rbac.subjectteacher");
    const t = teacher.page;
    const classes = t.getByRole("button", { name: /View students of/ });
    const refusal = t.getByText(/don’t have access|not available|not found|not one of your workspaces/i).first();
    await t.goto(`${school()}/my-classes`);
    await expect(classes.first()).toBeVisible();
    const suspendUrl = `${orgApi()}/members/${ids.members["rbac.subjectteacher"]}/suspend`;

    // A current colleague, and last year's teaching by the person who will leave.
    const office = await start(browser, "rbac.school_a");
    const o = office.page;
    await o.goto(`${school()}/teaching`);
    await o.getByRole("button", { name: "New assignment" }).click();
    await dialog(o).getByLabel("Staff member").selectOption({ label: "Kavya Classteacher" });
    await dialog(o).getByLabel("Responsibility").selectOption("CLASS_TEACHER");
    await dialog(o).getByLabel("Academic year").selectOption({ label: "Current Year" });
    await dialog(o).getByLabel("Class", { exact: true }).selectOption({ label: "Class Seven" });
    await dialog(o).getByLabel(/^Section/).selectOption({ label: "A" });
    await dialog(o).getByLabel("Reason").fill("Timetable");
    await dialog(o).getByRole("button", { name: "Create assignment" }).click();
    await expect(dialog(o)).toHaveCount(0);
    await expect.poll(() => office.session.workspace).not.toBe("");
    const years = (await api(o, office.session.workspace, "GET", `${orgApi()}/schools/${ids.school}/academic-years?limit=50`)).body;
    const past = years.items.find((y: { year_code: string }) => y.year_code === "OLD");
    await o.getByRole("button", { name: "Record past teaching" }).click();
    await dialog(o).getByLabel(/^Staff member/).selectOption({ label: "Sanjay Subjectteacher" });
    await dialog(o).getByLabel("Academic year").selectOption({ label: "Past Year" });
    await dialog(o).getByLabel("Class", { exact: true }).selectOption({ label: "Class Seven" });
    await dialog(o).getByLabel(/^Section/).selectOption({ label: "A" });
    await dialog(o).getByLabel("From").fill(past.starts_on);
    await dialog(o).getByLabel("Until").fill(past.ends_on);
    await dialog(o).getByLabel("Reason").fill("Imported record");
    await dialog(o).getByRole("button", { name: "Record", exact: true }).click();
    await expect(dialog(o)).toHaveCount(0);
    await office.context.close();

    for (const who of ["rbac.school_a", "rbac.trust2"]) {
      const other = await start(browser, who);
      const answer = await api(other.page, other.session.workspace, "POST", suspendUrl, { expected_row_version: 1 });
      expect([403, 404], who).toContain(answer.status);
      await other.context.close();
    }

    const admin = await start(browser, "rbac.trust1");
    const page = admin.page;
    await page.goto(member("rbac.subjectteacher"));
    await page.getByRole("button", { name: "Suspend member" }).click();
    await shot(page, "security", "US08", "AC02", "TRUSTADMIN", "SUSPEND-CONFIRMATION");
    await dialog(page).getByRole("button", { name: "Suspend", exact: true }).click();
    await expect(page.getByRole("button", { name: "Restore member" })).toBeVisible();

    // A page already open keeps what it had shown until it asks the server again.
    await expect(classes.first()).toBeVisible();
    await shot(t, "security", "BROWSER", "OPEN-PAGE", "SUSPENDEDTEACHER", "ALREADY-SHOWN-CONTENT");
    await t.reload();
    await expect(refusal).toBeVisible();
    await expect(classes).toHaveCount(0);
    await shot(t, "security", "US08", "AC04", "SUSPENDEDTEACHER", "ACCESS-WITHDRAWN");
    await t.goto("/account");
    await expect(t.getByRole("heading", { name: /account/i }).first()).toBeVisible();
    await t.goBack();
    await expect(refusal).toBeVisible();
    await expect(classes).toHaveCount(0);
    await shot(t, "security", "BROWSER", "BACK", "SUSPENDEDTEACHER", "BACK-SHOWS-NOTHING");

    await page.getByRole("button", { name: "Restore member" }).click();
    await dialog(page).getByRole("button", { name: "Restore", exact: true }).click();
    await expect(page.getByRole("button", { name: "Suspend member" })).toBeVisible();
    // Suspension does not sign anyone out: the same session is served again once the membership is restored.
    await t.goto(`${school()}/my-classes`);
    await expect(classes.first()).toBeVisible();
    await shot(t, "security", "US08", "AC05", "RESTOREDTEACHER", "SAME-SESSION-SERVED-AGAIN");
    await teacher.context.close();

    await page.getByRole("button", { name: `Remove from ${ALPHA}` }).click();
    await expect(dialog(page)).toContainText("Removing now would end:");
    await expect(dialog(page)).toContainText("2 teaching assignments");
    await shots(page, "US08", "AC06-AC08", "TRUSTADMIN", "SCHOOL-REMOVAL-PREVIEW");
    await dialog(page).getByRole("button", { name: "Remove from School" }).click();
    await expect(page.getByText(`Removed from ${ALPHA}.`, { exact: true })).toBeVisible();

    // "Left School" is what a current teacher sees beside a former colleague on an earlier year's record.
    const colleague = await start(browser, "rbac.classteacher");
    await colleague.page.goto(`${school()}/my-classes`);
    await tab(colleague.page, "Previous years").click();
    await colleague.page.getByLabel("Previous academic year").selectOption({ label: "Past Year" });
    await colleague.page.getByRole("button", { name: "View record of Dev Synthetic" }).click();
    await expect(colleague.page.getByText("Sanjay Subjectteacher")).toBeVisible();
    await expect(colleague.page.getByText("Left School").first()).toBeVisible();
    await shot(colleague.page, "desktop", "BROWSER", "FORMER-TEACHER", "CLASSTEACHER", "LEFT-SCHOOL");
    await colleague.context.close();

    await page.getByRole("button", { name: "Remove member" }).click();
    await expect(dialog(page)).toContainText("Removing now would end:");
    await dialog(page).getByRole("button", { name: "Remove member" }).click();
    await expect(page.getByText("Member removed.")).toBeVisible();
    await admin.context.close();
  });

  test("R5 an ended membership is refused at the direct link", async ({ browser }) => {
    await resolve(browser);
    const gone = await start(browser, "rbac.subjectteacher");
    await gone.page.goto(`${school()}/my-classes`);
    await expect(gone.page.getByRole("button", { name: /View students of/ })).toHaveCount(0);
    await expect(gone.page.getByText(/don’t have access|not available|not one of your workspaces/i).first()).toBeVisible();
    await shot(gone.page, "security", "BROWSER", "ENDED-MEMBERSHIP", "FORMERMEMBER", "REFUSED");
    await gone.context.close();
  });
});
