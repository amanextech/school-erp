/**
 * TRUST-ACCEPTANCE-001: consolidated Trust Foundation journey. Runs only inside
 * infrastructure/e2e-environment.ps1 with seed-acceptance.py. Synthetic data only. It does not repeat the
 * per-activity CRUD journeys; it checks that the features work together inside one shell and one permission model.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn, signOut } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustId = 0;

const FEATURE_LINKS = [
  "Legal Entity & Registration",
  "Governance Register",
  "Documents & Compliance",
  "Master Templates",
  "Institutional Branding",
];
const FEATURE_APIS = [
  "legal-entity",
  "governance-register/bodies",
  "trust-documents",
  "trust-templates",
  "trust-branding",
];
const MANAGE_BUTTONS = /^(Set up legal profile|Add governing body|Add document|Create template|Create branding|New branding version)$/;

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
const dialog = (page: Page) => page.getByRole("dialog");
async function go(page: Page, link: string, url: RegExp) {
  await page.getByRole("link", { name: link, exact: true }).first().click();
  await expect(page).toHaveURL(url);
  trustId = Number(/\/trusts\/(\d+)/.exec(page.url())![1]);
}
async function noFeatureLinks(page: Page) {
  for (const l of FEATURE_LINKS) await expect(page.getByRole("link", { name: l, exact: true })).toHaveCount(0);
}

test.describe("TRUST-ACCEPTANCE-001 consolidated Trust Foundation", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-02/03/04/05/07: one administrator journey across every Trust feature", async ({ page }) => {
    await login(page, "acc.admin");
    await expect(page.getByTestId("trustee-shell")).toBeVisible();
    await expect(page.getByTestId("workspace-identity")).toContainText("Accept Trust One");
    await expect(page.getByTestId("workspace-switcher")).toHaveCount(0);
    await shot(page, "acc-overview");

    await go(page, "Trust Profile", /\/trusts\/\d+$/);
    await expect(page.getByText("Accept Trust One").first()).toBeVisible();
    await go(page, "Staff & Invitations", /\/trusts\/\d+\/staff$/);
    await go(page, "Roles", /\/trusts\/\d+\/roles$/);
    await expect(page.getByTestId("trustee-shell")).toBeVisible();

    // Legal entity: the registered name is its own record.
    await go(page, "Legal Entity & Registration", /\/legal-entity$/);
    await page.getByRole("button", { name: "Set up legal profile" }).click();
    await dialog(page).getByLabel("Legal name").fill("Accept Legal Trust Name");
    await dialog(page).getByLabel("Entity type").selectOption("PUBLIC_CHARITABLE_TRUST");
    await dialog(page).getByLabel("Registration status").selectOption("REGISTERED");
    await dialog(page).getByLabel("Registration number").fill("REG/2020/777");
    await dialog(page).getByLabel("Registering authority").fill("Synthetic Registrar");
    await dialog(page).getByLabel("Registration date").fill("2020-06-01");
    await dialog(page).getByLabel("Reason for recording").fill("Acceptance fixture");
    await dialog(page).getByRole("button", { name: "Record profile" }).click();
    await expect(page.getByText("Legal profile recorded.")).toBeVisible();

    // Governance: a member without an application account; the account lists do not gain a person.
    await go(page, "Governance Register", /\/governance-register$/);
    await page.getByRole("button", { name: "Add governing body" }).first().click();
    await dialog(page).getByLabel("Code").fill("BOT");
    await dialog(page).getByLabel("Name").fill("Board of Trustees");
    await dialog(page).getByLabel("Type").selectOption("BOARD_OF_TRUSTEES");
    await dialog(page).getByRole("button", { name: "Create body" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await page.getByRole("tab", { name: "Governance Members" }).click();
    await page.getByRole("button", { name: "Add member" }).click();
    await dialog(page).getByLabel("Full name").fill("Alice Registerperson");
    await dialog(page).getByRole("button", { name: "Record member" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByText("Member recorded. No application access was created.")).toBeVisible();
    await go(page, "Staff & Invitations", /\/staff$/);
    await expect(page.getByText("Alice Registerperson")).toHaveCount(0);
    await go(page, "Roles", /\/roles$/);
    await expect(page.getByText("Alice Registerperson")).toHaveCount(0);

    // Documents reference the governing body of this Trust.
    await go(page, "Documents & Compliance", /\/documents$/);
    await page.getByRole("button", { name: "Add document" }).first().click();
    await dialog(page).getByLabel("Title").fill("Registration certificate");
    await dialog(page).getByRole("button", { name: "Record document" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await page.getByRole("button", { name: "View Registration certificate" }).click();
    await page.getByRole("button", { name: "Link a record" }).click();
    await dialog(page).getByLabel("Record type").selectOption("GOVERNING_BODY");
    await dialog(page).getByLabel("Record", { exact: true }).selectOption({ label: "Board of Trustees" });
    await dialog(page).getByRole("button", { name: "Link record" }).click();
    await expect(page.getByText("Related record linked.")).toBeVisible();

    // Templates: the catalogue loads inside the same shell (publish and adoption were verified in TRUST-FE-018).
    await go(page, "Master Templates", /\/templates$/);
    await expect(page.getByRole("tablist", { name: "Master template sections" })).toBeVisible();

    // Branding: display identity is separate from the legal name; a School keeps its own legal identity.
    await go(page, "Institutional Branding", /\/branding$/);
    await page.getByRole("button", { name: "Create branding" }).first().click();
    await dialog(page).getByLabel("Display name", { exact: true }).fill("Accept Brand");
    await dialog(page).getByLabel(/^Primary colour/).fill("#102C59");
    await dialog(page).getByLabel("Effective from").fill("2026-01-01");
    await dialog(page).getByLabel("Reason for this version").fill("Acceptance fixture");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Draft version 1 created/)).toBeVisible();
    await page.getByRole("tab", { name: "Branding History" }).click();
    await page.getByRole("button", { name: "Activate version 1" }).click();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/Version 1 activated/)).toBeVisible();
    await page.getByRole("tab", { name: "Current Branding" }).click();
    await expect(page.getByLabel("Official presentation preview").getByText("Accept Brand")).toBeVisible();
    await expect(page.getByText("Accept Legal Trust Name (legal profile)")).toBeVisible();
    await page.getByRole("tab", { name: "Logo and Presentation Identity" }).click();
    await page.getByLabel("School", { exact: true }).selectOption({ label: "Accept School Alpha" });
    const region = page.getByLabel("School branding resolution");
    await expect(region.getByText("Trust fallback").first()).toBeVisible();
    await expect(region.getByText("Accept School Alpha (Legal Name)")).toBeVisible();
    await expect(region.getByText("Accept Legal Trust Name")).toHaveCount(0);
    await shot(page, "acc-branding-school");

    await go(page, "Schools", /\/schools$/);
    await expect(page.getByText("Accept School Alpha").first()).toBeVisible();
    await expect(page.getByText("Accept School Beta").first()).toBeVisible();
    await signOut(page);
  });

  test("AC-08: a read-only user sees each feature without management controls", async ({ page }) => {
    await login(page, "acc.viewer");
    for (const [link, url] of [
      ["Legal Entity & Registration", /\/legal-entity$/],
      ["Governance Register", /\/governance-register$/],
      ["Documents & Compliance", /\/documents$/],
      ["Master Templates", /\/templates$/],
      ["Institutional Branding", /\/branding$/],
    ] as [string, RegExp][]) {
      await go(page, link, url);
      await expect(page.getByTestId("trustee-shell")).toBeVisible();
      await expect(page.getByRole("button", { name: MANAGE_BUTTONS })).toHaveCount(0);
    }
    await expect(page.getByLabel("Official presentation preview")).toBeVisible();
    const refused = await apiFromPage(page, "POST", `/api/v1/organizations/${trustId}/trust-branding`, {
      display_name: "Nope", effective_from: "2026-01-01", change_reason: "x",
    });
    expect(refused.status).toBe(403);
    await shot(page, "acc-viewer-branding");
  });

  test("AC-09: unauthorized, School-only and other-Trust users are refused everywhere", async ({ page }) => {
    for (const who of ["acc.nobody", "acc.principala"]) {
      await login(page, who);
      await noFeatureLinks(page);
      for (const api of FEATURE_APIS) {
        const r = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/${api}`);
        expect(r.status, `${who} ${api}`).toBe(403);
        expect(JSON.stringify(r.json)).not.toMatch(/Accept (Legal|Brand|Trust)|Registration certificate|Alice/);
      }
      await page.context().clearCookies();
    }
    await login(page, "acc.other");
    await expect(page.getByText("Accept Trust One")).toHaveCount(0);
    for (const api of FEATURE_APIS) {
      const r = await apiFromPage(page, "GET", `/api/v1/organizations/${trustId}/${api}`);
      expect([403, 404], `other Trust ${api}`).toContain(r.status);
      expect(JSON.stringify(r.json)).not.toMatch(/Accept (Legal|Brand)|Registration certificate|Alice/);
    }
    await page.context().clearCookies();
  });

  test("AC-10: switching workspaces leaves no Trust data behind", async ({ page }) => {
    await login(page, "acc.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Work in Accept Trust One \(Trust-wide\)/ }).click();
    await go(page, "Institutional Branding", /\/branding$/);
    await expect(page.getByLabel("Official presentation preview").getByText("Accept Brand")).toBeVisible();
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    await switcher.selectOption({ label: "Accept School Alpha — Accept Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await noFeatureLinks(page);
    for (const text of ["Accept Brand", "Accept Legal Trust Name", "Registration certificate", "Alice Registerperson"]) {
      await expect(page.getByText(text)).toHaveCount(0);
    }
    await page.goto(`/trusts/${trustId}/documents`);
    await expect(page.getByText("Registration certificate")).toHaveCount(0);
    await page.goto(`/trusts/${trustId}/governance-register`);
    await expect(page.getByText("Alice Registerperson")).toHaveCount(0);
    await switcher.selectOption({ label: "Accept Trust One (Trust-wide)" });
    await expect(page.getByTestId("trustee-shell")).toBeVisible();
    await signOut(page);
  });
});
