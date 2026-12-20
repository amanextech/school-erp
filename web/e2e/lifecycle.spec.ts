/**
 * RISK-010 and the sign-out confirmation, reproduced by holding back one response each.
 * Runs inside infrastructure/e2e-environment.ps1 with seed-workspaces.py. Nothing here
 * waits for the page to "settle": each test decides when the held response arrives.
 */
import { expect, test, type Page } from "@playwright/test";

import { expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
const NEW_PW = `${PW} changed`;

async function login(page: Page, who: string, password = PW) {
  await signIn(page, who, password);
  await expectSignedIn(page);
}

/** Holds the matching response until the returned function is called. */
async function hold(page: Page, url: string) {
  let release = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  let calls = 0;
  await page.route(url, async (route) => {
    if (route.request().method() !== "GET") calls += 1;
    else if (url.includes("privacy-requests")) return route.continue();
    else calls += url.includes("/auth/") ? 1 : 0;
    const response = await route.fetch();
    await gate;
    await route.fulfill({ response });
  });
  return { release: () => release(), calls: () => calls };
}

const WORKSPACES = "**/api/v1/auth/workspaces";
const field = (page: Page, name: string) => page.getByLabel(name, { exact: true });
const entered = (page: Page) => expect(page.getByTestId("workspace-identity")).toBeVisible();

test.describe("RISK-010 page state through workspace initialization", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");

  test("no page content is mounted before the person is known", async ({ page }) => {
    await login(page, "ws.trust");
    const me = await hold(page, "**/api/v1/auth/me");
    await page.goto("/account/security");
    await expect(page.getByTestId("workspace-loading-shell")).toBeVisible();
    await expect(field(page, "Current password")).toHaveCount(0);
    me.release();
    await expect(field(page, "Current password")).toBeVisible();
  });

  test("typed input and validation survive a late workspace; password change is confirmed once", async ({ page }) => {
    await login(page, "ws.trust");
    const workspaces = await hold(page, WORKSPACES);
    await page.goto("/account/security");
    await field(page, "Current password").fill(PW);
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.getByText("Enter your current password.")).toHaveCount(0);
    const invalid = await field(page, "New password").getAttribute("aria-invalid");
    expect(invalid).toBe("true");
    await field(page, "New password").fill(NEW_PW);
    workspaces.release();
    await entered(page);
    await expect(field(page, "Current password")).toHaveValue(PW);
    await expect(field(page, "New password")).toHaveValue(NEW_PW);
    await expect(field(page, "New password")).toHaveAttribute("aria-invalid", "true");

    await field(page, "Confirm new password").fill(NEW_PW);
    const change = await hold(page, "**/api/v1/auth/password/change");
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.getByRole("button", { name: "Saving…" })).toBeDisabled();
    change.release();
    await expect(page.getByText("Your password was changed.")).toBeVisible();
    expect(change.calls()).toBe(1);
  });

  test("a data-rights request sent before the workspace arrives is confirmed once", async ({ page }) => {
    await login(page, "ws.school");
    const workspaces = await hold(page, WORKSPACES);
    await page.goto("/account/privacy");
    await field(page, "Request details").fill("Lifecycle regression request.");
    const submit = await hold(page, "**/api/v1/**/privacy-requests");
    // The list is already loaded; only the submission is counted and held from here.
    const button = page.getByRole("button", { name: /^(Submit request|Submitting…|Saving…)$/ });
    await button.click();
    await expect(button).toBeDisabled();
    workspaces.release();
    await entered(page);
    submit.release();
    await expect(page.getByText(/Request submitted\./)).toBeVisible();
    expect(submit.calls()).toBe(1);
    await expect(page.getByRole("table", { name: "My privacy requests" }).getByRole("row")).toHaveCount(2);
  });

  test("switching workspace discards page state and the previous School", async ({ page }) => {
    await login(page, "ws.multi");
    await page.getByTestId("workspace-picker").getByRole("button", { name: "Work in Workspace School Alpha" }).click();
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await page.getByRole("link", { name: "My account" }).first().click();
    await page.getByRole("link", { name: "Password and security" }).click();
    await field(page, "Current password").filter({ visible: true }).fill("typed in Alpha");
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Workspace School Beta — Workspace Trust One" });
    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByRole("combobox", { name: /switch workspace/i }).locator("option:checked")).toHaveText("Workspace School Beta — Workspace Trust One");
    await page.getByRole("link", { name: "My account" }).first().click();
    await page.getByRole("link", { name: "Password and security" }).click();
    await expect(field(page, "Current password").filter({ visible: true })).toHaveValue("");
  });

  test("sign-out is confirmed even when another request notices the ended session first", async ({ page }) => {
    // Not ws.trust: an earlier test changes that account's password.
    await login(page, "ws.school");
    await entered(page);
    const logout = await hold(page, "**/api/v1/auth/logout");
    await page.getByRole("button", { name: /^Sign out$/i }).first().click();
    await expect.poll(() => logout.calls()).toBe(1);
    // The server has ended the session; the tab regaining focus re-reads it and is refused.
    await expect(async () => {
      await page.evaluate(() => window.dispatchEvent(new Event("focus")));
      await expect(page).toHaveURL(/\/\?next=/, { timeout: 1000 });
    }).toPass();
    logout.release();
    await expect(page.getByText("You have signed out.").filter({ visible: true })).toBeVisible();
    await expect(page.getByText("Workspace School Alpha").filter({ visible: true })).toHaveCount(0);
    const me = await page.evaluate(async () => (await fetch("/api/v1/auth/me")).status);
    expect(me).toBe(401);
  });
});
