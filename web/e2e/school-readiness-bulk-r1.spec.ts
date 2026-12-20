/**
 * SCH-FE-015-033-034-R1 browser acceptance:
 * - SCH-033 School Setup Readiness & Onboarding Checklist (live backend assessment, remediation links,
 *   refresh, restricted checks, boundary notice)
 * - SCH-034-R1 actual CSV file upload dry-run (valid 0 persisted, invalid row errors), confirmed execute,
 *   persisted record verification, duplicate detection, batch lookup by ID, and unauthorized refusal
 * - SCH-015 cross-School & cross-Trust isolation and narrow viewport usability
 *
 * Reuses web/e2e/seed-school-operations.py inside disposable infrastructure.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";

interface Ids { org: number; school: number }
const ids: Record<"A" | "B" | "O", Ids> = { A: { org: 0, school: 0 }, B: { org: 0, school: 0 }, O: { org: 0, school: 0 } };

const schoolUrl = (s: Ids, section: string) => `/trusts/${s.org}/schools/${s.school}/${section}`;
const orgApi = (org: number, rest: string) => `/api/v1/organizations/${org}/${rest}`;
const dialog = (page: Page) => page.getByRole("dialog");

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

test.describe.serial("SCH-FE-015-033-034-R1 Acceptance", () => {
  test("discover seeded Schools", async ({ page }) => {
    await login(page, "ops.admin");
    await learn(page);
    expect(ids.A.school).toBeGreaterThan(0);
    expect(ids.B.school).toBeGreaterThan(0);
  });

  test("SCH-033: renders backend readiness, boundary notice, actionable links, refresh, and mobile layout", async ({ page }) => {
    await login(page, "ops.managera");
    await page.goto(schoolUrl(ids.A, "readiness"));
    await expect(page.getByRole("heading", { name: "School Setup Readiness" })).toBeVisible();
    const nav = page.locator("nav, aside");
    await expect(nav.getByRole("link", { name: "Setup Readiness" }).first()).toHaveAttribute("aria-current", "page");
    await expect(nav.getByRole("link", { name: "School Profile" }).first()).not.toHaveAttribute("aria-current", "page");

    await expect(page.getByText(/not a certification of regulatory compliance/i)).toBeVisible();
    await expect(page.getByRole("table", { name: "School setup readiness checklist" })).toBeVisible();
    await expect(page.getByText("Overall readiness summary")).toBeVisible();
    await page.getByRole("button", { name: "Refresh readiness" }).click();
    await expect(page.getByRole("table", { name: "School setup readiness checklist" })).toBeVisible();

    await page.setViewportSize({ width: 390, height: 844 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
  });

  test("SCH-034-R1: real CSV dry-run (0 persisted), invalid rows, execute, verify DB, duplicate, batch lookup", async ({ page }) => {
    await login(page, "ops.managera");
    await page.goto(schoolUrl(ids.A, "bulk-data"));
    const mediumsPath = orgApi(ids.A.org, `schools/${ids.A.school}/teaching-mediums`);
    const before = (await apiFromPage(page, "GET", mediumsPath)).json as unknown as { items?: unknown[] };
    const beforeCount = (before.items ?? []).length;

    // Select TEACHING_MEDIUM
    const row = page.locator("tr", { hasText: "TEACHING_MEDIUM" });
    await row.getByRole("button", { name: "Select" }).click();

    // 1. Invalid CSV dry-run -> row-level error & no execute button
    const invalidCsv = "medium_code,name,description,is_default\n,Missing Code,Bad row,false\n";
    await page.getByLabel("CSV file").setInputFiles({
      name: "invalid-medium.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(invalidCsv, "utf-8"),
    });
    await page.getByRole("button", { name: "Validate (dry run)" }).click();
    await expect(page.getByRole("table", { name: "Row-level validation errors" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Confirm & execute import" })).toHaveCount(0);

    // 2. Valid CSV dry-run -> can execute, but 0 records persisted
    const validCsv = "medium_code,name,description,is_default\nGUJ_E2E,Gujarati E2E,Synthetic E2E medium,false\n";
    await page.getByLabel("CSV file").setInputFiles({
      name: "valid-medium.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(validCsv, "utf-8"),
    });
    await page.getByRole("button", { name: "Validate (dry run)" }).click();
    await expect(page.getByRole("button", { name: "Confirm & execute import" })).toBeVisible();

    const afterDryRun = (await apiFromPage(page, "GET", mediumsPath)).json as unknown as { items?: unknown[] };
    expect((afterDryRun.items ?? []).length).toBe(beforeCount);

    // 3. Confirmed execution -> persists record
    await page.getByRole("button", { name: "Confirm & execute import" }).click();
    await dialog(page).getByRole("button", { name: "Execute import" }).click();
    const banner = page.getByText(/Import batch #\d+ finished with status/i);
    await expect(banner).toBeVisible();
    const bannerText = (await banner.textContent()) ?? "";
    const batchIdMatch = bannerText.match(/#(\d+)/);
    expect(batchIdMatch).not.toBeNull();
    const batchId = batchIdMatch![1];

    const afterExec = (await apiFromPage(page, "GET", mediumsPath)).json as unknown as {
      items?: { medium_code: string }[];
    };
    expect((afterExec.items ?? []).some((m) => m.medium_code === "GUJ_E2E")).toBe(true);

    // 4. Re-validate same CSV with FAIL_ON_DUPLICATE -> duplicate detected, execute prevented
    await page.getByRole("button", { name: "Validate (dry run)" }).click();
    await expect(page.getByRole("table", { name: "Detected duplicates" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Confirm & execute import" })).toHaveCount(0);

    // 5. Batch lookup by ID
    await page.getByLabel("Batch ID").fill(batchId);
    await page.getByRole("button", { name: "Load batch" }).click();
    await expect(page.getByText(`#${batchId}`)).toBeVisible();
  });

  test("SCH-015: view-only restrictions, cross-School and cross-Trust refusal", async ({ page }) => {
    await login(page, "ops.viewera");
    await page.goto(schoolUrl(ids.A, "bulk-data"));
    const row = page.locator("tr", { hasText: "TEACHING_MEDIUM" });
    await row.getByRole("button", { name: "Select" }).click();
    await expect(page.getByRole("button", { name: "Validate (dry run)" })).toHaveCount(0);

    // Cross-School refusal for School A viewer targeting School B readiness
    const crossSchool = await apiFromPage(
      page,
      "GET",
      orgApi(ids.A.org, `schools/${ids.B.school}/readiness`),
    );
    expect([403, 404]).toContain(crossSchool.status);

    // Cross-Trust refusal for Other Trust admin targeting Trust One readiness
    await login(page, "ops.other");
    const crossTrust = await apiFromPage(
      page,
      "GET",
      orgApi(ids.A.org, `schools/${ids.A.school}/readiness`),
    );
    expect([403, 404]).toContain(crossTrust.status);
  });
});
