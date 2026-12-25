/**
 * RBAC-FE-BATCH-002 — real-backend browser verification of individual, institutional and
 * record-level access. Runs only on an isolated disposable stack seeded with
 * seed-rbac-fe-batch-002.py. The journeys share state and run in order. Every screenshot is
 * taken after the assertions for the state it shows, so a file named PASS was asserted.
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

/** When the refusal journey runs alone, find the seeded records through the School admin's own screens. */
async function resolveIds({ page, session }: Awaited<ReturnType<typeof open>>) {
  ids.org = (await api(page, "", "GET", "/auth/me")).body.memberships[0].organization_id;
  await page.goto(`/trusts/${ids.org}/staff`);
  await expect.poll(() => session.workspace).not.toBe("");
  const schools = (await api(page, session.workspace, "GET", `/organizations/${ids.org}/schools?limit=100`)).body;
  ids.school = schools.items.find((s: { school_code: string }) => s.school_code === "RBAC-A").id;
  const members = (await api(page, session.workspace, "GET", `/organizations/${ids.org}/members?school_id=${ids.school}&limit=100`)).body;
  for (const m of members.items) ids.members[String(m.login_email).split("@")[0]] = m.membership_id;
  await page.goto(`${school()}/students`);
  const href = await page.getByRole("link", { name: "Asha Synthetic" }).first().getAttribute("href");
  ids.asha = Number(href!.split("/").pop());
}

const dialog = (page: Page) => page.getByRole("dialog");
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });
const done = (page: Page, text: string) => expect(page.getByText(text, { exact: true })).toBeVisible();

const ids = { org: 0, otherOrg: 0, school: 0, asha: 0, bina: 0, members: {} as Record<string, number> };
const school = () => `/trusts/${ids.org}/schools/${ids.school}`;
const apiSchool = () => `/organizations/${ids.org}/schools/${ids.school}`;
const member = (name: string) => `/trusts/${ids.org}/staff/${ids.members[name]}`;

test.describe.serial("RBAC-FE-BATCH-002", () => {
  test.skip(!PW, "E2E_RBAC_PASSWORD is not set");

  test("US-01 US-02 US-03 US-05 US-06: individual roles, additions, restrictions and provenance", async ({ browser }) => {
    const { page, session, context } = await open(browser, "rbac.trust1");
    const me = (await api(page, "", "GET", "/auth/me")).body;
    ids.org = me.memberships[0].organization_id;
    await page.goto(`/trusts/${ids.org}/staff`);
    await expect.poll(() => session.workspace).not.toBe("");
    const members = (await api(page, session.workspace, "GET", `/organizations/${ids.org}/members?limit=100`)).body;
    for (const m of members.items) ids.members[String(m.login_email).split("@")[0]] = m.membership_id;
    const schools = (await api(page, session.workspace, "GET", `/organizations/${ids.org}/schools?limit=100`)).body;
    ids.school = schools.items.find((s: { school_code: string }) => s.school_code === "RBAC-A").id;

    // US-01: a second role is added and withdrawn; the first is untouched.
    await page.goto(member("rbac.staff2"));
    const roles = page.getByRole("table", { name: "Role assignments" });
    await expect(roles.getByText("School Alpha Viewer")).toBeVisible();
    await page.getByRole("button", { name: "Assign role" }).click();
    await dialog(page).getByLabel("Role", { exact: true }).selectOption({ label: "Trust Audit Viewer" });
    await dialog(page).getByRole("button", { name: "Assign role" }).click();
    await done(page, "Role assigned.");
    await expect(roles.getByRole("row").filter({ hasText: "Trust Audit Viewer" })).toContainText("Whole Trust");
    await expect.soft(roles.getByRole("row").filter({ hasText: "School Alpha Viewer" })).toContainText("RBAC School Alpha");
    await shot(page, "desktop", "RBAC-011", "AC01-AC05", "TRUSTADMIN", "TWO-ROLES-HELD");
    await page.getByRole("button", { name: "Withdraw Trust Audit Viewer" }).click();
    await dialog(page).getByRole("button", { name: "Withdraw role" }).click();
    await expect(roles.getByRole("row").filter({ hasText: "Trust Audit Viewer" })).toContainText("Withdrawn");
    await expect(page.getByRole("button", { name: "Withdraw School Alpha Viewer" })).toBeVisible();
    await shot(page, "desktop", "RBAC-011", "AC03-AC08", "TRUSTADMIN", "ONE-WITHDRAWN-OTHER-KEPT");

    // US-02: a personal addition, shown as affecting this person only.
    await tab(page, "Additions and restrictions").click();
    await page.getByRole("button", { name: "Add permission" }).click();
    await expect(dialog(page)).toContainText("This affects rbac.staff2@synthetic.example only.");
    await dialog(page).getByLabel("Applies to").selectOption({ label: "RBAC School Alpha" });
    await dialog(page).getByLabel("Permission", { exact: true }).selectOption("membership.view");
    await dialog(page).getByLabel("Reason").fill("Covering the staff desk");
    await dialog(page).getByRole("button", { name: "Grant permission" }).click();
    await done(page, "Permission added.");

    // US-02 AC-06: amend the reason and end date.
    await page.getByRole("button", { name: "Amend membership.view" }).click();
    await dialog(page).getByLabel("New last day").fill("2027-03-31");
    await dialog(page).getByRole("button", { name: "Save change" }).click();
    await done(page, "Change saved.");

    // US-03: a restriction on a permission the person also holds through a role.
    await page.getByRole("button", { name: "Restrict permission" }).click();
    await dialog(page).getByLabel("Applies to").selectOption({ label: "RBAC School Alpha" });
    await dialog(page).getByLabel("Permission", { exact: true }).selectOption("student.view");
    await dialog(page).getByLabel("Reason").fill("Not to view student records");
    await dialog(page).getByRole("button", { name: "Apply restriction" }).click();
    await done(page, "Restriction added.");
    await shots(page, "RBAC-012-013", "AC01-AC05", "TRUSTADMIN", "ADDITION-AND-RESTRICTION");

    // US-05: the server's answer, with the restriction winning over the role.
    await tab(page, "Effective access").click();
    // Whole Trust: a permission held only in a School is named as such, never hidden.
    await expect(page.getByText("Allowed in named Schools").first()).toBeVisible();
    await page.getByLabel("School context").selectOption({ label: "RBAC School Alpha" });
    const students = page.getByRole("region", { name: /student/i }).locator("li").filter({ hasText: "student.view" }).first();
    await expect(students).toContainText("Restricted");
    await expect(students).toContainText("Role: School Alpha Viewer");
    await expect(students).toContainText("Not to view student records");
    await expect(page.getByText(/No granting authority/)).toBeVisible();
    await page.getByLabel("Outcome").selectOption("restricted");
    await expect(page.getByText(/Showing 1 permissions/)).toBeVisible();
    await shots(page, "RBAC-015", "AC02-AC08", "TRUSTADMIN", "RESTRICTION-PRECEDES-ROLE");
    await page.getByLabel("Outcome").selectOption("all");

    // Withdrawing the restriction restores the role's permission.
    await tab(page, "Additions and restrictions").click();
    await page.getByRole("button", { name: "Revoke student.view" }).click();
    await dialog(page).getByLabel("Reason").fill("Restriction no longer needed");
    await dialog(page).getByRole("button", { name: "Lift restriction" }).click();
    await done(page, "Restriction lifted.");
    await tab(page, "Effective access").click();
    await expect(students).toContainText("Allowed");
    await expect(students).not.toContainText("Personal restriction");

    // No self-service: the administrator's own page offers no individual change.
    await page.goto(member("rbac.trust1"));
    await tab(page, "Additions and restrictions").click();
    await expect(page.getByText("You cannot grant or restrict your own individual permissions.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Add permission" })).toHaveCount(0);
    await shot(page, "security", "RBAC-028", "AC05", "TRUSTADMIN", "NO-SELF-SERVICE");
    await context.close();
  });

  test("US-04: assignments, teacher views, exceptions, contact privacy and invalidation", async ({ browser }) => {
    test.setTimeout(150_000);
    const admin = await open(browser, "rbac.school_a");
    const a = admin.page;

    // Class teacher and subject teacher, created by the authorized School administrator.
    await a.goto(`${school()}/teaching`);
    await expect.poll(() => admin.session.workspace).not.toBe("");
    for (const [who, responsibility] of [
      ["Kavya Classteacher", "CLASS_TEACHER"],
      ["Sanjay Subjectteacher", "SUBJECT_TEACHER"],
    ]) {
      await a.getByRole("button", { name: "New assignment" }).click();
      await dialog(a).getByLabel("Staff member").selectOption({ label: who });
      await dialog(a).getByLabel("Responsibility").selectOption(responsibility);
      await dialog(a).getByLabel("Academic year").selectOption({ label: "Current Year" });
      await dialog(a).getByLabel("Class", { exact: true }).selectOption({ label: "Class Seven" });
      await dialog(a).getByLabel(/^Section/).selectOption({ label: "A" });
      if (responsibility === "SUBJECT_TEACHER") await dialog(a).getByLabel("Subject").selectOption({ label: "Mathematics" });
      await dialog(a).getByLabel("Reason").fill("Timetable for the year");
      await dialog(a).getByRole("button", { name: "Create assignment" }).click();
      await done(a, "Assignment created.");
    }
    const table = a.getByRole("table", { name: "Teaching assignments" });
    await expect(table.getByRole("row").filter({ hasText: "Sanjay" })).toContainText("Mathematics");

    // A duplicate is refused with the server's explanation.
    await a.getByRole("button", { name: "New assignment" }).click();
    await dialog(a).getByLabel("Staff member").selectOption({ label: "Kavya Classteacher" });
    await dialog(a).getByLabel("Academic year").selectOption({ label: "Current Year" });
    await dialog(a).getByLabel("Class", { exact: true }).selectOption({ label: "Class Seven" });
    await dialog(a).getByLabel(/^Section/).selectOption({ label: "A" });
    await dialog(a).getByLabel("Reason").fill("Duplicate");
    await dialog(a).getByRole("button", { name: "Create assignment" }).click();
    await expect(dialog(a).getByRole("alert")).toBeVisible();
    await shot(a, "security", "RBAC-014", "AC02", "SCHOOLADMIN", "OVERLAP-REFUSED");
    await dialog(a).getByRole("button", { name: "Cancel" }).click();

    // Past teaching, so the history has an ended record.
    await a.getByRole("button", { name: "Record past teaching" }).click();
    await dialog(a).getByLabel(/^Staff member/).selectOption({ label: "Kavya Classteacher" });
    await dialog(a).getByLabel("Academic year").selectOption({ label: "Past Year" });
    await dialog(a).getByLabel("Class", { exact: true }).selectOption({ label: "Class Seven" });
    await dialog(a).getByLabel(/^Section/).selectOption({ label: "A" });
    const year = (await api(a, admin.session.workspace, "GET", `${apiSchool()}/academic-years?limit=50`)).body.items.find(
      (y: { year_code: string }) => y.year_code === "OLD",
    );
    await dialog(a).getByLabel("From").fill(year.starts_on);
    await dialog(a).getByLabel("Until").fill(year.ends_on);
    await dialog(a).getByLabel("Reason").fill("Imported record");
    await dialog(a).getByRole("button", { name: "Record", exact: true }).click();
    await done(a, "Past teaching recorded.");

    // Guardian contacts appear only after the School's review.
    await a.getByRole("checkbox", { name: "The School has reviewed contact restrictions" }).check();
    await a.getByRole("button", { name: "Show contacts to teachers" }).click();
    await dialog(a).getByRole("button", { name: "Show contacts" }).click();
    await done(a, "Contact setting saved.");
    await expect(a.getByText("Contacts shown to teachers", { exact: true })).toBeVisible();
    await shots(a, "RBAC-014", "AC01-AC03", "SCHOOLADMIN", "TEACHER-ASSIGNMENTS");

    // The class teacher, whose only role grants nothing about schools or students.
    const teacher = await open(browser, "rbac.classteacher");
    const t = teacher.page;
    await t.goto(`${school()}/my-classes`);
    await t.getByRole("button", { name: "View students of Class Seven · A" }).click();
    const roster = t.getByRole("table", { name: "Students of Class Seven · A" });
    await expect(roster.getByRole("link", { name: "Asha Synthetic" })).toBeVisible();
    await expect(roster.getByRole("link")).toHaveCount(1); // Bina is in section B
    await shots(t, "RBAC-014", "AC04", "CLASSTEACHER", "MY-CLASS-AND-STUDENTS");
    const href = await roster.getByRole("link", { name: "Asha Synthetic" }).getAttribute("href");
    ids.asha = Number(href!.split("/").pop());
    await roster.getByRole("link", { name: "Asha Synthetic" }).click();
    await expect(t.getByText("Mother of Asha Synthetic")).toBeVisible();
    await expect(t.getByText("+919800000001 · mother@synthetic.example")).toBeVisible();
    await expect(t.getByRole("button", { name: /Edit|Add|Restrict|End/ })).toHaveCount(0);
    await shots(t, "RBAC-014", "AC04-AC12", "CLASSTEACHER", "STUDENT-AND-GUARDIANS");

    // AC-05: a teacher has no sensitive or School-wide access.
    await expect.poll(() => teacher.session.workspace).not.toBe("");
    for (const url of [
      `${apiSchool()}/students/${ids.asha}`,
      `${apiSchool()}/students/${ids.asha}/guardians`,
      `${apiSchool()}/teaching-assignments`,
      `${apiSchool()}/record-access`,
    ]) {
      const result = await api(t, teacher.session.workspace, "GET", url);
      expect([403, 404], url).toContain(result.status);
    }

    // AC-06 AC-07: earlier years, academic information only.
    await t.goto(`${school()}/my-classes`);
    await tab(t, "Previous years").click();
    await t.getByLabel("Previous academic year").selectOption({ label: "Past Year" });
    await t.getByRole("button", { name: "View record of Dev Synthetic" }).click();
    await expect(t.getByText(/Class Seven · A:/)).toBeVisible();
    await expect(t.getByText("Kavya Classteacher").first()).toBeVisible();
    await expect(t.getByText(/\+91/)).toHaveCount(0);
    await shots(t, "RBAC-014", "AC06-AC07", "CLASSTEACHER", "PREVIOUS-YEAR-RECORD");

    // AC-12: the administrator withholds one guardian's contact.
    await a.goto(`${school()}/students/${ids.asha}`);
    await tab(a, "Guardians").click();
    const mother = a.getByRole("row").filter({ hasText: "Mother of Asha Synthetic" });
    await mother.getByRole("button", { name: "Restrict contact" }).click();
    await dialog(a).getByLabel("Reason").fill("Family request");
    await dialog(a).getByRole("button", { name: "Restrict contact" }).click();
    await expect(a.getByText("Contact restriction saved.")).toBeVisible();
    await t.goto(`${school()}/my-classes/${ids.asha}`);
    await expect(t.getByText("Contact restricted")).toBeVisible();
    await expect(t.getByText(/\+919800000001/)).toHaveCount(0);
    await shot(t, "security", "RBAC-014", "AC12", "CLASSTEACHER", "RESTRICTED-CONTACT");

    // AC-08 AC-09: an additional section, then a restriction on one student, then revocation.
    await a.goto(member("rbac.classteacher"));
    await tab(a, "Teaching and records").click();
    await a.getByRole("button", { name: "Add exception" }).click();
    await dialog(a).getByLabel("Academic year").selectOption({ label: "Current Year" });
    await dialog(a).getByLabel("Class", { exact: true }).selectOption({ label: "Class Seven" });
    await dialog(a).getByLabel("Section", { exact: true }).selectOption({ label: "B" });
    await dialog(a).getByLabel("Reason").fill("Cover duty");
    await dialog(a).getByRole("button", { name: "Save exception" }).click();
    await done(a, "Record access saved.");
    await t.goto(`${school()}/my-classes`);
    await expect(t.getByRole("button", { name: "View students of Class Seven · B" })).toBeVisible();

    await a.getByRole("button", { name: "Add exception" }).click();
    await dialog(a).getByLabel("Effect").selectOption("DENY");
    await dialog(a).getByLabel("Record type").selectOption("STUDENT");
    await dialog(a).getByLabel("Student", { exact: true }).selectOption({ label: "Asha Synthetic" });
    await dialog(a).getByLabel("Reason").fill("Conflict of interest");
    await dialog(a).getByRole("button", { name: "Save exception" }).click();
    await done(a, "Record access saved.");
    await shots(a, "RBAC-014", "AC08-AC09", "SCHOOLADMIN", "RECORD-EXCEPTIONS");
    await t.goto(`${school()}/my-classes/${ids.asha}`);
    await expect(t.getByRole("alert").first()).toBeVisible();
    await expect(t.getByText("Mother of Asha Synthetic")).toHaveCount(0);
    await shot(t, "security", "RBAC-014", "AC08", "CLASSTEACHER", "DENIED-STUDENT-ON-DIRECT-LINK");

    const restriction = a.getByRole("table", { name: "Record access exceptions" }).getByRole("row").filter({ hasText: "Conflict of interest" });
    await restriction.getByRole("button", { name: /Revoke exception/ }).click();
    await dialog(a).getByLabel("Reason").fill("Resolved");
    await dialog(a).getByRole("button", { name: "Revoke exception" }).click();
    await done(a, "Record access revoked.");
    await t.reload();
    await expect(t.getByRole("heading", { name: "Asha Synthetic" })).toBeVisible();

    // AC-02 AC-07 AC-13, access invalidation: ending the assignment removes access without a new sign-in.
    await a.getByRole("button", { name: "End Kavya Classteacher Class teacher" }).click();
    await dialog(a).getByLabel("Reason").fill("Reallocated");
    await dialog(a).getByRole("button", { name: "End assignment" }).click();
    await done(a, "Assignment ended.");
    const own = a.getByRole("table", { name: "Teaching assignments" });
    await expect(own.getByRole("row").filter({ hasText: "Reallocated" })).toContainText(/Ended|Expired/);
    await shot(a, "desktop", "RBAC-014", "AC07-AC13", "SCHOOLADMIN", "ENDED-AND-HISTORICAL");
    await t.reload();
    await expect(t.getByRole("heading", { name: "Asha Synthetic" })).toHaveCount(0);
    await shot(t, "security", "RBAC-014", "AC02", "CLASSTEACHER", "ACCESS-GONE-AFTER-END");

    // The subject teacher sees only their own assignment's class.
    const subject = await open(browser, "rbac.subjectteacher");
    await subject.page.goto(`${school()}/my-classes`);
    await expect(subject.page.getByText("You: Subject teacher")).toBeVisible();
    await expect(subject.page.getByRole("button", { name: /View students of/ })).toHaveCount(1);
    await shot(subject.page, "desktop", "RBAC-014", "AC03-AC04", "SUBJECTTEACHER", "SUBJECT-CLASS");

    await subject.context.close();
    await teacher.context.close();
    await admin.context.close();
  });

  test("US-01 to US-06: refusals for self-grant, limited staff and another School or Trust", async ({ browser }) => {
    const admin = await open(browser, "rbac.school_a");
    if (!ids.org) await resolveIds(admin);
    await admin.page.goto(member("rbac.school_a"));
    await expect.poll(() => admin.session.workspace).not.toBe("");
    const own = ids.members["rbac.school_a"];
    const selfGrant = await api(admin.page, admin.session.workspace, "POST", `/organizations/${ids.org}/members/${own}/permission-overrides`, {
      permission_code: "student.view", effect: "ALLOW", scope_type: "SCHOOL", school_id: ids.school, reason: "self",
    });
    expect([403, 409, 422]).toContain(selfGrant.status);
    const selfRecord = await api(admin.page, admin.session.workspace, "POST", `${apiSchool()}/record-access`, {
      membership_id: own, effect: "ALLOW", target_kind: "STUDENT", student_id: ids.asha, ends_on: "2027-01-31", reason: "self",
    });
    expect([403, 409, 422]).toContain(selfRecord.status);

    for (const [user, page] of [
      ["rbac.staff1", `${school()}/teaching`],
      ["rbac.school_b", `${school()}/teaching`],
      ["rbac.trust2", member("rbac.staff2")],
    ]) {
      const other = await open(browser, user);
      await other.page.goto(page);
      await expect(other.page.getByRole("button", { name: "New assignment" })).toHaveCount(0);
      await expect(other.page.getByRole("tab", { name: "Additions and restrictions" })).toHaveCount(0);
      await expect(
        other.page.getByText(/not available|don’t have|do not have|not found|no access|not one of your workspaces|permission/i).first(),
      ).toBeVisible();
      await shot(other.page, "security", "RBAC-015", "AC10", user.replace("rbac.", "").toUpperCase().replace("_", ""), "REFUSED");
      for (const url of [
        `${apiSchool()}/teaching-assignments`,
        `${apiSchool()}/record-access`,
        `/organizations/${ids.org}/members/${ids.members["rbac.staff2"]}/effective-access-inventory`,
      ]) {
        const result = await api(other.page, other.session.workspace, "GET", url);
        console.log("REFUSAL", user, url, result.status, result.body?.code);
        expect(result.status, `${user} ${url}`).toBeGreaterThanOrEqual(400);
        expect(result.status, `${user} ${url}`).toBeLessThan(500);
      }
      await other.context.close();
    }
    await admin.context.close();
  });
});
