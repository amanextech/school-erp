/**
 * FE-WORKSPACE-001 browser acceptance: workspace discovery, selection, switching, isolation.
 * Runs only inside infrastructure/e2e-environment.ps1 with seed-workspaces.py. Request headers
 * are checked for presence only; token values are never logged or written anywhere.
 */
import { expect, test, type Page, type Request } from "@playwright/test";

import { expectSignedIn, shot, signIn, signOut, OWNER } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
const HEADER = "x-workspace-context";

type Seen = { method: string; path: string; hasContext: boolean };
function watch(page: Page) {
  const seen: Seen[] = [];
  const onRequest = (r: Request) => {
    const url = new URL(r.url());
    if (!url.pathname.startsWith("/api/v1/")) return;
    seen.push({ method: r.method(), path: url.pathname.replace("/api/v1", ""), hasContext: !!r.headers()[HEADER] });
  };
  page.on("request", onRequest);
  return {
    seen,
    count: (re: RegExp) => seen.filter((s) => re.test(s.path)).length,
    organizationCalls: () => seen.filter((s) => /^\/organizations\/\d+/.test(s.path)),
    reset: () => (seen.length = 0),
  };
}

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

const identity = (page: Page) => page.getByTestId("workspace-identity");

test.describe("FE-WORKSPACE-001", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");

  test("AC-01 single Trust workspace: direct entry, no picker, no switcher", async ({ page }) => {
    const net = watch(page);
    await login(page, "ws.trust");
    await expect(page.getByTestId("trustee-shell")).toBeVisible();
    await expect(identity(page)).toContainText("Workspace Trust One");
    await expect(identity(page)).toContainText("Trust");
    await expect(page.getByTestId("workspace-picker")).toHaveCount(0);
    await expect(page.getByTestId("workspace-switcher")).toHaveCount(0);
    expect(net.count(/^\/auth\/workspaces\/select$/)).toBe(1);
    // AC-05: every organization request carried the context.
    expect(net.organizationCalls().length).toBeGreaterThan(0);
    expect(net.organizationCalls().every((c) => c.hasContext)).toBe(true);
    await shot(page, "ws-single-trust");
  });

  test("AC-01 single School workspace: direct entry into the School shell", async ({ page }) => {
    const net = watch(page);
    await login(page, "ws.school");
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(identity(page)).toContainText("Workspace School Alpha");
    await expect(page.getByTestId("workspace-picker")).toHaveCount(0);
    await expect(page.getByTestId("workspace-switcher")).toHaveCount(0);
    expect(net.organizationCalls().every((c) => c.hasContext)).toBe(true);
  });

  test("AC-02/04/06 several Schools: choose, enter, switch, identity and navigation follow", async ({ page }) => {
    const net = watch(page);
    await login(page, "ws.multi");
    const picker = page.getByTestId("workspace-picker");
    await expect(picker).toBeVisible();
    // Nothing institutional was requested before a workspace was chosen.
    expect(net.organizationCalls()).toHaveLength(0);
    await expect(picker.getByRole("button", { name: "Work in Workspace School Alpha" })).toBeVisible();
    await expect(picker.getByRole("button", { name: "Work in Workspace School Beta" })).toBeVisible();
    await shot(page, "ws-picker-schools");

    await picker.getByRole("button", { name: "Work in Workspace School Alpha" }).click();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(identity(page)).toContainText("Workspace School Alpha");
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    await expect(switcher).toBeVisible();

    await switcher.selectOption({ label: "Workspace School Beta — Workspace Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(switcher).toHaveValue(/SCHOOL:\d+:\d+/);
    await expect(page.getByTestId("workspace-identity").locator("option:checked")).toContainText("Workspace School Beta");
    expect(net.count(/^\/auth\/workspaces\/select$/)).toBe(2);
    await shot(page, "ws-switched-school");
  });

  test("AC-03 Trust and School access: choose either, switch both ways", async ({ page }) => {
    await login(page, "ws.choice");
    const picker = page.getByTestId("workspace-picker");
    await expect(picker.getByRole("button", { name: /Work in Workspace Trust One \(Trust-wide\)/ })).toBeVisible();
    await picker.getByRole("button", { name: "Work in Workspace School Alpha" }).click();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    await switcher.selectOption({ label: "Workspace Trust One (Trust-wide)" });
    await expect(page.getByTestId("trustee-shell")).toBeVisible();
    await switcher.selectOption({ label: "Workspace School Alpha — Workspace Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
  });

  test("AC-07 a slow answer from the previous workspace is never shown after switching", async ({ page }) => {
    await login(page, "ws.multi");
    await page.getByRole("button", { name: "Work in Workspace School Beta" }).click();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    await expect(switcher).toBeVisible();
    // Hold every institutional answer back, switch to Alpha, then straight back to Beta
    // while Alpha's answers are still on their way.
    await page.route(/\/api\/v1\/organizations\//, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 2500));
      await route.continue().catch(() => undefined);
    });
    await switcher.selectOption({ label: "Workspace School Alpha — Workspace Trust One" });
    await switcher.selectOption({ label: "Workspace School Beta — Workspace Trust One" });
    await page.waitForTimeout(6000);
    await page.unroute(/\/api\/v1\/organizations\//);
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByTestId("workspace-identity").locator("option:checked")).toContainText("Workspace School Beta");
    expect(await page.locator("#school-shell-main").innerText()).not.toContain("Workspace School Alpha");
  });

  test("AC-08 unauthorized selection is refused by the server and shows nothing", async ({ page, context }) => {
    // Learn School Beta's id from an account that is allowed to see it.
    await login(page, "ws.multi");
    const listed = await page.evaluate(async () => (await fetch("/api/v1/auth/workspaces")).json());
    const beta = listed.workspaces.find((w: { school_name: string }) => w.school_name === "Workspace School Beta");
    expect(beta).toBeTruthy();
    await signOut(page);
    await context.clearCookies();

    await login(page, "ws.school");
    await expect(page.getByTestId("school-shell")).toBeVisible();
    const refused = await page.evaluate(async (b) => {
      const csrf = await (await fetch("/api/v1/auth/csrf")).json();
      const response = await fetch("/api/v1/auth/workspaces/select", {
        method: "POST",
        headers: { "Content-Type": "application/json", [csrf.header_name]: csrf.csrf_token },
        body: JSON.stringify({ organization_id: b.organization_id, scope_type: "SCHOOL", school_id: b.school_id }),
      });
      return { status: response.status, body: await response.text() };
    }, beta);
    expect(refused.status).toBe(403);
    expect(refused.body).not.toContain("context_token");

    // The same school reached by address shows nothing of Beta.
    await page.goto(`/trusts/${beta.organization_id}/schools/${beta.school_id}`);
    await page.waitForTimeout(1500);
    expect(await page.locator("body").innerText()).not.toContain("Workspace School Beta");
  });

  test("AC-09 refresh keeps the workspace the address names; AC-10 an invalid context recovers safely", async ({ page }) => {
    const net = watch(page);
    await login(page, "ws.multi");
    await page.getByRole("button", { name: "Work in Workspace School Beta" }).click();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await page.getByRole("link", { name: "School Profile" }).first().click();
    await expect(page).toHaveURL(/\/trusts\/\d+\/schools\/\d+$/);
    const profileUrl = page.url();
    await expect(page.locator("#school-shell-main").getByText("Workspace School Beta").first()).toBeVisible();
    await page.reload();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByTestId("workspace-switcher")).toBeVisible();
    await expect(page.getByTestId("workspace-identity").locator("option:checked")).toContainText("Workspace School Beta");
    // Nothing about the workspace is kept in browser storage.
    expect(await page.evaluate(() => window.sessionStorage.length + window.localStorage.length)).toBe(0);

    // On the dashboard the address does not name a workspace, so a refresh asks again.
    await page.goto("/dashboard");
    await expect(page.getByTestId("workspace-picker")).toBeVisible();

    // The server rejects the context once: the app asks for a fresh one and carries on.
    await page.getByRole("button", { name: "Work in Workspace School Beta" }).click();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    let rejected = false;
    await page.route(/\/api\/v1\/organizations\/\d+\/schools\/\d+$/, async (route) => {
      if (!rejected) {
        rejected = true;
        await route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ code: "WORKSPACE_CONTEXT_INVALID", message: "Not permitted." }) });
      } else await route.continue();
    });
    net.reset();
    await page.goto(profileUrl);
    await expect(page.getByTestId("school-shell")).toBeVisible({ timeout: 20_000 });
    await expect(page.locator("#school-shell-main").getByText("Workspace School Beta").first()).toBeVisible({ timeout: 20_000 });
    expect(rejected).toBe(true);
    expect(net.count(/^\/auth\/workspaces\/select$/)).toBeGreaterThanOrEqual(2);
  });

  test("AC-11 sign-out clears the workspace; the next person starts afresh", async ({ page }) => {
    await login(page, "ws.multi");
    await page.getByRole("button", { name: "Work in Workspace School Alpha" }).click();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await signOut(page);
    expect(await page.evaluate(() => window.sessionStorage.length + window.localStorage.length)).toBe(0);
    await page.goto("/dashboard");
    await expect(page.getByTestId("school-shell")).toHaveCount(0);
    // A different person on the same tab is not placed in the previous workspace.
    await login(page, "ws.choice");
    await expect(page.getByTestId("workspace-picker")).toBeVisible();
  });

  test("AC-12 a Platform Operator is unaffected", async ({ page }) => {
    const net = watch(page);
    await signIn(page, OWNER.username, OWNER.password);
    await expectSignedIn(page);
    await expect(page).toHaveURL(/\/platform/);
    await page.goto("/dashboard");
    await expect(page.getByTestId("workspace-switcher")).toHaveCount(0);
    await expect(page.getByTestId("workspace-picker")).toHaveCount(0);
    expect(net.count(/^\/auth\/workspaces/)).toBe(0);
  });

  test("a person with no workspace is told so", async ({ page }) => {
    await login(page, "ws.none");
    await expect(page.getByTestId("workspace-picker")).toHaveCount(0);
    await expect(page.getByTestId("workspace-switcher")).toHaveCount(0);
    await expect(page.getByText(/No active institution|No workspace available/i).first()).toBeVisible();
  });

  test("AC-13 mobile: choosing and switching are usable without horizontal scroll", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await login(page, "ws.multi");
    const picker = page.getByTestId("workspace-picker");
    await expect(picker).toBeVisible();
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(await overflow()).toBeLessThanOrEqual(1);
    await shot(page, "ws-picker-mobile");
    await picker.getByRole("button", { name: "Work in Workspace School Alpha" }).click();
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    await expect(switcher).toBeVisible();
    expect(await overflow()).toBeLessThanOrEqual(1);
    await switcher.focus();
    await expect(switcher).toBeFocused();
    await shot(page, "ws-switcher-mobile");
  });

  test("AC-13 tablet and keyboard: the picker can be operated by keyboard", async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 1024 });
    await login(page, "ws.multi");
    const first = page.getByRole("button", { name: "Work in Workspace School Alpha" });
    await first.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("school-shell")).toBeVisible();
  });
});
