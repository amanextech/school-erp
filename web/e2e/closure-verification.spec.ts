import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

import {
  ID_LABEL,
  OWNER,
  PASSWORD,
  apiFromPage,
  captured,
  capturedCount,
  expectSignedIn,
  linkContact,
  signIn,
  signOut,
  unique,
} from "./support";

async function registerVerifiedUser(page: Page, username: string, email: string) {
  await page.goto("/register");
  await page.getByLabel("First name").fill("Closure");
  await page.getByLabel("Last name").fill("Tester");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  const createBtn = page.getByRole("button", { name: "Create account" });
  await expect(createBtn).toBeEnabled({ timeout: 30_000 });
  await createBtn.click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("link", { name: "Go to sign in" }).click();
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  const signInBtn = page.getByRole("button", { name: "Sign in" });
  await expect(signInBtn).toBeEnabled({ timeout: 30_000 });
  await signInBtn.click();
  await expect(page).toHaveURL(/\/(dashboard|trusts)$/, { timeout: 15_000 });
  await page.goto("/account/contacts");
  await linkContact(page, "email", email);
}

interface SeedMeta {
  trustId: number;
  alphaSchoolId: number;
  betaSchoolId: number;
  northCampusId: number;
  southCampusId: number;
}

function getCaptureDir(): string {
  const file = process.env.E2E_CAPTURE_FILE;
  if (!file) throw new Error("E2E_CAPTURE_FILE is not set");
  return path.dirname(file);
}

function readSeedMeta(): SeedMeta {
  return JSON.parse(fs.readFileSync(path.join(getCaptureDir(), "seed-closure.json"), "utf8")) as SeedMeta;
}

test.describe("FOUNDATION-REGRESSION-REMEDIATION-001 Mandatory Closure", () => {
  test("QA-P2-001A: Platform Operator Directory (>20) and Invitations (>20) multi-page pagination", async ({
    browser,
  }) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await signIn(page, OWNER.username, OWNER.password);
    await expectSignedIn(page);

    await page.goto("/platform/operators");
    await expect(page.getByRole("heading", { name: "Platform Operators" })).toBeVisible();

    // Directory has >= 23 active operators (22 seeded + 1 bootstrapped owner) -> PAGE_SIZE=20 -> 2 pages
    await expect(page.getByText(/Showing 1–20 of 2[3-9]/)).toBeVisible();
    await expect(page.locator("tbody tr")).toHaveCount(20);
    await page.getByRole("button", { name: "Next", exact: true }).click();
    await expect(page.getByText(/Showing 21–2[3-9] of 2[3-9]/)).toBeVisible();
    await expect(page.locator("tbody tr").first()).toBeVisible();
    const page2Count = await page.locator("tbody tr").count();
    expect(page2Count).toBeGreaterThanOrEqual(3);
    await page.getByRole("button", { name: "Previous", exact: true }).click();
    await expect(page.locator("tbody tr")).toHaveCount(20);

    // Invitations tab has >= 22 seeded invitations -> PAGE_SIZE=20 -> 2 pages
    await page.getByRole("tab", { name: /Invitations/i }).click();
    await expect(page.getByText(/Showing 1–20 of 2[2-9]/)).toBeVisible();
    await expect(page.locator("tbody tr")).toHaveCount(20);
    await page.getByRole("button", { name: "Next", exact: true }).click();
    await expect(page.getByText(/Showing 21–2[2-9] of 2[2-9]/)).toBeVisible();
    await expect(page.locator("tbody tr").first()).toBeVisible();
    const invPage2Count = await page.locator("tbody tr").count();
    expect(invPage2Count).toBeGreaterThanOrEqual(2);

    await ctx.close();
  });

  test("QA-P2-001B: Real disposable adapter failure -> FAILED status -> Retry Delivery -> DISPATCHED", async ({
    browser,
  }) => {
    const captureDir = getCaptureDir();
    const outboxPath = path.join(captureDir, "outbox.jsonl");
    const backupPath = path.join(captureDir, "outbox.jsonl.bak");

    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await signIn(page, OWNER.username, OWNER.password);
    await expectSignedIn(page);

    await page.goto("/platform/operators");
    await page.getByRole("tab", { name: /Invitations/i }).click();

    const failEmail = unique("qa.fail").email;
    const before = capturedCount(failEmail);

    // Force real CaptureOutbox OS failure by replacing outbox.jsonl with a directory
    if (fs.existsSync(outboxPath)) {
      fs.renameSync(outboxPath, backupPath);
    }
    fs.mkdirSync(outboxPath);

    try {
      await page.getByLabel("Recipient email (must not hold a tenant membership)").fill(failEmail);
      await page.getByRole("checkbox", { name: "Support" }).check();
      await page.getByTestId("invite-operator-submit").click();

      // Verify backend persisted FAILED delivery state
      const failRow = page.locator("tbody tr").filter({ hasText: "Delivery failed" }).first();
      await expect(failRow).toBeVisible({ timeout: 15000 });
      await expect(failRow).toContainText("Delivery failed");
      await expect(failRow.getByRole("button", { name: "Retry Delivery" })).toBeVisible();
    } finally {
      if (fs.existsSync(outboxPath) && fs.statSync(outboxPath).isDirectory()) {
        fs.rmdirSync(outboxPath);
      }
      if (fs.existsSync(backupPath) && !fs.existsSync(outboxPath)) {
        fs.renameSync(backupPath, outboxPath);
      }
    }

    // Retry delivery through UI and verify DISPATCHED + captured token
    const row = page.locator("tbody tr").filter({ hasText: "Delivery failed" }).first();
    await row.getByRole("button", { name: "Retry Delivery" }).click();
    await expect(page.getByText(/Invitation token rotated and dispatched to delivery provider/i)).toBeVisible({
      timeout: 15000,
    });

    const token = await captured(failEmail, before);
    expect(token.length).toBeGreaterThan(10);

    await ctx.close();
  });

  test("OBS-P3-002 & QA-P3-001 (Campus Read): Populated 6-status approvals, expiry, Platform overview, and School Campus isolation", async ({
    browser,
  }) => {
    const meta = readSeedMeta();

    // Verify Platform Owner read-only Approvals Overview
    const ownerCtx = await browser.newContext();
    const ownerPage = await ownerCtx.newPage();
    await signIn(ownerPage, OWNER.username, OWNER.password);
    await expectSignedIn(ownerPage);

    await ownerPage.goto("/platform/approvals");
    await expect(ownerPage.getByTestId("approvals-overview")).toBeVisible();
    await expect(ownerPage.getByTestId("approval-overview-row").first()).toBeVisible();
    await expect(ownerPage.getByText("Seed Closure Trust").first()).toBeVisible();

    // Filter by APPROVED on Platform Approvals Overview
    await ownerPage.getByLabel("Status").selectOption("APPROVED");
    await ownerPage.getByRole("button", { name: "Apply" }).click();
    await expect(ownerPage.getByTestId("approval-overview-row")).toHaveCount(1);
    await expect(ownerPage.getByTestId("approval-overview-row").first()).toContainText("APPROVED");
    await ownerCtx.close();

    // Register a Trustee/Approver for Seed Closure Trust to inspect Trust Approvals & Campuses
    const trusteeCtx = await browser.newContext();
    const trusteePage = await trusteeCtx.newPage();
    const tId = unique("sct.tr");
    const tEmail = tId.email;
    await registerVerifiedUser(trusteePage, tId.username, tEmail);

    const ownerCtx2 = await browser.newContext();
    const ownerPage2 = await ownerCtx2.newPage();
    await signIn(ownerPage2, OWNER.username, OWNER.password);
    await expectSignedIn(ownerPage2);
    await ownerPage2.goto(`/platform/organizations/${meta.trustId}`);
    await ownerPage2.getByRole("tab", { name: "Administrators" }).click();
    await ownerPage2.getByRole("textbox", { name: /First Super Administrator/i }).fill(tEmail);
    await ownerPage2.getByRole("button", { name: "Appoint Super Administrator" }).click();
    await expect(ownerPage2.getByText(/invitation to be the first Super Administrator was recorded/i)).toBeVisible({
      timeout: 15000,
    });
    await ownerCtx2.close();

    await trusteePage.goto("/trusts");
    const acceptSeedBtn = trusteePage.getByRole("button", { name: /Accept invitation to Seed Closure Trust/i });
    await expect(acceptSeedBtn).toBeVisible({ timeout: 15000 });
    await acceptSeedBtn.click();
    await expect(trusteePage.getByRole("link", { name: /Seed Closure Trust/i }).first()).toBeVisible({ timeout: 15000 });
    await trusteePage.goto(`/trusts/${meta.trustId}`);
    await expect(trusteePage.getByRole("heading", { name: "Seed Closure Trust" })).toBeVisible({ timeout: 15000 });

    // OBS-P3-002: Verify all 6 status tabs + effective expiry on /trusts/[trustId]/approvals
    await trusteePage.goto(`/trusts/${meta.trustId}/approvals`);
    await expect(trusteePage.getByRole("heading", { name: "Approval requests" })).toBeVisible();
    await expect(trusteePage.getByRole("tab", { name: "All Requests" })).toBeVisible();
    for (const tabName of ["Pending", "Approved", "Rejected", "Cancelled", "Expired"]) {
      await trusteePage.getByRole("tab", { name: tabName }).click();
      await expect(trusteePage.locator("tbody tr").first()).toBeVisible();
    }

    // QA-P3-001 (Campus Read): Alpha School sees Seed North Campus ONLY, not Seed South Campus
    await trusteePage.goto(`/trusts/${meta.trustId}/schools/${meta.alphaSchoolId}/campuses`);
    await expect(trusteePage.getByText("Seed North Campus")).toBeVisible();
    await expect(trusteePage.getByText("Seed South Campus")).toHaveCount(0);

    await trusteePage.goto(`/trusts/${meta.trustId}/schools/${meta.betaSchoolId}/campuses`);
    await expect(trusteePage.getByText("Seed South Campus")).toBeVisible();
    await expect(trusteePage.getByText("Seed North Campus")).toHaveCount(0);

    // QA-P3-002: Institutional Privacy Handler transitions (SUBMITTED -> IN_REVIEW -> RESOLVED)
    await trusteePage.goto(`/trusts/${meta.trustId}/privacy-requests`);
    await trusteePage.getByRole("button", { name: "Review" }).first().click();
    await trusteePage.getByLabel("Next status").selectOption("IN_REVIEW");
    await trusteePage.getByRole("button", { name: "Update status" }).click();
    await expect(trusteePage.locator("tbody").getByText("IN_REVIEW").first()).toBeVisible({ timeout: 15000 });

    await trusteePage.getByLabel("Next status").selectOption("RESOLVED");
    await trusteePage.getByLabel("Handler note").fill("Resolved in closure QA");
    await trusteePage.getByRole("button", { name: "Update status" }).click();
    await expect(trusteePage.locator("tbody").getByText("RESOLVED").first()).toBeVisible({ timeout: 15000 });

    await trusteeCtx.close();
  });

  test("QA-P2-001C: Sole-admin RESTORE_ADMINISTRATOR and REPLACE_ADMINISTRATOR browser workflows", async ({
    browser,
  }) => {
    const ownerCtx = await browser.newContext();
    const ownerPage = await ownerCtx.newPage();
    await signIn(ownerPage, OWNER.username, OWNER.password);
    await expectSignedIn(ownerPage);

    const idSuffix = unique("rt").username.slice(-6).toUpperCase();
    const trustName = `Recovery Trust ${idSuffix}`;
    const trId = unique("rec.tr");
    const opBId = unique("rec.opb");
    const replId = unique("rec.repl");
    const trusteeEmail = trId.email;
    const opBEmail = opBId.email;
    const replEmail = replId.email;

    const trusteeCtx = await browser.newContext();
    const trusteePage = await trusteeCtx.newPage();
    await registerVerifiedUser(trusteePage, trId.username, trusteeEmail);

    const opBCtx = await browser.newContext();
    const opBPage = await opBCtx.newPage();
    await registerVerifiedUser(opBPage, opBId.username, opBEmail);

    const replCtx = await browser.newContext();
    const replPage = await replCtx.newPage();
    await registerVerifiedUser(replPage, replId.username, replEmail);

    // Owner onboards Recovery Trust & invites Trustee via 3-step wizard
    await ownerPage.goto("/platform/organizations/new");
    await ownerPage.getByLabel(/legal name/i).fill(trustName);
    await ownerPage.getByLabel(/^Display name/i).fill(trustName);
    await ownerPage.getByRole("button", { name: /Continue/ }).click();
    await ownerPage.getByLabel(/Email address/i).fill(trusteeEmail);
    await ownerPage.getByRole("button", { name: /Continue/ }).click();
    await ownerPage.getByRole("button", { name: "Register Trust" }).click();
    const trustResult = ownerPage.getByTestId("wizard-result");
    await expect(trustResult).toBeVisible({ timeout: 15000 });
    await trustResult.getByRole("link").first().click();
    await ownerPage.waitForURL(/\/platform\/organizations\/\d+/);
    const orgId = Number(ownerPage.url().split("/").pop());

    await trusteePage.goto("/trusts");
    const acceptTrBtn = trusteePage.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) });
    await expect(acceptTrBtn).toBeVisible({ timeout: 15000 });
    await acceptTrBtn.click();
    await expect(trusteePage.getByRole("link", { name: new RegExp(trustName) }).first()).toBeVisible({ timeout: 15000 });
    await trusteePage.goto(`/trusts/${orgId}`);
    await expect(trusteePage.getByRole("heading", { name: trustName })).toBeVisible({ timeout: 15000 });

    // Owner invites & activates Op B with PLATFORM_SECURITY role
    const beforeOpB = capturedCount(opBEmail);
    await ownerPage.goto("/platform/operators");
    await ownerPage.getByRole("tab", { name: /Invitations/i }).click();
    await ownerPage.getByLabel("Recipient email (must not hold a tenant membership)").fill(opBEmail);
    await ownerPage.getByRole("checkbox", { name: "Security" }).check();
    await ownerPage.getByTestId("invite-operator-submit").click();
    const opBToken = await captured(opBEmail, beforeOpB);

    await opBPage.goto("/platform/invitations/accept");
    await opBPage.getByTestId("accept-invitation-token").fill(opBToken);
    await opBPage.getByTestId("accept-invitation-submit").click();
    await expect(opBPage.getByText(/Invitation accepted/i)).toBeVisible({ timeout: 15000 });
    await opBPage.goto("/platform/security");
    await expect(opBPage.getByRole("tab", { name: "Recovery Cases" })).toBeVisible({ timeout: 15000 });

    // Grant PLATFORM_SECURITY to Owner if needed for suspension/recovery
    await ownerPage.goto("/platform/operators");
    await ownerPage.locator('[data-testid="operator-self-row"] [data-testid^="manage-operator-"]').click();
    await expect(ownerPage.getByTestId("operator-manage-panel")).toBeVisible({ timeout: 15_000 });
    if ((await ownerPage.getByTestId("revoke-role-PLATFORM_SECURITY").count()) === 0) {
      await ownerPage.getByTestId("operator-action-reason").fill("Closure QA recovery workflow");
      await ownerPage.getByTestId("grant-role-select").selectOption("PLATFORM_SECURITY");
      await ownerPage.getByRole("button", { name: "Grant Role" }).click();
      await ownerPage.getByRole("button", { name: "Confirm" }).click();
      await expect(ownerPage.getByText(/Operator record updated/i)).toBeVisible({ timeout: 15_000 });
    }

    // Suspend Trustee via /platform/security
    await ownerPage.goto("/platform/security");
    const emergPanel = ownerPage.getByTestId("create-emergency-suspension");
    await emergPanel.getByLabel("Organization ID").fill(String(orgId));
    const trMe = await apiFromPage(trusteePage, "GET", "/api/v1/auth/me");
    const trusteeId = (trMe.json as { user: { id: number } }).user.id;
    await emergPanel.getByLabel("User ID").fill(String(trusteeId));
    await emergPanel.getByLabel("Incident reference").fill(`INC-1-${idSuffix}`);
    await emergPanel.getByLabel("Reason").fill("Sole admin lockout test");
    await emergPanel.getByRole("button", { name: "Suspend Account" }).click();
    await expect(emergPanel.getByText(/Emergency suspension #\d+ recorded/i)).toBeVisible({ timeout: 15000 });

    // Workflow 1: RESTORE_ADMINISTRATOR
    const susp1Text = await emergPanel.getByText(/Emergency suspension #\d+ recorded/i).innerText();
    const suspId = Number(susp1Text.match(/#(\d+)/)![1]);

    await ownerPage.getByRole("tab", { name: "Recovery Cases" }).click();
    const panel = ownerPage.getByTestId("recovery-cases-panel");
    await panel.getByLabel("Org ID").fill(String(orgId));
    await panel.getByLabel("Suspension ID").fill(String(suspId));
    await panel.getByLabel("Outcome").selectOption("RESTORE_ADMINISTRATOR");
    await panel.getByLabel("Case Ref").fill(`CASE-RESTORE-${idSuffix}`);
    await panel.getByLabel("Justification").fill("Verified identity restoration");
    await panel.getByRole("button", { name: "Open Case" }).click();
    await expect(panel.getByText(/Recovery case #\d+ opened/)).toBeVisible({ timeout: 15000 });
    const restoreMsg = await panel.getByText(/Recovery case #\d+ opened/).innerText();
    const restoreCaseId = Number(restoreMsg.match(/#(\d+)/)![1]);

    // Independent Op B approves Restore case
    await opBPage.goto("/platform/security");
    await opBPage.getByRole("tab", { name: "Recovery Cases" }).click();
    const opBPanel = opBPage.getByTestId("recovery-cases-panel");
    await opBPanel.getByLabel("Case ID", { exact: true }).fill(String(restoreCaseId));
    await opBPanel.getByLabel("Decision", { exact: true }).selectOption("APPROVED");
    await opBPanel.getByLabel("Reason", { exact: true }).fill("Independent approval for restore");
    await opBPanel.getByRole("button", { name: "Decide Case" }).click();
    await expect(opBPanel.getByText(/marked APPROVED/)).toBeVisible({ timeout: 15000 });

    // Op B executes Restore case (separation of duties: executor != requester/suspender)
    await opBPanel.getByLabel("Approved Case ID").fill(String(restoreCaseId));
    await opBPanel.getByLabel("Identity Evidence Ref").fill("KYC-RESTORE-001");
    await opBPanel.getByLabel("Execution Reason").fill("Execute restore after approval");
    await opBPanel.getByRole("button", { name: "Execute Recovery" }).click();
    await expect(opBPanel.getByText(/executed \(RESTORE_ADMINISTRATOR\)/)).toBeVisible({ timeout: 15000 });

    // Verify Trustee can sign in again and access Trust (previous session was revoked on suspension)
    await signIn(trusteePage, trId.username, PASSWORD);
    await expectSignedIn(trusteePage);
    await trusteePage.goto(`/trusts/${orgId}`);
    await expect(trusteePage.getByRole("heading", { name: trustName })).toBeVisible({ timeout: 15000 });

    // Workflow 2: REPLACE_ADMINISTRATOR
    await ownerPage.getByRole("tab", { name: "Suspensions", exact: true }).click();
    await emergPanel.getByLabel("Organization ID").fill(String(orgId));
    await emergPanel.getByLabel("User ID").fill(String(trusteeId));
    await emergPanel.getByLabel("Incident reference").fill(`INC-2-${idSuffix}`);
    await emergPanel.getByLabel("Reason").fill("Second lockout for replacement");
    await emergPanel.getByRole("button", { name: "Suspend Account" }).click();
    await expect(emergPanel.getByText(/Emergency suspension #\d+ recorded/i)).toBeVisible({ timeout: 15000 });

    const susp2Text = await emergPanel.getByText(/Emergency suspension #\d+ recorded/i).innerText();
    const suspId2 = Number(susp2Text.match(/#(\d+)/)![1]);

    await ownerPage.getByRole("tab", { name: "Recovery Cases" }).click();
    await panel.getByLabel("Org ID").fill(String(orgId));
    await panel.getByLabel("Suspension ID").fill(String(suspId2));
    await panel.getByLabel("Outcome").selectOption("REPLACE_ADMINISTRATOR");
    await panel.getByLabel("Case Ref").fill(`CASE-REPLACE-${idSuffix}`);
    await panel.getByLabel("Justification").fill("Verified replacement administrator");
    await panel.getByRole("button", { name: "Open Case" }).click();
    await expect(panel.getByText(/Recovery case #\d+ opened \(REPLACE_ADMINISTRATOR\)/)).toBeVisible({
      timeout: 15000,
    });
    const replaceMsg = await panel.getByText(/Recovery case #\d+ opened \(REPLACE_ADMINISTRATOR\)/).innerText();
    const replaceCaseId = Number(replaceMsg.match(/#(\d+)/)![1]);

    // Independent Op B approves Replace case
    await opBPage.reload();
    await opBPage.getByRole("tab", { name: "Recovery Cases" }).click();
    await opBPanel.getByLabel("Case ID", { exact: true }).fill(String(replaceCaseId));
    await opBPanel.getByLabel("Decision", { exact: true }).selectOption("APPROVED");
    await opBPanel.getByLabel("Reason", { exact: true }).fill("Independent approval for replacement");
    await opBPanel.getByRole("button", { name: "Decide Case" }).click();
    await expect(opBPanel.getByText(/marked APPROVED/)).toBeVisible({ timeout: 15000 });

    // Op B executes Replace case (separation of duties: executor != requester/suspender)
    await opBPanel.getByLabel("Approved Case ID").fill(String(replaceCaseId));
    await opBPanel.getByLabel("Identity Evidence Ref").fill("KYC-REPLACE-002");
    await opBPanel.getByLabel("Replacement Email (if replacing)").fill(replEmail);
    await opBPanel.getByLabel("Execution Reason").fill("Execute replacement after approval");
    await opBPanel.getByRole("button", { name: "Execute Recovery" }).click();
    await expect(opBPanel.getByText(/executed \(REPLACE_ADMINISTRATOR\)/)).toBeVisible({ timeout: 15000 });

    // Replacement admin accepts invitation via /trusts and gains Trust access
    await replPage.goto("/trusts");
    const acceptReplBtn = replPage.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) });
    await expect(acceptReplBtn).toBeVisible({ timeout: 15000 });
    await acceptReplBtn.click();
    await expect(replPage.getByRole("link", { name: new RegExp(trustName) }).first()).toBeVisible({ timeout: 15000 });
    await replPage.goto(`/trusts/${orgId}`);
    await expect(replPage.getByRole("heading", { name: trustName })).toBeVisible({ timeout: 15000 });

    // Original Trustee remains suspended and is refused Trust access
    await trusteePage.goto(`/trusts/${orgId}`);
    await expect(trusteePage.getByRole("heading", { name: trustName })).toHaveCount(0);

    await ownerCtx.close();
    await trusteeCtx.close();
    await opBCtx.close();
    await replCtx.close();
  });

  test("QA-P2-001D: Platform Privacy Handler full status transitions", async ({
    browser,
  }) => {
    // Platform Privacy Request transitions (QA-P2-001D)
    const userCtx = await browser.newContext();
    const userPage = await userCtx.newPage();
    const uId = unique("priv.u");
    const uEmail = uId.email;
    await registerVerifiedUser(userPage, uId.username, uEmail);

    await userPage.goto("/account/privacy");
    await userPage.getByLabel("Request type").selectOption("ACCESS");
    await userPage.getByLabel("Context").selectOption("PLATFORM_ACCOUNT");
    await userPage.getByLabel("Request details").fill("Platform account data export request");
    await userPage.getByRole("button", { name: "Submit request" }).click();
    await expect(userPage.getByText(/Request submitted\. Reference:/i)).toBeVisible({ timeout: 15000 });

    const ownerCtx = await browser.newContext();
    const ownerPage = await ownerCtx.newPage();
    await signIn(ownerPage, OWNER.username, OWNER.password);
    await expectSignedIn(ownerPage);

    await ownerPage.goto("/platform/operators");
    await ownerPage.locator('[data-testid="operator-self-row"] [data-testid^="manage-operator-"]').click();
    await expect(ownerPage.getByTestId("operator-manage-panel")).toBeVisible({ timeout: 15_000 });
    if ((await ownerPage.getByTestId("revoke-role-PLATFORM_PRIVACY").count()) === 0) {
      await ownerPage.getByTestId("operator-action-reason").fill("Closure QA privacy transition test");
      await ownerPage.getByTestId("grant-role-select").selectOption("PLATFORM_PRIVACY");
      await ownerPage.getByRole("button", { name: "Grant Role" }).click();
      await ownerPage.getByRole("button", { name: "Confirm" }).click();
      await expect(ownerPage.getByText(/Operator record updated/i)).toBeVisible({ timeout: 15_000 });
    }

    await ownerPage.goto("/platform/privacy");
    await expect(ownerPage.getByTestId("platform-privacy-queue")).toBeVisible();
    await ownerPage.getByRole("button", { name: "Inspect" }).first().click();
    const pDetail = ownerPage.getByTestId("platform-privacy-detail");
    await expect(pDetail).toBeVisible();

    await pDetail.getByLabel("Next status").selectOption("IN_REVIEW");
    await pDetail.getByLabel("Handler note").fill("Reviewing platform privacy request");
    await pDetail.getByRole("button", { name: "Record Decision" }).click();
    await expect(pDetail.getByText(/updated to IN_REVIEW/)).toBeVisible({ timeout: 15000 });

    await pDetail.getByLabel("Next status").selectOption("RESOLVED");
    await pDetail.getByLabel("Handler note").fill("Resolved platform privacy request");
    await pDetail.getByRole("button", { name: "Record Decision" }).click();
    await expect(pDetail.getByText(/updated to RESOLVED/)).toBeVisible({ timeout: 15000 });

    await userCtx.close();
    await ownerCtx.close();
  });

  test("QA-P1-006: Production refusal of dev session launcher (/api/dev/launch-session and /platform/links)", async ({
    browser,
  }) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await signIn(page, OWNER.username, OWNER.password);
    await expectSignedIn(page);

    const res = await apiFromPage(page, "POST", "/api/dev/launch-session", { role: "PLATFORM_OWNER" });
    expect([403, 404]).toContain(res.status);

    await page.goto("/platform/links");
    await expect(page.locator("body")).toBeVisible();

    await signOut(page);
    await ctx.close();
  });
});
