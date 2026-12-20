/**
 * SCH-FE-014-020 browser acceptance: School Settings (approval rules, institutional policies,
 * and operational settings) against the real backend. Runs inside infrastructure/e2e-environment.ps1
 * with seed-school-settings.py. Synthetic data only.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";

interface Ids { org: number; school: number }
const ids: Record<"A" | "B" | "O", Ids> = { A: { org: 0, school: 0 }, B: { org: 0, school: 0 }, O: { org: 0, school: 0 } };

const settingsUrl = (s: Ids) => `/trusts/${s.org}/schools/${s.school}/settings`;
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
    workspaces: { organization_id: number; school_id: number | null; school_name: string | null }[];
  };
  const orgId = listed.workspaces[0]?.organization_id ?? 0;
  if (orgId > 0) {
    const schoolsRes = (await apiFromPage(page, "GET", `/api/v1/organizations/${orgId}/schools`)).json as unknown as {
      items?: { id: number; display_name: string }[];
    };
    for (const s of schoolsRes.items ?? []) {
      if (s.display_name.endsWith("Alpha")) ids.A = { org: orgId, school: s.id };
      if (s.display_name.endsWith("Beta")) ids.B = { org: orgId, school: s.id };
      if (s.display_name.endsWith("Other")) ids.O = { org: orgId, school: s.id };
    }
  }
}

test.describe.serial("SCH-FE-014-020 School Settings", () => {
  test("Trust admin seeds mandatory Trust approval rule and Trust policy", async ({ page }) => {
    await login(page, "set.admin");
    await learn(page);
    expect(ids.A.school).toBeGreaterThan(0);

    const ruleRes = await apiFromPage(page, "POST", orgApi(ids.A.org, "approval-policy-rules"), {
      scope_type: "TENANT",
      school_id: null,
      rule_code: "MANDATORY_CAP_RULE",
      target_kind: "CAPACITY_PLAN",
      action_code: "APPROVE",
      create_permission: "academic.manage",
      approve_permission: "academic_capacity.approve",
      required_steps: 1,
      allow_delegation: false,
      threshold_json: null,
      validity_hours: 24,
      effective_from: istDate(0),
      change_reason: "Mandatory Trust governance",
      is_mandatory: true,
    });
    expect(ruleRes.status).toBe(201);
    const rule = ruleRes.json as unknown as { id: number; row_version: number };
    const actRule = await apiFromPage(page, "POST", orgApi(ids.A.org, `approval-policy-rules/${rule.id}/activate`), {
      expected_row_version: rule.row_version,
    });
    expect(actRule.status).toBe(200);

    const polRes = await apiFromPage(page, "POST", orgApi(ids.A.org, "policies"), {
      policy_code: "calendar.default_week_start_day",
      scope_type: "TENANT",
      school_id: null,
      value_json: { value: "MONDAY" },
      is_mandatory: false,
      allow_school_override: true,
      change_reason: "Trust default week start",
      effective_from: istDate(0),
    });
    expect(polRes.status).toBe(201);
    const pol = polRes.json as unknown as { id: number; row_version: number };
    const actPol = await apiFromPage(page, "POST", orgApi(ids.A.org, `policies/${pol.id}/activate`), {
      expected_row_version: pol.row_version,
    });
    expect(actPol.status).toBe(200);
  });

  test("navigation highlights School Settings only, and Approval Rules shows mandatory Trust rule and override refusal", async ({ page }) => {
    await login(page, "set.managera");
    await page.goto(settingsUrl(ids.A));
    await expect(page.getByRole("heading", { name: "School Settings" })).toBeVisible();

    // Navigation active-state check (AC-S07)
    const nav = page.locator("nav, aside");
    await expect(nav.getByRole("link", { name: "School Settings" }).first()).toHaveAttribute("aria-current", "page");
    await expect(nav.getByRole("link", { name: "School Profile" }).first()).not.toHaveAttribute("aria-current", "page");

    // Mandatory Trust rule visible & read-only
    await expect(page.getByText("MANDATORY_CAP_RULE")).toBeVisible();
    await expect(page.getByText("Mandatory Trust", { exact: true })).toBeVisible();
    await expect(page.getByText("Inherited (read-only)").first()).toBeVisible();

    // Governing rule resolver
    await page.getByLabel(/Rule code/i).fill("MANDATORY_CAP_RULE");
    await page.getByRole("button", { name: "Resolve rule" }).click();
    await expect(page.getByText("Mandatory Trust rule").first()).toBeVisible();

    // Attempt prohibited School override of mandatory Trust rule (AC-014-05)
    await page.getByRole("button", { name: "New School rule" }).click();
    await dialog(page).getByLabel(/Rule code/i).fill("LOCAL_OVERRIDE_TRY");
    await dialog(page).getByLabel(/Target kind/i).fill("CAPACITY_PLAN");
    await dialog(page).getByLabel(/Action code/i).fill("APPROVE");
    await dialog(page).getByLabel(/Create permission/i).fill("academic.manage");
    await dialog(page).getByLabel(/Approve permission/i).fill("academic_capacity.approve");
    await dialog(page).getByLabel(/Effective from/i).fill(istDate(1));
    await dialog(page).getByLabel(/Change reason/i).fill("Attempt weakening");
    await dialog(page).getByRole("button", { name: "Create draft rule" }).click();
    await expect(dialog(page).getByText(/mandatory Trust/i)).toBeVisible();
    // Entered values preserved on error
    await expect(dialog(page).getByLabel(/Rule code/i)).toHaveValue("LOCAL_OVERRIDE_TRY");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    // Create, activate and retire a valid non-conflicting School draft rule
    await page.getByRole("button", { name: "New School rule" }).click();
    await dialog(page).getByLabel(/Rule code/i).fill("SCHOOL_CUSTOM_OK");
    await dialog(page).getByLabel(/Target kind/i).fill("CUSTOM_RECORD");
    await dialog(page).getByLabel(/Action code/i).fill("APPROVE");
    await dialog(page).getByLabel(/Create permission/i).fill("school.view");
    await dialog(page).getByLabel(/Approve permission/i).fill("policy.manage");
    await dialog(page).getByLabel(/Effective from/i).fill(istDate(1));
    await dialog(page).getByLabel(/Change reason/i).fill("Valid School rule");
    await dialog(page).getByRole("button", { name: "Create draft rule" }).click();
    await expect(page.getByText("SCHOOL_CUSTOM_OK", { exact: true })).toBeVisible();

    const row = page.locator("tr", { hasText: "SCHOOL_CUSTOM_OK" });
    await row.getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/now active/i)).toBeVisible();
    await row.getByRole("button", { name: "Retire" }).click();
    await dialog(page).getByLabel(/Reason for retiring/i).fill("End of test");
    await dialog(page).getByRole("button", { name: "Retire rule" }).click();
    await expect(page.getByText(/retired\. History remains preserved/i)).toBeVisible();

    // Link to existing Approval Requests screen (AC-014-08)
    await expect(page.getByRole("link", { name: "Approval Requests" })).toHaveAttribute(
      "href",
      `/trusts/${ids.A.org}/approvals`,
    );
  });

  test("Institutional Policies and Operational Settings tabs resolve, create override and preserve history", async ({ page }) => {
    await login(page, "set.managera");
    await page.goto(settingsUrl(ids.A));

    // Switch via keyboard ArrowRight to Institutional policies (AC-S06)
    const approvalsTab = page.getByRole("tab", { name: "Approval rules" });
    await approvalsTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Institutional policies" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByText(/does not automatically enforce downstream operational modules/i)).toBeVisible();

    // Create School policy override draft & activate
    await page.getByRole("button", { name: "New School policy version" }).click();
    await dialog(page).getByLabel(/Policy definition/i).selectOption("calendar.default_week_start_day");
    await dialog(page).getByLabel(/Value/i).selectOption("SUNDAY");
    await dialog(page).getByLabel(/Effective from/i).fill(istDate(0));
    await dialog(page).getByLabel(/Change reason/i).fill("School week starts Sunday");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/created/i)).toBeVisible();

    const pRow = page.locator("tr", { hasText: "SUNDAY" }).first();
    await pRow.getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/activated/i)).toBeVisible();

    // Resolve effective policy -> SCHOOL_OVERRIDE
    await page.getByLabel(/Policy to resolve/i).selectOption("calendar.default_week_start_day");
    await page.getByRole("button", { name: "Resolve policy" }).click();
    await expect(page.getByText("School override").first()).toBeVisible();

    // Operational settings tab
    await page.getByRole("tab", { name: "Operational settings" }).click();
    await page.getByRole("button", { name: "Record School setting" }).click();
    await dialog(page).getByLabel(/^Setting$/i).selectOption("default_section_capacity");
    await dialog(page).getByLabel(/Default Section Capacity/i).fill("38");
    await dialog(page).getByLabel(/Effective from/i).fill(istDate(0));
    await dialog(page).getByLabel(/Change reason/i).fill("Room size limit");
    await dialog(page).getByRole("button", { name: "Record setting" }).click();
    await expect(page.getByText(/Setting "Default Section Capacity" recorded\./i)).toBeVisible();

    await page.getByRole("button", { name: "Resolve settings" }).click();
    await expect(page.getByRole("table", { name: /Effective settings/i })).toBeVisible();
  });

  test("view-only, unauthorized and cross-School / cross-Trust isolation", async ({ page }) => {
    // View-only user sees records without manage buttons and API refuses mutation
    await login(page, "set.viewera");
    await page.goto(settingsUrl(ids.A));
    await expect(page.getByText("MANDATORY_CAP_RULE")).toBeVisible();
    await expect(page.getByRole("button", { name: "New School rule" })).toHaveCount(0);
    const refusedRule = await apiFromPage(page, "POST", orgApi(ids.A.org, "approval-policy-rules"), {
      scope_type: "SCHOOL",
      school_id: ids.A.school,
      rule_code: "NO_PERM",
      target_kind: "CUSTOM_RECORD",
      action_code: "APPROVE",
      create_permission: "school.view",
      approve_permission: "policy.manage",
      effective_from: istDate(1),
      change_reason: "Should fail",
    });
    expect(refusedRule.status).toBe(403);

    // Cross-School refusal for Beta manager requesting Alpha rules
    await login(page, "set.managerb");
    const crossSchool = await apiFromPage(
      page,
      "GET",
      orgApi(ids.A.org, `approval-policy-rules?school_id=${ids.A.school}`),
    );
    expect([403, 404]).toContain(crossSchool.status);

    // Cross-Trust refusal for Other Trust admin requesting Trust One rules
    await login(page, "set.other");
    const crossTrust = await apiFromPage(
      page,
      "GET",
      orgApi(ids.A.org, `approval-policy-rules?school_id=${ids.A.school}`),
    );
    expect([403, 404]).toContain(crossTrust.status);

    // Plain user without policy.view cannot see School Settings nav item
    await login(page, "set.plaina");
    await page.goto("/dashboard");
    await expect(page.getByRole("link", { name: "School Settings" })).toHaveCount(0);
  });

  test("dual-School workspace switch clears previous School context and narrow viewport stays usable", async ({ page }) => {
    await login(page, "set.dual");
    await page.goto(settingsUrl(ids.A));
    await expect(page.getByText(new RegExp(`School #${ids.A.school}`))).toBeVisible();
    await page.goto(settingsUrl(ids.B));
    await expect(page.getByText(new RegExp(`School #${ids.B.school}`))).toBeVisible();

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole("tab", { name: "Approval rules" })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
  });

  test("SCH-014 typed capacity threshold: create, activate, preview match/boundary/fallback, and mandatory Trust protection", async ({ page }) => {
    // 1. Verify mandatory Trust rule still blocks a School threshold rule on Alpha
    await login(page, "set.managera");
    await page.goto(settingsUrl(ids.A));
    await page.getByRole("button", { name: "New School rule" }).click();
    await dialog(page).getByLabel(/Rule code/i).fill("BLOCKED_CAP_GT60");
    await dialog(page).getByLabel(/Target kind/i).fill("CAPACITY_PLAN");
    await dialog(page).getByLabel(/Action code/i).fill("APPROVE");
    await dialog(page).getByLabel(/Create permission/i).fill("academic.manage");
    await dialog(page).getByLabel(/Approve permission/i).fill("academic_capacity.approve");
    await dialog(page).getByLabel(/Effective from/i).fill(istDate(0));
    await dialog(page).getByLabel(/Change reason/i).fill("Attempt threshold override");
    await dialog(page).getByLabel(/Apply planned_capacity threshold/i).check();
    await dialog(page).getByLabel(/Threshold operator/i).selectOption("GT");
    await dialog(page).getByLabel(/Threshold value/i).fill("60");
    await dialog(page).getByRole("button", { name: "Create draft rule" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    // 2. Trust admin retires mandatory rule and activates a non-mandatory Trust fallback rule
    await login(page, "set.admin");
    const listRes = await apiFromPage(page, "GET", orgApi(ids.A.org, "approval-policy-rules?scope_type=TENANT"));
    const rules = (listRes.json as unknown as { items?: { id: number; rule_code: string; row_version: number; status: string }[] }).items ?? [];
    const mandatory = rules.find((r) => r.rule_code === "MANDATORY_CAP_RULE" && r.status === "ACTIVE");
    expect(mandatory).toBeDefined();
    const retireRes = await apiFromPage(page, "POST", orgApi(ids.A.org, `approval-policy-rules/${mandatory!.id}/retire`), {
      expected_row_version: mandatory!.row_version,
      change_reason: "Retire for threshold browser test",
    });
    expect(retireRes.status).toBe(200);

    const fbRes = await apiFromPage(page, "POST", orgApi(ids.A.org, "approval-policy-rules"), {
      scope_type: "TENANT",
      school_id: null,
      rule_code: "TRUST_CAP_FALLBACK",
      target_kind: "CAPACITY_PLAN",
      action_code: "APPROVE",
      create_permission: "academic.manage",
      approve_permission: "academic_capacity.approve",
      required_steps: 1,
      allow_delegation: false,
      threshold_json: null,
      validity_hours: 48,
      effective_from: istDate(0),
      change_reason: "Non-mandatory Trust fallback",
      is_mandatory: false,
    });
    expect(fbRes.status).toBe(201);
    const fb = fbRes.json as unknown as { id: number; row_version: number };
    const fbAct = await apiFromPage(page, "POST", orgApi(ids.A.org, `approval-policy-rules/${fb.id}/activate`), {
      expected_row_version: fb.row_version,
    });
    expect(fbAct.status).toBe(200);

    // 3. School manager creates and activates a typed GT 60 threshold rule via UI
    await login(page, "set.managera");
    await page.goto(settingsUrl(ids.A));
    await page.getByRole("button", { name: "New School rule" }).click();
    await dialog(page).getByLabel(/Rule code/i).fill("SCHOOL_CAP_GT60");
    await dialog(page).getByLabel(/Target kind/i).fill("CAPACITY_PLAN");
    await dialog(page).getByLabel(/Action code/i).fill("APPROVE");
    await dialog(page).getByLabel(/Create permission/i).fill("academic.manage");
    await dialog(page).getByLabel(/Approve permission/i).fill("academic_capacity.approve");
    await dialog(page).getByLabel(/Effective from/i).fill(istDate(0));
    await dialog(page).getByLabel(/Change reason/i).fill("High capacity threshold");
    await dialog(page).getByLabel(/Apply planned_capacity threshold/i).check();
    await dialog(page).getByLabel(/Threshold operator/i).selectOption("GT");
    await dialog(page).getByLabel(/Threshold value/i).fill("60");
    await dialog(page).getByRole("button", { name: "Create draft rule" }).click();
    await expect(page.getByText("SCHOOL_CAP_GT60", { exact: true })).toBeVisible();

    const tRow = page.locator("tr", { hasText: "SCHOOL_CAP_GT60" });
    await expect(tRow.getByText(/planned_capacity > 60/)).toBeVisible();
    await tRow.getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/now active/i)).toBeVisible();

    // 4. Preview governing rule with planned_capacity = 65 (matches threshold rule)
    await page.getByLabel(/Rule code/i).fill("*");
    await page.getByLabel(/Target kind/i).fill("CAPACITY_PLAN");
    await page.getByLabel(/Action code/i).fill("APPROVE");
    await page.getByLabel(/As of date/i).fill(istDate(0));
    await page.getByLabel(/Planned capacity/i).fill("65");
    await page.getByRole("button", { name: "Resolve rule" }).click();
    await expect(page.getByText(/SCHOOL_CAP_GT60 \(#/)).toBeVisible();
    await expect(page.getByText("planned_capacity = 65")).toBeVisible();

    // 5. Preview exact boundary planned_capacity = 60 (falls back to Trust rule because GT is strict)
    await page.getByLabel(/Planned capacity/i).fill("60");
    await page.getByRole("button", { name: "Resolve rule" }).click();
    await expect(page.getByText(/TRUST_CAP_FALLBACK \(#/)).toBeVisible();
    await expect(page.getByText("planned_capacity = 60")).toBeVisible();
  });
});
