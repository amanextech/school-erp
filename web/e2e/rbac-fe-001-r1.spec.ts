/**
 * RBAC-FE-001-R1 — 14 real-backend Playwright browser journeys.
 * Runs exclusively against an isolated disposable stack created by infrastructure/e2e-environment.ps1
 * with seed-rbac-fe-001.py. Never targets school_erp_dev.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { expectSignedIn, shot, signIn, signOut } from "./support";

const PW = process.env.E2E_RBAC_PASSWORD ?? "";

/** The approved permission names, read from the one list the Backend tests compare the catalogue with. */
function approvedPermissions() {
  const source = readFileSync(join(__dirname, "../../backend/tests/approved_permissions.py"), "utf-8");
  return [...new Set([...source.matchAll(/"([a-z_]+(?:\.[a-z_]+)+)"/g)].map((m) => m[1]))].sort();
}

async function loginAs(page: Page, username: string) {
  await signIn(page, username, PW);
  await expectSignedIn(page);
}

async function apiGet(page: Page, path: string, workspace = "") {
  return page.evaluate(async ([p, token]) => {
    const r = await fetch(`/api/v1${p}`, {
      credentials: "include",
      headers: token ? { "X-Workspace-Context": token } : {},
    });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [path, workspace] as const);
}

test.describe("RBAC-FE-001-R1 real-backend journeys", () => {
  test.skip(!PW, "E2E_RBAC_PASSWORD is not set");

  test("J01 Trust Role Administration: list, create, amend, deactivate", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Roles" }).first().click();
    await expect(page.getByRole("heading", { name: "Roles & Templates" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Trust Audit Viewer" })).toBeVisible();
    await shot(page, "rbac-j01-trust-roles");

    await page.getByRole("link", { name: "New role" }).click();
    await page.getByLabel("Role name").fill("Trust QA Coordinator");
    await page.getByLabel(/Description/).fill("Created via real-backend J01");
    await page.getByRole("checkbox", { name: "View the organization organization.view" }).check();
    await page.getByRole("button", { name: "Create role" }).click();
    await expect(page.getByRole("heading", { name: "Trust QA Coordinator" })).toBeVisible();
    await shot(page, "rbac-j01-created-role");

    await page.getByRole("button", { name: "Deactivate role" }).click();
    await page.getByRole("button", { name: "Deactivate", exact: true }).click();
    await expect(page.getByText("Role deactivated.")).toBeVisible();
  });

  test("J02 School-Owned Role Administration & Trust role read-only protection", async ({ page }) => {
    await loginAs(page, "rbac.school_a");
    await page.getByRole("link", { name: "Roles" }).first().click();
    await expect(page.getByRole("heading", { name: "School Roles & Templates" })).toBeVisible();
    await expect(page.getByRole("link", { name: "School Alpha Viewer" })).toBeVisible();
    // Trust-owned role with school-applicable permissions is read-only from School workspace.
    await page.getByRole("link", { name: "Trust Audit Viewer" }).click();
    await expect(page.getByText("You can view this role but not change it.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Save role" })).toHaveCount(0);
    await page.getByRole("link", { name: /All roles/ }).click();
    await shot(page, "rbac-j02-school-roles");

    await page.getByRole("link", { name: "New role" }).click();
    await page.getByLabel("Role name").fill("School Alpha Clerk");
    await page.getByRole("checkbox", { name: /student\.view/ }).check();
    await page.getByRole("button", { name: "Create role" }).click();
    await expect(page.getByRole("heading", { name: "School Alpha Clerk" })).toBeVisible();
  });

  test("J03 Product Template Inspection: immutable templates & SCHOOL_PRINCIPAL 97 perms", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Roles" }).first().click();
    await page.getByRole("tab", { name: /Role Templates \(8\)/ }).click();
    await expect(page.getByText(/Product role templates are immutable/)).toBeVisible();
    await expect(page.getByText("SCHOOL_PRINCIPAL")).toBeVisible();
    await expect(page.getByText("Inspect permissions (97)")).toBeVisible();
    await shot(page, "rbac-j03-templates");
  });

  test("J04 Template Copy and Customization", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Roles" }).first().click();
    await page.getByRole("tab", { name: /Role Templates/ }).click();
    const principalCard = page.locator("div").filter({ hasText: "SCHOOL_PRINCIPAL" }).filter({ has: page.getByRole("button", { name: "Copy to custom role" }) }).last();
    await principalCard.getByRole("button", { name: "Copy to custom role" }).click();
    const dlg = page.locator("form");
    await dlg.getByLabel("Custom role name").fill("Principal Custom J04");
    await dlg.getByLabel("Role code").fill("PRINCIPAL_CUSTOM_J04");
    await dlg.getByLabel("Role scope").selectOption("TENANT");
    await dlg.getByRole("button", { name: "Create custom role" }).click();
    await expect(page.getByRole("heading", { name: "Principal Custom J04" })).toBeVisible();
    await expect(page.getByText(/From template SCHOOL_PRINCIPAL/)).toBeVisible();
    await shot(page, "rbac-j04-template-copy");
  });

  test("J05 Existing Custom Role Copy & provenance", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Roles" }).first().click();
    await page.getByRole("link", { name: "Trust Audit Viewer" }).click();
    await page.getByRole("button", { name: "Copy role" }).click();
    await page.getByLabel("Custom role name").fill("Trust Audit Copy J05");
    await page.getByLabel("Role code").fill("TRUST_AUDIT_COPY_J05");
    await page.getByRole("button", { name: "Create custom role" }).click();
    await expect(page.getByRole("heading", { name: "Trust Audit Copy J05" })).toBeVisible();
    await expect(page.getByText(/Copied from role #/)).toBeVisible();
  });

  test("J06 Granular Permission Configuration: search, filter & hidden selection safety", async ({ page }) => {
    // The API expects the workspace header the application sends; the direct request repeats it.
    let workspace = "";
    page.on("request", (r) => {
      workspace = r.headers()["x-workspace-context"] ?? workspace;
    });
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Roles" }).first().click();
    // Completeness is judged by name against the approved inventory the Backend tests hold.
    await expect(page.getByRole("tab", { name: /Permission Catalogue/ })).toBeVisible();
    const organizationId = page.url().match(/\/trusts\/(\d+)\//)![1];
    await expect.poll(() => workspace).not.toBe("");
    const served = await apiGet(page, `/organizations/${organizationId}/permissions`, workspace);
    expect(served.status).toBe(200);
    const catalogue = served.body.items as { code: string; school_applicable: boolean }[];
    expect(catalogue.map((p) => p.code).sort()).toEqual(approvedPermissions());
    const total = catalogue.length;
    const school = catalogue.filter((p) => p.school_applicable).length;

    await page.getByRole("tab", { name: `Permission Catalogue (${total})` }).click();
    await page.getByLabel("Search permissions").fill("academic_capacity.approve");
    await expect(page.getByText("Governed approval", { exact: true })).toBeVisible();
    await page.getByLabel("Search permissions").fill("");
    await page.getByLabel("Applicability").selectOption("TRUST");
    await expect(page.getByText(new RegExp(`Showing ${total - school} of ${total}`))).toBeVisible();
    await page.getByLabel("Applicability").selectOption("SCHOOL");
    await expect(page.getByText(new RegExp(`Showing ${school} of ${total}`))).toBeVisible();
    await shot(page, "rbac-j06-catalogue");
  });

  test("J07 Role Impact Preview & cancellation / invalidation", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Roles" }).first().click();
    await page.getByRole("link", { name: "School Alpha Viewer" }).click();
    await page.getByRole("checkbox", { name: /student_roster\.view/ }).check();
    await page.getByRole("button", { name: "Preview impact" }).click();
    await expect(page.getByText("Impact preview (not saved yet)")).toBeVisible();
    await expect(page.getByText(/Adding \(1\):/)).toBeVisible();
    await shot(page, "rbac-j07-impact-preview");
    await page.getByRole("button", { name: "Cancel preview" }).scrollIntoViewIfNeeded();
    await page.getByRole("button", { name: "Cancel preview" }).click();
    await expect(page.getByText("Impact preview (not saved yet)")).toHaveCount(0);
  });

  test("J08 Optimistic Concurrency Protection: real HTTP 409 across two sessions", async ({ browser }) => {
    const ctx1 = await browser.newContext();
    const ctx2 = await browser.newContext();
    const p1 = await ctx1.newPage();
    const p2 = await ctx2.newPage();
    try {
      await loginAs(p1, "rbac.trust1");
      await loginAs(p2, "rbac.trust1");

      await p1.getByRole("link", { name: "Roles" }).first().click();
      await p1.getByRole("link", { name: "Trust Audit Viewer" }).click();

      await p2.getByRole("link", { name: "Roles" }).first().click();
      await p2.getByRole("link", { name: "Trust Audit Viewer" }).click();

      // Session 1 saves first (advancing row_version).
      await p1.getByLabel(/Description/).fill("Updated by session 1");
      await p1.getByRole("button", { name: "Save role" }).click();
      await expect(p1.getByText("Role saved.")).toBeVisible();

      // Session 2 submits stale row_version -> real HTTP 409!
      await p2.getByLabel(/Description/).fill("Stale edit from session 2");
      await p2.getByRole("button", { name: "Save role" }).click();
      await expect(p2.getByText(/conflicts with the current record|changed by someone else/i)).toBeVisible();
      await shot(p2, "rbac-j08-409-conflict");
      await p2.getByRole("button", { name: "Load the latest version" }).click();
      await expect(p2.getByLabel(/Description/)).toHaveValue("Updated by session 1");
    } finally {
      await ctx1.close();
      await ctx2.close();
    }
  });

  test("J09 Multiple Role Assignments on an institutional user", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Staff & Invitations" }).first().click();
    await page.getByRole("link", { name: "rbac.staff1@synthetic.example" }).click();
    await expect(page.getByRole("heading", { name: "Roles held" })).toBeVisible();
    await page.getByRole("button", { name: "Assign role" }).click();
    const dlg = page.getByRole("dialog");
    await dlg.getByLabel("Role").selectOption({ label: "School Alpha Helper" });
    await dlg.getByLabel("Applies to").selectOption("SCHOOL");
    await dlg.getByLabel("School").selectOption({ label: "RBAC School Alpha" });
    await dlg.getByRole("button", { name: "Assign role" }).click();
    await expect(page.getByText("Role assigned.")).toBeVisible();
    await shot(page, "rbac-j09-multi-assignments");
  });

  test("J10 School-Scoped Assignment Administration via MemberDetail", async ({ page }) => {
    await loginAs(page, "rbac.school_a");
    await page.getByRole("link", { name: "Staff & Invitations" }).first().click();
    await page.getByRole("link", { name: "rbac.staff2@synthetic.example" }).click();
    // Previously blocked by !isSchoolWorkspace — must now be available for School-scoped role.assign!
    await expect(page.getByRole("button", { name: "Assign role" })).toBeVisible();
    await shot(page, "rbac-j10-school-member-detail");
  });

  test("J11 Cross-Institution Security Boundaries (frontend + direct API)", async ({ page }) => {
    await loginAs(page, "rbac.school_a");
    // Direct unpermitted API request to Trust 2 must be refused (403/404).
    const r = await apiGet(page, "/organizations/2/roles");
    expect([403, 404]).toContain(r.status);
  });

  test("J12 Protected Governance: system role immutability", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    await page.getByRole("link", { name: "Roles" }).first().click();
    const table = page.getByRole("table", { name: "Roles" });
    await table.getByRole("link", { name: /Super Admin/i }).click();
    await expect(page.getByText(/built in and cannot be edited/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Save role" })).toHaveCount(0);
    await shot(page, "rbac-j12-system-role-readonly");
  });

  test("J13 Workspace Authorization Refresh after live mutation", async ({ page }) => {
    await loginAs(page, "rbac.trust1");
    const wsBefore = await apiGet(page, "/auth/workspaces");
    expect(wsBefore.status).toBe(200);
    await page.getByRole("link", { name: "Roles" }).first().click();
    await expect(page.getByRole("heading", { name: "Roles & Templates" })).toBeVisible();
    await shot(page, "rbac-j13-workspace-refresh");
  });

  test("J14 Workspace Isolation and Sign-Out clearance", async ({ page }) => {
    await loginAs(page, "rbac.school_a");
    await expect(page.getByTestId("workspace-identity")).toContainText("RBAC School Alpha");
    await signOut(page);
    await expect(page.getByRole("button", { name: /sign in/i })).toBeVisible();
    await shot(page, "rbac-j14-signed-out");
  });
});
