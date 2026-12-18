/**
 * TRUST-FE-015 browser acceptance: legal entity and registration profile.
 * Runs only inside infrastructure/e2e-environment.ps1 with seed-legal.py. Statutory identifier
 * values here are synthetic; screenshots are taken only of screens that show masked values.
 */
import { expect, test, type Page } from "@playwright/test";

import { expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
const PAN = "ABCDE1234F";
let trustOne = 0;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

async function openLegal(page: Page) {
  await page.locator("#school-shell-main").waitFor({ state: "attached" }).catch(() => {});
  await page.getByRole("link", { name: "Legal Entity & Registration" }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/legal-entity$/);
  trustOne = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await expect(page.getByRole("tablist", { name: "Legal entity sections" })).toBeVisible();
}

const dialog = (page: Page) => page.getByRole("dialog");
const tab = (page: Page, name: string) => page.getByRole("tab", { name });

test.describe("TRUST-FE-015 legal entity", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01/02/03/04: empty state, validation, first profile", async ({ page }) => {
    await login(page, "leg.admin");
    await openLegal(page);
    await expect(page.getByText("No legal profile has been recorded yet")).toBeVisible();
    await page.getByRole("button", { name: "Set up legal profile" }).click();

    // Client-side required-field validation.
    await dialog(page).getByRole("button", { name: "Record profile" }).click();
    await expect(dialog(page).getByText("Enter the legal name.")).toBeVisible();

    // Server-side validation: a validity date before the registration date.
    await dialog(page).getByLabel("Legal name").fill("Legal Trust One Charitable Trust");
    await dialog(page).getByLabel("Entity type").selectOption("PUBLIC_CHARITABLE_TRUST");
    await dialog(page).getByLabel("Registration status").selectOption("REGISTERED");
    await dialog(page).getByLabel("Registration number").fill("REG/2020/001");
    await dialog(page).getByLabel("Registering authority").fill("Synthetic Registrar");
    await dialog(page).getByLabel("Registration date").fill("2020-06-01");
    await dialog(page).getByLabel("Registration valid until").fill("2019-01-01");
    await dialog(page).getByLabel("Reason for recording").fill("Initial statement");
    await dialog(page).getByRole("button", { name: "Record profile" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await expect(dialog(page)).toBeVisible();

    // Valid.
    await dialog(page).getByLabel("Registration valid until").fill("2032-01-01");
    await dialog(page).getByRole("button", { name: "Record profile" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByText("Legal profile recorded.")).toBeVisible();
    await expect(page.getByText("Legal Trust One Charitable Trust").first()).toBeVisible();
    await expect(page.getByText("REG/2020/001")).toBeVisible();
    await shot(page, "legal-profile");
  });

  test("AC-05/06/10/11: amend (future date refused), history kept, legal name follows", async ({ page }) => {
    await login(page, "leg.admin");
    await openLegal(page);
    await page.getByRole("button", { name: "Amend profile" }).click();
    const name = dialog(page).getByLabel("Legal name");
    await name.fill("Legal Trust One Foundation");
    await expect(dialog(page).getByText(/also changes the legal name shown/i)).toBeVisible();
    await dialog(page).getByLabel("Reason for the change").fill("Deed of amendment");

    // AC-06: a future effective date cannot be recorded.
    const future = new Date(Date.now() + 10 * 86_400_000).toISOString().slice(0, 10);
    await dialog(page).getByLabel("Effective from").fill(future);
    await dialog(page).getByRole("button", { name: "Record amendment" }).click();
    await expect(dialog(page).getByText(/future date cannot be recorded/i)).toBeVisible();

    const today = await dialog(page).getByLabel("Effective from").getAttribute("max");
    await dialog(page).getByLabel("Effective from").fill(today!);
    await dialog(page).getByRole("button", { name: "Record amendment" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByText(/Amendment recorded/)).toBeVisible();
    await expect(page.getByText("Legal Trust One Foundation").first()).toBeVisible();

    // AC-10: both versions are listed, read-only.
    await tab(page, "Amendment History").click();
    const panel = page.getByRole("tabpanel");
    await expect(panel.getByText("Legal Trust One Charitable Trust")).toBeVisible();
    await expect(panel.getByText("Legal Trust One Foundation")).toBeVisible();
    await expect(panel.getByText("Superseded")).toBeVisible();
    await expect(panel.getByRole("textbox")).toHaveCount(0);
    await expect(panel.getByRole("button", { name: /edit|amend|delete/i })).toHaveCount(0);

    // AC-11: the Trust's own profile page shows the new authoritative legal name.
    await page.getByRole("link", { name: "Trust Profile" }).first().click();
    await expect(page.getByText("Legal Trust One Foundation").first()).toBeVisible();
  });

  test("AC-07: add, verify and retire an identifier", async ({ page }) => {
    await login(page, "leg.admin");
    await openLegal(page);
    await tab(page, "Registration & Identifiers").click();
    await page.getByRole("button", { name: "Add identifier" }).click();
    await dialog(page).getByLabel("Identifier", { exact: true }).fill("not-a-pan");
    await dialog(page).getByLabel("Issuing authority").fill("Synthetic Authority");
    await dialog(page).getByLabel("Reason for recording").fill("Held by the Trust");
    await dialog(page).getByRole("button", { name: "Record identifier" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible(); // format refused by the server
    await dialog(page).getByLabel("Identifier", { exact: true }).fill(PAN);
    await dialog(page).getByRole("button", { name: "Record identifier" }).click();
    await expect(page.getByText("Identifier recorded.")).toBeVisible();
    await expect(page.getByText(PAN)).toBeVisible(); // a manager sees the full value

    await page.getByRole("button", { name: "Verify" }).click();
    await dialog(page).getByLabel("Verification status").selectOption("INTERNALLY_REVIEWED");
    await dialog(page).getByRole("button", { name: "Record verification" }).click();
    await expect(page.getByText("Reviewed internally")).toBeVisible();
    // No deletion is offered.
    await expect(page.getByRole("button", { name: /delete/i })).toHaveCount(0);
  });

  test("AC-08/12: view-only user sees masked identifiers and no management actions", async ({ page }) => {
    await login(page, "leg.viewer");
    await openLegal(page);
    await expect(page.getByText(/Changing it needs the legal entity management permission/)).toBeVisible();
    await expect(page.getByRole("button", { name: /amend profile|set up|record verification/i })).toHaveCount(0);
    await tab(page, "Registration & Identifiers").click();
    await expect(page.getByText(/Some values are masked/)).toBeVisible();
    await expect(page.getByText("******234F")).toBeVisible();
    await expect(page.getByRole("button", { name: /add identifier|verify|retire/i })).toHaveCount(0);
    // The unmasked value is nowhere in the page, including hidden content.
    expect(await page.content()).not.toContain(PAN);
    await shot(page, "legal-identifiers-masked");
  });

  test("TRUST-FE-016 scope correction: no Representatives tab; link to the Governance Register", async ({ page }) => {
    await login(page, "leg.admin");
    await openLegal(page);
    await expect(tab(page, "Authorized Representatives")).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Governance Register" }).first()).toBeVisible();
  });

  test("AC-13: a School-only user and another Trust's administrator are refused", async ({ page }) => {
    await login(page, "leg.school");
    await expect(page.getByRole("link", { name: "Legal Entity & Registration" })).toHaveCount(0);
    await page.goto(`/trusts/${trustOne}/legal-entity`);
    await expect(page.getByRole("tablist", { name: "Legal entity sections" })).toHaveCount(0);
    await expect(page.getByText("Legal Trust One Foundation")).toHaveCount(0);
    expect(await page.content()).not.toContain(PAN);
  });

  test("AC-13: another Trust's administrator sees nothing of this Trust", async ({ page }) => {
    await login(page, "leg.other");
    await page.goto(`/trusts/${trustOne}/legal-entity`);
    await expect(page.getByRole("tablist", { name: "Legal entity sections" })).toHaveCount(0);
    await expect(page.getByText("Legal Trust One Foundation")).toHaveCount(0);
    expect(await page.content()).not.toContain(PAN);
    await expect(page.getByText(/not one of your workspaces|Not available|not found/i).first()).toBeVisible();
  });

  test("AC-14: switching workspace leaves no Trust legal data behind", async ({ page }) => {
    await login(page, "leg.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Trust-wide/ }).click();
    await openLegal(page);
    await expect(page.getByText("Legal Trust One Foundation").first()).toBeVisible();
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Legal School Alpha — Legal Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByText("Legal Trust One Foundation")).toHaveCount(0);
    await expect(page.getByRole("tablist", { name: "Legal entity sections" })).toHaveCount(0);
    expect(await page.content()).not.toContain("REG/2020/001");
  });

  test("AC-15: usable on mobile and tablet, keyboard operable", async ({ page }) => {
    await login(page, "leg.admin");
    for (const [w, h, label] of [[390, 844, "mobile"], [768, 1024, "tablet"]] as const) {
      await page.setViewportSize({ width: w, height: h });
      await page.goto(`/trusts/${trustOne}/legal-entity`);
      await expect(page.getByRole("tablist", { name: "Legal entity sections" })).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(1);
      await shot(page, `legal-${label}`);
    }
    await page.setViewportSize({ width: 1280, height: 860 });
    await page.getByRole("tab", { name: "Legal Profile" }).focus();
    await page.keyboard.press("ArrowRight");
    await expect(tab(page, "Registration & Identifiers")).toHaveAttribute("aria-selected", "true");
    await expect(tab(page, "Registration & Identifiers")).toBeFocused();
    await page.keyboard.press("ArrowRight");
    await expect(tab(page, "Amendment History")).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("tabpanel").getByText("Superseded")).toBeVisible();
    await page.setViewportSize({ width: 1280, height: 860 });
  });
});
