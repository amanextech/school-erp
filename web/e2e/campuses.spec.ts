/**
 * SCH-FE-007 browser acceptance: Campus records. Runs only inside infrastructure/e2e-environment.ps1 with
 * seed-campuses.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn, signOut } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
const row = (page: Page, name: string | RegExp) => page.getByRole("row", { name });

async function openTrustCampuses(page: Page) {
  await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/campuses$/);
  trustId = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await expect(page.getByRole("table", { name: "Campuses" })).toBeVisible();
}
async function campusIds(page: Page): Promise<Record<string, number>> {
  const r = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campuses?limit=100`);
  const out: Record<string, number> = {};
  for (const c of (r.json as { items: { id: number; name: string }[] }).items) out[c.name] = c.id;
  return out;
}
async function assignmentCount(page: Page, campusId: number) {
  const r = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campus-assignments?campus_id=${campusId}&timeframe=ALL`);
  return (r.json as { total: number }).total;
}

test.describe("SCH-FE-007 campus records", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01/03/04/05/06/07/08/12: Trust administrator registers, amends and manages lifecycle", async ({ page }) => {
    await login(page, "cmp.admin");
    await openTrustCampuses(page);
    const table = page.getByRole("table", { name: "Campuses" });
    for (const n of ["Main Campus", "Shared Campus", "Beta Campus", "Spare Campus"]) await expect(table.getByText(n)).toBeVisible();
    await expect(table.getByText("Other Trust Campus")).toHaveCount(0);
    await shot(page, "cmp-register");

    // Filter.
    await page.getByLabel("Status").selectOption("INACTIVE");
    await expect(table.getByText("Spare Campus")).toBeVisible();
    await expect(table.getByText("Main Campus")).toHaveCount(0);
    await page.getByLabel("Status").selectOption("");
    await expect(table.getByText("Main Campus")).toBeVisible();

    // Validation, creation, duplicate code.
    await page.getByRole("button", { name: "Add campus" }).first().click();
    await dialog(page).getByRole("button", { name: "Create campus" }).click();
    await expect(dialog(page).getByText("Enter the campus name.")).toBeVisible();
    await dialog(page).getByLabel("Campus name").fill("East Campus");
    await dialog(page).getByLabel(/Campus code/).fill("EAST");
    await dialog(page).getByLabel(/^City/).fill("Nagpur");
    await dialog(page).getByRole("button", { name: "Create campus" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByText("Campus created.").first()).toBeVisible();
    await expect(table.getByText("East Campus")).toBeVisible();

    await page.getByRole("button", { name: "Add campus" }).first().click();
    await dialog(page).getByLabel("Campus name").fill("East Copy");
    await dialog(page).getByLabel(/Campus code/).fill("EAST");
    await dialog(page).getByRole("button", { name: "Create campus" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await expect(dialog(page)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await expect(table.getByText("East Copy")).toHaveCount(0);

    // Detail shows its School associations (read-only); an edit leaves them unchanged.
    const ids = await campusIds(page);
    const before = await assignmentCount(page, ids["Main Campus"]);
    await page.getByRole("button", { name: "View Main Campus" }).click();
    await expect(page.getByRole("heading", { name: /Campus Details — Main Campus/ })).toBeVisible();
    const assoc = page.getByRole("table", { name: "Current assignments" });
    await expect(assoc.getByText("Campus School Alpha")).toBeVisible();
    await expect(assoc.getByText("Campus School Beta")).toHaveCount(0);
    await page.getByRole("button", { name: "Edit campus" }).click();
    await dialog(page).getByLabel(/^City/).fill("Pune East");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Campus updated.").first()).toBeVisible();
    await expect(page.getByText(/Pune East/).first()).toBeVisible();
    await expect(assoc.getByText("Campus School Alpha")).toBeVisible();
    expect(await assignmentCount(page, ids["Main Campus"])).toBe(before);

    // A stale edit is refused by the server.
    await page.getByRole("button", { name: "Edit campus" }).click();
    const current = (await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campuses/${ids["Main Campus"]}`)).json as { row_version: number };
    await apiFromPage(page, "PATCH", `/api/v1/organizations/${trustId}/campuses/${ids["Main Campus"]}`, { expected_row_version: current.row_version, address: { city: "Pune East", note: "changed elsewhere" } });
    await dialog(page).getByLabel("Campus name").fill("Main Campus Renamed");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    // Lifecycle with confirmation.
    await page.getByRole("button", { name: "Close" }).click();
    await page.getByRole("button", { name: "View East Campus" }).click();
    await page.getByRole("button", { name: "Deactivate" }).click();
    await expect(dialog(page).getByText(/Existing assignments and history are kept/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Deactivate campus" }).click();
    await expect(page.getByText("Campus deactivated.").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Activate" })).toBeVisible();
    await page.getByRole("button", { name: "Activate" }).click();
    await dialog(page).getByRole("button", { name: "Activate campus" }).click();
    await expect(page.getByText("Campus activated.").first()).toBeVisible();
    await signOut(page);
  });

  test("AC-13: a view-only Trust user sees campuses without management controls", async ({ page }) => {
    await login(page, "cmp.viewer");
    await openTrustCampuses(page);
    await expect(page.getByRole("button", { name: /Add campus/ })).toHaveCount(0);
    await page.getByRole("button", { name: "View Main Campus" }).click();
    await expect(page.getByRole("heading", { name: /Campus Details — Main Campus/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /Edit campus|Deactivate|Activate/ })).toHaveCount(0);
    const ids = await campusIds(page);
    const r = await apiFromPage(page, "PATCH", `/api/v1/organizations/${trustId}/campuses/${ids["Main Campus"]}`, { expected_row_version: 1, name: "Nope" });
    expect(r.status).toBe(403);
    const c = await apiFromPage(page, "POST", `/api/v1/organizations/${trustId}/campuses`, { name: "Nope" });
    expect(c.status).toBe(403);
    await shot(page, "cmp-viewer");
    await page.context().clearCookies();
  });

  test("AC-09/10/11/12: a Principal sees own-School campuses and amends only what the server permits", async ({ page }) => {
    await login(page, "cmp.principala");
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
    await expect(page).toHaveURL(/\/schools\/\d+\/campuses$/);
    trustId = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
    const table = page.getByRole("table", { name: "Assigned campuses" });
    await expect(table.getByText("Main Campus")).toBeVisible();
    await expect(table.getByText("Shared Campus")).toBeVisible();
    await expect(table.getByText("Beta Campus")).toHaveCount(0);
    await expect(table.getByText("Spare Campus")).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Add campus/ })).toHaveCount(0);

    // Own, single-School Campus: permitted operational amendment; no Trust-level lifecycle control.
    await row(page, /Main Campus/).getByRole("button", { name: "View details" }).click();
    await expect(page.getByRole("button", { name: /Deactivate|Activate/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Edit campus" }).click();
    await dialog(page).getByLabel(/^Address line 1/).fill("12 School Road");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Campus updated.").first()).toBeVisible();
    await expect(page.getByText(/12 School Road/).first()).toBeVisible();
    await page.getByRole("button", { name: "Close" }).click();

    // A Campus shared with another School needs shared-Campus authority: the server refuses.
    await row(page, /Shared Campus/).getByRole("button", { name: "View details" }).click();
    await page.getByRole("button", { name: "Edit campus" }).click();
    await dialog(page).getByLabel("Campus name").fill("Shared Campus Hijacked");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    // API layer: no institution-wide administration, no unassigned Campus.
    const created = await apiFromPage(page, "POST", `/api/v1/organizations/${trustId}/campuses`, { name: "School-made" });
    expect(created.status).toBe(403);
    const list = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campuses?limit=100`);
    const names = ((list.json as { items?: { name: string }[] }).items ?? []).map((c) => c.name);
    expect(names).not.toContain("Beta Campus");
    expect(names).not.toContain("Spare Campus");
    await shot(page, "cmp-principal");
    await page.context().clearCookies();
  });

  test("AC-11/14: School viewer, unauthorized and other-Trust users get no campus administration or data", async ({ page }) => {
    await login(page, "cmp.schoolview");
    await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
    await row(page, /Main Campus/).getByRole("button", { name: "View details" }).click();
    await expect(page.getByRole("button", { name: /Edit campus|Deactivate|Activate/ })).toHaveCount(0);
    const ids = await campusIds(page);
    const patch = await apiFromPage(page, "PATCH", `/api/v1/organizations/${trustId || 0}/campuses/${ids["Main Campus"] ?? 0}`, { expected_row_version: 1, name: "Nope" });
    expect(patch.status).toBe(403);
    await page.context().clearCookies();

    await login(page, "cmp.nobody");
    await expect(page.getByRole("link", { name: "Campuses", exact: true })).toHaveCount(0);
    const none = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/campuses`);
    expect(none.status).toBe(403);
    expect(JSON.stringify(none.json)).not.toMatch(/Main Campus|Shared Campus/);
    await page.context().clearCookies();

    await login(page, "cmp.other");
    await expect(page.getByText("Campus Trust One")).toHaveCount(0);
    for (const url of [`/api/v1/organizations/${trustId}/campuses`, `/api/v1/organizations/${trustId}/campus-assignments`]) {
      const r = await apiFromPage(page, "GET", url);
      expect([403, 404], url).toContain(r.status);
      expect(JSON.stringify(r.json)).not.toMatch(/Main Campus|Shared Campus|Beta Campus/);
    }
    await page.context().clearCookies();
  });

  test("AC-15: switching workspace leaves no other-workspace campus data", async ({ page }) => {
    await login(page, "cmp.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Work in Campus Trust One \(Trust-wide\)/ }).click();
    await openTrustCampuses(page);
    await expect(page.getByRole("table", { name: "Campuses" }).getByText("Spare Campus")).toBeVisible();
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Campus School Alpha — Campus Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    for (const n of ["Spare Campus", "Beta Campus"]) await expect(page.getByText(n)).toHaveCount(0);
    await page.getByRole("link", { name: "Campuses", exact: true }).first().click();
    const table = page.getByRole("table", { name: "Assigned campuses" });
    await expect(table.getByText("Main Campus")).toBeVisible();
    await expect(table.getByText("Spare Campus")).toHaveCount(0);
    await page.goto(`/trusts/${trustId}/campuses`);
    await expect(page.getByText("Spare Campus")).toHaveCount(0);
    await page.context().clearCookies();
  });

  test("AC-16: the register is usable on a phone-sized screen", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, "cmp.admin");
    await page.goto(`/trusts/${trustId}/campuses`);
    await expect(page.getByRole("table", { name: "Campuses" })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await page.getByRole("button", { name: "Add campus" }).first().click();
    await expect(dialog(page).getByLabel("Campus name")).toBeVisible();
    const box = await dialog(page).boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(391);
    await shot(page, "cmp-mobile");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await page.context().clearCookies();
  });
});
