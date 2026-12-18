/**
 * TRUST-FE-019 browser acceptance: Trust Branding & Official Institutional Identity.
 * Runs only inside infrastructure/e2e-environment.ps1 with seed-branding.py. All records are synthetic.
 * School Alpha has no branding of its own (inherits the Trust's); School Beta has its own (takes precedence).
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;

// A real 2x2 PNG, and a text file that only claims to be a PNG.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFklEQVR4nGP8z8Dwn4EIwESMolGF9FUIAB3sAhHjR9lZAAAAAElFTkSuQmCC",
  "base64",
);

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
async function openBranding(page: Page) {
  await page.getByRole("link", { name: "Institutional Branding" }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/branding$/);
  trustId = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await expect(page.getByRole("tablist", { name: "Institutional branding sections" })).toBeVisible();
}
const dialog = (page: Page) => page.getByRole("dialog");
const tab = (page: Page, name: string) => page.getByRole("tab", { name }).click();
const row = (page: Page, text: string | RegExp) => page.getByRole("row", { name: text });

test.describe("TRUST-FE-019 institutional branding", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01/02/03/05: empty state, validation, create a draft, activate it", async ({ page }) => {
    await login(page, "br.admin");
    await openBranding(page);
    await expect(page.getByText("No branding is in effect")).toBeVisible();
    // The Trust's own name still appears as legal identity, apart from branding.
    await expect(page.getByText(/Brand Trust One \(/).first()).toBeVisible();
    await page.getByRole("button", { name: "Create branding" }).first().click();
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(dialog(page).getByText("Enter the display name.")).toBeVisible();
    await expect(dialog(page).getByText("Give the reason for this version.")).toBeVisible();
    await dialog(page).getByLabel("Display name", { exact: true }).fill("Brand Synthetic Trust");
    await dialog(page).getByLabel(/^Primary colour/).fill("blue");
    await dialog(page).getByLabel("Reason for this version").fill("Initial branding");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(dialog(page).getByText(/#RRGGBB, for example/)).toBeVisible();
    await dialog(page).getByLabel(/^Primary colour/).fill("#102C59");
    await dialog(page).getByLabel("Tagline").fill("Learning for everyone");
    await dialog(page).getByLabel(/^Website/).fill("not a web address");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(dialog(page).getByText(/starting with http/)).toBeVisible();
    await dialog(page).getByLabel(/^Website/).fill("https://trust.example");
    await dialog(page).getByLabel("Effective from").fill("2026-01-01");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Draft version 1 created/)).toBeVisible();

    // Nothing applies before activation.
    await expect(page.getByText("No branding is in effect")).toBeVisible();
    await tab(page, "Branding History");
    await expect(within(row(page, /Brand Synthetic Trust/)).getByText("Draft")).toBeVisible();
    await page.getByRole("button", { name: "Edit version 1" }).click();
    await dialog(page).getByLabel("Tagline").fill("Learning for all");
    await dialog(page).getByRole("button", { name: "Save draft" }).click();
    await expect(page.getByText(/Draft version 1 saved/)).toBeVisible();
    await page.getByRole("button", { name: "Activate version 1" }).click();
    await expect(dialog(page).getByText(/never edited afterwards/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/Version 1 activated/)).toBeVisible();
    await expect(within(row(page, /Brand Synthetic Trust/)).getByText("In effect")).toBeVisible();
    await expect(page.getByRole("button", { name: /Edit version 1|Retire version 1|Delete/ })).toHaveCount(0);

    await tab(page, "Current Branding");
    const preview = page.getByLabel("Official presentation preview");
    await expect(preview.getByText("Brand Synthetic Trust")).toBeVisible();
    await expect(preview.getByText("Learning for all")).toBeVisible();
    await expect(preview.getByText("#102C59")).toBeVisible();
    await expect(page.getByText(/does not change the VEENAKSHARA/)).toBeVisible();
    // The legal name is not replaced by the display name.
    await expect(page.getByText(/Brand Trust One \(/).first()).toBeVisible();
    // The inactive override and mandatory branding are not offered anywhere.
    await expect(page.getByText(/override|mandatory/i)).toHaveCount(0);
    await shot(page, "brand-current");
  });

  test("AC-06/07: refuses unsupported and invalid logos, accepts a PNG", async ({ page }) => {
    await login(page, "br.admin");
    await openBranding(page);
    await tab(page, "Logo and Presentation Identity");
    await expect(page.getByText(/Accepted: PNG or JPEG. Largest file: 5 MB/)).toBeVisible();
    await page.getByLabel("Reason for this logo").fill("First logo");
    await page.getByLabel("Logo file").setInputFiles({ name: "logo.gif", mimeType: "image/gif", buffer: Buffer.from("GIF89a") });
    await page.getByRole("button", { name: "Upload logo" }).click();
    await expect(page.getByText("This file is not a PNG or JPEG image.")).toBeVisible();
    // Claims to be a PNG but is not: the server checks the content and refuses it.
    await page.getByLabel("Logo file").setInputFiles({ name: "fake.png", mimeType: "image/png", buffer: Buffer.from("this is only text") });
    await page.getByRole("button", { name: "Upload logo" }).click();
    await expect(page.getByRole("alert")).toBeVisible();
    await expect(page.getByText("Logo version 1")).toHaveCount(0);

    await page.getByLabel("Logo file").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: PNG });
    await page.getByRole("button", { name: "Upload logo" }).click();
    await expect(page.getByText(/Logo version 1 uploaded/)).toBeVisible();
    await expect(row(page, /Logo version 1/)).toBeVisible();
    await expect(within(row(page, /Logo version 1/)).getByText("Not used")).toBeVisible();
    // Uploading alone changes nothing that applies.
    await expect(page.getByText(/No logo is in effect/)).toBeVisible();
    await page.getByRole("button", { name: "Preview logo version 1" }).click();
    await expect(dialog(page).getByRole("img", { name: "Logo version 1" })).toBeVisible();
    await dialog(page).getByRole("button", { name: "Close" }).first().click();
    await shot(page, "brand-logo-uploaded");
  });

  test("AC-04/08/09: replace branding with a logo; history is kept and read-only", async ({ page }) => {
    await login(page, "br.admin");
    await openBranding(page);
    await tab(page, "Branding History");
    await page.getByRole("button", { name: "New version from version 1" }).click();
    await expect(dialog(page).getByLabel("Display name", { exact: true })).toHaveValue("Brand Synthetic Trust");
    await dialog(page).getByLabel("Display name", { exact: true }).fill("Brand Synthetic Trust Renewed");
    await dialog(page).getByLabel(/^Logo/).selectOption({ index: 1 });
    await dialog(page).getByLabel("Reason for this version").fill("Renewed identity with logo");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Draft version 2 created/)).toBeVisible();
    // Activating from the same start overlaps the earlier version: refused unless it is replaced.
    await page.getByRole("button", { name: "Activate version 2" }).click();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByLabel(/End the earlier active version/).check();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/Version 2 activated/)).toBeVisible();
    await expect(within(row(page, /Renewed/)).getByText("In effect")).toBeVisible();
    await expect(within(row(page, /Brand Synthetic Trust Renewed/).first()).getByText("In effect")).toBeVisible();
    await expect(within(row(page, /^Version 1/)).getByText("Superseded")).toBeVisible();
    // The earlier version is a read-only record.
    await page.getByRole("button", { name: "View version 1" }).click();
    await expect(dialog(page).getByText("Read-only record.")).toBeVisible();
    await expect(dialog(page).getByLabel("Display name", { exact: true })).toHaveCount(0);
    await dialog(page).getByRole("button", { name: "Close" }).first().click();
    await expect(page.getByRole("button", { name: /Edit version [12]|Retire version [12]/ })).toHaveCount(0);

    await tab(page, "Current Branding");
    await expect(page.getByLabel("Official presentation preview").getByRole("img", { name: /logo/ })).toBeVisible();
    await tab(page, "Logo and Presentation Identity");
    await expect(within(row(page, /Logo version 1/)).getByText("In a branding version")).toBeVisible();
    await shot(page, "brand-history");
  });

  test("AC-10: a future-dated version is scheduled, not applied, and can be retired", async ({ page }) => {
    await login(page, "br.admin");
    await openBranding(page);
    await tab(page, "Branding History");
    await page.getByRole("button", { name: "New version from version 2" }).click();
    await dialog(page).getByLabel("Display name", { exact: true }).fill("Brand Synthetic Trust Future");
    await dialog(page).getByLabel("Effective from").fill("2030-04-01");
    await dialog(page).getByLabel("Reason for this version").fill("Planned rename");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Draft version 3 created/)).toBeVisible();
    await page.getByRole("button", { name: "Activate version 3" }).click();
    // Version 2 has no end date, so the later version must say it replaces it from its own start.
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByLabel(/End the earlier active version/).check();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/Version 3 activated/)).toBeVisible();
    await expect(within(row(page, /Future/)).getByText("Scheduled")).toBeVisible();
    await expect(within(row(page, /Renewed/).first()).getByText("In effect")).toBeVisible();
    await tab(page, "Current Branding");
    await expect(page.getByLabel("Official presentation preview").getByText("Brand Synthetic Trust Renewed")).toBeVisible();
    await expect(page.getByLabel("Official presentation preview").getByText("Brand Synthetic Trust Future")).toHaveCount(0);
    await expect(page.getByText("Scheduled branding")).toBeVisible();
    await tab(page, "Branding History");
    await page.getByRole("button", { name: "Retire version 3" }).click();
    await dialog(page).getByRole("button", { name: "Retire" }).click();
    await expect(page.getByText(/Version 3 retired/)).toBeVisible();
    await expect(within(row(page, /Future/)).getByText("Retired")).toBeVisible();
  });

  test("AC-11/12/13: School fallback and precedence; legal identity unchanged", async ({ page }) => {
    await login(page, "br.admin");
    await openBranding(page);
    await tab(page, "Logo and Presentation Identity");
    await page.getByLabel("School", { exact: true }).selectOption({ label: "Brand School Alpha" });
    const region = page.getByLabel("School branding resolution");
    await expect(region.getByText("Trust fallback").first()).toBeVisible();
    await expect(region.getByText("#102C59")).toBeVisible();
    await expect(region.getByRole("img", { name: /Logo that applies/ })).toBeVisible();
    await expect(region.getByText("Brand School Alpha (Legal Name)")).toBeVisible();
    await expect(region.getByText("br-a@school.example")).toBeVisible();
    await expect(region.getByText("Brand Trust One")).toHaveCount(0);
    await shot(page, "brand-school-fallback");

    await page.getByLabel("School", { exact: true }).selectOption({ label: "Brand School Beta" });
    await expect(region.getByText("#AA3300")).toBeVisible();
    await expect(region.getByText("School’s own").first()).toBeVisible();
    await expect(region.getByText("Beta's own tagline")).toBeVisible();
    await expect(region.getByText("Brand School Beta (Legal Name)")).toBeVisible();
    await expect(region.getByText("#102C59")).toHaveCount(0);
    await shot(page, "brand-school-precedence");
  });

  test("AC-15: a view-only user sees the branding but no management actions", async ({ page }) => {
    await login(page, "br.viewer");
    await openBranding(page);
    await expect(page.getByText(/needs the Trust branding management permission/)).toBeVisible();
    await expect(page.getByLabel("Official presentation preview")).toBeVisible();
    await expect(page.getByRole("button", { name: /Create branding|New branding version/ })).toHaveCount(0);
    await tab(page, "Logo and Presentation Identity");
    await expect(page.getByLabel("Logo file")).toHaveCount(0);
    await tab(page, "Branding History");
    await expect(page.getByRole("button", { name: "View version 2" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Edit|Activate|Retire|New version/ })).toHaveCount(0);
    const refused = await apiFromPage(page, "POST", `/api/v1/organizations/${trustId}/trust-branding`, {
      display_name: "Nope", effective_from: "2026-01-01", change_reason: "x",
    });
    expect(refused.status).toBe(403);
  });

  test("AC-16: School users and another Trust get no access and no information", async ({ page }) => {
    for (const who of ["br.principala", "br.schoolbrand"]) {
      await login(page, who);
      await expect(page.getByRole("link", { name: "Institutional Branding" })).toHaveCount(0);
      const read = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/trust-branding`);
      expect(read.status).toBe(403);
      expect(JSON.stringify(read.json)).not.toContain("Brand Synthetic Trust");
      const write = await apiFromPage(page, "POST", `/api/v1/organizations/${trustId}/trust-branding`, {
        display_name: "Nope", effective_from: "2026-01-01", change_reason: "x",
      });
      expect(write.status).toBe(403);
      await page.goto(`/trusts/${trustId}/branding`);
      await expect(page.getByLabel("Official presentation preview")).toHaveCount(0);
      await expect(page.getByText("Brand Synthetic Trust")).toHaveCount(0);
      await page.context().clearCookies();
    }
    await login(page, "br.other");
    for (const path of ["trust-branding", "trust-branding/identity", "trust-branding/logo/versions", "trust-branding/logo"]) {
      const r = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/${path}`);
      expect([403, 404]).toContain(r.status);
      expect(JSON.stringify(r.json)).not.toContain("Brand Synthetic Trust");
    }
    const mine = await apiFromPage(page, "POST", `/api/v1/organizations/${trustId}/trust-branding`, {
      display_name: "Nope", effective_from: "2026-01-01", change_reason: "x",
    });
    expect([403, 404]).toContain(mine.status);
  });

  test("AC-17: a School workspace of the same person shows none of the Trust's branding", async ({ page }) => {
    await login(page, "br.choice");
    const picker = page.getByTestId("workspace-picker");
    await picker.getByRole("button", { name: /Work in Brand Trust One \(Trust-wide\)/ }).click();
    await openBranding(page);
    await expect(page.getByLabel("Official presentation preview").getByText("Brand Synthetic Trust Renewed")).toBeVisible();
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    await switcher.selectOption({ label: "Brand School Alpha — Brand Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByRole("link", { name: "Institutional Branding" })).toHaveCount(0);
    await expect(page.getByText("Brand Synthetic Trust Renewed")).toHaveCount(0);
    const read = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/trust-branding/identity`);
    expect([400, 403]).toContain(read.status);
    await page.goto(`/trusts/${trustId}/branding`);
    await expect(page.getByLabel("Official presentation preview")).toHaveCount(0);
  });

  test("AC-18: usable on a phone, with keyboard-operable tabs", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await login(page, "br.admin");
    await openBranding(page);
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(await overflow()).toBeLessThanOrEqual(1);
    await page.getByRole("tab", { name: "Current Branding" }).focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Logo and Presentation Identity", selected: true })).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Branding History", selected: true })).toBeVisible();
    await expect(page.getByRole("table", { name: "Branding versions" })).toBeVisible();
    expect(await overflow()).toBeLessThanOrEqual(1);
    await shot(page, "brand-mobile-history");
    await page.getByRole("tab", { name: "Logo and Presentation Identity" }).click();
    expect(await overflow()).toBeLessThanOrEqual(1);
    await shot(page, "brand-mobile-logo");
  });
});

function within(locator: ReturnType<Page["getByRole"]>) {
  return locator;
}
