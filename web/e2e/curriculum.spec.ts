/**
 * SCH-FE-023-024 browser acceptance: teaching mediums, subjects, curriculum offerings and subject groups.
 * Runs only inside infrastructure/e2e-environment.ps1 with seed-ist.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;
let alphaId = 0;
let configId = 0;
let otherClass = 0;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
const sapi = (page: Page, method: string, path: string, body?: unknown, school = alphaId) =>
  apiFromPage(page, method, `/api/v1/organizations/${trustId}/schools/${school}/${path}`, body);
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true }).click();
const row = (page: Page, name: string | RegExp) => page.getByRole("row", { name });
const press = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).click();
const submit = (page: Page, name: string) => dialog(page).getByRole("button", { name, exact: true }).click();
const pick = (page: Page, label: string | RegExp, option: string) => dialog(page).getByLabel(label).selectOption({ label: option });
const made = async (page: Page, path: string, body: unknown) => {
  const r = await sapi(page, "POST", path, body);
  expect(r.status, `${path} ${JSON.stringify(r.json)}`).toBe(201);
  return r.json as { id: number; row_version: number };
};

async function openSetup(page: Page, section: string, who = "ist.principala") {
  await login(page, who);
  await page.getByRole("link", { name: "Academic Setup", exact: true }).first().click();
  await expect(page.getByRole("tab", { name: "Configurations" })).toBeVisible();
  const at = /\/trusts\/(\d+)\/schools\/(\d+)\//.exec(page.url())!;
  trustId = Number(at[1]);
  alphaId = Number(at[2]);
  await tab(page, section);
}
const choose = (page: Page) => page.getByLabel("Academic configuration").selectOption(String(configId));

test.describe("SCH-FE-023-024 mediums and curriculum", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-023-01..04/07: teaching mediums are added, amended and deactivated", async ({ page }) => {
    await openSetup(page, "Teaching mediums");
    await expect(page.getByText("No teaching medium", { exact: true })).toBeVisible();
    await expect(page.getByText(/separate from a language taught as a subject/)).toBeVisible();
    for (const [code, name, isDefault] of [["GUJ", "Gujarati", true], ["MAR", "Marathi", false]] as const) {
      await press(page, "Add teaching medium");
      await dialog(page).getByLabel("Medium code").fill(code);
      await dialog(page).getByLabel("Medium name").fill(name);
      if (isDefault) await dialog(page).getByRole("checkbox", { name: "School default medium" }).check();
      await submit(page, "Add medium");
      await expect(row(page, new RegExp(name))).toContainText("Active");
    }
    await press(page, "Add teaching medium");
    await dialog(page).getByLabel("Medium code").fill("guj");
    await dialog(page).getByLabel("Medium name").fill("Again");
    await submit(page, "Add medium");
    await expect(dialog(page).getByRole("alert")).toContainText(/already exists/);
    await dialog(page).getByLabel("Medium code").fill("bad code!");
    await submit(page, "Add medium");
    await expect(dialog(page).getByRole("alert")).toContainText(/medium_code/);
    await submit(page, "Cancel");

    await press(page, "Edit Marathi");
    await dialog(page).getByLabel("Description").fill("Second language of instruction");
    await submit(page, "Save changes");
    await expect(row(page, /Marathi/)).toContainText("Second language of instruction");
    await press(page, "Deactivate Marathi");
    await submit(page, "Deactivate medium");
    await expect(row(page, /Marathi/)).toContainText("Inactive");
    await press(page, "Reactivate Marathi");
    await submit(page, "Reactivate medium");
    await expect(row(page, /Marathi/)).toContainText("Active");
    // A medium is not a subject.
    await tab(page, "Subjects");
    await expect(page.getByText("No subject", { exact: true })).toBeVisible();
  });

  test("AC-024-01..05: subject master, refusals and lifecycle", async ({ page }) => {
    await openSetup(page, "Subjects");
    for (const [code, name, category] of [["HIN", "Hindi", "Language"], ["MATH", "Mathematics", "Core"], ["ART", "Art", "Co-curricular"]] as const) {
      await press(page, "Add subject");
      await dialog(page).getByLabel("Subject code").fill(code);
      await dialog(page).getByLabel("Subject name").fill(name);
      await pick(page, "Category", category);
      await submit(page, "Add subject");
      await expect(row(page, new RegExp(name))).toContainText("Active");
    }
    await press(page, "Add subject");
    await dialog(page).getByLabel("Subject code").fill("math");
    await dialog(page).getByLabel("Subject name").fill("Twice");
    await submit(page, "Add subject");
    await expect(dialog(page).getByRole("alert")).toContainText(/already exists/);
    await submit(page, "Cancel");

    await press(page, "Edit Art");
    await dialog(page).getByLabel("Subject name").fill("Fine Art");
    await submit(page, "Save changes");
    await expect(row(page, /Fine Art/)).toBeVisible();
    await press(page, "Retire Fine Art");
    await submit(page, "Retire subject");
    await expect(row(page, /Fine Art/)).toContainText("Retired");
    await page.getByLabel("Category filter").selectOption({ label: "Language" });
    await expect(row(page, /Hindi/)).toBeVisible();
    await expect(row(page, /Mathematics/)).toHaveCount(0);
    await shot(page, "curriculum-subjects");
    // A language subject does not become a medium.
    await tab(page, "Teaching mediums");
    await expect(row(page, /Hindi/)).toHaveCount(0);
  });

  test("AC-023-05/06: medium assignments and the server's resolution", async ({ page }) => {
    await openSetup(page, "Teaching mediums");
    configId = (await made(page, "academic-configs", { config_code: "STD", name: "Standard setup", effective_from: "2026-04-01" })).id;
    const other = (await made(page, "academic-configs", { config_code: "ALT", name: "Other setup", effective_from: "2026-04-01" })).id;
    otherClass = (await made(page, `academic-configs/${other}/classes`, { class_code: "X", name: "Elsewhere" })).id;
    await made(page, `academic-configs/${configId}/classes`, { class_code: "C10", name: "Class 10" });
    await made(page, `academic-configs/${configId}/classes`, { class_code: "C11", name: "Class 11", allows_streams: true });
    await made(page, `academic-configs/${configId}/streams`, { stream_code: "SCI", name: "Science" });
    await page.reload();
    await tab(page, "Teaching mediums");
    await choose(page);
    await press(page, "Assign a medium");
    await pick(page, /^Medium$/, "Gujarati");
    await submit(page, "Assign medium");
    await expect(row(page, /Whole configuration/)).toContainText("Gujarati");
    await press(page, "Assign a medium");
    await pick(page, /^Medium$/, "Marathi");
    await pick(page, "Applies to", "A class");
    await pick(page, "Which class", "Class 10");
    await submit(page, "Assign medium");
    await expect(row(page, /Class 10/)).toContainText("Marathi");
    await press(page, "Assign a medium");
    await pick(page, /^Medium$/, "Gujarati");
    await submit(page, "Assign medium");
    await expect(dialog(page).getByRole("alert")).toContainText(/already assigned/);
    await submit(page, "Cancel");

    await page.getByLabel("Check a class").selectOption({ label: "Class 10" });
    await press(page, "Check medium");
    await expect(page.getByText(/Applies: Marathi \(set for the class\)/)).toBeVisible();
    await page.getByLabel("Check a class").selectOption({ label: "Class 11" });
    await press(page, "Check medium");
    await expect(page.getByText(/Applies: Gujarati \(set for the whole configuration\)/)).toBeVisible();
    await shot(page, "curriculum-mediums");

    const mediums = (await sapi(page, "GET", "teaching-mediums")).json as { items: { id: number }[] };
    const crossed = await sapi(page, "POST", `academic-configs/${configId}/medium-assignments`, {
      medium_id: mediums.items[0].id, target_kind: "CLASS", class_id: otherClass,
    });
    expect(crossed.status, JSON.stringify(crossed.json)).toBe(404);
    await press(page, "Remove Marathi from Class 10");
    await submit(page, "Remove assignment");
    await expect(row(page, /Class 10/)).toContainText("Retired");
  });

  test("AC-024-06/07/08/11: offerings and subject groups", async ({ page }) => {
    await openSetup(page, "Curriculum");
    await choose(page);
    await expect(page.getByText("No offering", { exact: true })).toBeVisible();
    await press(page, "Add offering");
    await expect(dialog(page).getByLabel("Subject").getByRole("option")).toHaveText(["Choose", "Hindi (HIN)", "Mathematics (MATH)"]);
    await pick(page, "Subject", "Mathematics (MATH)");
    await pick(page, /^Class/, "Class 10");
    await expect(dialog(page).getByLabel(/^Stream/)).toHaveCount(0);
    await submit(page, "Add offering");
    await expect(row(page, /Mathematics/)).toContainText("Compulsory");

    await press(page, "Add offering");
    await pick(page, "Subject", "Mathematics (MATH)");
    await pick(page, /^Class/, "Class 10");
    await submit(page, "Add offering");
    await expect(dialog(page).getByRole("alert")).toContainText(/Duplicate curriculum offering/);
    await pick(page, "Subject", "Hindi (HIN)");
    await pick(page, /^Class/, "Class 11");
    await pick(page, /^Stream/, "Science");
    await pick(page, "Offering type", "Elective");
    await submit(page, "Add offering");
    await expect(row(page, /Hindi/)).toContainText("Class 11 · Science");

    const subjects = (await sapi(page, "GET", "subjects")).json as { items: { id: number }[] };
    const crossed = await sapi(page, "POST", `academic-configs/${configId}/curriculum-offerings`, {
      subject_id: subjects.items.at(-1)!.id, class_id: otherClass,
    });
    expect(crossed.status, JSON.stringify(crossed.json)).toBe(404);

    await press(page, "Add subject group");
    await dialog(page).getByLabel("Group code").fill("CORE");
    await dialog(page).getByLabel("Group name").fill("Core set");
    await pick(page, "Group kind", "Compulsory set");
    await submit(page, "Add group");
    await expect(row(page, /Core set/)).toContainText("At least 1, at most 1");
    await press(page, "Add subject to Core set");
    // An elective is not offered to a compulsory set.
    await expect(dialog(page).getByLabel("Curriculum offering").getByRole("option")).toHaveText(["Choose", "Mathematics · Class 10"]);
    await pick(page, "Curriculum offering", "Mathematics · Class 10");
    await submit(page, "Add to group");
    await expect(page.getByText("Subject added to Core set.")).toBeVisible();
    const members = page.getByRole("list", { name: "Members of Core set" });
    await expect(members.getByRole("listitem")).toHaveCount(1);
    await expect(members).toContainText("Mathematics (MATH)");
    await expect(members).toContainText("Compulsory · Class 10");
    // A current member is not offered again.
    await press(page, "Add subject to Core set");
    await expect(dialog(page).getByText(/No other eligible offering/)).toBeVisible();
    await submit(page, "Cancel");
    await press(page, "Remove Mathematics (MATH) from Core set");
    await submit(page, "Cancel");
    await expect(members.getByRole("listitem")).toHaveCount(1);
    await press(page, "Remove Mathematics (MATH) from Core set");
    await submit(page, "Remove from group");
    await expect(page.getByText("Mathematics (MATH) removed from Core set.")).toBeVisible();
    await expect(row(page, /Core set/)).toContainText("No subjects yet");
    await expect(row(page, /Mathematics/)).toContainText("Compulsory"); // the offering stays
    await press(page, "Add subject to Core set");
    await pick(page, "Curriculum offering", "Mathematics · Class 10");
    await submit(page, "Add to group");
    await expect(members.getByRole("listitem")).toHaveCount(1);
    await press(page, "Edit group Core set");
    await dialog(page).getByLabel("At most").fill("2");
    await submit(page, "Save changes");
    await expect(row(page, /Core set/)).toContainText("at most 2");

    await press(page, "Edit offering Hindi (HIN) for Class 11 · Science");
    await dialog(page).getByLabel("Display order").fill("3");
    await submit(page, "Save changes");
    await expect(row(page, /Hindi/)).toContainText("3");
    await shot(page, "curriculum-offerings");
  });

  test("AC-023-08/024-09: a configuration in use is read-only and keeps the recorded names", async ({ page }) => {
    await openSetup(page, "Curriculum");
    await choose(page);
    const current = (await sapi(page, "GET", `academic-configs/${configId}`)).json as { config: { row_version: number } };
    expect((await sapi(page, "POST", `academic-configs/${configId}/activate`, { expected_row_version: current.config.row_version })).status).toBe(200);
    await page.reload();
    await tab(page, "Curriculum");
    await choose(page);
    await press(page, "Remove Mathematics (MATH) from Core set");
    await submit(page, "Remove from group");
    await expect(dialog(page).getByRole("alert")).toContainText(/requires at least 1/);
    await shot(page, "curriculum-member-refused");
    await submit(page, "Close");
    await expect(page.getByRole("list", { name: "Members of Core set" }).getByRole("listitem")).toHaveCount(1);
    const year = await made(page, "academic-years", {
      year_code: "2026-27", name: "2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", academic_config_id: configId,
    });
    expect((await sapi(page, "POST", `academic-years/${year.id}/lifecycle`, { action: "ACTIVATE", expected_row_version: year.row_version })).status).toBe(200);

    await tab(page, "Subjects");
    await press(page, "Edit Mathematics");
    await dialog(page).getByLabel("Subject name").fill("Maths Renamed");
    await submit(page, "Save changes");
    await expect(row(page, /Maths Renamed/)).toBeVisible();

    await tab(page, "Curriculum");
    await choose(page);
    await expect(page.getByText(/kept as history and is read-only/)).toBeVisible();
    await expect(row(page, /Mathematics/).first()).toContainText("Read only");
    await expect(page.getByText(/Maths Renamed/)).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Add offering|^Add subject|^Edit |^Retire |^Remove / })).toHaveCount(0);
    await expect(page.getByRole("list", { name: "Members of Core set" })).toContainText("Mathematics (MATH)");
    const offerings = (await sapi(page, "GET", `academic-configs/${configId}/curriculum-offerings`)).json as { items: { id: number; row_version: number }[] };
    const bypass = await sapi(page, "POST", `academic-configs/${configId}/curriculum-offerings/${offerings.items[0].id}/retire`, {
      expected_row_version: offerings.items[0].row_version,
    });
    expect(bypass.status).toBe(409);
    await shot(page, "curriculum-history");
    await tab(page, "Teaching mediums");
    await choose(page);
    await expect(page.getByRole("button", { name: /Assign a medium|^Remove / })).toHaveCount(0);
  });

  test("AC-024-10: an adopted Trust template shows its curriculum and stays independent", async ({ page }) => {
    await login(page, "ist.admin");
    const trust = `/api/v1/organizations/${trustId}/trust-templates`;
    const structure = {
      classes: [{ class_code: "T1", name: "Template class" }],
      mediums: [{ medium_code: "ENG", name: "English" }],
      subjects: [{ subject_code: "EVS", name: "Environment", category: "CORE" }],
      medium_assignments: [{ medium_code: "ENG", target_kind: "CONFIG" }],
      offerings: [{ ref: "o1", subject_code: "EVS", class_code: "T1", offering_type: "MANDATORY" }],
      groups: [{ group_code: "TSET", name: "Template set", group_kind: "MANDATORY_SET", class_code: "T1", items: ["o1"] }],
    };
    const created = await apiFromPage(page, "POST", trust, { template_code: "CURR", name: "Curriculum standard", source_kind: "BLANK", structure });
    expect(created.status, JSON.stringify(created.json)).toBe(201);
    const detail = created.json as { template: { id: number }; versions: { id: number; row_version: number }[] };
    const versionId = detail.versions[0].id;
    const published = await apiFromPage(page, "POST", `${trust}/${detail.template.id}/versions/${versionId}/publish`, {
      expected_row_version: detail.versions[0].row_version,
    });
    expect(published.status, JSON.stringify(published.json)).toBeLessThan(300);
    const adopted = await sapi(page, "POST", "trust-templates/adopt", {
      template_version_id: versionId, config_code: "TPL", name: "Adopted setup", effective_from: "2028-04-01",
    });
    expect(adopted.status, JSON.stringify(adopted.json)).toBeLessThan(300);
    // Retiring the template afterwards changes nothing in the School.
    const saved = (await apiFromPage(page, "GET", `${trust}/${detail.template.id}`)).json as { template: { row_version: number } };
    const retired = await apiFromPage(page, "POST", `${trust}/${detail.template.id}/retire`, {
      expected_row_version: saved.template.row_version, reason: "Synthetic test",
    });
    expect(retired.status, JSON.stringify(retired.json)).toBeLessThan(300);

    await page.goto(`/trusts/${trustId}/schools/${alphaId}/academic-setup`);
    await tab(page, "Curriculum");
    await page.getByLabel("Academic configuration").selectOption({ label: "Adopted setup (version 1, draft)" });
    await expect(row(page, /Environment \(EVS\)/)).toContainText("Template class");
    await expect(row(page, /Template set/)).toContainText("Compulsory set");
    await expect(page.getByRole("list", { name: "Members of Template set" })).toContainText("Environment (EVS)");
    await tab(page, "Teaching mediums");
    await expect(row(page, /Whole configuration/)).toContainText("English");
    await shot(page, "curriculum-template");
  });

  test("AC-S02/S03/S04: viewers, other Trusts and other Schools", async ({ page }) => {
    await openSetup(page, "Curriculum", "ist.academicview");
    await choose(page);
    await expect(page.getByRole("button", { name: /^Add |^Edit |^Retire / })).toHaveCount(0);
    for (const section of ["Teaching mediums", "Subjects"]) {
      await tab(page, section);
      await expect(page.getByText("View only").first()).toBeVisible();
      await expect(page.getByRole("button", { name: /^Add |^Edit |^Retire |^Deactivate / })).toHaveCount(0);
    }
    await tab(page, "Curriculum");
    await page.getByLabel("Academic configuration").selectOption({ label: "Adopted setup (version 1, draft)" });
    await expect(page.getByRole("list", { name: "Members of Template set" })).toContainText("Environment (EVS)");
    await expect(page.getByRole("button", { name: /^Add |^Edit |^Retire |^Remove / })).toHaveCount(0);
    const configs = (await sapi(page, "GET", "academic-configs?limit=100")).json as { items: { id: number; name: string }[] };
    const adoptedId = configs.items.find((c) => c.name === "Adopted setup")!.id;
    const grouped = (await sapi(page, "GET", `academic-configs/${adoptedId}/subject-groups`)).json as { items: { id: number; items: { id: number }[] }[] };
    const removal = `academic-configs/${adoptedId}/subject-groups/${grouped.items[0].id}/items/${grouped.items[0].items[0].id}/retire`;
    expect((await sapi(page, "POST", removal)).status).toBe(403);
    const write = { medium_code: "Z", name: "Z" };
    expect((await sapi(page, "POST", "teaching-mediums", write)).status).toBe(403);
    expect((await sapi(page, "POST", "subjects", { subject_code: "Z", name: "Z" })).status).toBe(403);
    await page.context().clearCookies();

    await login(page, "ist.other");
    for (const [method, path, body] of [
      ["GET", "teaching-mediums", undefined],
      ["GET", "subjects", undefined],
      ["GET", `academic-configs/${configId}/curriculum-offerings`, undefined],
      ["GET", `academic-configs/${configId}/subject-groups`, undefined],
      ["POST", "teaching-mediums", write],
      ["POST", removal, undefined],
    ] as const) {
      expect([403, 404], `${method} ${path}`).toContain((await sapi(page, method, path, body)).status);
    }
    await page.context().clearCookies();

    await login(page, "ist.admin");
    const schools = (await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/schools`)).json as { items: { id: number }[] };
    const beta = schools.items.find((s) => s.id !== alphaId)!;
    await page.goto(`/trusts/${trustId}/schools/${beta.id}/academic-setup`);
    await tab(page, "Subjects");
    await expect(page.getByText("No subject", { exact: true })).toBeVisible();
    await tab(page, "Teaching mediums");
    await expect(page.getByText("No teaching medium", { exact: true })).toBeVisible();
    await expect(page.getByText("Gujarati")).toHaveCount(0);
  });

  test("AC-S05: the screens fit a phone and work by keyboard", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, "ist.principala");
    await page.goto(`/trusts/${trustId}/schools/${alphaId}/academic-setup`);
    for (const section of ["Teaching mediums", "Subjects", "Curriculum"]) {
      await tab(page, section);
      await page.waitForLoadState("networkidle");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), section).toBeLessThanOrEqual(1);
    }
    await tab(page, "Subjects");
    await page.getByRole("button", { name: "Add subject" }).press("Enter");
    await expect(dialog(page).getByLabel("Subject code")).toBeVisible();
    await shot(page, "curriculum-phone");
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
  });
});
