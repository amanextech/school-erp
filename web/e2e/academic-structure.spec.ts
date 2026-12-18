/**
 * SCH-FE-012-017-018 browser acceptance: academic structure, departments and configuration history. Runs only
 * inside infrastructure/e2e-environment.ps1 with seed-ist.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;
let alphaId = 0;
let configId = 0;
let otherConfigId = 0;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
const sapi = (page: Page, method: string, path: string, body?: unknown) =>
  apiFromPage(page, method, `/api/v1/organizations/${trustId}/schools/${alphaId}/${path}`, body);
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true }).click();
const row = (page: Page, name: string | RegExp) => page.getByRole("row", { name });
const submit = (page: Page, name: string) => dialog(page).getByRole("button", { name, exact: true }).click();
const made = async (page: Page, path: string, body: unknown) => {
  const r = await sapi(page, "POST", path, body);
  expect(r.status, `${path} ${JSON.stringify(r.json)}`).toBe(201);
  return r.json as { id: number; row_version: number };
};

async function openSetup(page: Page, who = "ist.principala") {
  await login(page, who);
  await page.getByRole("link", { name: "Academic Setup", exact: true }).first().click();
  await expect(page.getByRole("tab", { name: "Configurations" })).toBeVisible();
  const match = /\/trusts\/(\d+)\/schools\/(\d+)\//.exec(page.url())!;
  trustId = Number(match[1]);
  alphaId = Number(match[2]);
}

async function openConfig(page: Page, name: string, version = 1) {
  await tab(page, "Configurations");
  await page.getByRole("button", { name: `Open ${name} version ${version}` }).click();
  await expect(page.getByRole("heading", { name: `${name} · version ${version}` })).toBeVisible();
}

async function add(page: Page, what: "level" | "class" | "section" | "stream", code: string, name: string) {
  await page.getByRole("button", { name: `Add ${what}`, exact: true }).click();
  await dialog(page).getByLabel("Code").fill(code);
  await dialog(page).getByLabel("Name").fill(name);
}

test.describe("SCH-FE-012-017-018 academic structure", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-017-01/02/03: departments are created, amended, deactivated and reactivated", async ({ page }) => {
    await openSetup(page);
    await tab(page, "Departments");
    await page.getByRole("button", { name: "Add department" }).click();
    await dialog(page).getByLabel("Department code").fill("SCI");
    await dialog(page).getByLabel("Department name").fill("Sciences");
    await submit(page, "Add department");
    await expect(row(page, /Sciences/)).toContainText("Active");

    await page.getByRole("button", { name: "Add department" }).click();
    await dialog(page).getByLabel("Department code").fill("sci");
    await dialog(page).getByLabel("Department name").fill("Duplicate");
    await submit(page, "Add department");
    await expect(dialog(page).getByRole("alert")).toContainText(/already exists/);
    await submit(page, "Cancel");

    await page.getByRole("button", { name: "Edit Sciences" }).click();
    await dialog(page).getByLabel("Description").fill("Science subjects");
    await submit(page, "Save changes");
    await expect(row(page, /Sciences/)).toContainText("Science subjects");

    await page.getByRole("button", { name: "Deactivate Sciences" }).click();
    await submit(page, "Deactivate department");
    await expect(row(page, /Sciences/)).toContainText("Inactive");
    await page.getByRole("button", { name: "Reactivate Sciences" }).click();
    await submit(page, "Reactivate department");
    await expect(row(page, /Sciences/)).toContainText("Active");
    await shot(page, "structure-departments");
  });

  test("AC-012-01..06/08: levels, classes, streams and sections", async ({ page }) => {
    await openSetup(page);
    configId = (await made(page, "academic-configs", { config_code: "STD", name: "Standard setup", effective_from: "2026-04-01" })).id;
    otherConfigId = (await made(page, "academic-configs", { config_code: "ALT", name: "Other setup", effective_from: "2026-04-01" })).id;
    await openConfig(page, "Standard setup");
    await expect(page.getByText("No structure yet")).toBeVisible();

    await tab(page, "Levels");
    await add(page, "level", "SEC", "Secondary");
    await submit(page, "Add level");
    await expect(row(page, /Secondary/)).toContainText("Active");

    await tab(page, "Streams");
    await add(page, "stream", "SCIS", "Science stream");
    await dialog(page).getByLabel("Department").selectOption({ label: "Sciences" });
    await submit(page, "Add stream");
    await expect(row(page, /Science stream/)).toContainText("Sciences");

    await tab(page, "Classes");
    await add(page, "class", "C11", "Class 11");
    await dialog(page).getByLabel("Level").selectOption({ label: "Secondary" });
    await dialog(page).getByLabel("Department").selectOption({ label: "Sciences" });
    await dialog(page).getByRole("checkbox", { name: /belong to a stream/ }).check();
    await submit(page, "Add class");
    await expect(row(page, /Class 11/)).toContainText("Allowed");
    await add(page, "class", "C11", "Again");
    await submit(page, "Add class");
    await expect(dialog(page).getByRole("alert")).toContainText(/already exists/);
    await dialog(page).getByLabel("Code").fill("C10");
    await dialog(page).getByLabel("Name").fill("Class 10");
    await submit(page, "Add class");
    await expect(row(page, /Class 10/)).toContainText("Not used");

    await tab(page, "Sections");
    await add(page, "section", "A", "Section A");
    await dialog(page).getByLabel("Class").selectOption({ label: "Class 11" });
    await dialog(page).getByLabel("Stream").selectOption({ label: "Science stream" });
    await dialog(page).getByLabel("Section capacity").fill("40");
    await submit(page, "Add section");
    await expect(row(page, /Section A/)).toContainText("40");
    // A class that does not allow streams refuses one.
    await add(page, "section", "A", "Ten A");
    await dialog(page).getByLabel("Class").selectOption({ label: "Class 10" });
    await dialog(page).getByLabel("Stream").selectOption({ label: "Science stream" });
    await submit(page, "Add section");
    await expect(dialog(page).getByRole("alert")).toContainText(/does not allow streams/);
    await submit(page, "Cancel");

    await tab(page, "Structure overview");
    await expect(page.getByText("Secondary", { exact: true })).toBeVisible();
    await expect(page.getByText(/Sections:\s*Section A \(Science stream\)/)).toBeVisible();
    await shot(page, "structure-overview");
  });

  test("AC-012-07: relationships across configurations are refused", async ({ page }) => {
    await openSetup(page);
    const detail = (await sapi(page, "GET", `academic-configs/${configId}`)).json as {
      levels: { id: number }[]; streams: { id: number }[]; classes: { id: number }[];
    };
    const other = `academic-configs/${otherConfigId}`;
    const cls = await sapi(page, "POST", `${other}/classes`, { class_code: "X", name: "X", level_id: detail.levels[0].id });
    expect(cls.status, JSON.stringify(cls.json)).toBe(404);
    const section = await sapi(page, "POST", `${other}/sections`, { class_id: detail.classes[0].id, section_code: "X", name: "X" });
    expect(section.status).toBe(404);
    const level = await sapi(page, "POST", `${other}/levels`, { level_code: "X", name: "X", parent_level_id: detail.levels[0].id });
    expect(level.status).toBe(404);
  });

  test("AC-017-02/03/04 and AC-018-01/02/05: amendments, unit lifecycle and as-of view", async ({ page }) => {
    await openSetup(page);
    await openConfig(page, "Standard setup");
    await expect(page.getByText("Not yet active")).toBeVisible();

    await tab(page, "Classes");
    await page.getByRole("button", { name: "Edit class Class 11" }).click();
    await dialog(page).getByLabel("Name").fill("Class XI");
    await dialog(page).getByLabel("Effective from").fill("2026-06-01");
    await submit(page, "Save changes");
    await expect(row(page, /Class XI/)).toContainText("From 1 Jun 2026");
    // The server refuses to stop streams while a section uses one.
    await page.getByRole("button", { name: "Edit class Class XI" }).click();
    await dialog(page).getByRole("checkbox", { name: /belong to a stream/ }).uncheck();
    await submit(page, "Save changes");
    await expect(dialog(page).getByRole("alert")).toContainText(/Cannot disable allows_streams/);
    await submit(page, "Cancel");

    await tab(page, "Streams");
    await page.getByRole("button", { name: "Deactivate stream Science stream" }).click();
    await submit(page, "Deactivate stream");
    await expect(row(page, /Science stream/)).toContainText("Inactive");
    await page.getByRole("button", { name: "Reactivate stream Science stream" }).click();
    await submit(page, "Reactivate stream");
    await expect(row(page, /Science stream/)).toContainText("Active");

    // As of a date before the class starts, it is not listed and nothing can be changed.
    await page.getByLabel(/View the structure as of/).fill("2026-05-01");
    await page.getByRole("button", { name: "Show that date" }).click();
    await expect(page.getByText(/Showing the structure as of/)).toBeVisible();
    await tab(page, "Classes");
    await expect(row(page, /Class XI/)).toHaveCount(0);
    await expect(row(page, /Class 10/)).toBeVisible();
    await expect(page.getByRole("button", { name: /^Add |^Edit |^Archive|Create new version/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Show everything" }).click();
    await expect(row(page, /Class XI/)).toBeVisible();

    await page.getByRole("button", { name: "Edit details" }).click();
    await dialog(page).getByLabel("Name").fill("Standard structure");
    await submit(page, "Save changes");
    await expect(page.getByRole("heading", { name: "Standard structure · version 1" })).toBeVisible();
  });

  test("AC-018-03/04/07 and AC-017-05: use by a year locks history; a new version carries on", async ({ page }) => {
    await openSetup(page);
    await openConfig(page, "Standard structure");
    await page.getByRole("button", { name: "Activate", exact: true }).click();
    await submit(page, "Activate configuration");
    await expect(page.getByText("In its effective period")).toBeVisible();

    const year = await made(page, "academic-years", {
      year_code: "2026-27", name: "2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", academic_config_id: configId,
    });
    const active = await sapi(page, "POST", `academic-years/${year.id}/lifecycle`, { action: "ACTIVATE", expected_row_version: year.row_version });
    expect(active.status, JSON.stringify(active.json)).toBe(200);
    const departments = (await sapi(page, "GET", "academic-departments")).json as { items: { id: number; row_version: number }[] };
    const renamed = await sapi(page, "PATCH", `academic-departments/${departments.items[0].id}`, {
      name: "Science and Technology", expected_row_version: departments.items[0].row_version,
    });
    expect(renamed.status).toBe(200);

    await page.getByRole("button", { name: "Back to all configurations" }).click();
    await expect(row(page, /Standard structure/)).toContainText("Kept as history");
    await openConfig(page, "Standard structure");
    await expect(page.getByText(/kept as history/)).toBeVisible();
    await tab(page, "Classes");
    // The department name recorded at the time stays; today's name is not substituted.
    await expect(row(page, /Class XI/)).toContainText("Sciences");
    await expect(row(page, /Class XI/)).not.toContainText("Technology");
    await expect(row(page, /Class XI/)).toContainText("Read only");
    await expect(page.getByRole("button", { name: /^Add |^Edit class|Deactivate class/ })).toHaveCount(0);
    const detail = (await sapi(page, "GET", `academic-configs/${configId}`)).json as { classes: { id: number; row_version: number }[] };
    const bypass = await sapi(page, "PATCH", `academic-configs/${configId}/classes/${detail.classes[0].id}`, {
      name: "Rewritten", expected_row_version: detail.classes[0].row_version,
    });
    expect(bypass.status).toBe(409);
    await shot(page, "structure-history");

    await page.getByRole("button", { name: "Archive", exact: true }).click();
    await submit(page, "Archive configuration");
    await expect(dialog(page).getByRole("alert")).toContainText(/used by an active academic year/);
    await submit(page, "Close");

    await page.getByRole("button", { name: "Create new version" }).click();
    await dialog(page).getByLabel("Effective from").fill("2027-04-01");
    await submit(page, "Create new version");
    await expect(page.getByRole("heading", { name: "Standard structure · version 2" })).toBeVisible();
    await tab(page, "Classes");
    await expect(page.getByRole("button", { name: "Edit class Class XI" })).toBeVisible();
    await page.getByRole("button", { name: "Archive", exact: true }).click();
    await submit(page, "Archive configuration");
    await expect(page.getByText(/This configuration is archived and read-only/)).toBeVisible();
    await expect(page.getByRole("button", { name: /^Add |^Edit |Activate|^Archive/ })).toHaveCount(0);
  });

  test("AC-017-06/AC-S02: viewers and other Trusts cannot manage units", async ({ page }) => {
    await openSetup(page, "ist.academicview");
    await openConfig(page, "Other setup");
    await expect(page.getByRole("button", { name: /^Edit |Create new version|^Archive|^Activate/ })).toHaveCount(0);
    await tab(page, "Levels");
    await expect(page.getByRole("button", { name: "Add level" })).toHaveCount(0);
    await tab(page, "Departments");
    await expect(page.getByRole("button", { name: "Add department" })).toHaveCount(0);
    await shot(page, "structure-read-only");
    const unit = { level_code: "Z", name: "Z" };
    expect((await sapi(page, "POST", `academic-configs/${otherConfigId}/levels`, unit)).status).toBe(403);
    expect((await sapi(page, "POST", "academic-departments", { department_code: "Z", name: "Z" })).status).toBe(403);
    await page.context().clearCookies();

    await login(page, "ist.other");
    for (const [method, path, body] of [
      ["GET", `academic-configs/${configId}`, undefined],
      ["GET", "academic-departments", undefined],
      ["POST", `academic-configs/${otherConfigId}/levels`, unit],
    ] as const) {
      expect([403, 404], `${method} ${path}`).toContain((await sapi(page, method, path, body)).status);
    }
  });

  test("AC-S04: the structure screens fit a phone", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, "ist.principala");
    await page.goto(`/trusts/${trustId}/schools/${alphaId}/academic-setup`);
    const fits = async (name: string) => {
      await page.waitForLoadState("networkidle");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), name).toBeLessThanOrEqual(1);
    };
    await openConfig(page, "Other setup");
    for (const name of ["Structure overview", "Levels", "Classes", "Sections", "Streams"]) {
      await tab(page, name);
      await fits(name);
    }
    await tab(page, "Levels");
    await page.getByRole("button", { name: "Add level" }).click();
    await expect(dialog(page).getByLabel("Code")).toBeVisible();
    await shot(page, "structure-phone");
    await submit(page, "Cancel");
    await tab(page, "Departments");
    await fits("Departments");
  });
});
