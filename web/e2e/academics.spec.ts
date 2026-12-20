/**
 * SCH-FE-010-011 browser acceptance: academic boards, templates, years and calendars. Runs only inside
 * infrastructure/e2e-environment.ps1 with seed-ist.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;
let alphaId = 0;
let betaId = 0;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
const api = (page: Page, method: string, path: string, body?: unknown) =>
  apiFromPage(page, method, `/api/v1/organizations/${path}`, body);
const sapi = (page: Page, method: string, path: string, body?: unknown) => api(page, method, `${trustId}/schools/${alphaId}/${path}`, body);
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true }).click();
const row = (page: Page, name: string | RegExp) => page.getByRole("row", { name });
const workingDay = async (page: Page, date: string) =>
  (await sapi(page, "GET", `working-day-resolution?target_date=${date}`)).json as { is_working_day: boolean; reason?: string; resolution_source?: string };

async function openAsPrincipal(page: Page) {
  await login(page, "ist.principala");
  await expect(page.getByTestId("school-shell")).toBeVisible();
  await page.getByRole("link", { name: "Academic Setup", exact: true }).first().click();
  await expect(page.getByRole("tab", { name: "Academic boards" })).toBeVisible();
  const match = /\/trusts\/(\d+)\/schools\/(\d+)\//.exec(page.url())!;
  trustId = Number(match[1]);
  alphaId = Number(match[2]);
}

async function fillConfig(page: Page, code: string, name: string, from: string) {
  await dialog(page).getByLabel("Configuration code").fill(code);
  await dialog(page).getByLabel("Configuration name").fill(name);
  await dialog(page).getByLabel("Effective from").fill(from);
}

test.describe("SCH-FE-010-011 academic setup", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-010-01/02/03/04/06/07: boards, board selection and product templates", async ({ page }) => {
    await openAsPrincipal(page);
    await expect(page.getByText(/not a record of affiliation or recognition/)).toBeVisible();
    const boards = page.getByRole("table", { name: "Academic boards" });
    await expect(boards.getByRole("row")).not.toHaveCount(1);
    await shot(page, "academic-boards");

    await boards.getByRole("button", { name: /Select .* for a new configuration/ }).first().click();
    await fillConfig(page, "OWN", "Own setup", "2030-04-01");
    await dialog(page).getByRole("button", { name: "Create draft configuration" }).click();
    await expect(page.getByText(/Draft configuration OWN \(version 1\) created/)).toBeVisible();
    await expect(row(page, /Own setup/)).toContainText("Draft");

    await tab(page, "Academic templates");
    await page.getByRole("button", { name: /^View / }).first().click();
    await expect(page.getByRole("status").filter({ hasText: /not an officially certified/i }).last()).toBeVisible();
    await expect(page.getByRole("button", { name: /Edit|Delete|Retire|Publish/ })).toHaveCount(0);
    await shot(page, "academic-template-preview");
    await page.getByRole("button", { name: /^Use / }).first().click();
    await fillConfig(page, "STD", "Standard setup", "2026-04-01");
    await dialog(page).getByRole("checkbox", { name: /Activate the configuration/ }).check();
    await dialog(page).getByRole("button", { name: "Create from template" }).click();
    await expect(page.getByText(/Configuration STD \(version 1, active\) created/)).toBeVisible();

    // Using it again for the same dates is refused; nothing existing is overwritten.
    await page.getByRole("button", { name: /^Use / }).first().click();
    await fillConfig(page, "STD", "Second copy", "2026-04-01");
    await dialog(page).getByRole("checkbox", { name: /Activate the configuration/ }).check();
    await dialog(page).getByRole("button", { name: "Create from template" }).click();
    await expect(dialog(page).getByRole("alert")).toContainText(/overlapping/i);
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    await tab(page, "Academic boards");
    await expect(row(page, /Standard setup/)).toContainText("From a template");
    await expect(row(page, /Second copy/)).toHaveCount(0);
  });

  test("AC-011-01..06/08/10: academic years, validation and lifecycle", async ({ page }) => {
    await openAsPrincipal(page);
    await tab(page, "Academic years");
    const add = async (code: string, from: string, to: string) => {
      await page.getByRole("button", { name: "Add academic year" }).click();
      await dialog(page).getByLabel("Year code").fill(code);
      await dialog(page).getByLabel("Name").fill(`Year ${code}`);
      await dialog(page).getByLabel("First day").fill(from);
      await dialog(page).getByLabel("Last day").fill(to);
    };
    await add("2026-27", "2026-04-01", "2027-03-01");
    await dialog(page).getByLabel("Academic configuration").selectOption({ label: "Standard setup (version 1, active)" });
    await dialog(page).getByRole("button", { name: "Create draft year" }).click();
    await expect(row(page, /Year 2026-27/)).toContainText("Not in effect");

    await add("2026-27", "2027-04-01", "2028-03-31");
    await dialog(page).getByRole("button", { name: "Create draft year" }).click();
    await expect(dialog(page).getByRole("alert")).toContainText(/already exists/);
    await dialog(page).getByLabel("Year code").fill("BAD");
    await dialog(page).getByLabel("Last day").fill("2027-03-01");
    await dialog(page).getByRole("button", { name: "Create draft year" }).click();
    await expect(dialog(page)).toContainText("The last day cannot be before the first day.");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    expect((await sapi(page, "POST", "academic-years", { year_code: "BAD", name: "Bad", starts_on: "2027-04-01", ends_on: "2027-03-01" })).status).toBe(422);

    await page.getByRole("button", { name: "Edit Year 2026-27" }).click();
    await dialog(page).getByLabel("Last day").fill("2027-03-31");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Academic year Year 2026-27 updated.")).toBeVisible();

    // A year with no configuration cannot be activated: the server's reason is shown.
    await add("2027-28", "2027-04-01", "2028-03-31");
    await dialog(page).getByRole("button", { name: "Create draft year" }).click();
    await page.getByRole("button", { name: "Activate Year 2027-28" }).click();
    await dialog(page).getByRole("button", { name: "Activate year" }).click();
    await expect(dialog(page).getByRole("alert")).toContainText(/requires an active academic configuration/);
    await dialog(page).getByRole("button", { name: "Close" }).click();
    await page.getByRole("button", { name: "Archive Year 2027-28" }).click();
    await dialog(page).getByRole("button", { name: "Archive year" }).click();
    await expect(row(page, /Year 2027-28/)).toContainText("Never took effect");
    await expect(page.getByRole("button", { name: "Edit Year 2027-28" })).toHaveCount(0);
    await shot(page, "academic-years");
  });

  test("AC-011-07/08/09/10: calendar entries, draft versus effective, and history", async ({ page }) => {
    await openAsPrincipal(page);
    await tab(page, "Academic calendars");
    await page.getByLabel("Academic year", { exact: true }).selectOption({ label: "Year 2026-27 (draft)" });
    await expect(page.getByText("Not in effect")).toBeVisible();
    await page.getByRole("button", { name: "Add term" }).click();
    await dialog(page).getByLabel("Term code").fill("T1");
    await dialog(page).getByLabel("Term name").fill("First term");
    await dialog(page).getByLabel("First day").fill("2026-04-01");
    await dialog(page).getByLabel("Last day").fill("2026-09-30");
    await dialog(page).getByRole("button", { name: "Save term" }).click();
    await expect(row(page, /First term/)).toContainText("Active");
    await page.getByRole("button", { name: "Add calendar entry" }).click();
    await dialog(page).getByLabel("Title").fill("Founders holiday");
    await dialog(page).getByLabel("First day").fill("2026-07-01");
    await dialog(page).getByRole("button", { name: "Save entry" }).click();
    await expect(row(page, /Founders holiday/)).toContainText("Holiday");

    // While the year is a draft its holiday decides nothing.
    const before = await workingDay(page, "2026-07-01");
    expect(before.is_working_day).toBe(true);
    await shot(page, "academic-calendar-draft");

    await tab(page, "Academic years");
    await page.getByRole("button", { name: "Activate Year 2026-27" }).click();
    await dialog(page).getByRole("button", { name: "Activate year" }).click();
    await expect(row(page, /Year 2026-27/)).toContainText("Current");
    expect((await workingDay(page, "2026-07-01")).is_working_day).toBe(false);

    await page.getByRole("button", { name: "Open calendar of Year 2026-27" }).click();
    await expect(page.getByText("Current", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Edit Founders holiday" }).click();
    await dialog(page).getByLabel("Title").fill("Founders day holiday");
    await dialog(page).getByRole("button", { name: "Save entry" }).click();
    await expect(page.getByText("Calendar entry Founders day holiday saved.")).toBeVisible();
    await page.getByRole("button", { name: "Cancel entry Founders day holiday" }).click();
    await dialog(page).getByRole("button", { name: "Cancel this entry" }).click();
    await expect(row(page, /Founders day holiday/)).toContainText("Cancelled");
    expect((await workingDay(page, "2026-07-01")).is_working_day).toBe(true);

    await tab(page, "Academic years");
    await page.getByRole("button", { name: "Close Year 2026-27" }).click();
    await dialog(page).getByRole("button", { name: "Close year" }).click();
    await expect(row(page, /Year 2026-27/)).toContainText("Historical");
    await page.getByRole("button", { name: "Open calendar of Year 2026-27" }).click();
    await expect(row(page, /Founders day holiday/)).toContainText("Cancelled");
    await expect(row(page, /First term/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Add term|Add calendar entry|^Edit |Cancel entry/ })).toHaveCount(0);
    await shot(page, "academic-calendar-history");

    // SCH-POLICY-002: the screen shows the server's refusal; adjacent dates are accepted.
    await tab(page, "Academic years");
    const submit = async (code: string, from: string, to: string) => {
      await page.getByRole("button", { name: "Add academic year" }).click();
      await dialog(page).getByLabel("Year code").fill(code);
      await dialog(page).getByLabel("Name").fill(`Year ${code}`);
      await dialog(page).getByLabel("First day").fill(from);
      await dialog(page).getByLabel("Last day").fill(to);
      await dialog(page).getByRole("button", { name: "Create draft year" }).click();
    };
    await submit("CLASH", "2027-03-31", "2028-03-30");
    await expect(dialog(page).getByRole("alert")).toContainText("These dates overlap academic year 2026-27");
    await shot(page, "academic-year-overlap");
    await dialog(page).getByLabel("First day").fill("2027-04-01");
    await dialog(page).getByLabel("Last day").fill("2028-03-31");
    await dialog(page).getByRole("button", { name: "Create draft year" }).click();
    await expect(page.getByText("Draft academic year Year CLASH created.")).toBeVisible();
    await page.getByRole("button", { name: "Edit Year CLASH" }).click();
    await dialog(page).getByLabel("First day").fill("2027-03-01");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(page).getByRole("alert")).toContainText("These dates overlap academic year 2026-27");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
  });

  test("AC-010-05/AC-S01: the Trust template screen is reused", async ({ page }) => {
    await login(page, "ist.admin");
    await page.getByRole("link", { name: "Schools", exact: true }).first().click();
    await expect(page).toHaveURL(/\/trusts\/\d+\/schools$/);
    trustId = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
    const list = (await api(page, "GET", `${trustId}/schools?limit=100`)).json as { items: { id: number; display_name: string }[] };
    alphaId = list.items.find((s) => s.display_name.endsWith("Alpha"))!.id;
    betaId = list.items.find((s) => s.display_name.endsWith("Beta"))!.id;
    const created = await api(page, "POST", `${trustId}/trust-templates`, {
      template_code: "TRUSTSTD", name: "Trust standard", source_kind: "BLANK",
      structure: { subjects: [{ subject_code: "MATH", name: "Mathematics" }] },
    });
    expect(created.status, JSON.stringify(created.json)).toBe(201);
    const detail = created.json as { template: { id: number }; versions: { id: number; row_version: number }[] };
    const published = await api(page, "POST", `${trustId}/trust-templates/${detail.template.id}/versions/${detail.versions[0].id}/publish`, {
      expected_row_version: detail.versions[0].row_version,
    });
    expect(published.status, JSON.stringify(published.json)).toBeLessThan(300);

    // A Trust user reaches a School's academic setup from its profile.
    await page.goto(`/trusts/${trustId}/schools/${alphaId}`);
    await page.getByRole("link", { name: "Open Academic Setup" }).click();
    await tab(page, "Academic templates");
    await expect(page.getByText("Trust standard")).toHaveCount(0); // product catalogue only
    await page.getByRole("link", { name: "Open Trust templates" }).click();
    await expect(row(page, /Trust standard/)).toContainText("Published");
    await page.getByRole("button", { name: "Preview adoption of Trust standard" }).click();
    await expect(dialog(page)).toContainText("Ist School Alpha");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
  });

  test("AC-010-08/AC-011-11/AC-S02: viewers, other Schools and other Trusts are refused", async ({ page }) => {
    await login(page, "ist.academicview");
    await page.getByRole("link", { name: "Academic Setup", exact: true }).first().click();
    await expect(page.getByRole("table", { name: "Academic configurations" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Select |^Activate / })).toHaveCount(0);
    await tab(page, "Academic years");
    await expect(page.getByRole("table", { name: "Academic years" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Add academic year|^Edit |^Activate |^Archive / })).toHaveCount(0);
    await shot(page, "academic-read-only");
    const year = { year_code: "X1", name: "X", starts_on: "2029-04-01", ends_on: "2030-03-31" };
    expect((await sapi(page, "POST", "academic-years", year)).status).toBe(403);
    expect((await sapi(page, "POST", "academic-configs", { config_code: "X", name: "X", effective_from: "2029-04-01" })).status).toBe(403);
    expect([403, 404]).toContain((await api(page, "GET", `${trustId}/schools/${betaId}/academic-years`)).status);
    await page.context().clearCookies();

    await login(page, "ist.other");
    for (const [method, path, body] of [
      ["GET", "academic-boards", undefined],
      ["GET", "academic-years", undefined],
      ["POST", "academic-years", year],
    ] as const) {
      expect([403, 404], `${method} ${path}`).toContain((await sapi(page, method, path, body)).status);
    }
    await page.goto(`/trusts/${trustId}/schools/${alphaId}/academic-setup`);
    await expect(page.getByRole("tab", { name: "Academic boards" })).toHaveCount(0);
  });

  test("AC-S03: academic setup is usable on a phone-sized screen with the keyboard", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, "ist.principala");
    await page.goto(`/trusts/${trustId}/schools/${alphaId}/academic-setup`);
    await page.getByRole("tab", { name: "Academic boards" }).focus();
    for (let i = 0; i < 10; i += 1) await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Academic years" })).toHaveAttribute("aria-selected", "true");
    for (const name of ["Academic boards", "Academic templates", "Academic years", "Academic calendars"]) {
      await tab(page, name);
      await page.waitForLoadState("networkidle");
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, name).toBeLessThanOrEqual(1);
    }
    await tab(page, "Academic years");
    await page.getByRole("button", { name: "Add academic year" }).click();
    await expect(dialog(page).getByLabel("Year code")).toBeVisible();
    await shot(page, "academic-phone");
  });
});
