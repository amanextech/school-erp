/**
 * SCH-FE-002-004-019 and SCH-POLICY-001 browser acceptance: School registration, lifecycle and IST. Runs only inside
 * infrastructure/e2e-environment.ps1 with seed-ist.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, OWNER, shot, signIn, signOut } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;
let otherTrustId = 0;
let alphaId = 0;
let betaId = 0;
let legacyId = 0;

type SchoolRow = { id: number; display_name: string; status: string; effective_timezone: string | null; timezone_inherited: boolean | null };

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
const api = (page: Page, method: string, path: string, body?: unknown) =>
  apiFromPage(page, method, `/api/v1/organizations/${path}`, body);

async function openSchools(page: Page) {
  await page.getByRole("link", { name: "Schools", exact: true }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/schools$/);
  trustId = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await expect(page.getByRole("table", { name: "Schools" })).toBeVisible();
}
async function learn(page: Page) {
  const r = await api(page, "GET", `${trustId}/schools?limit=100`);
  for (const s of (r.json as { items: SchoolRow[] }).items) {
    if (s.display_name.endsWith("Alpha")) alphaId = s.id;
    if (s.display_name.endsWith("Beta")) betaId = s.id;
  }
}
const school = async (page: Page, id: number) => (await api(page, "GET", `${trustId}/schools/${id}`)).json as SchoolRow;

test.describe("SCH-FE-002-004-019 school registration, lifecycle and IST", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("DEC-IST-001: Platform Trust and standalone-School onboarding are IST only", async ({ page }) => {
    await signIn(page, OWNER.username, OWNER.password);
    await expectSignedIn(page);
    const next = page.getByRole("button", { name: /Continue/ });
    const noZoneControl = async () => {
      await expect(page.getByLabel(/time zone/i)).toHaveCount(0);
      await expect(page.getByTestId("timezone-note")).toContainText("Indian Standard Time (IST)");
    };

    await page.goto("/platform/organizations/new");
    await page.getByLabel(/^Trust \/ Organization legal name/).fill("Onboarded Gujarat Trust");
    await page.getByLabel(/^Display name/).fill("Onboarded Trust");
    await noZoneControl();
    await shot(page, "policy-trust-onboarding");
    await next.click();
    await page.getByLabel(/^Email address/).fill("trust.admin@onboard.example");
    await next.click();
    await expect(page.getByTestId("wizard-review")).toContainText("Indian Standard Time (IST)");
    await page.getByRole("button", { name: "Register Trust" }).click();

    await expect(page.getByTestId("wizard-review")).toHaveCount(0);
    await page.goto("/platform/schools/new");
    await page.getByLabel(/^School name/).fill("Onboarded Standalone School");
    await page.getByLabel(/^Display name/).fill("Onboarded School");
    await page.getByLabel(/^School code/).fill("ONB1");
    await page.getByLabel(/^School contact email/).fill("office@onboard.example");
    await noZoneControl();
    await next.click();
    await page.getByLabel(/^Email address/).fill("school.admin@onboard.example");
    await next.click();
    await expect(page.getByTestId("wizard-review")).toContainText("Indian Standard Time (IST)");
    await page.getByRole("button", { name: "Onboard School" }).click();
    await expect(page.getByRole("button", { name: "Onboard another school" }).or(page.getByRole("link", { name: "Onboard another school" }))).toBeVisible();
    await shot(page, "policy-school-onboarded");

    const listed = (await apiFromPage(page, "GET", "/api/v1/platform/organizations?limit=100")).json as { items: { id: number; display_name: string }[] };
    for (const name of ["Onboarded Trust", "Onboarded School"]) {
      const id = listed.items.find((o) => o.display_name === name)!.id;
      const detail = (await apiFromPage(page, "GET", `/api/v1/platform/organizations/${id}`)).json as { timezone: string };
      expect(detail.timezone, name).toBe("Asia/Kolkata");
    }
    // The running API refuses any other zone, whatever the screen offers.
    for (const [url, body] of [
      ["/api/v1/organizations", { legal_name: "L", display_name: "L", timezone: "Europe/London" }],
      ["/api/v1/organizations/standalone-school", { legal_name: "L", display_name: "L", timezone: "UTC", school_code: "L1", contact_email: "l@onboard.example" }],
    ] as [string, unknown][]) {
      const r = await apiFromPage(page, "POST", url, body);
      expect(r.status, url).toBe(422);
    }
    await page.context().clearCookies();
  });

  test("SCH-002/019: registration needs no time zone and the new School resolves to Asia/Kolkata", async ({ page }) => {
    await login(page, "ist.admin");
    await openSchools(page);
    await learn(page);
    await page.getByRole("button", { name: "Add a school" }).click();
    const d = dialog(page);
    await expect(d.getByLabel(/time zone/i)).toHaveCount(0);
    await expect(d.getByRole("combobox")).toHaveCount(0);
    await expect(d.getByText("Indian Standard Time (IST)")).toBeVisible();
    await d.getByRole("button", { name: "Add school" }).click();
    await expect(d.getByText("Enter a school code.")).toBeVisible();

    // Duplicate code is refused by the server and nothing is created.
    const before = ((await api(page, "GET", `${trustId}/schools?limit=100`)).json as { total: number }).total;
    await d.getByLabel("School code").fill("IST-A");
    await d.getByLabel("Legal name").fill("Duplicate Legal");
    await d.getByLabel("Display name").fill("Duplicate School");
    await d.getByRole("button", { name: "Add school" }).click();
    await expect(d.getByRole("alert")).toBeVisible();
    expect(((await api(page, "GET", `${trustId}/schools?limit=100`)).json as { total: number }).total).toBe(before);

    await d.getByLabel("School code").fill("IST-C");
    await d.getByLabel("Legal name").fill("Gujarat Gamma Legal");
    await d.getByLabel("Display name").fill("Gujarat Gamma School");
    await d.getByRole("button", { name: "Add school" }).click();
    await expect(d).toHaveCount(0);
    await expect(page.getByText("Gujarat Gamma School was added.")).toBeVisible();
    await shot(page, "ist-registered");

    const created = ((await api(page, "GET", `${trustId}/schools?limit=100`)).json as { items: SchoolRow[] }).items.find((s) => s.display_name === "Gujarat Gamma School")!;
    expect(created.effective_timezone).toBe("Asia/Kolkata");
    expect(created.timezone_inherited).toBe(true);

    // Handoff to the School profile, which shows the zone as plain information.
    await page.getByRole("link", { name: "Open its profile" }).click();
    await expect(page).toHaveURL(new RegExp(`/schools/${created.id}$`));
    await expect(page.getByTestId("timezone-value")).toHaveText("Indian Standard Time (IST)");
    await page.getByRole("button", { name: "Edit profile" }).click();
    await expect(dialog(page).getByLabel(/time zone/i)).toHaveCount(0);
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await signOut(page);
  });

  test("SCH-004: deactivate, refusal of an invalid transition, reactivate", async ({ page }) => {
    await login(page, "ist.admin");
    await openSchools(page);
    const betaRow = page.getByRole("row", { name: /Ist School Beta/ });
    await expect(betaRow.getByText("Active")).toBeVisible();
    await page.getByRole("button", { name: "Deactivate Ist School Beta" }).click();
    await dialog(page).getByRole("button", { name: "Deactivate school" }).click();
    await expect(dialog(page).getByText(/Enter the reason/)).toBeVisible();
    await dialog(page).getByLabel("Reason").fill("Closed for the term");
    await dialog(page).getByRole("button", { name: "Deactivate school" }).click();
    await expect(page.getByText("Ist School Beta deactivated.")).toBeVisible();
    await page.waitForLoadState("networkidle"); // the workspace is re-resolved, remounting the screen
    await expect(betaRow.getByText("Inactive")).toBeVisible();
    expect((await school(page, betaId)).status).toBe("INACTIVE");

    // The dialog is open on the inactive School; another administrator reactivates it meanwhile, so submitting is refused.
    await page.getByRole("button", { name: "Reactivate Ist School Beta" }).click();
    await dialog(page).getByLabel("Reason").fill("Stale attempt");
    const live = (await api(page, "GET", `${trustId}/schools/${betaId}`)).json as { row_version: number };
    const meanwhile = await api(page, "POST", `${trustId}/schools/${betaId}/lifecycle`, { target_status: "ACTIVE", reason: "Reopened elsewhere", expected_row_version: live.row_version });
    expect(meanwhile.status).toBe(200);
    await dialog(page).getByRole("button", { name: "Reactivate school" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    expect((await school(page, betaId)).status).toBe("ACTIVE");
    await dialog(page).getByRole("button", { name: "Keep as it is" }).click();
    await page.reload();
    await page.getByRole("button", { name: "Deactivate Ist School Beta" }).click();
    await dialog(page).getByLabel("Reason").fill("Second closure");
    await dialog(page).getByRole("button", { name: "Deactivate school" }).click();
    await expect(page.getByText("Ist School Beta deactivated.")).toBeVisible();
    await page.waitForLoadState("networkidle"); // the workspace is re-resolved, remounting the screen
    await page.getByRole("button", { name: "Reactivate Ist School Beta" }).click();
    await dialog(page).getByLabel("Reason").fill("Reopened");
    await dialog(page).getByRole("button", { name: "Reactivate school" }).click();
    await expect(page.getByText("Ist School Beta reactivated.")).toBeVisible();
    await expect(page.getByRole("row", { name: /Ist School Beta/ }).getByText("Active")).toBeVisible();
    await signOut(page);
  });

  test("DEC-SCH-001: a Principal sees the status, keeps School administration and cannot change the lifecycle", async ({ page }) => {
    await login(page, "ist.principala");
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await page.getByRole("link", { name: /School profile|Profile/ }).first().click();
    await expect(page.getByRole("heading", { name: "Ist School Alpha" }).first()).toBeVisible();
    await expect(page.getByText("Active", { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /Deactivate school|Reactivate school/ })).toHaveCount(0);
    await shot(page, "policy-principal");
    const version = async () => ((await api(page, "GET", `${trustId}/schools/${alphaId}`)).json as { row_version: number }).row_version;
    for (const target of ["INACTIVE", "ACTIVE"]) {
      const r = await api(page, "POST", `${trustId}/schools/${alphaId}/lifecycle`, { target_status: target, reason: "x", expected_row_version: await version() });
      expect(r.status, target).toBe(403);
    }
    const patched = await api(page, "PATCH", `${trustId}/schools/${alphaId}`, { expected_row_version: await version(), status: "INACTIVE" });
    expect(patched.status).toBe(403);
    expect((await school(page, alphaId)).status).toBe("ACTIVE");

    // The Principal's other School administration is unchanged.
    await page.getByRole("button", { name: "Edit profile" }).click();
    await dialog(page).getByLabel("Contact phone").fill("+91 79 5550 0199");
    await dialog(page).getByRole("button", { name: /Save/ }).click();
    await expect(page.getByText("School profile updated.")).toBeVisible();
    await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
    await expect(page.getByRole("button", { name: "Add new campus" }).or(page.getByRole("tab", { name: "Assignments and history" }))).not.toHaveCount(0);
    await page.context().clearCookies();
  });

  test("SCH-019: working-day answer, IST calendar date and existing profile, Campus and Trust screens intact", async ({ page }) => {
    await login(page, "ist.admin");
    await page.goto(`/trusts/${trustId}/schools/${alphaId}`);
    await expect(page.getByTestId("timezone-value")).toHaveText("Indian Standard Time (IST)");
    const istToday = await page.evaluate(() => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date()));
    await expect(page.getByLabel("Date")).toHaveValue(istToday);
    await page.getByLabel("Date").fill("2027-01-04");
    await page.getByRole("button", { name: "Check working day" }).click();
    const server = await api(page, "GET", `${trustId}/schools/${alphaId}/working-day-resolution?target_date=2027-01-04`);
    expect(server.status).toBe(200);
    expect((server.json as { timezone: string }).timezone).toBe("Asia/Kolkata");
    const working = (server.json as { is_working_day: boolean }).is_working_day;
    await expect(page.getByText(new RegExp(`2027-01-04: ${working ? "a working day" : "not a working day"} in Indian Standard Time`))).toBeVisible();
    await shot(page, "ist-working-day");

    // SCH-003 profile edit and SCH-007 Campus screens still work.
    await page.getByRole("button", { name: "Edit profile" }).click();
    await dialog(page).getByLabel("Contact phone").fill("+91 79 5550 0100");
    await dialog(page).getByRole("button", { name: /Save/ }).click();
    await expect(page.getByText("School profile updated.")).toBeVisible();
    await page.goto(`/trusts/${trustId}/campuses`);
    await expect(page.getByRole("table", { name: "Campuses" }).getByText("Main Campus")).toBeVisible();

    // No time zone selector on the Trust profile edit form either.
    await page.goto(`/trusts/${trustId}`);
    await page.getByRole("button", { name: "Edit details" }).click();
    await expect(page.getByLabel(/time zone/i)).toHaveCount(0);
    await expect(page.getByText("Time zone:")).toBeVisible();
    await signOut(page);
  });

  test("SCH-019: a legacy non-IST record is shown as the server reports it", async ({ page }) => {
    await login(page, "ist.other");
    await page.getByRole("link", { name: "Schools", exact: true }).first().click();
    await expect(page).toHaveURL(/\/trusts\/\d+\/schools$/);
    otherTrustId = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
    const list = (await api(page, "GET", `${otherTrustId}/schools?limit=100`)).json as { items: SchoolRow[] };
    legacyId = list.items[0].id;
    expect(list.items[0].effective_timezone).toBe("Europe/London");
    await page.goto(`/trusts/${otherTrustId}/schools/${legacyId}`);
    await expect(page.getByTestId("timezone-value")).toHaveText("Europe/London");
    await expect(page.getByText("Indian Standard Time (IST)")).toHaveCount(0);
    // A new School would inherit the old zone, so it is refused until the Trust is corrected.
    await page.goto(`/trusts/${otherTrustId}/schools`);
    await page.getByRole("button", { name: "Add a school" }).click();
    await expect(dialog(page).getByTestId("timezone-note")).toContainText("Europe/London");
    await dialog(page).getByLabel("School code").fill("LEG2");
    await dialog(page).getByLabel("Legal name").fill("Legacy Two Legal");
    await dialog(page).getByLabel("Display name").fill("Legacy Two");
    await dialog(page).getByRole("button", { name: "Add school" }).click();
    await expect(dialog(page).getByRole("alert")).toContainText("Indian Standard Time");
    await shot(page, "policy-legacy-refused");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    await page.goto(`/trusts/${otherTrustId}`);
    await page.getByRole("button", { name: "Edit details" }).click();
    await page.getByRole("checkbox", { name: /Change to Indian Standard Time/ }).check();
    await page.getByRole("button", { name: /Save/ }).click();
    await expect(page.getByTestId("timezone-value")).toHaveText("Indian Standard Time (IST)");
    const corrected = await api(page, "POST", `${otherTrustId}/schools`, { school_code: "LEG2", legal_name: "Legacy Two Legal", display_name: "Legacy Two" });
    expect(corrected.status).toBe(201);
    expect((corrected.json as SchoolRow).effective_timezone).toBe("Asia/Kolkata");

    // Cross-Trust access to the first Trust is refused without leaking its Schools.
    for (const [m, p, b] of [
      ["GET", `${trustId}/schools`, undefined],
      ["POST", `${trustId}/schools/${alphaId}/lifecycle`, { target_status: "INACTIVE", reason: "x", expected_row_version: 1 }],
      ["POST", `${trustId}/schools`, { school_code: "X", legal_name: "x", display_name: "x" }],
    ] as [string, string, unknown][]) {
      const r = await api(page, m, p, b);
      expect([403, 404], `${m} ${p}`).toContain(r.status);
      expect(JSON.stringify(r.json)).not.toMatch(/Ist School/);
    }
    await page.context().clearCookies();
  });

  test("AC-S01/S02: unauthorized users are refused and workspace switching stays isolated", async ({ page }) => {
    await login(page, "ist.viewer");
    await openSchools(page);
    await expect(page.getByRole("button", { name: /Add a school|Deactivate|Reactivate/ })).toHaveCount(0);
    expect((await api(page, "POST", `${trustId}/schools`, { school_code: "Z", legal_name: "z", display_name: "z" })).status).toBe(403);
    expect((await api(page, "POST", `${trustId}/schools/${alphaId}/lifecycle`, { target_status: "INACTIVE", reason: "x", expected_row_version: 1 })).status).toBe(403);
    await page.context().clearCookies();

    await login(page, "ist.nobody");
    // Without even school.view the School's existence is not revealed (404); either way it is refused.
    expect([403, 404]).toContain((await api(page, "POST", `${trustId}/schools/${alphaId}/lifecycle`, { target_status: "INACTIVE", reason: "x", expected_row_version: 1 })).status);
    await page.context().clearCookies();

    await login(page, "ist.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Work in Gujarat Trust One \(Trust-wide\)/ }).click();
    await openSchools(page);
    await expect(page.getByRole("row", { name: /Ist School Beta/ })).toBeVisible();
    await expect(page.getByRole("button", { name: "Deactivate Ist School Alpha" })).toBeVisible();
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Ist School Alpha — Gujarat Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByText("Ist School Beta")).toHaveCount(0);
    await page.getByRole("link", { name: /School profile|Profile/ }).first().click();
    await expect(page.getByRole("heading", { name: "Ist School Alpha" }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Edit profile" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Deactivate school|Reactivate school/ })).toHaveCount(0);
    await page.context().clearCookies();
  });

  test("AC-S03: registration and lifecycle are usable on a phone-sized screen", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, "ist.admin");
    await page.goto(`/trusts/${trustId}/schools`);
    await expect(page.getByRole("table", { name: "Schools" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    await page.getByRole("button", { name: "Add a school" }).click();
    const box = await dialog(page).boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(391);
    await shot(page, "ist-mobile");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await page.context().clearCookies();
  });
});
