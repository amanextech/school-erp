/**
 * SCH-FE-025-035-026 browser acceptance against the real backend: Campus facilities, academic Campus/facility
 * associations and capacity plans. Runs only inside infrastructure/e2e-environment.ps1 with seed-planning.py.
 * Synthetic data only. No approval rule exists on this stack, so plan approval is the direct, no-policy path.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

import { shot } from "./support";
import { asJson, ids, learn, login, orgApi, PW, schoolApi, type Json } from "./planning-support";

const dialog = (page: Page) => page.getByRole("dialog");
const field = (page: Page, label: string | RegExp) => dialog(page).getByLabel(label);
const route = (s: { org: number; school: number }, rest: string) => `/trusts/${s.org}/schools/${s.school}/${rest}`;
const visible = (l: Locator) => l.filter({ visible: true }).first();
const fx = { mainCampus: 0, sharedCampus: 0, betaCampus: 0, configId: 0, classId: 0, sectionA: 0, sectionB: 0, yearId: 0, buildingId: 0, floorId: 0, facilityId: 0 };

const campusApi = (page: Page, method: string, campus: number, rest: string, body?: unknown) =>
  orgApi(page, method, ids.A.org, `campuses/${campus}/${rest}`, body);
const items = (r: { json: Record<string, unknown> | null }) => (r.json as unknown as { items: (Json & Record<string, unknown>)[] }).items;

async function openCampus(page: Page, name: string) {
  await page.goto(route(ids.A, "campuses"));
  const row = page.getByRole("row", { name: new RegExp(name) }).filter({ visible: true }).first();
  await row.getByRole("button", { name: "View details" }).click();
  await expect(page.getByRole("heading", { name: new RegExp(`Campus Details — ${name}`) })).toBeVisible();
}

async function openSetup(page: Page, tab: string) {
  await page.goto(route(ids.A, "academic-setup"));
  await page.getByRole("tab", { name: tab, exact: true }).click();
}

async function noOverflow(page: Page, name: string) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 860 });
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over, `${name} at ${width}px`).toBeLessThanOrEqual(0);
    await shot(page, `planning-${name}-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 860 });
}

/** One dialog by keyboard alone: opens from its button, holds the focus, names every field, closes on Escape. */
async function keyboardDialog(page: Page, opener: Locator, invalid: { submit: string; message: string | RegExp }) {
  await opener.focus();
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toBeVisible();
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 860 });
    const box = (await dialog(page).boundingBox())!;
    expect(box.x >= 0 && box.x + box.width <= width, `dialog at ${width}px`).toBe(true);
  }
  await page.setViewportSize({ width: 1280, height: 860 });
  const unnamed = await dialog(page).evaluate((node) =>
    [...node.querySelectorAll<HTMLInputElement>("input, select, textarea")].filter((e) => !e.labels?.length && !e.getAttribute("aria-label")).length,
  );
  expect(unnamed, "fields without a label").toBe(0);
  for (let i = 0; i < 30; i += 1) {
    await page.keyboard.press("Tab");
    const outside = await page.evaluate(() => {
      const at = document.activeElement;
      return !!at && at !== document.body && !at.closest("dialog");
    });
    expect(outside, "focus left the dialog").toBe(false);
  }
  await dialog(page).getByRole("button", { name: invalid.submit }).focus();
  await page.keyboard.press("Enter");
  await expect(dialog(page).getByText(invalid.message)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(opener).toBeFocused();
}

test.describe("SCH-FE-025-035-026 facilities, location associations and capacity plans", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("fixtures: Campuses (one School's, one shared), a configuration with a class and two sections", async ({ page }) => {
    await login(page, "pln.admin");
    await learn(page);
    const A = ids.A;
    const main = await orgApi(page, "POST", A.org, `schools/${A.school}/campuses`, { name: "Alpha Main", campus_code: "A-MAIN", address: null, starts_on: "2026-04-01", ends_on: null });
    expect(main.status, JSON.stringify(main.json)).toBe(201);
    fx.mainCampus = asJson(main).id;
    const beta = await orgApi(page, "POST", A.org, `schools/${ids.B.school}/campuses`, { name: "Beta Only", campus_code: "B-ONLY", address: null, starts_on: "2026-04-01", ends_on: null });
    expect(beta.status, JSON.stringify(beta.json)).toBe(201);
    fx.betaCampus = asJson(beta).id;
    const shared = await orgApi(page, "POST", A.org, "campuses", { name: "Shared Hub", campus_code: "HUB", address: null });
    expect(shared.status, JSON.stringify(shared.json)).toBe(201);
    fx.sharedCampus = asJson(shared).id;
    for (const school of [A.school, ids.B.school]) {
      const r = await orgApi(page, "POST", A.org, `schools/${school}/campus-assignments`, { campus_id: fx.sharedCampus, starts_on: "2026-04-01", ends_on: null });
      expect(r.status, JSON.stringify(r.json)).toBe(201);
    }
    // A configuration with a class and two sections, and no academic year yet (a year locks it as history).
    const cfg = await schoolApi(page, "POST", A, "academic-configs", { config_code: "CFG-PL", name: "Plan configuration", effective_from: "2026-04-01", effective_to: null });
    expect(cfg.status, JSON.stringify(cfg.json)).toBe(201);
    fx.configId = asJson(cfg).id;
    const cls = await schoolApi(page, "POST", A, `academic-configs/${fx.configId}/classes`, { class_code: "C6", name: "Class 6", display_order: 1, allows_streams: false });
    expect(cls.status, JSON.stringify(cls.json)).toBe(201);
    fx.classId = asJson(cls).id;
    for (const code of ["A", "B"]) {
      const sec = await schoolApi(page, "POST", A, `academic-configs/${fx.configId}/sections`, { section_code: code, name: `Section ${code}`, class_id: fx.classId, display_order: 1 });
      expect(sec.status, JSON.stringify(sec.json)).toBe(201);
      if (code === "A") fx.sectionA = asJson(sec).id;
      else fx.sectionB = asJson(sec).id;
    }
  });

  test("SCH-025: a building, a floor and a facility are recorded with their hierarchy, capacity and status", async ({ page }) => {
    await login(page, "pln.managera");
    await openCampus(page, "Alpha Main");
    await expect(page.getByRole("heading", { name: "Buildings, floors and facilities" })).toBeVisible();
    await page.getByRole("button", { name: "Add building" }).click();
    await dialog(page).getByRole("button", { name: "Record building" }).click();
    await expect(dialog(page).getByText("Enter a building code, for example MAIN.")).toBeVisible();
    await field(page, /^Building code/).fill("main");
    await field(page, "Building name").fill("Main Block");
    await dialog(page).getByRole("button", { name: "Record building" }).click();
    await expect(page.getByText("Building recorded.")).toBeVisible();

    await page.getByRole("tab", { name: "Floors", exact: true }).click();
    await page.getByRole("button", { name: "Add floor" }).click();
    await field(page, /^Floor code/).fill("gf");
    await field(page, "Floor name").fill("Ground floor");
    await dialog(page).getByRole("button", { name: "Record floor" }).click();
    await expect(page.getByText("Floor recorded.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Building floors" })).toContainText("Ground floor");

    await page.getByRole("tab", { name: "Facilities", exact: true }).click();
    await page.getByRole("button", { name: "Add facility" }).click();
    await field(page, /^Facility code/).fill("r101");
    await field(page, "Facility name").fill("Room 101");
    await field(page, /^Physical capacity/).fill("40");
    await field(page, /^Building/).selectOption({ label: "Main Block (MAIN)" });
    await expect(field(page, /^Floor/)).toBeEnabled();
    await field(page, /^Floor/).selectOption({ label: "Ground floor" });
    await dialog(page).getByRole("button", { name: "Record facility" }).click();
    await expect(page.getByText("Facility recorded.")).toBeVisible();
    const table = page.getByRole("table", { name: "Campus facilities" });
    await expect(table).toContainText("Room 101");
    await expect(table).toContainText("Main Block · Ground floor");
    await expect(table).toContainText("40 seats");
    await shot(page, "facilities-1280");
    fx.facilityId = items(await campusApi(page, "GET", fx.mainCampus, "facilities"))[0].id;
    fx.buildingId = items(await campusApi(page, "GET", fx.mainCampus, "buildings"))[0].id;
    fx.floorId = items(await campusApi(page, "GET", fx.mainCampus, `buildings/${fx.buildingId}/floors`))[0].id;
  });

  test("SCH-025: duplicates and invalid records are refused, and a code, building or floor cannot be reassigned", async ({ page }) => {
    await login(page, "pln.managera");
    await openCampus(page, "Alpha Main");
    await page.getByRole("button", { name: "Add facility" }).click();
    await field(page, /^Facility code/).fill("R101");
    await field(page, "Facility name").fill("Duplicate");
    await dialog(page).getByRole("button", { name: "Record facility" }).click();
    await expect(dialog(page).getByText(/facility_code already exists/)).toBeVisible();
    await field(page, /^Physical capacity/).fill("0");
    await dialog(page).getByRole("button", { name: "Record facility" }).click();
    await expect(dialog(page).getByText(/whole number of seats above zero/)).toBeVisible();
    await page.keyboard.press("Escape");
    // The API refuses a reassignment and offers no deletion.
    const moved = await campusApi(page, "PATCH", fx.mainCampus, `facilities/${fx.facilityId}`, { expected_row_version: 1, building_id: 999 });
    expect(moved.status).toBe(422);
    expect((await campusApi(page, "DELETE", fx.mainCampus, `facilities/${fx.facilityId}`)).status).toBe(405);
    // A floor needs its building.
    const orphan = await campusApi(page, "POST", fx.mainCampus, "facilities", { facility_code: "X1", name: "X", facility_type: "HALL", floor_id: fx.floorId });
    expect(orphan.status).toBe(422);
    // An active building with active floors cannot be retired.
    const retire = await campusApi(page, "PATCH", fx.mainCampus, `buildings/${fx.buildingId}`, { expected_row_version: 1, status: "RETIRED" });
    expect(retire.status).toBe(409);
  });

  test("SCH-025: a facility is amended and retired, and a retired one is kept as history", async ({ page }) => {
    await login(page, "pln.managera");
    await openCampus(page, "Alpha Main");
    await visible(page.getByRole("button", { name: "Edit facility Room 101" })).click();
    await field(page, "Facility name").fill("Room 101 (renamed)");
    await field(page, /^Physical capacity/).fill("45");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Facility updated.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Campus facilities" })).toContainText("45 seats");
    await visible(page.getByRole("button", { name: "Edit facility Room 101 (renamed)" })).click();
    await field(page, "Status").selectOption({ label: "Retired" });
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Facility updated.")).toBeVisible();
    await expect(page.getByText("This Campus has no active facilities.")).toBeVisible();
    await page.getByRole("checkbox", { name: /Show inactive and retired/ }).check();
    await expect(page.getByRole("table", { name: "Campus facilities" })).toContainText("Retired");
    await expect(page.getByRole("button", { name: /Edit facility Room 101/ })).toHaveCount(0);
    const back = await campusApi(page, "PATCH", fx.mainCampus, `facilities/${fx.facilityId}`, { expected_row_version: 99, status: "ACTIVE" });
    expect([409, 422]).toContain(back.status);
    // A fresh active facility for the associations below.
    await page.getByRole("button", { name: "Add facility" }).click();
    await field(page, /^Facility code/).fill("R201");
    await field(page, "Facility name").fill("Room 201");
    await field(page, /^Physical capacity/).fill("40");
    await dialog(page).getByRole("button", { name: "Record facility" }).click();
    await expect(page.getByText("Facility recorded.")).toBeVisible();
    fx.facilityId = items(await campusApi(page, "GET", fx.mainCampus, "facilities")).find((f) => f.facility_code === "R201")!.id;
  });

  test("SCH-025: a shared Campus needs shared-Campus authority; view-only and other-School users cannot change anything", async ({ page }) => {
    await login(page, "pln.managera");
    await openCampus(page, "Shared Hub");
    await page.getByRole("button", { name: "Add facility" }).click();
    await field(page, /^Facility code/).fill("HALL1");
    await field(page, "Facility name").fill("Hub hall");
    await dialog(page).getByRole("button", { name: "Record facility" }).click();
    await expect(dialog(page).getByText(/shared-Campus authority|Shared Campus facility management/)).toBeVisible();
    await page.keyboard.press("Escape");

    await login(page, "pln.viewera");
    await openCampus(page, "Alpha Main");
    await expect(page.getByRole("table", { name: "Campus facilities" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add facility" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Add building" })).toHaveCount(0);
    await expect(page.getByText(/needs the Campus management permission/)).toBeVisible();

    await login(page, "pln.plaina");
    expect([403, 404]).toContain((await campusApi(page, "GET", fx.mainCampus, "facilities")).status);

    await login(page, "pln.managerb");
    expect([403, 404]).toContain((await campusApi(page, "GET", fx.mainCampus, "facilities")).status);
    expect([403, 404]).toContain((await campusApi(page, "POST", fx.mainCampus, "facilities", { facility_code: "B1", name: "B", facility_type: "HALL" })).status);

    await login(page, "pln.other");
    expect([403, 404]).toContain((await campusApi(page, "GET", fx.mainCampus, "facilities")).status);
  });

  test("SCH-035: a Campus and a facility are associated with parts of the academic structure", async ({ page }) => {
    await login(page, "pln.managera");
    await openSetup(page, "Campus and facilities");
    await expect(page.getByText(/Associations are optional/)).toBeVisible();
    await page.getByRole("button", { name: "Add Campus association" }).click();
    await field(page, /^Class/).selectOption({ label: "Class 6" });
    await field(page, "Campus").selectOption({ label: "Alpha Main" });
    await dialog(page).getByRole("button", { name: "Record association" }).click();
    await expect(page.getByText("Campus association recorded.")).toBeVisible();
    const campusTable = page.getByRole("table", { name: "Campus associations" });
    await expect(campusTable).toContainText("Class 6");
    await expect(campusTable).toContainText("Alpha Main (A-MAIN)");
    await expect(campusTable).toContainText("Current");

    await page.getByRole("button", { name: "Add facility association" }).click();
    await field(page, "Applies to").selectOption({ label: "A section" });
    await field(page, /^Section/).selectOption({ label: "Class 6 · Section A" });
    await field(page, "Campus").selectOption({ label: "Alpha Main" });
    await expect(field(page, "Facility")).toBeEnabled();
    await field(page, "Facility").selectOption({ label: "Room 201 (R201)" });
    await dialog(page).getByRole("button", { name: "Record association" }).click();
    await expect(page.getByText("Facility association recorded.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Facility associations" })).toContainText("Room 201 (R201)");
    await shot(page, "associations-1280");
  });

  test("SCH-035: overlaps and cross-School references are refused, and a future association is Scheduled", async ({ page }) => {
    await login(page, "pln.managera");
    await openSetup(page, "Campus and facilities");
    // A second primary for the same class and period overlaps the first.
    await page.getByRole("button", { name: "Add Campus association" }).click();
    await field(page, /^Class/).selectOption({ label: "Class 6" });
    await field(page, "Campus").selectOption({ label: "Alpha Main" });
    await dialog(page).getByRole("button", { name: "Record association" }).click();
    await expect(dialog(page).getByText(/overlapping primary Campus association/)).toBeVisible();
    await page.keyboard.press("Escape");
    // The same class, not primary, from a future date at the shared Campus: recorded and Scheduled.
    await page.getByRole("button", { name: "Add Campus association" }).click();
    await field(page, /^Class/).selectOption({ label: "Class 6" });
    await field(page, "Campus").selectOption({ label: "Shared Hub" });
    await field(page, "From").fill("2027-01-01");
    await dialog(page).getByLabel(/^Primary location/).uncheck();
    await dialog(page).getByRole("button", { name: "Record association" }).click();
    await expect(page.getByText("Campus association recorded.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Campus associations" })).toContainText("Scheduled");

    const base = `academic-configs/${fx.configId}`;
    const body = { target_kind: "CLASS", class_id: fx.classId, campus_id: fx.betaCampus, is_primary: false, effective_from: "2026-05-01", effective_to: null };
    // A Campus that is not assigned to this School.
    expect([404, 409, 422]).toContain((await schoolApi(page, "POST", ids.A, `${base}/campus-associations`, body)).status);
    // A facility of another Campus than the one named.
    const mismatch = await schoolApi(page, "POST", ids.A, `${base}/facility-associations`, {
      target_kind: "SECTION", section_id: fx.sectionB, campus_id: fx.sharedCampus, facility_id: fx.facilityId, is_primary: true, effective_from: "2026-05-01", effective_to: null,
    });
    expect([404, 409, 422]).toContain(mismatch.status);
    // An academic unit that is not part of this configuration.
    expect([404, 422]).toContain((await schoolApi(page, "POST", ids.A, `${base}/campus-associations`, { ...body, class_id: 999999, campus_id: fx.mainCampus })).status);

    await login(page, "pln.managerb");
    expect([403, 404]).toContain((await schoolApi(page, "GET", ids.A, `${base}/campus-associations`)).status);
    expect([403, 404]).toContain((await schoolApi(page, "POST", ids.A, `${base}/campus-associations`, { ...body, campus_id: fx.mainCampus })).status);
    await login(page, "pln.other");
    expect([403, 404]).toContain((await schoolApi(page, "GET", ids.A, `${base}/facility-associations`)).status);
  });

  test("SCH-035: an association is amended, ended and retired, and stays as history", async ({ page }) => {
    await login(page, "pln.managera");
    await openSetup(page, "Campus and facilities");
    await visible(page.getByRole("button", { name: /^Edit association for Class 6/ })).click();
    await field(page, "Until").fill("2027-03-01");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Association updated.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Campus associations" })).toContainText("1 Mar 2027");

    const facilityTable = page.getByRole("table", { name: "Facility associations" });
    await visible(facilityTable.getByRole("button", { name: /^End association for/ })).click();
    await field(page, "No longer applies from").fill("2027-02-01");
    await dialog(page).getByRole("button", { name: "End association" }).click();
    await expect(page.getByText("Association ended.")).toBeVisible();

    await visible(page.getByRole("table", { name: "Facility associations" }).getByRole("button", { name: /^Retire association for/ })).click();
    await dialog(page).getByRole("button", { name: "Retire association" }).click();
    await expect(page.getByText(/Association retired/)).toBeVisible();
    await expect(page.getByText("No facility associations")).toBeVisible();
    await page.getByRole("checkbox", { name: "Show retired associations" }).check();
    await expect(page.getByRole("table", { name: "Facility associations" })).toContainText("Retired");
    await expect(page.getByRole("table", { name: "Facility associations" }).getByRole("button", { name: /^Edit association/ })).toHaveCount(0);
  });

  test("fixture: an academic year that uses the configuration", async ({ page }) => {
    await login(page, "pln.admin");
    const yr = await schoolApi(page, "POST", ids.A, "academic-years", { year_code: "2026-27", name: "Year 2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", academic_config_id: fx.configId });
    expect(yr.status, JSON.stringify(yr.json)).toBe(201);
    fx.yearId = asJson(yr).id;
  });

  test("SCH-035: associations stay visible once an academic year uses the configuration", async ({ page }) => {
    await login(page, "pln.managera");
    await openSetup(page, "Campus and facilities");
    await expect(page.getByRole("table", { name: "Campus associations" })).toContainText("Alpha Main");
    const locked = await page.getByText(/cannot be changed here/).count();
    if (locked > 0) await expect(page.getByRole("button", { name: "Add Campus association" })).toHaveCount(0);
    else await expect(page.getByRole("button", { name: "Add Campus association" })).toBeVisible();
  });

  test("SCH-026: a draft capacity plan is recorded, edited and checked against the backend's rules", async ({ page }) => {
    await login(page, "pln.managera");
    await openSetup(page, "Capacity planning");
    await expect(page.getByText(/enrol, reserve a seat/)).toBeVisible();
    await page.getByRole("button", { name: "Add capacity plan" }).click();
    await field(page, "Section").selectOption({ label: "Class 6 · Section A" });
    await field(page, "Planned seats").fill("40");
    await field(page, "Campus").selectOption({ label: "Alpha Main" });
    await dialog(page).getByRole("button", { name: "Record draft" }).click();
    await expect(page.getByText("Draft capacity plan recorded.")).toBeVisible();
    const table = page.getByRole("table", { name: "Capacity plans" });
    await expect(table).toContainText("Class 6 · Section A");
    await expect(table).toContainText("Alpha Main");
    await expect(table).toContainText("Draft");
    // A duplicate draft for the same scope is refused.
    await page.getByRole("button", { name: "Add capacity plan" }).click();
    await field(page, "Section").selectOption({ label: "Class 6 · Section A" });
    await field(page, "Planned seats").fill("30");
    await field(page, "Campus").selectOption({ label: "Alpha Main" });
    await dialog(page).getByRole("button", { name: "Record draft" }).click();
    await expect(dialog(page).getByText(/draft or pending capacity plan already exists/)).toBeVisible();
    await page.keyboard.press("Escape");
    // Dates outside the year are refused.
    await page.getByRole("button", { name: "Add capacity plan" }).click();
    await field(page, "Applies to").selectOption({ label: "Whole School" });
    await field(page, "Planned seats").fill("500");
    await field(page, "First day").fill("2025-01-01");
    await dialog(page).getByRole("button", { name: "Record draft" }).click();
    await expect(dialog(page).getByText(/must fall within the academic year/)).toBeVisible();
    await page.keyboard.press("Escape");

    await visible(page.getByRole("button", { name: /^Edit capacity plan for Class 6/ })).click();
    await field(page, "Planned seats").fill("42");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Draft capacity plan updated.")).toBeVisible();
    await expect(table).toContainText("42");
    await expect(page.getByRole("button", { name: /^Submit capacity plan for Class 6/ }).first()).toBeVisible();
  });

  test("SCH-026: an approved plan resolves as effective capacity, is revised as a draft, and history is kept", async ({ page }) => {
    // No approval rule is active on this stack: submission goes straight to the approver, who decides in the screen.
    await login(page, "pln.managera");
    await openSetup(page, "Capacity planning");
    await visible(page.getByRole("button", { name: /^Submit capacity plan for Class 6/ })).click();
    await dialog(page).getByRole("button", { name: "Submit for approval" }).click();
    await expect(page.getByText(/submitted for approval/)).toBeVisible();
    await expect(page.getByRole("button", { name: /^Approve capacity plan/ })).toHaveCount(0); // the manager lacks the permission
    await login(page, "pln.approvera");
    await openSetup(page, "Capacity planning");
    await visible(page.getByRole("button", { name: /^Approve capacity plan for Class 6/ })).click();
    await dialog(page).getByRole("button", { name: "Approve capacity plan" }).click();
    await expect(page.getByText(/Capacity plan approved/)).toBeVisible();
    const draft = items(await schoolApi(page, "GET", ids.A, `capacity-plans?academic_year_id=${fx.yearId}`)).find((p) => p.status === "APPROVED")!;

    await login(page, "pln.managera");
    await openSetup(page, "Capacity planning");
    await expect(page.getByRole("table", { name: "Capacity plans" })).toContainText("Approved");
    await page.getByLabel("Resolve for").selectOption({ label: "A section" });
    await page.getByLabel("Part of the structure").selectOption({ label: "Class 6 · Section A" });
    // The plan is for Alpha Main: the server resolves it for that Campus.
    await page.getByLabel("Campus (optional)").selectOption({ label: "Alpha Main" });
    await page.getByRole("button", { name: "Show effective capacity" }).click();
    await expect(page.getByText("42 seats")).toBeVisible();
    await expect(page.getByText("Yes: an approved plan")).toBeVisible();
    // A manager without the protected approval permission cannot retire an approved plan.
    await expect(page.getByRole("button", { name: /^Retire capacity plan for Class 6/ })).toHaveCount(0);
    const retire = await schoolApi(page, "POST", ids.A, `capacity-plans/${draft.id}/retire`, { expected_row_version: 99 });
    expect([403, 409]).toContain(retire.status);

    await visible(page.getByRole("button", { name: /^Revise capacity plan for Class 6/ })).click();
    await field(page, "Planned seats").fill("48");
    await dialog(page).getByRole("button", { name: "Record draft revision" }).click();
    await expect(page.getByText(/Draft revision 2 recorded/)).toBeVisible();
    await page.getByRole("checkbox", { name: /Show earlier revisions/ }).check();
    const table = page.getByRole("table", { name: "Capacity plans" });
    await expect(table).toContainText("Approved");
    await expect(table).toContainText("Draft");
    // The approved figure is unchanged while the revision is a draft.
    await page.getByRole("button", { name: "Show effective capacity" }).click();
    await expect(page.getByText("42 seats")).toBeVisible();
    await shot(page, "capacity-1280");
  });

  test("SCH-026 / BG-1: a mandatory Trust rule governs, the request is traceable and the approver sees the plan", async ({ page }) => {
    await login(page, "pln.admin");
    const rule = {
      target_kind: "CAPACITY_PLAN", action_code: "APPROVE", create_permission: "academic.manage", approve_permission: "academic_capacity.approve",
      validity_hours: 24, effective_from: "2026-01-01",
    };
    const mandatory = await orgApi(page, "POST", ids.A.org, "approval-policy-rules", { ...rule, scope_type: "TENANT", rule_code: "CAP_TRUST_MANDATORY", change_reason: "Trust-wide", is_mandatory: true });
    expect(mandatory.status, JSON.stringify(mandatory.json)).toBe(201);
    const m = asJson(mandatory);
    expect((await orgApi(page, "POST", ids.A.org, `approval-policy-rules/${m.id}/activate`, { expected_row_version: m.row_version })).status).toBe(200);

    await login(page, "pln.managera");
    // A School's differently coded rule can no longer be written over the mandatory Trust rule.
    const local = await orgApi(page, "POST", ids.A.org, "approval-policy-rules", { ...rule, scope_type: "SCHOOL", school_id: ids.A.school, rule_code: "CAP_SCHOOL_LOCAL", validity_hours: 720, change_reason: "Local" });
    expect(local.status, JSON.stringify(local.json)).toBe(409);

    await openSetup(page, "Capacity planning");
    await page.getByRole("button", { name: "Add capacity plan" }).click();
    await field(page, "Applies to").selectOption({ label: "Whole School" });
    await field(page, "Planned seats").fill("500");
    await dialog(page).getByRole("button", { name: "Record draft" }).click();
    await expect(page.getByText("Draft capacity plan recorded.")).toBeVisible();
    await visible(page.getByRole("button", { name: /^Submit capacity plan for Whole School/ })).click();
    await dialog(page).getByRole("button", { name: "Submit for approval" }).click();
    await expect(page.getByText(/submitted for approval/)).toBeVisible();

    const pending = items(await schoolApi(page, "GET", ids.A, `capacity-plans?academic_year_id=${fx.yearId}`)).find((p) => p.status === "PENDING_APPROVAL")!;
    const requestId = pending.approval_request_id as unknown as number;
    const read = await orgApi(page, "GET", ids.A.org, `approvals/${requestId}?school_id=${ids.A.school}`);
    const request = (read.json as unknown as { request: Record<string, unknown> }).request;
    expect(request.policy_rule_id).toBe(m.id);
    expect(request.request_type).toBe("CAP_TRUST_MANDATORY");

    // The approver sees the plan in words on the existing approval screen.
    await page.getByRole("link", { name: /^View the approval request for Whole School/ }).click();
    await expect(page.getByRole("heading", { name: "Capacity plan" })).toBeVisible();
    await expect(page.getByText("500")).toBeVisible();
    await expect(page.getByText("Plan School Alpha").first()).toBeVisible();
    await expect(page.getByText(/planned_capacity/)).toHaveCount(0);
    await shot(page, "approval-capacity-1280");

    // The requester cannot decide it; the plan cannot be finalized before the request is approved.
    expect([403, 404, 409]).toContain((await orgApi(page, "POST", ids.A.org, `approvals/${requestId}/approve?school_id=${ids.A.school}`, { remarks: "self" })).status);
    await login(page, "pln.approvera");
    await openSetup(page, "Capacity planning");
    await visible(page.getByRole("button", { name: /^Approve capacity plan for Whole School/ })).click();
    await dialog(page).getByRole("button", { name: "Approve capacity plan" }).click();
    await expect(dialog(page).getByText(/must be APPROVED before finalizing/)).toBeVisible();
    await page.keyboard.press("Escape");
    const decided = await orgApi(page, "POST", ids.A.org, `approvals/${requestId}/approve?school_id=${ids.A.school}`, { remarks: "Reviewed" });
    expect(decided.status, JSON.stringify(decided.json)).toBe(200);
    await openSetup(page, "Capacity planning");
    await visible(page.getByRole("button", { name: /^Approve capacity plan for Whole School/ })).click();
    await dialog(page).getByRole("button", { name: "Approve capacity plan" }).click();
    await expect(page.getByText(/Capacity plan approved/)).toBeVisible();
    await expect(page.getByRole("table", { name: "Capacity plans" })).toContainText("500");

    // A rejection keeps the plan as history and the approved capacity unchanged.
    await login(page, "pln.managera");
    await openSetup(page, "Capacity planning");
    await page.getByRole("checkbox", { name: /Show earlier revisions/ }).check();
    await visible(page.getByRole("button", { name: /^Edit capacity plan for Class 6/ })).click();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await visible(page.getByRole("button", { name: /^Submit capacity plan for Class 6/ })).click();
    await dialog(page).getByRole("button", { name: "Submit for approval" }).click();
    await expect(page.getByText(/submitted for approval/)).toBeVisible();
    await login(page, "pln.approvera");
    await openSetup(page, "Capacity planning");
    await page.getByRole("checkbox", { name: /Show earlier revisions/ }).check();
    await visible(page.getByRole("button", { name: /^Reject capacity plan for Class 6/ })).click();
    await field(page, /^Reason for rejecting/).fill("Over budget");
    await dialog(page).getByRole("button", { name: "Reject capacity plan" }).click();
    await expect(page.getByText(/Capacity plan rejected/)).toBeVisible();
    await expect(page.getByRole("table", { name: "Capacity plans" })).toContainText("Rejected");
    await page.getByLabel("Resolve for").selectOption({ label: "A section" });
    await page.getByLabel("Part of the structure").selectOption({ label: "Class 6 · Section A" });
    await page.getByLabel("Campus (optional)").selectOption({ label: "Alpha Main" });
    await page.getByRole("button", { name: "Show effective capacity" }).click();
    await expect(page.getByText("42 seats")).toBeVisible();
  });

  test("SCH-026: view-only and unauthorized access, cross-School and cross-Trust isolation", async ({ page }) => {
    await login(page, "pln.viewera");
    await openSetup(page, "Capacity planning");
    await expect(page.getByRole("table", { name: "Capacity plans" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add capacity plan" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Edit capacity plan|^Revise|^Retire/ })).toHaveCount(0);
    expect((await schoolApi(page, "POST", ids.A, "capacity-plans", { academic_year_id: fx.yearId, config_id: fx.configId, scope_level: "SCHOOL", planned_capacity: 10 })).status).toBe(403);

    await login(page, "pln.managerb");
    expect([403, 404]).toContain((await schoolApi(page, "GET", ids.A, "capacity-plans")).status);
    expect([403, 404]).toContain((await schoolApi(page, "POST", ids.A, "capacity-plans", { academic_year_id: fx.yearId, config_id: fx.configId, scope_level: "SCHOOL", planned_capacity: 10 })).status);
    await login(page, "pln.other");
    expect([403, 404]).toContain((await schoolApi(page, "GET", ids.A, "capacity-plans")).status);
    expect([403, 404]).toContain((await schoolApi(page, "GET", ids.A, `capacity-resolution?academic_year_id=${fx.yearId}`)).status);
    // The manager cannot approve: approval is a separate, protected permission.
    await login(page, "pln.managera");
    expect((await schoolApi(page, "POST", ids.A, "capacity-plans/1/approve", { expected_row_version: 1 })).status).toBe(403);
  });

  test("workspace switching shows only the School in view, and nothing survives the switch", async ({ page }) => {
    await login(page, "pln.dual");
    await page.getByRole("button", { name: "Work in Plan School Alpha" }).click();
    await page.goto(route(ids.A, "academic-setup"));
    await page.getByRole("tab", { name: "Capacity planning", exact: true }).click();
    await expect(page.getByRole("table", { name: "Capacity plans" })).toContainText("Class 6 · Section A");
    await page.goto(route(ids.B, "academic-setup"));
    await page.getByRole("tab", { name: "Capacity planning", exact: true }).click();
    await expect(page.getByText("No academic year yet")).toBeVisible();
    await expect(page.getByText("Class 6 · Section A")).toHaveCount(0);
    await page.goto(route(ids.B, "campuses"));
    await expect(page.getByText("Alpha Main")).toHaveCount(0);
  });

  test("keyboard operation and responsive layouts", async ({ page }) => {
    await login(page, "pln.managera");
    await openCampus(page, "Alpha Main");
    await keyboardDialog(page, page.getByRole("button", { name: "Add facility" }), { submit: "Record facility", message: "Enter a facility code, for example ROOM-101." });
    await noOverflow(page, "facilities");
    await openSetup(page, "Campus and facilities");
    await keyboardDialog(page, page.getByRole("button", { name: "Add Campus association" }), { submit: "Record association", message: "Choose what this applies to." });
    await noOverflow(page, "associations");
    await openSetup(page, "Capacity planning");
    await keyboardDialog(page, page.getByRole("button", { name: "Add capacity plan" }), { submit: "Record draft", message: "Choose what this plan applies to." });
    await noOverflow(page, "capacity");
  });
});
