/**
 * RBAC-FE-FINAL-CLOSURE-001 — the staff invitation dialog's subscription warning (RBAC-025). Runs only on
 * an isolated disposable stack seeded with seed-rbac-fe-remediation-001.py, where Student Management is
 * entitled at RBAC School Alpha only.
 */
import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

import { apiFromPage, captured, expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_RBAC_PASSWORD ?? "";
const WARNING = "Module not available in this subscription";
type Row = {
  id: number; school_code: string; membership_id: number; login_email: string | null;
  school_id: number | null; status: string; state: string;
};
type Body = {
  items: Row[]; memberships: { organization_id: number }[]; allowed: boolean;
  entitlement: { availability: string };
};

const VIEWPORTS = {
  desktop: { width: 1440, height: 900 },
  tablet: { width: 768, height: 1024 },
  mobile: { width: 390, height: 844 },
} as const;

async function shots(page: Page, ac: string, scenario: string, passed: boolean) {
  const dir = process.env.E2E_REPORT_DIR;
  if (!dir) return;
  for (const [device, size] of Object.entries(VIEWPORTS)) {
    await page.setViewportSize(size);
    await page.screenshot({
      path: path.join(dir, "screenshots", device,
        `US02_${ac}_TRUSTADMIN_${size.width}x${size.height}_${scenario}_${passed ? "PASS" : "FAIL"}.png`),
    });
  }
  await page.setViewportSize(VIEWPORTS.desktop);
}

test("US-02 the invitation warning follows the selected School's subscription", async ({ browser }) => {
  test.skip(!PW, "E2E_RBAC_PASSWORD is not set");
  const context = await browser.newContext({ baseURL: process.env.E2E_BASE_URL, viewport: VIEWPORTS.desktop });
  const page = await context.newPage();
  let workspace = "";
  page.on("request", (r) => {
    const token = r.headers()["x-workspace-context"];
    if (token && /\/api\/v1\/organizations\/\d+/.test(r.url())) workspace = token;
  });
  await signIn(page, "rbac.trust1", PW);
  await expectSignedIn(page);
  const get = async (url: string) =>
    (await apiFromPage(page, "GET", `/api/v1${url}`, undefined, "none",
      workspace ? { "X-Workspace-Context": workspace } : {})) as unknown as { status: number; json: Body };

  const org = (await get("/auth/me")).json.memberships[0].organization_id as number;
  await page.goto(`/trusts/${org}/staff`);
  await expect.poll(() => workspace).not.toBe("");
  const schools = (await get(`/organizations/${org}/schools?limit=100`)).json.items;
  const alpha = schools.find((s) => s.school_code === "RBAC-A")!.id;
  const beta = schools.find((s) => s.school_code === "RBAC-B")!.id;

  await page.getByRole("button", { name: "Invite staff member" }).click();
  const dialog = page.getByRole("dialog");
  const warning = dialog.getByText(WARNING);
  await dialog.getByLabel("Email").fill("rbac.trust2@synthetic.example");
  await dialog.getByLabel("Role", { exact: true }).selectOption({ label: "Student Viewer" });
  await dialog.getByLabel("Applies to").selectOption("SCHOOL");

  /** Chooses a School and judges the warning only after that School's entitlement has been read. */
  async function choose(schoolId: number, expected: boolean, ac: string, scenario: string) {
    const read = page.waitForResponse(
      (r) => r.url().includes("/module-entitlements") && r.url().includes(`school_id=${schoolId}`),
      { timeout: 8_000 },
    ).catch(() => null);
    await dialog.getByLabel("School", { exact: true }).selectOption(String(schoolId));
    const response = await read;
    await page.waitForLoadState("networkidle");
    const passed = response !== null && ((await warning.count()) > 0) === expected;
    await shots(page, ac, scenario, passed);
    expect(response, `entitlement of school ${schoolId} was not read`).not.toBeNull();
    await expect(warning).toHaveCount(expected ? 1 : 0);
  }

  await choose(beta, true, "AC01-AC02", "UNSUBSCRIBED-SCHOOL-WARNING");
  await expect(warning.locator("..")).toContainText("Student Management");
  await choose(alpha, false, "AC03", "SUBSCRIBED-SCHOOL-NO-WARNING");
  await choose(beta, true, "AC02", "BACK-TO-UNSUBSCRIBED-WARNING");

  // The warning informs and does not block: the invitation is created, and accepting it gives no use.
  await dialog.getByRole("button", { name: "Create invitation" }).click();
  await expect(dialog).toHaveCount(0);
  const token = await captured("rbac.trust2@synthetic.example").catch(() => "");

  const guestContext = await browser.newContext({ baseURL: process.env.E2E_BASE_URL });
  const guest = await guestContext.newPage();
  let guestWorkspace = "";
  guest.on("request", (r) => {
    const value = r.headers()["x-workspace-context"];
    if (value && r.url().includes(`/api/v1/organizations/${org}`)) guestWorkspace = value;
  });
  await signIn(guest, "rbac.trust2", PW);
  await expectSignedIn(guest);
  const mine = (await apiFromPage(guest, "GET", "/api/v1/invitations/mine")) as unknown as { json: Body };
  const invitation = mine.json.items.find((i) => i.state === "AVAILABLE");
  const accepted = token && !invitation
    ? await apiFromPage(guest, "POST", "/api/v1/invitations/accept", { token })
    : await apiFromPage(guest, "POST", `/api/v1/invitations/${invitation!.id}/accept`, {});
  expect(accepted.status, JSON.stringify(accepted.json)).toBe(200);

  // Stored as approved (CON-006): the School assignment exists.
  const members = (await get(`/organizations/${org}/members?limit=100`)).json.items;
  const joined = members.find((m) => m.login_email === "rbac.trust2@synthetic.example")!;
  const held = await get(`/organizations/${org}/role-assignments?membership_id=${joined.membership_id}`);
  expect(held.status).toBe(200);
  expect(held.json.items.some((a) => a.school_id === beta && a.status === "ACTIVE")).toBe(true);

  // Runtime enforcement is unchanged. `allowed` is the role's permission; `entitlement` is the subscription.
  const access = async (membershipId: number, school: number) =>
    (await get(`/organizations/${org}/members/${membershipId}/effective-access?permission=student.view&school_id=${school}`)).json;
  const atBeta = await access(joined.membership_id, beta);
  const atAlpha = await access(joined.membership_id, alpha);
  const control = members.find((m) => String(m.login_email).startsWith("rbac.staff1@"))!;
  const subscribed = await access(control.membership_id, alpha);

  await guest.goto(`/trusts/${org}/schools/${beta}/students`);
  await guest.waitForLoadState("networkidle");
  const students = async (school: number) =>
    await apiFromPage(guest, "GET", `/api/v1/organizations/${org}/schools/${school}/students`,
      undefined, "none", guestWorkspace ? { "X-Workspace-Context": guestWorkspace } : {});
  const direct = await students(beta);
  const elsewhere = await students(alpha);
  test.info().annotations.push({
    type: "enforcement",
    description: JSON.stringify({
      atBeta, atAlpha, subscribed,
      studentsAtBeta: { status: direct.status, body: direct.json },
      studentsAtAlpha: { status: elsewhere.status, body: elsewhere.json },
    }),
  });

  expect(atBeta.entitlement.availability).toBe("BLOCKED");
  expect(atAlpha.allowed, "no role at the other School").toBe(false);
  expect(subscribed.allowed, "subscribed control").toBe(true);
  expect(subscribed.entitlement.availability).toBe("AVAILABLE");
  expect(direct.status).toBe(403);
  expect(JSON.stringify(direct.json)).toMatch(/entitle/i);
  expect([403, 404]).toContain(elsewhere.status);
  await guestContext.close();
  await context.close();
});
