/**
 * TRUST-FE-018 browser acceptance: Trust-Wide Master Configuration & Templates.
 * Runs only inside infrastructure/e2e-environment.ps1 with seed-templates.py. All records are
 * synthetic. School Alpha already holds a different "MATH" subject, so adopting there conflicts.
 */
import { expect, test, type Page } from "@playwright/test";

import { expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustOne = 0;
let schoolBeta = 0;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
async function openTemplates(page: Page) {
  await page.getByRole("link", { name: "Master Templates" }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/templates$/);
  trustOne = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await expect(page.getByRole("tablist", { name: "Master template sections" })).toBeVisible();
}
async function openSchoolTemplates(page: Page) {
  await page.getByRole("link", { name: "Trust Templates" }).first().click();
  await expect(page).toHaveURL(/\/schools\/\d+\/trust-templates$/);
  schoolBeta = Number(/\/schools\/(\d+)\//.exec(page.url())![1]);
}
const dialog = (page: Page) => page.getByRole("dialog");
const openTemplate = async (page: Page, name: string) => {
  await page.getByRole("button", { name: `Open ${name}` }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
};

async function startAdoption(page: Page, code: string) {
  await page.getByRole("button", { name: "Preview adoption of Standard structure" }).click();
  await dialog(page).getByLabel(/^New configuration code/).fill(code);
  await dialog(page).getByRole("button", { name: "Preview adoption" }).click();
  await expect(dialog(page).getByLabel("Adoption preview")).toBeVisible();
}

test.describe("TRUST-FE-018 master templates", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01/02: catalogue, and a product template is read-only", async ({ page }) => {
    await login(page, "tpl.admin");
    await openTemplates(page);
    await expect(page.getByText("No templates", { exact: true })).toBeVisible();
    await page.getByRole("tab", { name: "Product Templates" }).click();
    await expect(page.getByText(/cannot be edited, retired/)).toBeVisible();
    await expect(page.getByText("Product-provided, read-only").first()).toBeVisible();
    // The server offers no way to change a product template, and none is offered here.
    await expect(page.getByRole("button", { name: /^(View|Edit|Retire)/ })).toHaveCount(0);
    await page.getByRole("button", { name: /^Copy / }).first().click();
    await dialog(page).getByLabel("Template code").fill("PRODUCT-COPY");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Template created as a draft/)).toBeVisible();
    await expect(page.getByText("Trust-created").first()).toBeVisible();
    await page.getByRole("button", { name: "Back to templates" }).click();
    await expect(page.getByRole("row", { name: /PRODUCT-COPY/ })).toBeVisible();
    await shot(page, "tpl-product");
  });

  test("AC-03/04/05/06/07: create, edit with structured fields, refused publish, publish, read-only", async ({ page }) => {
    await login(page, "tpl.admin");
    await openTemplates(page);
    await page.getByRole("button", { name: "Create template" }).first().click();
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(dialog(page).getByText("Enter a template code.")).toBeVisible();
    await dialog(page).getByLabel("Template code").fill("STD");
    await dialog(page).getByLabel("Name").fill("Standard structure");
    await dialog(page).getByLabel("Description").fill("Approved standard structure");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Template created as a draft/)).toBeVisible();

    await page.getByRole("button", { name: "Edit version 1" }).click();
    await expect(page.getByRole("textbox", { name: /json/i })).toHaveCount(0);
    await page.getByRole("button", { name: "Add subject", exact: true }).click();
    await page.getByLabel("subject 1 Code").fill("MATH");
    await page.getByLabel("subject 1 Name").fill("Mathematics");
    await page.getByLabel("subject 1 Category").selectOption("CORE");
    // An incomplete second subject: a draft may be saved, but the server reports what is missing.
    await page.getByRole("button", { name: "Add subject", exact: true }).click();
    await page.getByLabel("subject 2 Name").fill("Nameless code");
    await page.getByRole("button", { name: "Save draft" }).click();
    await expect(page.getByText("Draft saved.")).toBeVisible();
    await expect(page.getByText(/does not yet pass the server’s checks/)).toBeVisible();

    await page.getByRole("button", { name: "Publish version" }).click();
    await expect(dialog(page).getByText(/immutable/)).toBeVisible();
    await expect(dialog(page).getByText("version 1")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Publish version" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Close" }).click();
    await expect(page.getByText(/is published and can no longer be changed/)).toHaveCount(0);

    await page.getByRole("button", { name: "Remove subject 2", exact: true }).click();
    await page.getByRole("button", { name: "Add class", exact: true }).click();
    await page.getByLabel("class 1 Code").fill("C1");
    await page.getByLabel("class 1 Name").fill("Class One");
    await page.getByRole("button", { name: "Add class 1 section", exact: true }).click();
    await page.getByLabel("class 1 section 1 Code").fill("A");
    await page.getByLabel("class 1 section 1 Name").fill("Section A");
    await page.getByRole("button", { name: "Save draft" }).click();
    await expect(page.getByText("Draft saved.")).toBeVisible();
    await expect(page.getByText(/does not yet pass/)).toHaveCount(0);
    await shot(page, "tpl-editor");
    await page.getByRole("button", { name: "Publish version" }).click();
    await dialog(page).getByRole("button", { name: "Publish version" }).click();
    await expect(page.getByText(/is published and can no longer be changed/)).toBeVisible();
    await expect(page.getByText(/immutable/).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /Save draft|Publish version/ })).toHaveCount(0);
    await expect(page.getByLabel("subject 1 Code")).toHaveCount(0);
    await expect(page.getByText("Mathematics")).toBeVisible();
  });

  test("AC-08/09: a new draft keeps the published version unchanged", async ({ page }) => {
    await login(page, "tpl.admin");
    await openTemplates(page);
    await openTemplate(page, "Standard structure");
    await page.getByRole("button", { name: "New draft version" }).click();
    await expect(dialog(page).getByText(/published version stays exactly as it is/)).toBeVisible();
    await dialog(page).getByLabel("Version label").fill("Second");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByLabel("subject 1 Code")).toHaveValue("MATH");
    await page.getByRole("button", { name: "Add subject", exact: true }).click();
    await page.getByLabel("subject 2 Code").fill("SCI");
    await page.getByLabel("subject 2 Name").fill("Science");
    await page.getByRole("button", { name: "Save draft" }).click();
    await expect(page.getByText("Draft saved.")).toBeVisible();
    await page.getByRole("button", { name: /^Back to Standard structure/ }).click();
    const versions = page.getByRole("table", { name: "Template versions" });
    await expect(versions.getByRole("row", { name: /Version 1.*Published/ })).toBeVisible();
    await expect(versions.getByRole("row", { name: /Version 2.*Draft/ })).toBeVisible();
    await versions.getByRole("button", { name: "Open version 1" }).click();
    await expect(page.getByText("Science")).toHaveCount(0);
    await expect(page.getByText("Mathematics")).toBeVisible();
    await shot(page, "tpl-versions");
  });

  test("AC-11/12/13/14: School sees only published templates, previews, adopts", async ({ page }) => {
    await login(page, "tpl.principalb");
    await openSchoolTemplates(page);
    await expect(page.getByRole("heading", { name: /Trust templates available to Tpl School Beta/ })).toBeVisible();
    const list = page.getByRole("table", { name: "Published Trust templates" });
    await expect(list.getByRole("row", { name: /Standard structure.*Version 1/ })).toBeVisible();
    // The draft version 2 is never shown to a School.
    await expect(page.getByText("Second")).toHaveCount(0);
    await expect(page.getByText("Science")).toHaveCount(0);
    await expect(page.getByText("Nothing adopted yet")).toBeVisible();

    await startAdoption(page, "STD-BETA");
    await expect(dialog(page).getByText(/Will be created:.*subjects/)).toBeVisible();
    await expect(dialog(page).getByText("No conflicts. This template can be adopted.")).toBeVisible();
    await shot(page, "tpl-preview");
    await dialog(page).getByRole("button", { name: "Adopt template" }).click();
    await expect(page.getByText(/the School owns them afterwards/)).toBeVisible();
    await page.getByRole("button", { name: "Adopt into School" }).click();
    await expect(page.getByText(/Adopted into Tpl School Beta as configuration STD-BETA/)).toBeVisible();
    const history = page.getByRole("table", { name: "Template adoptions" });
    await expect(history.getByRole("row", { name: /Standard structure.*Version 1.*STD-BETA/ })).toBeVisible();
    await shot(page, "tpl-adopted");
  });

  test("AC-15: a conflicting adoption is refused and nothing is overwritten", async ({ page }) => {
    await login(page, "tpl.principala");
    await openSchoolTemplates(page);
    await startAdoption(page, "STD-ALPHA");
    await expect(dialog(page).getByText(/different name or category/)).toBeVisible();
    await expect(dialog(page).getByText(/Nothing will be changed or merged/)).toBeVisible();
    await expect(dialog(page).getByRole("button", { name: "Cannot adopt" })).toBeVisible();
    await shot(page, "tpl-conflict");
    await dialog(page).getByRole("button", { name: "Cannot adopt" }).click();
    await expect(page.getByText(/Adopted into/)).toHaveCount(0);
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByText("Nothing adopted yet")).toBeVisible();
  });

  test("AC-16: publishing a later version leaves the adopted configuration unchanged", async ({ page }) => {
    await login(page, "tpl.admin");
    await openTemplates(page);
    await openTemplate(page, "Standard structure");
    await page.getByRole("button", { name: "Edit version 2" }).click();
    await page.getByRole("button", { name: "Publish version" }).click();
    await dialog(page).getByRole("button", { name: "Publish version" }).click();
    await expect(page.getByText(/Version 2 of Standard structure is published/)).toBeVisible();

    await page.context().clearCookies();
    await login(page, "tpl.principalb");
    await openSchoolTemplates(page);
    await expect(page.getByRole("table", { name: "Published Trust templates" }).getByRole("row", { name: /Standard structure.*Version 2/ })).toBeVisible();
    const history = page.getByRole("table", { name: "Template adoptions" });
    await expect(history.getByRole("row", { name: /STD-BETA/ })).toContainText("Version 1");
    await expect(history.getByRole("row", { name: /STD-BETA/ })).not.toContainText("Version 2");
    await expect(history.getByRole("row")).toHaveCount(2); // header and the single adoption
  });

  test("AC-17: retiring the template keeps what a School adopted", async ({ page }) => {
    await login(page, "tpl.admin");
    await openTemplates(page);
    await openTemplate(page, "Standard structure");
    await page.getByRole("button", { name: "Retire template" }).click();
    await expect(dialog(page).getByText(/not changed or removed/)).toBeVisible();
    await dialog(page).getByLabel("Reason").fill("Superseded by a new structure");
    await dialog(page).getByRole("button", { name: "Retire template" }).click();
    await expect(page.getByText(/Template retired/)).toBeVisible();
    await expect(page.getByText(/This template is retired/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Retire template|Edit details|New draft version/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Back to templates" }).click();
    await page.getByLabel("Status").selectOption("RETIRED");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page.getByRole("row", { name: /Standard structure/ }).getByText("Retired").first()).toBeVisible();
    await page.getByRole("tab", { name: "School Adoptions" }).click();
    await expect(page.getByRole("row", { name: /STD-BETA/ })).toBeVisible();

    await page.context().clearCookies();
    await login(page, "tpl.principalb");
    await openSchoolTemplates(page);
    await expect(page.getByText("No published templates")).toBeVisible();
    await expect(page.getByRole("table", { name: "Template adoptions" }).getByRole("row", { name: /STD-BETA/ })).toBeVisible();
  });

  test("AC-19: view-only users see information without management actions", async ({ page }) => {
    await login(page, "tpl.viewer");
    await openTemplates(page);
    await expect(page.getByText(/Changing them needs the template management permission/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Create template" })).toHaveCount(0);
    await page.getByLabel("Status").selectOption("RETIRED");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await openTemplate(page, "Standard structure");
    await expect(page.getByRole("button", { name: /Retire template|Edit details|New draft version/ })).toHaveCount(0);

    await page.context().clearCookies();
    await login(page, "tpl.readerb");
    await openSchoolTemplates(page);
    await expect(page.getByText(/Adopting one needs the academic management permission/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Preview adoption/ })).toHaveCount(0);
  });

  test("AC-18: a School user cannot reach Trust templates, another Trust sees nothing, no cross-School access", async ({ page, browser }) => {
    await login(page, "tpl.principalb");
    await expect(page.getByRole("link", { name: "Master Templates" })).toHaveCount(0);
    await page.goto(`/trusts/${trustOne}/templates`);
    await expect(page.getByRole("tablist", { name: "Master template sections" })).toHaveCount(0);
    await expect(page.getByText("Standard structure", { exact: true })).toHaveCount(0);
    // Another School's adoption surface is refused by the server.
    const status = await page.evaluate(async ([org, school]) => {
      const r = await fetch(`/api/v1/organizations/${org}/schools/${school}/trust-templates`, { credentials: "include" });
      return r.status;
    }, [trustOne, schoolBeta - 1]);
    expect([403, 404]).toContain(status);

    const other = await (await browser.newContext()).newPage();
    await login(other, "tpl.other");
    await other.goto(`/trusts/${trustOne}/templates`);
    await expect(other.getByRole("tablist", { name: "Master template sections" })).toHaveCount(0);
    await expect(other.getByText("Standard structure", { exact: true })).toHaveCount(0);
    await other.context().close();
  });

  test("AC-20: switching workspace leaves no template data behind", async ({ page }) => {
    await login(page, "tpl.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Trust-wide/ }).click();
    await openTemplates(page);
    await page.getByLabel("Status").selectOption("RETIRED");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page.getByText("Standard structure", { exact: true })).toBeVisible();
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Tpl School Alpha — Tpl Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByRole("tablist", { name: "Master template sections" })).toHaveCount(0);
    await expect(page.getByText("Standard structure", { exact: true })).toHaveCount(0);
  });

  test("AC-21: usable on mobile and tablet, keyboard operable", async ({ page }) => {
    await login(page, "tpl.admin");
    await openTemplates(page);
    await page.getByLabel("Status").selectOption("RETIRED");
    await page.getByRole("button", { name: "Apply filters" }).click();
    for (const [w, h, name] of [[390, 844, "tpl-mobile"], [768, 1024, "tpl-tablet"]] as const) {
      await page.setViewportSize({ width: w, height: h });
      await expect(page.getByText("Standard structure", { exact: true })).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(1);
      await shot(page, name);
    }
    await page.setViewportSize({ width: 1280, height: 860 });
    await page.getByRole("tab", { name: "Trust Templates" }).focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Product Templates" })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "School Adoptions" })).toHaveAttribute("aria-selected", "true");
  });

  test("SCHOOL_SNAPSHOT: a Trust template from a School configuration, source unchanged", async ({ page }) => {
    await login(page, "tpl.admin");
    await openTemplates(page);
    await page.getByRole("button", { name: "Create template" }).first().click();
    await dialog(page).getByLabel("Start from").selectOption("SCHOOL_SNAPSHOT");
    await expect(dialog(page).getByText(/codes only: no people, campuses or transactions/)).toBeVisible();
    await dialog(page).getByLabel("Template code").fill("SNAP-1");
    await dialog(page).getByLabel("Name").fill("Snapshot of Beta");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(dialog(page).getByText("Choose the School.")).toBeVisible();
    // A School without a configuration says so instead of offering an empty choice.
    await dialog(page).getByLabel("School", { exact: true }).selectOption({ label: "Tpl School Alpha" });
    await expect(dialog(page).getByText(/has no academic configuration to copy/)).toBeVisible();
    await dialog(page).getByLabel("School", { exact: true }).selectOption({ label: "Tpl School Beta" });
    await dialog(page).getByLabel("School configuration").selectOption({ label: "Beta school structure (BETA-CFG, version 1, Active)" });
    await shot(page, "tpl-snapshot-dialog");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Template created as a draft/)).toBeVisible();
    await page.getByRole("button", { name: "Edit version 1" }).click();
    // A draft opens in the editor: the snapshot's codes are in its fields (exactly what the server stored).
    await expect(page.getByRole("button", { name: "Save draft" })).toBeVisible();
    await expect(page.getByLabel("class 1 Code")).toHaveValue("SNAP-C1");
    await expect(page.getByLabel("class 1 Name")).toHaveValue("Snapshot Class One");
    await expect(page.getByLabel("level 1 Code")).toHaveValue("PRIMARY");
    await expect(page.getByText(/Origin: School snapshot/i)).toBeVisible();
    await shot(page, "tpl-snapshot-version");
    // The School's own configuration is untouched by the snapshot.
    const source = await page.evaluate(async ([org, school]) => {
      const r = await fetch(`/api/v1/organizations/${org}/schools/${school}/academic-configs`, { credentials: "include" });
      const body = await r.json();
      return body.items.map((c: { config_code: string; version_number: number; status: string }) => `${c.config_code}:${c.version_number}:${c.status}`);
    }, [trustOne, schoolBeta]);
    expect(source).toContain("BETA-CFG:1:ACTIVE");
    expect(source).toHaveLength(2); // BETA-CFG and the earlier adoption; the snapshot added nothing
  });
});
