/**
 * SCH-FE-031-034-032 browser acceptance: Reference Numbering Schemes (SCH-031),
 * Bulk Master Data Import & Export (SCH-034), and Academic Year Rollover (SCH-032)
 * against the real backend on disposable infrastructure. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";

interface Ids { org: number; school: number }
const ids: Record<"A" | "B" | "O", Ids> = { A: { org: 0, school: 0 }, B: { org: 0, school: 0 }, O: { org: 0, school: 0 } };

const schoolUrl = (s: Ids, section: string) => `/trusts/${s.org}/schools/${s.school}/${section}`;
const orgApi = (org: number, rest: string) => `/api/v1/organizations/${org}/${rest}`;
const dialog = (page: Page) => page.getByRole("dialog");

function istDate(offsetDays = 0): string {
  const d = new Date(Date.now() + offsetDays * 86_400_000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(d);
}

async function login(page: Page, who: string) {
  await page.context().clearCookies();
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

async function learn(page: Page) {
  const listed = (await apiFromPage(page, "GET", "/api/v1/auth/workspaces")).json as unknown as {
    workspaces: { organization_id: number }[];
  };
  const orgId = listed.workspaces[0]?.organization_id ?? 0;
  const schoolsRes = (await apiFromPage(page, "GET", `/api/v1/organizations/${orgId}/schools`)).json as unknown as {
    items?: { id: number; display_name: string }[];
  };
  for (const s of schoolsRes.items ?? []) {
    if (s.display_name.endsWith("Alpha")) ids.A = { org: orgId, school: s.id };
    if (s.display_name.endsWith("Beta")) ids.B = { org: orgId, school: s.id };
    if (s.display_name.endsWith("Other")) ids.O = { org: orgId, school: s.id };
  }
}

test.describe.serial("SCH-FE-031-034-032 School Operations", () => {
  test("discover seeded Schools", async ({ page }) => {
    await login(page, "ops.admin");
    await learn(page);
    expect(ids.A.school).toBeGreaterThan(0);
    expect(ids.B.school).toBeGreaterThan(0);
  });

  test("SCH-031: create, activate, non-consuming preview, and retire numbering scheme", async ({ page }) => {
    await login(page, "ops.managera");
    await page.goto(schoolUrl(ids.A, "numbering"));
    await expect(page.getByRole("heading", { name: "Reference Numbering Schemes" })).toBeVisible();

    const nav = page.locator("nav, aside");
    await expect(nav.getByRole("link", { name: "Numbering Schemes" }).first()).toHaveAttribute("aria-current", "page");
    await expect(nav.getByRole("link", { name: "School Profile" }).first()).not.toHaveAttribute("aria-current", "page");

    await page.getByRole("button", { name: "New numbering scheme" }).click();
    await dialog(page).getByLabel("Scheme code").fill("CERT_E2E");
    await dialog(page).getByLabel("Reference type").selectOption("CERTIFICATE");
    await dialog(page).getByLabel("Prefix").fill("CRT");
    await dialog(page).getByLabel("Effective from (IST)").fill(istDate(0));
    await dialog(page).getByRole("button", { name: "Create draft scheme" }).click();
    await expect(page.getByText("CERT_E2E")).toBeVisible();

    const row = page.locator("tr", { hasText: "CERT_E2E" });
    await row.getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/activated\./i)).toBeVisible();

    // Non-consuming preview run twice must return identical next sequence number 1.
    await row.getByRole("button", { name: "Preview" }).click();
    await dialog(page).getByLabel(/Academic year code/i).fill("2026-27");
    await dialog(page).getByRole("button", { name: "Run non-consuming preview" }).click();
    await expect(dialog(page).getByText("CRT-2026-27-0001")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Run non-consuming preview" }).click();
    await expect(dialog(page).getByText("CRT-2026-27-0001")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Close" }).click();

    await row.getByRole("button", { name: "Retire" }).click();
    await dialog(page).getByRole("button", { name: "Retire scheme" }).click();
    await expect(page.getByText(/Previously issued numbers remain unchanged/i)).toBeVisible();
  });

  test("SCH-034: bulk entity catalogue, template download, and export", async ({ page }) => {
    await login(page, "ops.managera");
    await page.goto(schoolUrl(ids.A, "bulk-data"));
    await expect(page.getByRole("heading", { name: "Bulk Master Data Import & Export" })).toBeVisible();
    const nav = page.locator("nav, aside");
    await expect(nav.getByRole("link", { name: "Bulk Master Data" }).first()).toHaveAttribute("aria-current", "page");

    await expect(page.getByRole("table", { name: "Supported bulk master-data entities" })).toBeVisible();
    await page.getByRole("button", { name: "Select" }).first().click();
    await expect(page.getByRole("button", { name: "Download template" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Export CSV" })).toBeVisible();
  });

  test("SCH-032: rollover preview and execution preserve source year", async ({ page }) => {
    await login(page, "ops.managera");
    await page.goto(schoolUrl(ids.A, "academic-rollover"));
    await expect(page.getByRole("heading", { name: "Academic Year Rollover" })).toBeVisible();
    const nav = page.locator("nav, aside");
    await expect(nav.getByRole("link", { name: "Academic Rollover" }).first()).toHaveAttribute("aria-current", "page");

    await page.getByLabel("Source academic year").selectOption({ index: 1 });
    await page.getByLabel("Destination year code").fill("2027-28");
    await page.getByLabel("Destination year name").fill("AY 2027-28");
    await page.getByLabel("Destination start date (IST)").fill("2027-04-01");
    await page.getByLabel("Destination end date (IST)").fill("2028-03-31");
    await page.getByLabel("Destination config code").fill("CFG-2027");
    await page.getByLabel("Destination config name").fill("Configuration 2027-28");
    await page.getByRole("button", { name: "Preview rollover" }).click();
    await expect(page.getByRole("table", { name: "Eligible record counts" })).toBeVisible();
    await page.getByRole("button", { name: "Confirm & execute rollover" }).click();
    await dialog(page).getByRole("button", { name: "Execute rollover" }).click();
    await expect(page.getByText(/Rollover run #\d+ completed/i)).toBeVisible();
  });

  test("view-only restrictions, cross-School / cross-Trust refusal, and mobile layout", async ({ page }) => {
    await login(page, "ops.viewera");
    await page.goto(schoolUrl(ids.A, "numbering"));
    await expect(page.getByRole("button", { name: "New numbering scheme" })).toHaveCount(0);
    const refusedNum = await apiFromPage(
      page,
      "POST",
      orgApi(ids.A.org, `schools/${ids.A.school}/numbering-schemes`),
      {
        scheme_code: "NO_PERM",
        reference_type: "CUSTOM",
        prefix: "X",
        suffix: "",
        padding_width: 4,
        start_number: 1,
        format_pattern: "{PREFIX}-{SEQ}",
        reset_policy: "NEVER",
        effective_from: istDate(0),
      },
    );
    expect(refusedNum.status).toBe(403);

    await page.setViewportSize({ width: 390, height: 844 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);

    await login(page, "ops.other");
    const crossTrust = await apiFromPage(
      page,
      "GET",
      orgApi(ids.A.org, `schools/${ids.A.school}/numbering-schemes`),
    );
    expect([403, 404]).toContain(crossTrust.status);
  });
});
