/**
 * GROUP-A-UI-FIX-001 — single-step sign-in and server-side Turnstile, in the disposable stack.
 *
 * Run only with `infrastructure/e2e-environment.ps1 -Turnstile` (Cloudflare's published
 * always-pass TEST keys; FastAPI enforces Turnstile and redeems every token with Cloudflare's
 * real Siteverify endpoint). Nothing here touches the developer database.
 */
import { expect, test, type Page } from "@playwright/test";

import { ID_LABEL, OWNER, shot } from "./support";

const TURNSTILE = process.env.E2E_TURNSTILE === "1";

async function checkComplete(page: Page) {
  const botCheck = page.getByTestId("bot-check");
  await expect(botCheck).toBeVisible();
  await expect(botCheck).toContainText("Automated-access check complete.", { timeout: 20_000 });
}

async function loginCsrf(page: Page) {
  const response = await page.request.get("/api/v1/auth/login/csrf");
  expect(response.status()).toBe(200);
  return (await response.json()) as { csrf_token: string; header_name: string };
}

test.describe("GROUP-A-UI-FIX-001 sign-in", () => {
  test.skip(!TURNSTILE, "needs the -Turnstile disposable stack");

  test("both entry points show identifier, password and a live Turnstile check at once", async ({ page }) => {
    for (const entry of ["/platform", "/"] as const) {
      await page.goto(entry);
      await expect(page.getByLabel(ID_LABEL)).toBeVisible();
      await expect(page.getByLabel("Password", { exact: true })).toBeVisible();
      await expect(page.getByRole("button", { name: "Show password" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Continue" })).toHaveCount(0);
      await expect(page.getByRole("link", { name: "Forgot your password?" })).toBeVisible();
      // The status changes only when Cloudflare's script issues a token: a real widget.
      await checkComplete(page);
      const createAccount = page.getByRole("link", { name: "Create an account" });
      if (entry === "/platform") await expect(createAccount).toHaveCount(0);
      else await expect(createAccount.first()).toBeVisible();
      await shot(page, entry === "/platform" ? "group-a-platform-sign-in" : "group-a-institutional-sign-in");
    }
  });

  test("the server refuses a missing or malformed Turnstile token before any credential work", async ({ page }) => {
    await page.goto("/platform");
    const body = { identifier_type: "username", identifier: OWNER.username, password: "not the password" };

    let csrf = await loginCsrf(page);
    const missing = await page.request.post("/api/v1/auth/login/password", {
      headers: { [csrf.header_name]: csrf.csrf_token },
      data: body,
    });
    expect(missing.status()).toBe(403);
    expect((await missing.json()).code).toBe("BOT_CHECK_REQUIRED");

    csrf = await loginCsrf(page);
    const malformed = await page.request.post("/api/v1/auth/login/password", {
      headers: { [csrf.header_name]: csrf.csrf_token, "X-Turnstile-Token": "not a token!" },
      data: body,
    });
    expect(malformed.status()).toBe(403);
    expect((await malformed.json()).code).toBe("BOT_CHECK_FAILED");

    // Neither attempt created a session.
    expect((await page.request.get("/api/v1/auth/me")).status()).toBe(401);
  });

  test("a legitimate single-step sign-in sends the solved token and is accepted", async ({ page }) => {
    await page.goto("/platform");
    await page.getByLabel(ID_LABEL).fill(OWNER.username);
    await page.getByLabel("Password", { exact: true }).fill(OWNER.password);
    await checkComplete(page);
    const isLogin = (url: string, method: string) => url.endsWith("/api/v1/auth/login/password") && method === "POST";
    const request = page.waitForRequest((r) => isLogin(r.url(), r.method()));
    const response = page.waitForResponse((r) => isLogin(r.url(), r.request().method()));
    await page.getByRole("button", { name: "Sign in" }).click();
    expect((await request).headers()["x-turnstile-token"]).toBeTruthy();
    expect((await response).status()).toBe(200);
    // The synthetic owner lands on Platform Administration, or on email verification if
    // its email is not verified yet in this fresh stack; either way it is signed in.
    await expect(page).toHaveURL(/\/(platform|account\/contacts)(\?.*)?$/);
    expect((await page.request.get("/api/v1/auth/me")).status()).toBe(200);
    await shot(page, "group-a-after-sign-in");
  });
});
