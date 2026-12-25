/**
 * RBAC-FE-BATCH-001 — real-backend browser verification of the role screens. Runs only on an
 * isolated disposable stack seeded with seed-rbac-fe-batch-001.py. Every screenshot is taken
 * after the assertions for the state it shows, so a file named PASS was asserted.
 */
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

import { expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_RBAC_PASSWORD ?? "";
const VIEWPORTS = {
  desktop: { width: 1440, height: 900 },
  tablet: { width: 768, height: 1024 },
  mobile: { width: 390, height: 844 },
} as const;
type Device = keyof typeof VIEWPORTS;
const TAG = Date.now().toString(36).slice(-4).toUpperCase();

async function shot(page: Page, folder: string, activity: string, ac: string, user: string, scenario: string) {
  const dir = process.env.E2E_REPORT_DIR;
  if (!dir) return;
  const { width, height } = page.viewportSize()!;
  await page.screenshot({
    path: path.join(dir, "screenshots", folder, `${activity}_${ac}_${user}_${width}x${height}_${scenario}_PASS.png`),
    fullPage: true,
  });
}

/** Sign in, remembering the workspace header the application itself sends. */
async function login(page: Page, username: string, device: Device = "desktop") {
  await page.setViewportSize(VIEWPORTS[device]);
  const session = { workspace: "", org: 0 };
  page.on("request", (r) => {
    const token = r.headers()["x-workspace-context"];
    const org = /\/api\/v1\/organizations\/(\d+)/.exec(r.url());
    if (token && org) Object.assign(session, { workspace: token, org: Number(org[1]) });
  });
  await signIn(page, username, PW);
  await expectSignedIn(page);
  await expect.poll(() => session.org, { timeout: 30_000 }).toBeGreaterThan(0);
  return session;
}

/** A direct request, with the same CSRF and workspace headers the application would send. */
async function api(page: Page, workspace: string, method: string, url: string, body?: unknown) {
  return page.evaluate(
    async ({ workspace, method, url, body }) => {
      const headers: Record<string, string> = { "X-Workspace-Context": workspace };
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

async function noSidewaysScroll(page: Page) {
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(extra, "page scrolls sideways").toBeLessThanOrEqual(1);
}

const tab = (page: Page, name: RegExp) => page.getByRole("tab", { name });
const openRoles = (page: Page, org: number) => page.goto(`/trusts/${org}/roles`);
async function openRole(page: Page, org: number, name: string) {
  await openRoles(page, org);
  await page.getByRole("table", { name: "Roles" }).getByRole("link", { name, exact: true }).click();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
}
const card = (page: Page, code: string) =>
  page.locator("div.rounded-card").filter({ has: page.getByText(code, { exact: true }) }).last();

test.describe("RBAC-FE-BATCH-001", () => {
  test.skip(!PW, "E2E_RBAC_PASSWORD is not set");

  test("Trust administrator: catalogue, templates, copy, create", async ({ page }) => {
    const { org } = await login(page, "rbac.trust1");
    const d = (a: string, ac: string, s: string) => shot(page, "desktop", a, ac, "TRUST-ADMIN", s);
    await openRoles(page, org);
    await expect(page.getByText(/Trust scope: RBAC Trust One/)).toBeVisible();
    await expect(page.getByRole("table", { name: "Roles" })).toBeVisible();
    await d("RBAC-003", "AC03", "ROLE-CATALOGUE");
    await d("RBAC-004", "AC01", "TRUST-SCOPE");

    await tab(page, /Permission Catalogue/).click();
    await expect(page.getByText(/Showing (\d+) of \1 permissions/)).toBeVisible();
    await page.getByLabel("Classification").selectOption("SENSITIVE");
    await expect(page.getByText("Sensitive data", { exact: true }).filter({ visible: true }).first()).toBeVisible();
    await d("RBAC-002", "AC03", "SENSITIVE-FILTER");
    await page.getByLabel("Classification").selectOption("ALL");
    await page.getByLabel("Search permissions").fill("zzzz-nothing");
    await expect(page.getByText("No matching permissions")).toBeVisible();
    await d("RBAC-002", "AC05", "EMPTY-SEARCH");
    await page.getByLabel("Search permissions").fill("academic_capacity");
    await expect(page.getByText("Governed approval", { exact: true })).toBeVisible();
    await d("RBAC-002", "AC02", "GROUPED-BY-MODULE");

    await tab(page, /Role Templates \(8\)/).click();
    await expect(page.getByRole("button", { name: "Copy to custom role" })).toHaveCount(8);
    await d("RBAC-006", "AC01", "EIGHT-TEMPLATES");
    const principal = card(page, "SCHOOL_PRINCIPAL");
    await principal.getByText(/Inspect permissions \(\d+\)/).click();
    await expect(principal.getByText("View school profiles").or(principal.getByText(/school\.view/)).first()).toBeVisible();
    await d("RBAC-007", "AC01", "PRINCIPAL-TEMPLATE");

    // Copy a template, change it before saving.
    await card(page, "ACADEMIC_COORDINATOR").getByRole("button", { name: "Copy to custom role" }).click();
    await page.getByLabel("Custom role name").fill(`Coordinator ${TAG}`);
    await page.getByRole("checkbox", { name: /academic_calendar\.manage/ }).uncheck();
    await expect(page.getByText(/Removing \(\d+\):/)).toBeVisible();
    await d("RBAC-009", "AC03", "TEMPLATE-COMPARISON");
    await page.getByRole("button", { name: "Create custom role" }).click();
    await expect(page.getByText(/From template ACADEMIC_COORDINATOR/)).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /academic_calendar\.manage/ })).not.toBeChecked();
    await d("RBAC-009", "AC02", "CUSTOMIZED-COPY-SAVED");

    // A new School-owned role: owning School, guarded group selection.
    await openRoles(page, org);
    await page.getByRole("link", { name: "New role" }).click();
    await page.getByLabel("Role name").fill(`Office Desk ${TAG}`);
    await page.getByLabel("Role scope").selectOption("SCHOOL");
    await page.getByRole("button", { name: "Create role" }).click();
    await expect(page.getByText("Choose the School that owns this role.")).toBeVisible();
    await d("RBAC-004", "AC02", "SCHOOL-REQUIRED");
    await page.getByLabel("Owning School").selectOption({ label: "RBAC School Alpha" });
    await expect(page.getByRole("checkbox", { name: /school_principal\.manage/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Select ordinary Guardians & contacts" }).click();
    await expect(page.getByRole("checkbox", { name: /student_relationship\.contact_view/ })).not.toBeChecked();
    await page.getByRole("button", { name: "Select ordinary Campuses" }).click();
    await expect(page.getByRole("checkbox", { name: /campus\.view/ })).toBeChecked();
    await page.getByLabel("Search permissions").fill("campus");
    await page.getByLabel("Search permissions").fill("");
    await expect(page.getByRole("checkbox", { name: /campus\.view/ })).toBeChecked();
    await d("RBAC-010", "AC06", "GROUP-SELECT");
    await page.getByRole("button", { name: "Create role" }).click();
    await expect(page.getByRole("heading", { name: `Office Desk ${TAG}` })).toBeVisible();
    await d("RBAC-008", "AC01", "ROLE-CREATED");

    // Protected permissions cannot be added to a Trust role.
    await openRoles(page, org);
    await page.getByRole("link", { name: "New role" }).click();
    await expect(page.getByRole("checkbox", { name: /school_principal\.manage/ })).toBeDisabled();
    await shot(page, "security", "RBAC-023", "AC02", "TRUST-ADMIN", "PROTECTED-LOCKED");
  });

  test("Trust administrator: affected people, SoD, history, copy, deactivate, conflict", async ({ page, browser }) => {
    const session = await login(page, "rbac.trust1");
    const { org } = session;
    const d = (a: string, ac: string, s: string) => shot(page, "desktop", a, ac, "TRUST-ADMIN", s);

    await openRole(page, org, "Trust Audit Viewer");
    await expect(page.getByRole("table", { name: "People with this role" })).toContainText("Staff One");
    await d("RBAC-027", "AC02", "PEOPLE-AND-STATUS");

    // An interrupted earlier run may have left the advisory permission saved.
    const members = page.getByRole("checkbox", { name: /membership\.view/ });
    await expect(members).toBeVisible();
    if (await members.isChecked()) {
      await members.uncheck();
      await page.getByRole("button", { name: "Save role" }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Apply changes" }).click();
      await expect(page.getByText("Role saved.")).toBeVisible();
      await openRole(page, org, "Trust Audit Viewer");
    }

    // Mandatory separation of duties: the server's preview blocks it.
    await page.getByRole("checkbox", { name: /\bdocument\.view/ }).check();
    await page.getByRole("button", { name: "Preview impact" }).click();
    await expect(page.getByText("Blocked by policy")).toBeVisible();
    await expect(page.getByRole("button", { name: "Save role" })).toBeDisabled();
    await shot(page, "security", "RBAC-024", "AC03", "TRUST-ADMIN", "MANDATORY-SOD-BLOCKED");
    await page.getByRole("button", { name: "Cancel preview" }).click();
    await page.getByRole("checkbox", { name: /\bdocument\.view/ }).uncheck();

    // Advisory: warned, not blocked; confirmation names who is affected.
    await page.getByRole("checkbox", { name: /membership\.view/ }).check();
    await expect(page.getByText(/Advisory warning: Staff list and audit history/)).toBeVisible();
    await d("RBAC-024", "AC04", "ADVISORY-WARNING");
    await page.getByRole("button", { name: "Save role" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("People affected: Staff One");
    await page.screenshot({
      path: path.join(process.env.E2E_REPORT_DIR!, "screenshots", "desktop", "RBAC-027_AC03_TRUST-ADMIN_1440x900_AFFECTED-PEOPLE_PASS.png"),
    });
    await dialog.getByRole("button", { name: "Apply changes" }).click();
    await expect(page.getByText("Role saved.")).toBeVisible();
    // Reopen the role so the history is read for the saved version.
    await openRole(page, org, "Trust Audit Viewer");
    await expect(page.getByRole("checkbox", { name: /membership\.view/ })).toBeChecked();
    await page.getByRole("button", { name: "Show history" }).click();
    await expect(page.getByText("Permissions changed").first()).toBeVisible();
    await d("RBAC-027", "AC02", "CHANGE-HISTORY");

    // Put it back for repeat runs.
    await page.getByRole("checkbox", { name: /membership\.view/ }).uncheck();
    await page.getByRole("button", { name: "Save role" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Apply changes" }).click();
    await expect(page.getByText("Role saved.")).toBeVisible();

    // Copy an existing role unchanged: provenance kept, original untouched.
    await page.getByRole("button", { name: "Copy role" }).click();
    await page.getByLabel("Custom role name").fill(`Audit Copy ${TAG}`);
    await d("RBAC-009", "AC01", "ROLE-COPY");
    await page.getByRole("button", { name: "Create custom role" }).click();
    await expect(page.getByText(/Copied from role #/)).toBeVisible();
    await d("RBAC-009", "AC04", "PROVENANCE");

    await page.getByRole("button", { name: "Deactivate role" }).click();
    await expect(page.getByRole("dialog")).toContainText("loses its permissions");
    await d("RBAC-008", "AC07", "DEACTIVATE-CONFIRM");
    await page.getByRole("dialog").getByRole("button", { name: "Deactivate" }).click();
    await expect(page.getByText("Role deactivated.")).toBeVisible();
    await page.getByRole("button", { name: "Reactivate role" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Reactivate" }).click();
    await expect(page.getByText("Role reactivated.")).toBeVisible();
    await d("RBAC-008", "AC02", "REACTIVATED");

    // A second sign-in saves first: the first one is told and can reload.
    const other = await browser.newContext();
    const second = await other.newPage();
    await login(second, "rbac.trust1");
    await openRole(second, org, `Audit Copy ${TAG}`);
    await openRole(page, org, `Audit Copy ${TAG}`);
    await second.getByLabel(/Description/).fill("Saved by the other session");
    await second.getByRole("button", { name: "Save role" }).click();
    await expect(second.getByText("Role saved.")).toBeVisible();
    await page.getByLabel(/Description/).fill("Stale edit");
    await page.getByRole("button", { name: "Save role" }).click();
    await expect(page.getByRole("button", { name: "Load the latest version" })).toBeVisible();
    await d("RBAC-008", "AC05", "CONFLICT");
    await page.getByRole("button", { name: "Load the latest version" }).click();
    await expect(page.getByLabel(/Description/)).toHaveValue("Saved by the other session");
    await other.close();
  });

  test("Principal: School scope, protected responsibility, no escalation", async ({ page }) => {
    const session = await login(page, "rbac.principal");
    const { org } = session;
    const d = (a: string, ac: string, s: string) => shot(page, "desktop", a, ac, "PRINCIPAL", s);
    await openRoles(page, org);
    await expect(page.getByText(/School scope: RBAC School Alpha/)).toBeVisible();
    await expect(page.getByRole("link", { name: "School Beta Access Admin" })).toHaveCount(0);
    await d("RBAC-004", "AC03", "SCHOOL-SCOPE");
    await tab(page, /Role Templates \(7\)/).click();
    await d("RBAC-006", "AC04", "SCHOOL-TEMPLATES");

    await openRole(page, org, "School Alpha Principal");
    await expect(page.getByText("Protected responsibility.")).toBeVisible();
    await expect(page.getByText("You hold this role yourself")).toBeVisible();
    await expect(page.getByRole("button", { name: "Deactivate role" })).toHaveCount(0);
    await expect(page.getByRole("checkbox", { name: /View schools school\.view/ })).toBeDisabled();
    await expect(page.getByRole("checkbox", { name: /student_government_id\.reveal/ })).toBeDisabled();
    await d("RBAC-007", "AC02", "PROTECTED-RESPONSIBILITY");
    await shot(page, "security", "RBAC-023", "AC01", "PRINCIPAL", "NO-SELF-ESCALATION");

    await openRole(page, org, "Trust Audit Viewer");
    await expect(page.getByText("You can view this role but not change it.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Save role" })).toHaveCount(0);
    await shot(page, "security", "RBAC-004", "AC04", "PRINCIPAL", "TRUST-ROLE-READ-ONLY");

    // Direct requests are refused by the server and change nothing.
    const schools = await api(page, session.workspace, "GET", `/organizations/${org}/schools?limit=10`);
    const schoolId = schools.body.items[0].id as number;
    const list = () => api(page, session.workspace, "GET", `/organizations/${org}/roles?school_id=${schoolId}&limit=100`);
    const before = (await list()).body;
    const own = before.items.find((r: { display_name: string }) => r.display_name === "School Alpha Principal");
    const attempts = [
      await api(page, session.workspace, "POST", `/organizations/${org}/roles`, {
        role_code: `X_TRUST_${TAG}`, display_name: "Trust wide", scope_type: "TENANT", permissions: ["organization.view"],
      }),
      await api(page, session.workspace, "POST", `/organizations/${org}/roles`, {
        role_code: `X_PROT_${TAG}`, display_name: "Protected", scope_type: "SCHOOL", school_id: schoolId,
        permissions: ["school_principal.manage"],
      }),
      await api(page, session.workspace, "PATCH", `/organizations/${org}/roles/${own.id}`, {
        expected_row_version: own.row_version, permissions: [...own.permissions, "student_government_id.reveal"],
      }),
    ];
    for (const refused of attempts) expect([403, 404, 409]).toContain(refused.status);
    const after = (await list()).body;
    expect(after.total).toBe(before.total);
    expect(after.items.find((r: { id: number }) => r.id === own.id).row_version).toBe(own.row_version);
    test.info().annotations.push({
      type: "direct-api",
      description: attempts.map((r) => `${r.status} ${r.body?.code}`).join("; "),
    });
  });

  test("Limited staff and another institution are refused", async ({ page, browser }) => {
    const staff = await login(page, "rbac.staff2");
    const { org } = staff;
    for (const url of [`/trusts/${org}/roles`, `/trusts/${org}/roles/new`]) {
      await page.goto(url);
      await expect(page.getByText("Not available to your account")).toBeVisible();
    }
    await shot(page, "security", "RBAC-004", "AC05", "LIMITED-STAFF", "DIRECT-NAVIGATION");
    const create = { role_code: `X_STAFF_${TAG}`, display_name: "Nope", scope_type: "TENANT", permissions: ["organization.view"] };
    const refused = await api(page, staff.workspace, "POST", `/organizations/${org}/roles`, create);
    expect(refused.status).toBe(403);

    const context = await browser.newContext();
    const other = await context.newPage();
    const outsider = await login(other, "rbac.trust2");
    expect(outsider.org).not.toBe(org);
    await other.goto(`/trusts/${org}/roles`);
    await other.waitForLoadState("networkidle");
    await expect(other.getByRole("table", { name: "Roles" })).toHaveCount(0);
    await expect(other.getByText("That institution is not one of your workspaces.")).toBeVisible();
    await shot(other, "security", "RBAC-023", "AC03", "OTHER-INSTITUTION", "CROSS-TRUST-PAGE");
    await other.goto(`/trusts/${outsider.org}/roles`);
    await expect(other.getByText(/Trust scope: RBAC Trust Two/)).toBeVisible();
    const read = await api(other, outsider.workspace, "GET", `/organizations/${org}/roles`);
    const write = await api(other, outsider.workspace, "POST", `/organizations/${org}/roles`, create);
    for (const r of [read, write]) expect([403, 404, 409]).toContain(r.status);
    test.info().annotations.push({
      type: "direct-api",
      description: `staff create ${refused.status} ${refused.body?.code}; cross-trust read ${read.status} ${read.body?.code}, write ${write.status} ${write.body?.code}`,
    });
    await context.close();

    // Nothing was created by any refused request.
    const check = await browser.newContext();
    const admin = await check.newPage();
    const trust = await login(admin, "rbac.trust1");
    const roles = await api(admin, trust.workspace, "GET", `/organizations/${org}/roles?limit=100`);
    expect(roles.body.items.filter((r: { role_code: string }) => r.role_code.startsWith("X_"))).toEqual([]);
    await check.close();
  });

  for (const device of ["tablet", "mobile"] as const) {
    test(`Layout at ${device} width`, async ({ page }) => {
      const { org } = await login(page, "rbac.trust1", device);
      const d = (a: string, s: string) => shot(page, device, a, "AC05", "TRUST-ADMIN", s);
      const view = async (a: string, s: string) => {
        await noSidewaysScroll(page);
        await d(a, s);
      };
      await openRoles(page, org);
      await expect(page.getByRole("table", { name: "Roles" })).toBeVisible();
      await view("RBAC-027", "ROLE-CATALOGUE");
      await tab(page, /Role Templates/).click();
      const principal = card(page, "SCHOOL_PRINCIPAL");
      await principal.getByText(/Inspect permissions/).click();
      await view("RBAC-027", "TEMPLATE-DETAILS");
      await card(page, "STUDENT_RECORDS_ADMIN").getByRole("button", { name: "Copy to custom role" }).click();
      await expect(page.getByRole("button", { name: "Create custom role" })).toBeVisible();
      await view("RBAC-027", "TEMPLATE-COPY");
      await openRoles(page, org);
      await page.getByRole("link", { name: "New role" }).click();
      await expect(page.getByRole("button", { name: "Create role" })).toBeVisible();
      await view("RBAC-027", "NEW-ROLE-PERMISSIONS");
      await openRole(page, org, "Trust Audit Viewer");
      await expect(page.getByRole("table", { name: "People with this role" })).toBeVisible();
      await view("RBAC-027", "ROLE-DETAIL");
      await page.getByRole("checkbox", { name: /numbering\.view/ }).check();
      await page.getByRole("button", { name: "Save role" }).click();
      await expect(page.getByRole("dialog")).toContainText("People affected");
      await page.screenshot({
        path: path.join(process.env.E2E_REPORT_DIR!, "screenshots", device,
          `RBAC-027_AC05_TRUST-ADMIN_${VIEWPORTS[device].width}x${VIEWPORTS[device].height}_CONFIRM-DIALOG_PASS.png`),
      });
      await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();

      // Keyboard: the permission boxes are reachable and operable without a pointer.
      const box = page.getByRole("checkbox", { name: /school\.view/ });
      await box.focus();
      await page.keyboard.press("Space");
      await expect(box).toBeChecked();
    });
  }
});
