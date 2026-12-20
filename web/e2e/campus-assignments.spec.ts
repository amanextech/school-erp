/**
 * SCH-FE-008-009-016 browser acceptance: School–Campus assignments and their history. Runs only inside
 * infrastructure/e2e-environment.ps1 with seed-assignments.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn, signOut } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;
let alphaId = 0;
let betaId = 0;

/** A date next year in India, so "scheduled" stays in the future whenever the journey runs. */
const NEXT_YEAR = Number(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date()).slice(0, 4)) + 1;
const later = (monthDay: string) => `${NEXT_YEAR}-${monthDay}`;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
const row = (page: Page, name: string | RegExp) => page.getByRole("row", { name });
const tab = (page: Page, name: RegExp | string) => page.getByRole("tab", { name });

async function openRegisterAssignments(page: Page) {
  await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/campuses$/);
  trustId = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await tab(page, "School assignments").click();
  await expect(tab(page, /^Current/)).toBeVisible();
}
async function learnSchools(page: Page) {
  const r = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/schools?limit=100`);
  for (const s of (r.json as { items: { id: number; display_name: string }[] }).items) {
    if (s.display_name.endsWith("Alpha")) alphaId = s.id;
    if (s.display_name.endsWith("Beta")) betaId = s.id;
  }
}
const countAll = async (page: Page, query: string) =>
  ((await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campus-assignments?${query}&limit=100`)).json as { total: number }).total;

test.describe("SCH-FE-008-009-016 campus assignments", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("SCH-008/009/016: Trust administrator assigns, refuses overlaps, reassigns, ends and cancels", async ({ page }) => {
    await login(page, "cmp.admin");
    await openRegisterAssignments(page);
    await learnSchools(page);

    // Register: current rows, shared campus marked, history read-only.
    await expect(row(page, /Campus School Alpha.*Main Campus/)).toBeVisible();
    await expect(row(page, /Campus School Beta.*Shared Campus/).getByText("Shared")).toBeVisible();
    await shot(page, "asg-register");
    await tab(page, /^History/).click();
    const history = page.getByRole("table", { name: "Assignment history" });
    await expect(history.getByText("Ended", { exact: true })).toBeVisible();
    await expect(history.getByText("Cancelled", { exact: true })).toBeVisible();
    await expect(history.getByRole("button")).toHaveCount(0);
    const historyBefore = await history.getByRole("row").count();
    await tab(page, /^Current/).click();

    // An overlapping assignment is refused by the server and nothing is created.
    const campusesBefore = await countAll(page, "timeframe=ALL");
    await page.getByRole("button", { name: "Assign campus" }).click();
    await dialog(page).getByRole("button", { name: "Assign campus" }).click();
    await expect(dialog(page).getByText("Choose the school.")).toBeVisible();
    await dialog(page).getByLabel("School").selectOption({ label: "Campus School Alpha" });
    await dialog(page).getByLabel("Campus").selectOption({ label: "Main Campus (MAIN)" });
    await dialog(page).getByLabel("Starts on").fill("2026-02-01");
    await dialog(page).getByRole("button", { name: "Assign campus" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    expect(await countAll(page, "timeframe=ALL")).toBe(campusesBefore);

    // Reassign a campus the School used before: a new scheduled row; the earlier history is untouched.
    await dialog(page).getByLabel("Campus").selectOption({ label: "Beta Campus (BETA)" });
    await dialog(page).getByLabel("Starts on").fill(later("01-01"));
    await dialog(page).getByRole("button", { name: "Assign campus" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByText("Campus assigned.").first()).toBeVisible();
    await tab(page, /^Scheduled/).click();
    const scheduled = page.getByRole("table", { name: "Scheduled assignments" });
    await expect(row(page, /Campus School Alpha.*Beta Campus.*Scheduled/)).toBeVisible();
    await expect(row(page, /Beta Campus/).getByText("Shared")).toBeVisible();
    await tab(page, /^History/).click();
    expect(await history.getByRole("row").count()).toBe(historyBefore);
    await shot(page, "asg-scheduled-history");

    // Shorten, then cancel the scheduled assignment: kept as cancelled, the Campus record remains.
    await tab(page, /^Scheduled/).click();
    await scheduled.getByRole("button", { name: /^End assignment Beta Campus/ }).click();
    await dialog(page).getByRole("button", { name: "End assignment" }).click();
    await expect(dialog(page).getByText("Enter the end date.")).toBeVisible();
    await dialog(page).getByLabel("End date").fill(later("06-30"));
    await dialog(page).getByRole("button", { name: "End assignment" }).click();
    await expect(page.getByText("Assignment ended.").first()).toBeVisible();
    await scheduled.getByRole("button", { name: /^Cancel assignment Beta Campus/ }).click();
    await expect(dialog(page).getByText(/kept in the history as cancelled, not deleted/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel assignment" }).click();
    await expect(page.getByText("Assignment cancelled.").first()).toBeVisible();
    await expect(tab(page, /^Scheduled \(0\)/)).toBeVisible();
    await tab(page, /^History/).click();
    expect(await history.getByRole("row").count()).toBe(historyBefore + 1);
    await tab(page, "Campuses").click();
    await expect(page.getByRole("table", { name: "Campuses" }).getByText("Beta Campus")).toBeVisible();

    // Deactivating a campus leaves its assignments exactly as they were.
    const before = await countAll(page, "timeframe=ALL");
    await page.getByRole("button", { name: "View Shared Campus" }).click();
    await page.getByRole("button", { name: "Deactivate" }).click();
    await dialog(page).getByRole("button", { name: "Deactivate campus" }).click();
    await expect(page.getByText("Campus deactivated.").first()).toBeVisible();
    expect(await countAll(page, "timeframe=ALL")).toBe(before);
    await expect(page.getByRole("heading", { name: /Campus Details — Shared Campus/ })).toBeVisible();
    await expect(page.getByRole("tab", { name: /^Current \(2\)/ })).toBeVisible();

    // Create a new campus and its first assignment atomically from the School.
    await page.goto(`/trusts/${trustId}/schools/${alphaId}/campuses`);
    await tab(page, "Assignments and history").click();
    await page.getByRole("button", { name: "Add new campus" }).click();
    await dialog(page).getByLabel("Campus name").fill("Annex Campus");
    await dialog(page).getByLabel(/Campus code/).fill("ANNEX");
    await dialog(page).getByLabel(/^Assignment starts on/).fill(later("02-01"));
    await dialog(page).getByRole("button", { name: "Create and assign" }).click();
    await expect(page.getByText("Campus created and assigned.").first()).toBeVisible();
    await tab(page, /^Scheduled/).click();
    await expect(row(page, /Annex Campus.*Scheduled/)).toBeVisible();
    await signOut(page);
  });

  test("SCH-009/016: a Principal sees only the own School's assignments and cannot take another School's campus", async ({ page }) => {
    await login(page, "cmp.principala");
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
    await tab(page, "Assignments and history").click();
    await expect(tab(page, /^Current \(2\)/)).toBeVisible();
    const current = page.getByRole("table", { name: "Current assignments" });
    await expect(current.getByText("Main Campus")).toBeVisible();
    await expect(current.getByText("Beta Campus")).toHaveCount(0);
    await tab(page, /^History/).click();
    const history = page.getByRole("table", { name: "Assignment history" });
    await expect(history.getByText("Ended", { exact: true })).toBeVisible();
    await expect(history.getByRole("button")).toHaveCount(0);

    // A Campus used only by another School cannot be taken by a Principal.
    await tab(page, /^Current/).click();
    await page.getByRole("button", { name: "Assign campus" }).click();
    await expect(dialog(page).getByLabel("Campus")).toBeVisible();
    const options = await dialog(page).getByLabel("Campus").locator("option").allTextContents();
    if (options.some((o) => o.includes("Beta Campus"))) {
      await dialog(page).getByLabel("Campus").selectOption({ label: "Beta Campus (BETA)" });
      await dialog(page).getByLabel("Starts on").fill(later("05-01"));
      await dialog(page).getByRole("button", { name: "Assign campus" }).click();
      await expect(dialog(page).getByRole("alert")).toBeVisible();
    }
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    // API layer: no other School's data, no other School's lifecycle.
    const mine = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campus-assignments?timeframe=ALL&limit=100`);
    const rows = (mine.json as { items: { school_id: number }[] }).items;
    expect(rows.length).toBeGreaterThan(0);
    expect(rows.every((r) => r.school_id === alphaId)).toBe(true);
    const other = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/schools/${betaId}/campus-assignments`);
    expect([403, 404]).toContain(other.status);
    await shot(page, "asg-principal");
    await page.context().clearCookies();
  });

  test("AC-S01/S02/009-04: view-only, unauthorized, cross-Trust and workspace isolation", async ({ page }) => {
    await login(page, "cmp.viewer");
    await openRegisterAssignments(page);
    await expect(page.getByRole("button", { name: /Assign campus|^End assignment|^Cancel assignment/ })).toHaveCount(0);
    const refused = await apiFromPage(page, "POST", `/api/v1/organizations/${trustId}/schools/${alphaId}/campus-assignments`, { campus_id: 1, starts_on: later("01-01") });
    expect(refused.status).toBe(403);
    await page.context().clearCookies();

    await login(page, "cmp.nobody");
    const none = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campus-assignments`);
    expect(none.status).toBe(403);
    await page.context().clearCookies();

    await login(page, "cmp.other");
    const me = (await apiFromPage(page, "GET", "/api/v1/auth/me")).json as { memberships: { organization_id: number }[] };
    const otherTrust = me.memberships[0].organization_id;
    for (const [method, url, body] of [
      ["GET", `/api/v1/organizations/${trustId}/campus-assignments`, undefined],
      ["POST", `/api/v1/organizations/${trustId}/schools/${alphaId}/campus-assignments`, { campus_id: 1, starts_on: later("01-01") }],
      ["POST", `/api/v1/organizations/${otherTrust}/schools/${alphaId}/campus-assignments`, { campus_id: 1, starts_on: later("01-01") }],
    ] as [string, string, unknown][]) {
      const r = await apiFromPage(page, method, url, body);
      expect([403, 404, 409], `${method} ${url}`).toContain(r.status);
      expect(JSON.stringify(r.json)).not.toMatch(/Main Campus|Shared Campus|Annex/);
    }
    await page.context().clearCookies();

    await login(page, "cmp.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Work in Campus Trust One \(Trust-wide\)/ }).click();
    await openRegisterAssignments(page);
    await expect(row(page, /Campus School Beta.*Shared Campus/)).toBeVisible();
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Campus School Alpha — Campus Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByText("Campus School Beta")).toHaveCount(0);
    await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
    await tab(page, "Assignments and history").click();
    await expect(page.getByText("Campus School Beta")).toHaveCount(0);
    await page.context().clearCookies();
  });

  test("AC-S03: assignment management is usable on a phone-sized screen", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, "cmp.admin");
    await page.goto(`/trusts/${trustId}/campuses`);
    await tab(page, "School assignments").click();
    await expect(tab(page, /^Current/)).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await page.getByRole("button", { name: "Assign campus" }).click();
    const box = await dialog(page).boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(391);
    await shot(page, "asg-mobile");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await page.context().clearCookies();
  });
});
