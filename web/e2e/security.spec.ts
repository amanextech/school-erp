/**
 * SECURITY-FOUNDATION-001 in the real browser (desktop project).
 *
 * SEC-APP-001: the page and API security headers are actually sent and the Content Security
 * Policy is enforced without blocking the application. SEC-BOT-001 (only with the harness's
 * -Turnstile switch): the Turnstile widget appears only on public journeys, is solved with
 * Cloudflare's published test site key and verified with Cloudflare's real Siteverify endpoint
 * (always-pass test secret) on every protected step of the other specs; the API refuses
 * missing and malformed tokens. Steps checked
 * through fetch() from inside the page are marked "[api-layer]".
 */
import { expect, test, type Page } from "@playwright/test";

import { ID_LABEL, shot } from "./support";

const TURNSTILE = process.env.E2E_TURNSTILE === "1";
const CF = "https://challenges.cloudflare.com";

function cspViolations(page: Page) {
  const seen: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && /Content Security Policy/i.test(message.text())) {
      seen.push(message.text());
    }
  });
  return seen;
}

test("pages send the security headers and the CSP does not break them", async ({ page }) => {
  const violations = cspViolations(page);
  for (const route of ["/", "/platform", "/register", "/forgot-password", "/trusts"]) {
    const response = await page.goto(route);
    const headers = response!.headers();
    const csp = headers["content-security-policy"];
    expect(csp, route).toContain("frame-ancestors 'none'");
    expect(csp, route).toContain("object-src 'none'");
    expect(csp, route).toContain(`script-src 'self' 'unsafe-inline' ${CF}`);
    expect(csp, route).toContain(`frame-src ${CF}`);
    expect(csp, route).not.toContain("unsafe-eval");
    expect(headers["x-frame-options"]).toBe("DENY");
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["permissions-policy"]).toContain("camera=()");
    // Local HTTP: never pinned to HTTPS.
    expect(headers["strict-transport-security"]).toBeUndefined();
  }
  // The application hydrated under the policy: the sign-in form is interactive.
  await page.goto("/");
  await page.getByLabel(ID_LABEL).fill("synthetic.reader");
  await expect(page.getByLabel("Password", { exact: true })).toBeEditable();
  expect(violations).toEqual([]);
});

test("[api-layer] API responses carry the JSON-only policy and no-store", async ({ page }) => {
  await page.goto("/");
  const headers = await page.evaluate(async () => {
    const r = await fetch("/api/v1/auth/me");
    return {
      status: r.status,
      csp: r.headers.get("content-security-policy"),
      xfo: r.headers.get("x-frame-options"),
      cache: r.headers.get("cache-control"),
    };
  });
  expect(headers.status).toBe(401);
  expect(headers.csp).toContain("default-src 'none'");
  expect(headers.xfo).toBe("DENY");
  expect(headers.cache).toBe("no-store");
});

test("a page cannot be framed by another site", async ({ page }) => {
  await page.setContent(`<iframe id="f" src="${new URL("/", test.info().project.use.baseURL).href}"></iframe>`);
  const frame = page.frameLocator("#f");
  // frame-ancestors 'none' / X-Frame-Options DENY: the frame never shows the form.
  await expect(frame.getByLabel(ID_LABEL)).toHaveCount(0, { timeout: 5_000 });
});

test.describe("bot check (Turnstile, test keys)", () => {
  test.skip(!TURNSTILE, "run the harness with -Turnstile");

  test("is not shown while browsing, only where an operation needs it", async ({ page }) => {
    const violations = cspViolations(page);
    await page.goto("/legal/privacy-policy");
    await expect(page.getByTestId("legal-page-layout")).toBeVisible();
    await expect(page.getByTestId("bot-check")).toHaveCount(0);
    await page.goto("/");
    await expect(page.getByLabel(ID_LABEL)).toBeVisible();
    await expect(page.getByTestId("bot-check")).toBeVisible();
    await page.goto("/forgot-password");
    await expect(page.getByTestId("bot-check")).toBeVisible();
    await expect(page.getByText("Automated-access check complete.")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("button", { name: "Send reset instructions" })).toBeEnabled();
    await shot(page, "security-turnstile-forgot-password");
    expect(violations).toEqual([]);
  });

  test("[api-layer] the API refuses a missing or malformed token", async ({ page }) => {
    await page.goto("/forgot-password");
    const results = await page.evaluate(async () => {
      const csrf = await (await fetch("/api/v1/auth/login/csrf")).json();
      const send = async (token?: string) => {
        const headers: Record<string, string> = {
          "Content-Type": "application/json",
          [csrf.header_name]: csrf.csrf_token,
        };
        if (token) headers["X-Turnstile-Token"] = token;
        const r = await fetch("/api/v1/auth/password/forgot", {
          method: "POST",
          headers,
          body: JSON.stringify({ identifier: "synthetic.nobody" }),
        });
        return { status: r.status, code: (await r.json()).code };
      };
      return { missing: await send(), malformed: await send("not a <token>") };
    });
    expect(results.missing).toEqual({ status: 403, code: "BOT_CHECK_REQUIRED" });
    expect(results.malformed).toEqual({ status: 403, code: "BOT_CHECK_FAILED" });
    // Cloudflare's always-pass test secret accepts any well-formed token, so a rejection *by
    // Siteverify* is proven separately against the real endpoint with the always-fail test
    // secret (backend/tests/test_turnstile_provider.py, opt-in).
  });
});
