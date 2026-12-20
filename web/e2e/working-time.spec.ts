/**
 * SCH-027 browser acceptance against the real backend: working patterns, School shifts and working-day
 * resolution. Runs only inside infrastructure/e2e-environment.ps1 with seed-working-time.py. Synthetic data only.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

import { shot } from "./support";
import { asJson, buildAcademics, ids, learn, login, orgApi, PW, schoolApi } from "./planning-support";

const dialog = (page: Page) => page.getByRole("dialog");
const field = (page: Page, label: string | RegExp) => dialog(page).getByLabel(label);
const route = (s: { org: number; school: number }, rest: string) => `/trusts/${s.org}/schools/${s.school}/${rest}`;
const fx = { campus: 0, betaCampus: 0, yearId: 0 };
/** Today in India: the server's own notion of the School's date. */
const TODAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());

// Every later date follows from today, so the journey does not expire.
const day = (iso: string, plus: number) => new Date(Date.parse(iso) + plus * 86_400_000).toISOString().slice(0, 10);
const weekday = (iso: string) => new Date(iso).getUTCDay();
const monthStart = (ahead: number) => new Date(Date.UTC(Number(TODAY.slice(0, 4)), Number(TODAY.slice(5, 7)) - 1 + ahead, 1)).toISOString().slice(0, 10);
const NEXT = monthStart(1);
const SAT1 = day(NEXT, (6 - weekday(NEXT) + 7) % 7);
const MONDAY = day(SAT1, 2);
const SAT2 = day(SAT1, 7);
const SUNDAY = day(SAT2, 1);
const HOLIDAY = day(SAT2, 10);
/** The academic year (April to March) holding those dates. */
const FY = Number(NEXT.slice(0, 4)) - (Number(NEXT.slice(5, 7)) < 4 ? 1 : 0);
/** The day the first records hand over to their successors. */
const HANDOVER = monthStart(4);
const ANCHOR = day(HANDOVER, (1 - weekday(HANDOVER) + 7) % 7);

async function openTab(page: Page, tab: "Working patterns" | "Shifts") {
  await page.goto(route(ids.A, "academic-setup"));
  await page.getByRole("tab", { name: tab, exact: true }).click();
  await expect(page.getByRole("heading", { name: tab, exact: true }).first()).toBeVisible();
}

const table = (page: Page, name: "Working patterns" | "Shifts") => page.getByRole("table", { name });
const press = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).filter({ visible: true }).first().click();

async function confirm(page: Page, label: string) {
  await dialog(page).getByRole("button", { name: label, exact: true }).click();
  await expect(dialog(page)).toHaveCount(0);
}

async function resolve(page: Page, date: string, campus: string) {
  await page.getByLabel("Resolve for Campus").selectOption({ label: campus });
  await page.getByLabel("Date", { exact: true }).fill(date);
  const answered = page.waitForResponse((r) => r.url().includes("/working-day-resolution?"));
  await page.getByRole("button", { name: "Check working day" }).click();
  await answered;
}

async function noOverflow(page: Page, name: string) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 860 });
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over, `${name} at ${width}px`).toBeLessThanOrEqual(0);
    await shot(page, `working-time-${name}-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 860 });
}

/** One dialog by keyboard alone: opens from its button, holds the focus, names every field, closes on Escape. */
async function keyboardDialog(page: Page, opener: Locator, invalid: { submit: string; message: string }) {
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

test.describe("SCH-027 working patterns and shifts", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("fixtures: a Campus per School and an active academic year with a holiday and an exception", async ({ page }) => {
    await login(page, "pln.admin");
    await learn(page);
    const main = await orgApi(page, "POST", ids.A.org, `schools/${ids.A.school}/campuses`, { name: "Alpha Main", campus_code: "A-MAIN", address: null, starts_on: "2026-04-01", ends_on: null });
    expect(main.status, JSON.stringify(main.json)).toBe(201);
    fx.campus = asJson(main).id;
    const beta = await orgApi(page, "POST", ids.A.org, `schools/${ids.B.school}/campuses`, { name: "Beta Only", campus_code: "B-ONLY", address: null, starts_on: "2026-04-01", ends_on: null });
    expect(beta.status, JSON.stringify(beta.json)).toBe(201);
    fx.betaCampus = asJson(beta).id;
    const { year, config } = await buildAcademics(page, ids.A, "WT", FY);
    const detail = (await schoolApi(page, "GET", ids.A, `academic-configs/${config.id}`)).json as unknown as { config: { row_version: number } };
    const ready = await schoolApi(page, "POST", ids.A, `academic-configs/${config.id}/activate`, { expected_row_version: detail.config.row_version });
    expect(ready.status, JSON.stringify(ready.json)).toBe(200);
    fx.yearId = year.id;
    const active = await schoolApi(page, "POST", ids.A, `academic-years/${year.id}/lifecycle`, { expected_row_version: year.row_version, action: "ACTIVATE" });
    expect(active.status, JSON.stringify(active.json)).toBe(200);
    for (const entry of [
      { title: "Republic Day", entry_type: "HOLIDAY", starts_on: HOLIDAY, ends_on: HOLIDAY },
      { title: "Compensation Sunday", entry_type: "WORKING_DAY_EXCEPTION", starts_on: SUNDAY, ends_on: SUNDAY, is_working_day: true },
    ]) {
      const made = await schoolApi(page, "POST", ids.A, `academic-years/${year.id}/calendar-entries`, entry);
      expect(made.status, JSON.stringify(made.json)).toBe(201);
    }
  });

  test("a School-wide pattern and a Campus alternative govern the days the server says they do", async ({ page }) => {
    await login(page, "pln.managera");
    await openTab(page, "Working patterns");

    await press(page, "Add working pattern");
    await field(page, "Code").fill("STD");
    await field(page, "Name").fill("Standard week");
    await field(page, "From").fill(TODAY);
    await confirm(page, "Record draft");
    await expect(table(page, "Working patterns")).toContainText("Draft");
    await press(page, "Activate Standard week");
    await confirm(page, "Activate");
    await expect(table(page, "Working patterns")).toContainText("Current");

    await press(page, "Add working pattern");
    await field(page, "Code").fill("SAT13");
    await field(page, "Name").fill("Main Campus Saturdays");
    await field(page, "Pattern").selectOption({ label: "Some days in certain weeks of the month" });
    await dialog(page).getByRole("group", { name: "Working weekdays" }).getByRole("checkbox", { name: "Saturday" }).check();
    const weeks = dialog(page).getByRole("group", { name: "Saturday of the month" });
    await weeks.getByRole("checkbox", { name: "1st" }).check();
    await weeks.getByRole("checkbox", { name: "3rd" }).check();
    await field(page, /^Campus/).selectOption({ label: "Alpha Main" });
    await expect(field(page, /^Campus/).locator("option", { hasText: "Beta Only" })).toHaveCount(0);
    await field(page, "From").fill(TODAY);
    await confirm(page, "Record draft");
    await press(page, "Activate Main Campus Saturdays");
    await confirm(page, "Activate");

    await resolve(page, SAT1, "Whole School");
    await expect(page.getByText(/is not a working day, decided by a working pattern/)).toBeVisible();
    await resolve(page, SAT1, "Alpha Main");
    await expect(page.getByText(/is a working day, decided by a working pattern/)).toBeVisible();
    await resolve(page, SAT2, "Alpha Main");
    await expect(page.getByText(/is not a working day, decided by a working pattern/)).toBeVisible();
    await resolve(page, HOLIDAY, "Alpha Main");
    await expect(page.getByText(/is not a working day, decided by a holiday or vacation/)).toBeVisible();
    await resolve(page, SUNDAY, "Whole School");
    await expect(page.getByText(/is a working day, decided by a working-day exception/)).toBeVisible();
    await shot(page, "working-time-patterns");

    // A Campus of another School is refused by the server, whatever the screen offers.
    const crossed = await schoolApi(page, "POST", ids.A, "working-patterns", { pattern_code: "X", name: "X", pattern_type: "WEEKLY", weekdays: ["MON"], campus_id: fx.betaCampus, effective_from: TODAY });
    expect([404, 409, 422]).toContain(crossed.status);
  });

  test("overlaps are refused with the server's reason; a retired pattern hands over to a scheduled one", async ({ page }) => {
    await login(page, "pln.managera");
    await openTab(page, "Working patterns");
    await press(page, "Add working pattern");
    await field(page, "Code").fill("ALT");
    await field(page, "Name").fill("Alternate weeks");
    await field(page, "Pattern").selectOption({ label: "Two weeks that alternate" });
    await field(page, "First week starts").fill(ANCHOR);
    await dialog(page).getByRole("group", { name: "Weekdays in the other week" }).getByRole("checkbox", { name: "Saturday" }).check();
    await field(page, "From").fill(HANDOVER);
    await confirm(page, "Record draft");
    await press(page, "Activate Alternate weeks");
    await dialog(page).getByRole("button", { name: "Activate", exact: true }).click();
    await expect(dialog(page).getByText(/overlapping/i)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);

    await press(page, "Retire Standard week");
    await field(page, /^No longer applies from/).fill(HANDOVER);
    await confirm(page, "Retire");
    await expect(table(page, "Working patterns")).toContainText("Current, ending");
    await press(page, "Activate Alternate weeks");
    await confirm(page, "Activate");
    await expect(table(page, "Working patterns")).toContainText("Scheduled");
    await resolve(page, day(ANCHOR, 12), "Whole School");
    await expect(page.getByText(/is a working day, decided by a working pattern/)).toBeVisible();
    await resolve(page, day(ANCHOR, 5), "Whole School");
    await expect(page.getByText(/is not a working day, decided by a working pattern/)).toBeVisible();
    await shot(page, "working-time-scheduled");
  });

  test("shifts are created, activated, refused when repeated, and end-dated", async ({ page }) => {
    await login(page, "pln.managera");
    await openTab(page, "Shifts");
    const add = async (code: string, name: string, start: string, end: string, campus: string) => {
      await press(page, "Add shift");
      await field(page, "Code").fill(code);
      await field(page, "Name").fill(name);
      await field(page, "Starts at").fill(start);
      await field(page, "Ends at").fill(end);
      await field(page, /^Campus/).selectOption({ label: campus });
      await field(page, "From").fill(TODAY);
      await dialog(page).getByRole("button", { name: "Record draft" }).click();
    };
    await add("MORN", "Morning shift", "07:30", "12:30", "Whole School");
    await expect(dialog(page)).toHaveCount(0);
    await press(page, "Activate Morning shift");
    await confirm(page, "Activate");
    await add("NOON", "Noon shift", "13:00", "17:00", "Alpha Main");
    await expect(dialog(page)).toHaveCount(0);
    await press(page, "Activate Noon shift");
    await confirm(page, "Activate");
    await add("MORN", "Morning again", "08:00", "09:00", "Whole School");
    await expect(dialog(page).getByText(/shift_code already exists/)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(table(page, "Shifts")).toContainText("07:30 – 12:30");
    await shot(page, "working-time-shifts");

    await openTab(page, "Working patterns");
    await resolve(page, MONDAY, "Alpha Main");
    await expect(page.getByText(/Hours \(IST\): Morning shift 07:30–12:30; Noon shift 13:00–17:00/)).toBeVisible();
    await resolve(page, MONDAY, "Whole School");
    await expect(page.getByText(/Hours \(IST\): Morning shift 07:30–12:30\./)).toBeVisible();

    await openTab(page, "Shifts");
    await press(page, "Retire Noon shift");
    await field(page, /^No longer applies from/).fill(HANDOVER);
    await confirm(page, "Retire");
    await expect(table(page, "Shifts")).toContainText("Current, ending");
  });

  test("past configuration is a School administrator's act, and a voided record is kept", async ({ page }) => {
    await login(page, "pln.managera");
    await openTab(page, "Shifts");
    await press(page, "Add shift");
    await expect(dialog(page).getByRole("checkbox", { name: /past record/ })).toHaveCount(0);
    await page.keyboard.press("Escape");
    const past = { pattern_code: "PAST", name: "Earlier week", pattern_type: "WEEKLY", weekdays: ["MON"], effective_from: "2024-04-01", effective_to: "2025-04-01", historical: true, historical_reason: "Onboarding" };
    expect((await schoolApi(page, "POST", ids.A, "working-patterns", past)).status).toBe(403);

    await login(page, "pln.admin");
    await openTab(page, "Working patterns");
    await press(page, "Add working pattern");
    await field(page, "Code").fill("PAST");
    await field(page, "Name").fill("Earlier week");
    await dialog(page).getByRole("checkbox", { name: /past record/ }).check();
    await field(page, "From").fill("2024-04-01");
    await field(page, "Until").fill("2025-04-01");
    await field(page, "Why it is being recorded").fill("Onboarding");
    await confirm(page, "Record draft");
    await press(page, "Activate Earlier week");
    await confirm(page, "Activate");
    await page.getByRole("checkbox", { name: /Show ended and withdrawn/ }).check();
    await expect(table(page, "Working patterns")).toContainText("Recorded history");
    await press(page, "Void Earlier week");
    await field(page, "Reason for the correction").fill("Wrong weekdays");
    await confirm(page, "Void record");
    await expect(table(page, "Working patterns")).toContainText("Earlier week");
    await expect(table(page, "Working patterns")).toContainText("Withdrawn");
    await expect(page.getByRole("button", { name: /Earlier week/ })).toHaveCount(0);
  });

  test("a viewer reads only; other Schools and Trusts are refused; switching keeps Schools apart", async ({ page }) => {
    const draft = { pattern_code: "NO", name: "No", pattern_type: "WEEKLY", weekdays: ["MON"], effective_from: "2028-01-01" };
    const shift = { shift_code: "NO", name: "No", start_time_local: "09:00", end_time_local: "10:00", effective_from: "2028-01-01" };
    await login(page, "pln.viewera");
    await openTab(page, "Working patterns");
    await expect(table(page, "Working patterns")).toContainText("Standard week");
    await expect(page.getByRole("button", { name: /^(Add|Edit|Retire|Activate|Withdraw|Void|End)/ })).toHaveCount(0);
    await openTab(page, "Shifts");
    await expect(table(page, "Shifts")).toContainText("Morning shift");
    await expect(page.getByRole("button", { name: /^(Add|Edit|Retire|Activate|Withdraw|Void|End)/ })).toHaveCount(0);
    expect((await schoolApi(page, "POST", ids.A, "working-patterns", draft)).status).toBe(403);
    expect((await schoolApi(page, "POST", ids.A, "shifts", shift)).status).toBe(403);

    for (const who of ["pln.managerb", "pln.other"]) {
      await login(page, who);
      for (const rest of ["working-patterns", "shifts", `working-day-resolution?target_date=${TODAY}`]) {
        expect([403, 404], `${who} GET ${rest}`).toContain((await schoolApi(page, "GET", ids.A, rest)).status);
      }
      expect([403, 404]).toContain((await schoolApi(page, "POST", ids.A, "working-patterns", draft)).status);
      expect([403, 404]).toContain((await schoolApi(page, "POST", ids.A, "shifts", shift)).status);
    }

    await login(page, "pln.dual");
    await page.getByRole("button", { name: "Work in Plan School Alpha" }).click();
    await openTab(page, "Working patterns");
    await expect(table(page, "Working patterns")).toContainText("Standard week");
    await page.goto(route(ids.B, "academic-setup"));
    await page.getByRole("tab", { name: "Working patterns", exact: true }).click();
    await expect(page.getByText("No working patterns")).toBeVisible();
    await expect(page.getByText("Standard week")).toHaveCount(0);
    await page.getByRole("tab", { name: "Shifts", exact: true }).click();
    await expect(page.getByText("No shifts")).toBeVisible();
    await expect(page.getByText("Morning shift")).toHaveCount(0);
  });

  test("a reassigned Campus does not inherit its earlier pattern or shift until they are configured", async ({ page }) => {
    const again = monthStart(2);
    const saturday = day(again, (6 - weekday(again) + 7) % 7); // a first Saturday of its month
    await login(page, "pln.managera");
    const rows = (await schoolApi(page, "GET", ids.A, "campus-assignments")).json as unknown as { items: { id: number; row_version: number; campus_id: number }[] };
    const held = rows.items.find((a) => a.campus_id === fx.campus)!;
    const monday = day(again, (1 - weekday(again) + 7) % 7); // a Monday of the new assignment

    // Ending warns what will have to be configured again, and closing the warning changes nothing.
    await page.goto(route(ids.A, "campuses"));
    await page.getByRole("tab", { name: "Assignments and history" }).click();
    const end = page.getByRole("button", { name: /^End assignment Alpha Main/ });
    await end.click();
    const warning = dialog(page).getByText(/1 working pattern and 1 shift are set up under this assignment/);
    await expect(warning).toContainText("kept as history, not deleted");
    await page.setViewportSize({ width: 390, height: 860 });
    await expect(warning).toBeVisible();
    await shot(page, "working-time-end-warning-390");
    await page.setViewportSize({ width: 1280, height: 860 });
    await shot(page, "working-time-end-warning");
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    const unchanged = (await schoolApi(page, "GET", ids.A, "campus-assignments")).json as unknown as { items: { id: number; row_version: number; ends_on: string | null }[] };
    expect(unchanged.items.find((a) => a.id === held.id)).toMatchObject({ row_version: held.row_version, ends_on: null });

    await end.click();
    await field(page, "End date").fill(again);
    await confirm(page, "End assignment");
    const back = await schoolApi(page, "POST", ids.A, "campus-assignments", { campus_id: fx.campus, starts_on: again, ends_on: null });
    expect(back.status, JSON.stringify(back.json)).toBe(201);

    await openTab(page, "Working patterns");
    const guidance = page.getByText(/Alpha Main has a newer assignment to this School/);
    await expect(guidance).toBeVisible();
    await resolve(page, SAT1, "Alpha Main");
    await expect(page.getByText(/is a working day, decided by a working pattern/)).toBeVisible();
    await resolve(page, saturday, "Alpha Main");
    await expect(page.getByText(/is not a working day, decided by a working pattern/)).toBeVisible();
    await shot(page, "working-time-reassigned");

    await press(page, "Add working pattern");
    await field(page, "Code").fill("SAT13B");
    await field(page, "Name").fill("Main Campus again");
    await field(page, "Pattern").selectOption({ label: "Some days in certain weeks of the month" });
    await dialog(page).getByRole("group", { name: "Working weekdays" }).getByRole("checkbox", { name: "Saturday" }).check();
    await dialog(page).getByRole("group", { name: "Saturday of the month" }).getByRole("checkbox", { name: "1st" }).check();
    await field(page, /^Campus/).selectOption({ label: "Alpha Main" });
    await field(page, "From").fill(again);
    await confirm(page, "Record draft");
    await press(page, "Activate Main Campus again");
    await confirm(page, "Activate");
    await expect(guidance).toHaveCount(0);
    await resolve(page, saturday, "Alpha Main");
    await expect(page.getByText(/is a working day, decided by a working pattern/)).toBeVisible();

    // The Campus shift of the earlier assignment does not come back either.
    await openTab(page, "Shifts");
    const shiftGuidance = page.getByText(/Earlier Campus shifts do not carry over/);
    await expect(shiftGuidance).toBeVisible();
    await openTab(page, "Working patterns");
    await resolve(page, monday, "Alpha Main");
    await expect(page.getByText(/Hours \(IST\): Morning shift 07:30–12:30\./)).toBeVisible();

    await openTab(page, "Shifts");
    await press(page, "Add shift");
    await field(page, "Code").fill("NOON");
    await field(page, "Name").fill("Afternoon again");
    await field(page, "Starts at").fill("14:00");
    await field(page, "Ends at").fill("18:00");
    await field(page, /^Campus/).selectOption({ label: "Alpha Main" });
    await field(page, "From").fill(again);
    await confirm(page, "Record draft");
    await press(page, "Activate Afternoon again");
    await confirm(page, "Activate");
    await expect(shiftGuidance).toHaveCount(0);
    await openTab(page, "Working patterns");
    await resolve(page, monday, "Alpha Main");
    await expect(page.getByText(/Hours \(IST\): Morning shift 07:30–12:30; Afternoon again 14:00–18:00/)).toBeVisible();
    await resolve(page, MONDAY, "Alpha Main");
    await expect(page.getByText(/Hours \(IST\): Morning shift 07:30–12:30; Noon shift 13:00–17:00/)).toBeVisible();

    await login(page, "pln.viewera");
    await openTab(page, "Working patterns");
    await expect(table(page, "Working patterns")).toContainText("Main Campus Saturdays");
    await noOverflow(page, "reassigned");
    await openTab(page, "Shifts");
    await expect(table(page, "Shifts")).toContainText("Noon shift");
    await expect(table(page, "Shifts")).toContainText("Afternoon again");
    await noOverflow(page, "reassigned-shifts");
  });

  test("keyboard operation and responsive layouts", async ({ page }) => {
    await login(page, "pln.managera");
    await openTab(page, "Working patterns");
    await keyboardDialog(page, page.getByRole("button", { name: "Add working pattern" }), { submit: "Record draft", message: "Enter a code." });
    await noOverflow(page, "patterns");
    await openTab(page, "Shifts");
    await keyboardDialog(page, page.getByRole("button", { name: "Add shift" }), { submit: "Record draft", message: "Enter a code." });
    await noOverflow(page, "shifts");
  });
});
