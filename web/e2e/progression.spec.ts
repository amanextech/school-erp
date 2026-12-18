/**
 * SCH-FE-013 browser acceptance: class progression and promotion rules. Runs only inside
 * infrastructure/e2e-environment.ps1 with seed-ist.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;
let alphaId = 0;
let configId = 0;
let otherClass = 0;
const classIds: Record<string, number> = {};

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
const sapi = (page: Page, method: string, path: string, body?: unknown) =>
  apiFromPage(page, method, `/api/v1/organizations/${trustId}/schools/${alphaId}/${path}`, body);
const row = (page: Page, name: string | RegExp) => page.getByRole("row", { name });
const submit = (page: Page, name: string) => dialog(page).getByRole("button", { name, exact: true }).click();
const made = async (page: Page, path: string, body: unknown) => {
  const r = await sapi(page, "POST", path, body);
  expect(r.status, `${path} ${JSON.stringify(r.json)}`).toBe(201);
  return r.json as { id: number; row_version: number };
};

async function openRules(page: Page, who = "ist.principala") {
  await login(page, who);
  await page.getByRole("link", { name: "Academic Setup", exact: true }).first().click();
  await expect(page.getByRole("tab", { name: "Configurations" })).toBeVisible();
  const at = /\/trusts\/(\d+)\/schools\/(\d+)\//.exec(page.url())!;
  trustId = Number(at[1]);
  alphaId = Number(at[2]);
  await page.getByRole("tab", { name: "Progression rules", exact: true }).click();
}

async function addRule(page: Page, name: string, from: string, to?: string, outcome?: string, start?: string) {
  await page.getByRole("button", { name: "Add progression rule" }).click();
  await dialog(page).getByLabel("Rule name").fill(name);
  await dialog(page).getByLabel("From class").selectOption({ label: from });
  if (outcome) await dialog(page).getByLabel("Outcome").selectOption({ label: outcome });
  if (to) await dialog(page).getByLabel("To class").selectOption({ label: to });
  if (start) await dialog(page).getByLabel("Effective from").fill(start);
}

test.describe("SCH-FE-013 progression rules", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01/02/03/04: empty register, then rules created from class names", async ({ page }) => {
    await openRules(page);
    await expect(page.getByText("No academic configuration yet")).toBeVisible();
    configId = (await made(page, "academic-configs", { config_code: "STD", name: "Standard setup", effective_from: "2026-04-01" })).id;
    const other = (await made(page, "academic-configs", { config_code: "ALT", name: "Other setup", effective_from: "2026-04-01" })).id;
    otherClass = (await made(page, `academic-configs/${other}/classes`, { class_code: "X", name: "Elsewhere" })).id;
    for (const n of ["10", "11", "12"]) {
      classIds[n] = (await made(page, `academic-configs/${configId}/classes`, { class_code: `C${n}`, name: `Class ${n}` })).id;
    }
    await page.reload();
    await page.getByRole("tab", { name: "Progression rules", exact: true }).click();
    await page.getByLabel("Academic configuration").selectOption(String(configId));
    await expect(page.getByText("No progression rules", { exact: true })).toBeVisible();

    // Only classes of the chosen configuration are offered.
    await addRule(page, "Ten to eleven", "Class 10", "Class 11", undefined, "2026-04-01");
    await expect(dialog(page).getByLabel("To class").getByRole("option")).toHaveText(["Choose", "Class 11", "Class 12"]);
    await submit(page, "Create draft rule");
    await expect(row(page, /Ten to eleven/)).toContainText("Class 10 → Class 11");
    await expect(row(page, /Ten to eleven/)).toContainText("Draft");

    await addRule(page, "Twelve leaves", "Class 12", undefined, "Graduate (no next class)", "2026-04-01");
    await submit(page, "Create draft rule");
    await expect(row(page, /Twelve leaves/)).toContainText("Class 12 → No next class");
    await shot(page, "progression-register");
  });

  test("AC-05/06/08: activation, duplicate and invalid rules, prohibited relationships", async ({ page }) => {
    await openRules(page);
    await page.getByLabel("Academic configuration").selectOption(String(configId));
    await page.getByRole("button", { name: "Activate rule Ten to eleven" }).click();
    await submit(page, "Activate rule");
    await expect(row(page, /Ten to eleven/)).toContainText("Active");

    await addRule(page, "Ten to twelve", "Class 10", "Class 12", undefined, "2026-05-01");
    await submit(page, "Create draft rule");
    await page.getByRole("button", { name: "Activate rule Ten to twelve" }).click();
    await submit(page, "Activate rule");
    await expect(dialog(page).getByRole("alert")).toContainText(/default progression rule already exists/);
    await submit(page, "Close");

    await addRule(page, "Backwards dates", "Class 11", "Class 12", undefined, "2026-05-01");
    await dialog(page).getByLabel("Effective to").fill("2026-04-01");
    await submit(page, "Create draft rule");
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await submit(page, "Cancel");

    const bad = { config_id: configId, rule_name: "x", source_class_id: classIds["10"], effective_from: "2026-04-01" };
    const self = await sapi(page, "POST", "academic-progression-rules", { ...bad, outcome_type: "PROMOTE", target_class_id: classIds["10"] });
    expect(self.status, JSON.stringify(self.json)).toBe(422);
    const crossed = await sapi(page, "POST", "academic-progression-rules", { ...bad, outcome_type: "PROMOTE", target_class_id: otherClass });
    expect(crossed.status).toBe(404);
    const graduate = await sapi(page, "POST", "academic-progression-rules", { ...bad, outcome_type: "GRADUATE", target_class_id: classIds["11"] });
    expect(graduate.status).toBe(422);
  });

  test("SCH-FE-013-R1: streams, stay in class, alternative pathway and integrity refusals", async ({ page }) => {
    await openRules(page);
    const unit = `academic-configs/${configId}`;
    const sci = (await made(page, `${unit}/classes`, { class_code: "C11S", name: "Class 11 Science", allows_streams: true })).id;
    classIds["11S"] = sci;
    await made(page, `${unit}/streams`, { stream_code: "SCI", name: "Science" });
    await page.reload();
    await page.getByRole("tab", { name: "Progression rules", exact: true }).click();
    await page.getByLabel("Academic configuration").selectOption(String(configId));

    await addRule(page, "Into science", "Class 10", "Class 11 Science", "Alternative pathway", "2026-04-01");
    await expect(dialog(page).getByLabel(/From stream/)).toHaveCount(0);
    await dialog(page).getByLabel(/To stream/).selectOption({ label: "Science" });
    await dialog(page).getByRole("checkbox", { name: /Default rule/ }).uncheck();
    await submit(page, "Create draft rule");
    await expect(row(page, /Into science/)).toContainText("Class 11 Science (Science)");
    await page.getByRole("button", { name: "Activate rule Into science" }).click();
    await submit(page, "Activate rule");
    await expect(row(page, /Into science/)).toContainText("Active");

    await addRule(page, "Repeat eleven", "Class 11", undefined, "Stay in the same class", "2026-04-01");
    await dialog(page).getByRole("checkbox", { name: /Default rule/ }).uncheck();
    await submit(page, "Create draft rule");
    await page.getByRole("button", { name: "Activate rule Repeat eleven" }).click();
    await submit(page, "Activate rule");
    await expect(row(page, /Repeat eleven/)).toContainText("Class 11 → Class 11");

    await addRule(page, "Same again", "Class 10", "Class 11", undefined, "2026-04-01");
    await submit(page, "Create draft rule");
    await expect(dialog(page).getByRole("alert")).toContainText(/identical progression rule/);
    await submit(page, "Cancel");

    await addRule(page, "Back down", "Class 11", "Class 10", "Alternative pathway", "2026-04-01");
    await dialog(page).getByRole("checkbox", { name: /Default rule/ }).uncheck();
    await submit(page, "Create draft rule");
    await page.getByRole("button", { name: "Activate rule Back down" }).click();
    await submit(page, "Activate rule");
    await expect(dialog(page).getByRole("alert")).toContainText(/circular progression chain/);
    await shot(page, "progression-circular");
    await submit(page, "Close");

    const graduate = await sapi(page, "POST", "academic-progression-rules", {
      config_id: configId, rule_name: "x", source_class_id: sci, outcome_type: "GRADUATE",
      target_stream_id: 1, effective_from: "2026-04-01",
    });
    expect(graduate.status, JSON.stringify(graduate.json)).toBe(422);

    // DEC-PROG-001: no destination stream is named, so a rule for any stream of that class can lead back.
    await addRule(page, "Twelve to science", "Class 12", "Class 11 Science", "Alternative pathway", "2026-04-01");
    await dialog(page).getByRole("checkbox", { name: /Default rule/ }).uncheck();
    await submit(page, "Create draft rule");
    await page.getByRole("button", { name: "Activate rule Twelve to science" }).click();
    await submit(page, "Activate rule");
    await expect(row(page, /Twelve to science/)).toContainText("Active");
    await addRule(page, "Science to twelve", "Class 11 Science", "Class 12", undefined, "2026-04-01");
    await dialog(page).getByLabel(/From stream/).selectOption({ label: "Science" });
    await submit(page, "Create draft rule");
    await page.getByRole("button", { name: "Activate rule Science to twelve" }).click();
    await submit(page, "Activate rule");
    await expect(dialog(page).getByRole("alert")).toContainText(/circular progression chain.*retire or cancel/);
    await submit(page, "Close");

    // DEC-PROG-002: the class cannot give up streams while rules still use them.
    await page.getByRole("button", { name: "View class structure" }).click();
    await page.getByRole("tab", { name: "Classes", exact: true }).click();
    await page.getByRole("button", { name: "Edit class Class 11 Science" }).click();
    await dialog(page).getByRole("checkbox", { name: /belong to a stream/ }).uncheck();
    await submit(page, "Save changes");
    await expect(dialog(page).getByRole("alert")).toContainText(/progression rules use this class's streams: Into science/);
    await expect(dialog(page).getByRole("alert")).toContainText(/Retire or cancel them first/);
    await shot(page, "progression-stream-dependency");
    await submit(page, "Cancel");
  });

  test("AC-07/08/09/10: cancel, retire and replace; history stays read-only", async ({ page }) => {
    await openRules(page);
    await page.getByLabel("Academic configuration").selectOption(String(configId));
    await page.getByRole("button", { name: "Cancel rule Ten to twelve" }).click();
    await submit(page, "Cancel this rule");
    await expect(row(page, /Ten to twelve/)).toContainText("Cancelled");
    await expect(row(page, /Ten to twelve/)).toContainText("History");

    // A rule is changed by retiring it and writing another.
    await expect(page.getByRole("button", { name: /^Edit/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Retire rule Ten to eleven" }).click();
    await submit(page, "Retire rule");
    await expect(row(page, /Ten to eleven/)).toContainText("Retired");
    await expect(row(page, /Ten to eleven/)).toContainText("(excluded)");
    await expect(row(page, /Ten to eleven/)).toContainText("History");

    await page.getByLabel("Class", { exact: true }).selectOption({ label: "Class 10" });
    await page.getByLabel("On date").fill("2026-05-01");
    await page.getByRole("button", { name: "Check" }).click();
    await expect(page.getByText(/Ten to eleven \(applies first\)/)).toBeVisible();
    await page.getByLabel("On date").fill("2027-05-01");
    await page.getByRole("button", { name: "Check" }).click();
    // The retired rule has ended; only rules still in effect are answered.
    await expect(page.getByRole("listitem").filter({ hasText: "Into science" })).toBeVisible();
    await expect(page.getByRole("listitem").filter({ hasText: "Ten to eleven" })).toHaveCount(0);
    await shot(page, "progression-history");

    await page.getByRole("button", { name: "View class structure" }).click();
    await expect(page.getByRole("heading", { name: "Standard setup · version 1" })).toBeVisible();
    await page.getByRole("button", { name: "Progression rules", exact: true }).click();
    await expect(row(page, /Twelve leaves/)).toBeVisible();
  });

  test("AC-11/12/13: viewers, other Trusts and other Schools", async ({ page }) => {
    await openRules(page, "ist.academicview");
    await page.getByLabel("Academic configuration").selectOption(String(configId));
    await expect(row(page, /Twelve leaves/)).toContainText("View only");
    await expect(page.getByRole("button", { name: /Add progression rule|^Activate|^Retire|^Cancel/ })).toHaveCount(0);
    await shot(page, "progression-read-only");
    const rules = (await sapi(page, "GET", `academic-progression-rules?config_id=${configId}`)).json as { items: { id: number; rule_name: string; row_version: number }[] };
    const draft = rules.items.find((r) => r.rule_name === "Twelve leaves")!;
    const activate = { expected_row_version: draft.row_version };
    expect((await sapi(page, "POST", `academic-progression-rules/${draft.id}/activate`, activate)).status).toBe(403);
    await page.context().clearCookies();

    await login(page, "ist.other");
    for (const [method, path, body] of [
      ["GET", "academic-progression-rules", undefined],
      ["GET", `academic-progression-rules/preview?config_id=${configId}&source_class_id=${classIds["10"]}&as_of=2026-05-01`, undefined],
      ["POST", `academic-progression-rules/${draft.id}/activate`, activate],
      ["POST", `academic-progression-rules/${draft.id}/retire`, activate],
    ] as const) {
      expect([403, 404], `${method} ${path}`).toContain((await sapi(page, method, path, body)).status);
    }
    await page.context().clearCookies();

    // The Trust administrator sees none of School Alpha's rules in another School.
    await login(page, "ist.admin");
    const schools = (await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/schools`)).json as { items: { id: number }[] };
    const beta = schools.items.find((s) => s.id !== alphaId)!;
    await page.goto(`/trusts/${trustId}/schools/${beta.id}/academic-setup`);
    await page.getByRole("tab", { name: "Progression rules", exact: true }).click();
    await expect(page.getByText("No academic configuration yet")).toBeVisible();
    await expect(page.getByText("Twelve leaves")).toHaveCount(0);
  });

  test("a configuration in use still refuses a backdated rule", async ({ page }) => {
    await openRules(page);
    const config = (await sapi(page, "GET", `academic-configs/${configId}`)).json as { config: { row_version: number } };
    expect((await sapi(page, "POST", `academic-configs/${configId}/activate`, { expected_row_version: config.config.row_version })).status).toBe(200);
    const year = await made(page, "academic-years", {
      year_code: "2026-27", name: "2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", academic_config_id: configId,
    });
    expect((await sapi(page, "POST", `academic-years/${year.id}/lifecycle`, { action: "ACTIVATE", expected_row_version: year.row_version })).status).toBe(200);
    await page.reload();
    await page.getByRole("tab", { name: "Progression rules", exact: true }).click();
    await page.getByLabel("Academic configuration").selectOption(String(configId));
    await addRule(page, "Too early", "Class 11", "Class 12", undefined, "2026-04-01");
    await expect(dialog(page).getByText(/cannot start before today/)).toBeVisible();
    await submit(page, "Create draft rule");
    await expect(dialog(page).getByRole("alert")).toContainText(/may not be backdated/);
  });

  test("AC-14: the register and dialog fit a tablet and a phone, by keyboard", async ({ page }) => {
    await login(page, "ist.principala");
    for (const width of [768, 390]) {
      await page.setViewportSize({ width, height: 844 });
      await page.goto(`/trusts/${trustId}/schools/${alphaId}/academic-setup`);
      await page.getByRole("tab", { name: "Progression rules", exact: true }).click();
      await page.getByLabel("Academic configuration").selectOption(String(configId));
      await expect(page.getByText("Twelve leaves").first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), String(width)).toBeLessThanOrEqual(1);
    }
    await page.getByRole("button", { name: "Add progression rule" }).press("Enter");
    await expect(dialog(page).getByLabel("Rule name")).toBeVisible();
    await shot(page, "progression-phone");
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
  });
});
