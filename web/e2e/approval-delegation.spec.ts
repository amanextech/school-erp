/**
 * SCH-014-FE-IMPL-001 browser acceptance against the real backend: School approval rules, approval
 * delegation and the delegated approval journey. Runs only inside infrastructure/e2e-environment.ps1
 * with seed-approval-delegation.py. Synthetic data only.
 *
 * One condition cannot be reached by waiting (a rule is valid for at least an hour), so the approval
 * expiry step moves the deadline of one request into the past in this run's disposable database.
 */
import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

import { buildAcademics, ids, learn, login, orgApi, PW, schoolApi, asJson, type Json } from "./planning-support";
import { apiFromPage, RUN, shot } from "./support";

const dialog = (page: Page) => page.getByRole("dialog");
const settingsUrl = () => `/trusts/${ids.A.org}/schools/${ids.A.school}/settings`;
const requestUrl = (id: number) => `/trusts/${ids.A.org}/approvals/${id}`;
const fx = { yearId: 0, configId: 0, classId: 0, sectionA: 0, sectionB: 0 };
const plans: Record<string, { plan: number; request: number }> = {};

const ist = (offsetDays = 0) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offsetDays * 86_400_000));

async function delegationTab(page: Page) {
  await page.goto(settingsUrl());
  await page.getByRole("tab", { name: "Approval delegation" }).click();
  await expect(page.getByRole("heading", { name: "Approval delegations" })).toBeVisible();
}

async function open(page: Page, key: string) {
  await page.goto(requestUrl(plans[key].request));
  await expect(page.getByRole("heading", { name: "Capacity plan" })).toBeVisible();
}

async function act(page: Page, button: string, submit: string) {
  await page.getByRole("button", { name: button, exact: true }).click();
  await dialog(page).getByRole("button", { name: submit, exact: true }).click();
  await expect(dialog(page)).toHaveCount(0);
}

async function readPlan(page: Page, key: string) {
  const listed = await schoolApi(page, "GET", ids.A, `capacity-plans?academic_year_id=${fx.yearId}&include_history=true`);
  return (listed.json as unknown as { items: (Json & { status: string })[] }).items.find((p) => p.id === plans[key].plan)!;
}

/** Record a draft and submit it for approval, as the signed-in person. */
async function submitPlan(page: Page, key: string, scope: "SCHOOL" | "CLASS" | "SECTION", unit: number | null, seats: number) {
  const made = await schoolApi(page, "POST", ids.A, "capacity-plans", {
    academic_year_id: fx.yearId, config_id: fx.configId, scope_level: scope,
    class_id: scope === "CLASS" ? unit : null, section_id: scope === "SECTION" ? unit : null, planned_capacity: seats,
  });
  expect(made.status, JSON.stringify(made.json)).toBe(201);
  const plan = asJson(made);
  const sent = await schoolApi(page, "POST", ids.A, `capacity-plans/${plan.id}/submit`, {
    expected_row_version: plan.row_version, reason: `Seats for ${key}`,
  });
  expect(sent.status, JSON.stringify(sent.json)).toBe(200);
  plans[key] = { plan: plan.id, request: (sent.json as unknown as { approval_request_id: number }).approval_request_id };
  expect(plans[key].request, `${key} has no approval request`).toBeGreaterThan(0);
}

async function expireRequest(id: number) {
  const sql = `UPDATE school_erp_e2e_${RUN}_dev.approval_request SET expires_at = UTC_TIMESTAMP() - INTERVAL 1 MINUTE WHERE id = ${Number(id)};`;
  execFileSync("docker", [
    "exec", `school-erp-verify-e2e-${RUN}-db`, "sh", "-c",
    `MYSQL_PWD="\${MARIADB_ROOT_PASSWORD:-$(cat "$MARIADB_ROOT_PASSWORD_FILE")}" mariadb -uroot -e "${sql}"`,
  ]);
}

async function noOverflow(page: Page, name: string) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 860 });
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over, `${name} at ${width}px`).toBeLessThanOrEqual(0);
    await shot(page, `sch014-${name}-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 860 });
}

async function newRule(page: Page, code: string, options: { delegable: boolean; above?: number }) {
  await page.getByRole("button", { name: "New School rule" }).click();
  await dialog(page).getByLabel("Rule code").fill(code);
  await dialog(page).getByLabel(/^Effective from/).fill(ist());
  await dialog(page).getByLabel("Change reason").fill("School approval rule");
  if (options.delegable) await dialog(page).getByRole("checkbox", { name: /Allow delegation/ }).check();
  if (options.above !== undefined) {
    await dialog(page).getByRole("checkbox", { name: /threshold/ }).check();
    await dialog(page).getByLabel("Threshold value").fill(String(options.above));
  }
  await dialog(page).getByRole("button", { name: "Create draft rule" }).click();
  await expect(page.getByText(`Draft approval rule "${code}" created.`)).toBeVisible();
  const row = page.getByRole("row").filter({ has: page.getByText(code, { exact: true }) });
  await row.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText(`Rule "${code}" is now active.`)).toBeVisible();
  return row;
}

async function grant(page: Page, colleague: string, reason: string) {
  await page.getByRole("button", { name: "Delegate approval" }).click();
  await dialog(page).getByLabel("Colleague").selectOption({ label: colleague });
  await dialog(page).getByLabel("Approval rule").selectOption({ label: "SEATS (School rule, seat capacity)" });
  await dialog(page).getByLabel("End date").fill(ist(7));
  await dialog(page).getByLabel("Reason").fill(reason);
  await dialog(page).getByRole("button", { name: "Delegate", exact: true }).click();
  await expect(page.getByText(`Approval duty delegated to ${colleague}.`)).toBeVisible();
}

const delegationRow = (page: Page, text: string) =>
  page.getByRole("table", { name: "Approval delegations" }).getByRole("row").filter({ hasText: text });

test.describe("SCH-014 approval rules and delegation", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("Principal creates, activates and previews School rules (AC-01, AC-03, AC-04)", async ({ page }) => {
    await login(page, "dlg.principal");
    await learn(page);
    await page.goto(settingsUrl());
    const row = await newRule(page, "SEATS", { delegable: true });
    await expect(row).toContainText("Delegation allowed");
    const large = await newRule(page, "SEATS_LARGE", { delegable: false, above: 400 });
    await expect(large).toContainText("Delegation not allowed");
    await expect(page.getByText(/unsupported/i)).toHaveCount(0);

    await page.getByLabel("Planned capacity (optional)").fill("500");
    await page.getByRole("button", { name: "Resolve rule" }).click();
    await expect(page.getByText(/SEATS_LARGE \(decided by/)).toBeVisible();
    await expect(page.getByText("School rule").first()).toBeVisible();
    await page.getByLabel("Planned capacity (optional)").fill("40");
    await page.getByRole("button", { name: "Resolve rule" }).click();
    await expect(page.getByText(/^SEATS \(decided by/)).toBeVisible();

    await page.getByLabel("Scope").selectOption("TENANT");
    await expect(page.getByText("No rules match the current filters.")).toBeVisible();
    await page.getByLabel("Scope").selectOption("SCHOOL");
    await expect(page.getByRole("table", { name: "Approval policy rules" })).toContainText("SEATS_LARGE");
    // The row's status and actions are on screen at desktop width, not behind a sideways scroll.
    const box = (await large.getByRole("button", { name: "Retire" }).boundingBox())!;
    expect(box.x + box.width).toBeLessThanOrEqual(1280);
    await noOverflow(page, "rules");

    // At every width the status and the permitted action are on screen, with no sideways scroll.
    const table = page.getByRole("table", { name: "Approval policy rules" });
    for (const width of [390, 768, 1280]) {
      await page.setViewportSize({ width, height: 860 });
      expect(await table.evaluate((el) => el.parentElement!.scrollWidth - el.parentElement!.clientWidth), `rules table at ${width}px`).toBeLessThanOrEqual(0);
      // Rows of the rules table only: the preview below lists the same rule codes.
      for (const code of ["SEATS", "SEATS_LARGE"]) {
        const item = table.locator("tbody tr").filter({ has: page.getByText(code, { exact: true }) });
        for (const shown of [item.getByText("Active", { exact: true }), item.getByRole("button", { name: "Retire" })]) {
          await expect(shown).toBeVisible();
          const at = (await shown.boundingBox())!;
          expect(at.x >= 0 && at.x + at.width <= width, `rule row at ${width}px`).toBe(true);
        }
      }
    }

    // Seat capacity approval is the only operation offered, for creating and for previewing.
    await expect(page.getByLabel(/Rule code|Target kind|Action code/)).toHaveCount(0);
    await expect(page.getByText(/\(optional\)\s*\(optional\)/)).toHaveCount(0);
    for (const width of [1280, 768, 390]) {
      await page.setViewportSize({ width, height: 860 });
      await page.getByRole("button", { name: "New School rule" }).click();
      await expect(dialog(page).getByText("Seat capacity approval")).toBeVisible();
      await expect(dialog(page).getByLabel(/Target kind|Action code|Permission/i)).toHaveCount(0);
      await shot(page, `sch014-create-rule-${width}`);
      await page.keyboard.press("Escape");
      await expect(dialog(page)).toHaveCount(0);
      await page.getByRole("heading", { name: "Preview which rule applies" }).scrollIntoViewIfNeeded();
      await shot(page, `sch014-preview-${width}`);
    }
    await page.setViewportSize({ width: 1280, height: 860 });
  });

  test("Principal delegates to a named colleague with dates and a reason (AC-05, AC-06)", async ({ page }) => {
    await login(page, "dlg.principal");
    await delegationTab(page);
    await page.getByRole("button", { name: "Delegate approval" }).click();
    await expect(dialog(page).getByRole("option", { name: "Priya Dlg" })).toHaveCount(0);
    await expect(dialog(page).getByRole("option", { name: "Bharat Dlg" })).toHaveCount(0);
    await dialog(page).getByRole("button", { name: "Delegate", exact: true }).click();
    await expect(dialog(page).getByText("Choose the end date. A delegation always ends.")).toBeVisible();
    await page.setViewportSize({ width: 390, height: 860 });
    const box = (await dialog(page).boundingBox())!;
    expect(box.x >= 0 && box.x + box.width <= 390).toBe(true);
    await shot(page, "sch014-grant-dialog-390");
    await page.setViewportSize({ width: 1280, height: 860 });
    await page.keyboard.press("Escape");

    await grant(page, "Deepa Dlg", "Principal on leave");
    await expect(delegationRow(page, "Principal on leave")).toContainText("Active");
    await expect(delegationRow(page, "Principal on leave")).toContainText("Priya Dlg");
    await noOverflow(page, "delegations");
  });

  test("Planner submits requests; nobody decides their own (AC-07)", async ({ page }) => {
    await login(page, "dlg.planner");
    const built = await buildAcademics(page, ids.A, "D1");
    Object.assign(fx, {
      yearId: built.year.id, configId: built.config.id, classId: built.klass.id,
      sectionA: built.sections[0].id, sectionB: built.sections[1].id,
    });
    await submitPlan(page, "approve", "SECTION", fx.sectionA, 40);
    await submitPlan(page, "reject", "SECTION", fx.sectionB, 30);
    await submitPlan(page, "withdraw", "CLASS", fx.classId, 70);
    await submitPlan(page, "interrupted", "SCHOOL", null, 200);

    await open(page, "withdraw");
    await expect(page.getByText("You made this request, so someone else must decide it.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
    const self = await orgApi(page, "POST", ids.A.org, `approvals/${plans.withdraw.request}/approve?school_id=${ids.A.school}`, { remarks: null });
    expect(self.status).toBe(403);
    await act(page, "Cancel request", "Cancel request");
    await expect(page.getByText("The request was cancelled.")).toBeVisible();
    expect((await readPlan(page, "withdraw")).status).toBe("DRAFT");
    await shot(page, "sch014-withdrawn");
  });

  test("Delegate sees covered requests, approves in one action and rejects (AC-07, AC-09)", async ({ page }) => {
    await login(page, "dlg.delegate");
    await page.goto(`/trusts/${ids.A.org}/approvals`);
    const table = page.getByRole("table", { name: "Approval requests" });
    await expect(table).toContainText(`Request ID#${plans.approve.request}Request Type`);
    await shot(page, "sch014-delegate-list");
    // The delegate gained no academic access.
    const academic = await schoolApi(page, "GET", ids.A, `capacity-plans?academic_year_id=${fx.yearId}`);
    expect(academic.status).toBe(403);

    await open(page, "approve");
    await expect(page.getByText("No decisions recorded")).toBeVisible();
    await noOverflow(page, "approval-detail");
    await act(page, "Approve", "Approve");
    await expect(page.getByText("Approved. The capacity plan is now in effect.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
    await shot(page, "sch014-delegate-approved");

    await open(page, "reject");
    await act(page, "Reject", "Reject");
    await expect(page.getByText("The request was rejected.")).toBeVisible();

    await login(page, "dlg.principal");
    expect((await readPlan(page, "approve")).status).toBe("APPROVED");
    expect((await readPlan(page, "reject")).status).toBe("REJECTED");
  });

  test("An interrupted completion is shown and can be completed (AC-07)", async ({ page }) => {
    await login(page, "dlg.delegate");
    await open(page, "interrupted");
    await page.route("**/capacity-plans/*/approve", (route) => route.abort(), { times: 1 });
    await act(page, "Approve", "Approve");
    await expect(page.getByText("Approved, not yet completed")).toBeVisible();
    await expect(page.getByRole("button", { name: "Complete", exact: true })).toBeVisible();
    await shot(page, "sch014-incomplete");
    await act(page, "Complete", "Complete");
    await expect(page.getByText("Approval completed. The capacity plan is now in effect.")).toBeVisible();
    await expect(page.getByText("Approved, not yet completed")).toHaveCount(0);
  });

  test("Revocation takes effect on an open screen; other requests stay out of reach (AC-05, AC-08)", async ({ page, browser }) => {
    await login(page, "dlg.planner");
    await submitPlan(page, "revoked", "SECTION", fx.sectionB, 31);
    // The withdrawn plan is a draft again: raise it above the threshold and send it once more.
    const draft = await readPlan(page, "withdraw");
    const raised = await schoolApi(page, "PATCH", ids.A, `capacity-plans/${draft.id}`, { expected_row_version: draft.row_version, planned_capacity: 500 });
    expect(raised.status, JSON.stringify(raised.json)).toBe(200);
    const resent = await schoolApi(page, "POST", ids.A, `capacity-plans/${draft.id}/submit`, { expected_row_version: asJson(raised).row_version, reason: "More seats" });
    expect(resent.status, JSON.stringify(resent.json)).toBe(200);
    plans.large = { plan: draft.id, request: (resent.json as unknown as { approval_request_id: number }).approval_request_id };

    await login(page, "dlg.delegate");
    // Governed by the non-delegable threshold rule: not listed, not readable.
    await page.goto(`/trusts/${ids.A.org}/approvals`);
    const listed = page.getByRole("table", { name: "Approval requests" });
    await expect(listed).toContainText(`Request ID#${plans.revoked.request}Request Type`);
    await expect(listed).not.toContainText(`Request ID#${plans.large.request}Request Type`);
    await page.goto(requestUrl(plans.large.request));
    const unrelated = await orgApi(page, "GET", ids.A.org, `approvals/${plans.large.request}?school_id=${ids.A.school}`);
    console.log("delegate reading an uncovered request:", unrelated.status, JSON.stringify(unrelated.json));
    await page.waitForLoadState("networkidle");
    console.log("uncovered request page:", (await page.locator("main").innerText()).slice(0, 400));
    await shot(page, "sch014-uncovered-request");
    expect([403, 404]).toContain(unrelated.status);
    await expect(page.getByRole("heading", { name: "Capacity plan" })).toHaveCount(0);
    await open(page, "revoked");
    await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeVisible();

    const other = await browser.newContext({ viewport: { width: 1280, height: 860 } });
    const principal = await other.newPage();
    await login(principal, "dlg.principal");
    await delegationTab(principal);
    await principal.getByRole("button", { name: "Revoke delegation to Deepa Dlg" }).click();
    await dialog(principal).getByLabel("Reason").fill("Principal is back");
    await dialog(principal).getByRole("button", { name: "Revoke delegation" }).click();
    await expect(principal.getByText("Delegation to Deepa Dlg revoked.")).toBeVisible();
    await expect(delegationRow(principal, "Principal on leave")).toContainText("Revoked");
    await expect(delegationRow(principal, "Principal on leave")).toContainText("Principal is back");
    await shot(principal, "sch014-revoked");
    await other.close();

    await act(page, "Approve", "Approve");
    await expect(page.getByRole("alert").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
    await shot(page, "sch014-refused-after-revocation");
    await login(page, "dlg.principal");
    expect((await readPlan(page, "revoked")).status).toBe("PENDING_APPROVAL");
  });

  test("An expired delegation is refused and shown as expired (AC-06, AC-08)", async ({ page }) => {
    await login(page, "dlg.principal");
    const rules = await orgApi(page, "GET", ids.A.org, `approval-policy-rules?school_id=${ids.A.school}`);
    const rule = (rules.json as unknown as { items: (Json & { rule_code: string })[] }).items.find((r) => r.rule_code === "SEATS")!;
    const members = await orgApi(page, "GET", ids.A.org, `members?school_id=${ids.A.school}&limit=100`);
    const deepa = (members.json as unknown as { items: { membership_id: number; first_name: string }[] }).items.find((m) => m.first_name === "Deepa")!;
    const ends = Date.now() + 25_000;
    const granted = await orgApi(page, "POST", ids.A.org, "approval-delegations", {
      approval_policy_rule_id: rule.id, recipient_membership_id: deepa.membership_id, permission_code: "academic_capacity.approve",
      scope_type: "SCHOOL", school_id: ids.A.school, reason: "Short cover", ends_at: new Date(ends).toISOString(), is_continuing: false,
    });
    expect(granted.status, JSON.stringify(granted.json)).toBe(201);

    await login(page, "dlg.delegate");
    await open(page, "revoked");
    await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeVisible();
    await page.waitForTimeout(Math.max(0, ends - Date.now()) + 4_000);
    await act(page, "Approve", "Approve");
    await expect(page.getByRole("alert").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
    await shot(page, "sch014-refused-after-expiry");

    await login(page, "dlg.principal");
    await delegationTab(page);
    await expect(delegationRow(page, "Short cover")).toContainText("Expired");
    expect((await readPlan(page, "revoked")).status).toBe("PENDING_APPROVAL");
  });

  test("An approval that expired before completion can only be rejected (AC-08)", async ({ page }) => {
    await login(page, "dlg.principal");
    const decided = await orgApi(page, "POST", ids.A.org, `approvals/${plans.revoked.request}/approve?school_id=${ids.A.school}`, { remarks: "ok" });
    expect(decided.status, JSON.stringify(decided.json)).toBe(200);
    await expireRequest(plans.revoked.request);

    await login(page, "dlg.planner");
    await open(page, "revoked");
    await expect(page.getByText(/authorised (person|approver) must/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Complete|Reject/ })).toHaveCount(0);

    await login(page, "dlg.principal");
    await open(page, "revoked");
    await expect(page.getByText(/expired before it was completed/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Complete", exact: true })).toHaveCount(0);
    await shot(page, "sch014-approval-expired");
    await act(page, "Reject and plan again", "Reject plan");
    await expect(page.getByText("The capacity plan was rejected. It can be planned and submitted again.")).toBeVisible();
    expect((await readPlan(page, "revoked")).status).toBe("REJECTED");
  });

  test("Another School's Principal and another Trust are refused (AC-10)", async ({ page }) => {
    await login(page, "dlg.beta");
    for (const path of [
      `approval-delegations?school_id=${ids.A.school}`,
      `approvals/${plans.large.request}?school_id=${ids.A.school}`,
      `approval-policy-rules?school_id=${ids.A.school}`,
    ]) {
      const refused = await orgApi(page, "GET", ids.A.org, path);
      expect([403, 404], `${path} -> ${refused.status}`).toContain(refused.status);
    }
    await page.goto(requestUrl(plans.large.request));
    await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
    await shot(page, "sch014-cross-school");

    await login(page, "dlg.other");
    const foreign = await apiFromPage(page, "GET", `/api/v1/organizations/${ids.A.org}/approval-delegations`);
    expect([403, 404]).toContain(foreign.status);
  });

  test("Retiring the rule ends its delegations; a mandatory Trust rule takes precedence (AC-02, AC-06)", async ({ page }) => {
    await login(page, "dlg.principal");
    await delegationTab(page);
    await grant(page, "Chetan Dlg", "Cover during audit");
    await page.getByRole("tab", { name: "Approval rules" }).click();
    for (const code of ["SEATS", "SEATS_LARGE"]) {
      const row = page.getByRole("row").filter({ has: page.getByText(code, { exact: true }) });
      await row.getByRole("button", { name: "Retire" }).click();
      await dialog(page).getByLabel("Reason for retiring").fill("Replaced by the Trust");
      await dialog(page).getByRole("button", { name: "Retire rule" }).click();
      await expect(page.getByText(`Rule "${code}" retired. History remains preserved.`)).toBeVisible();
    }
    await page.getByRole("tab", { name: "Approval delegation" }).click();
    await expect(delegationRow(page, "Cover during audit")).toContainText("Not in effect");
    await expect(delegationRow(page, "Cover during audit")).toContainText("no longer in force");

    await login(page, "dlg.admin");
    const made = await orgApi(page, "POST", ids.A.org, "approval-policy-rules", {
      scope_type: "TENANT", school_id: null, rule_code: "TRUST_SEATS", target_kind: "CAPACITY_PLAN", action_code: "APPROVE",
      create_permission: "academic.manage", approve_permission: "academic_capacity.approve", allow_delegation: true,
      validity_hours: 24, effective_from: ist(), change_reason: "Trust control", is_mandatory: true,
    });
    expect(made.status, JSON.stringify(made.json)).toBe(201);
    const rule = asJson(made);
    expect((await orgApi(page, "POST", ids.A.org, `approval-policy-rules/${rule.id}/activate`, { expected_row_version: rule.row_version })).status).toBe(200);
    const members = await orgApi(page, "GET", ids.A.org, "members?limit=100");
    const chetan = (members.json as unknown as { items: { membership_id: number; first_name: string }[] }).items.find((m) => m.first_name === "Chetan")!;
    const trustWide = await orgApi(page, "POST", ids.A.org, "approval-delegations", {
      approval_policy_rule_id: rule.id, recipient_membership_id: chetan.membership_id, permission_code: "academic_capacity.approve",
      scope_type: "TENANT", school_id: null, reason: "Trust-wide cover", ends_at: new Date(Date.now() + 86_400_000).toISOString(), is_continuing: false,
    });
    expect(trustWide.status, JSON.stringify(trustWide.json)).toBe(201);

    await login(page, "dlg.principal");
    await page.goto(settingsUrl());
    await expect(page.getByText("A mandatory Trust rule is in force.", { exact: false })).toBeVisible();
    const trustRow = page.getByRole("row").filter({ has: page.getByText("TRUST_SEATS", { exact: true }) });
    await expect(trustRow).toContainText("Inherited (read-only)");
    await page.getByRole("button", { name: "New School rule" }).click();
    await dialog(page).getByLabel("Rule code").fill("LOCAL_OVERRIDE");
    await dialog(page).getByLabel(/^Effective from/).fill(ist());
    await dialog(page).getByLabel("Change reason").fill("Attempt");
    await dialog(page).getByRole("button", { name: "Create draft rule" }).click();
    await expect(dialog(page).getByText(/mandatory/i).last()).toBeVisible();
    await shot(page, "sch014-mandatory-refusal");
    await page.keyboard.press("Escape");
    await page.getByRole("tab", { name: "Approval delegation" }).click();
    await expect(delegationRow(page, "Trust-wide cover")).toContainText("Trust-wide (read-only)");
    await expect(page.getByRole("button", { name: "Delegate approval" })).toHaveCount(0);
    await shot(page, "sch014-trust-wide");
  });
});
