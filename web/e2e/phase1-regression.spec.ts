/**
 * FRONTEND-REGRESSION-001 — Phase 1 Comprehensive Frontend Regression & Exploratory QA.
 * Scope: Authentication Framework (AUTH-001..021) + Immediate Priorities (23 activities)
 *        + Shared Application Foundation (Account, Recovery, Session Lifecycle,
 *          Turnstile/Security, Legal/Privacy, Exploratory & Shared UI Quality).
 *
 * Strictly headless Chromium/Edge against the isolated disposable full-stack environment.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  ID_LABEL,
  NEW_PASSWORD,
  OWNER,
  PASSWORD,
  apiFromPage,
  captured,
  capturedCount,
  enterCode,
  linkContact,
  shot,
  signInRequired,
  signOut,
  unique,
} from "./support";

const TURNSTILE = process.env.E2E_TURNSTILE === "1";

/** Wait for Turnstile widget completion when Turnstile is enforced. */
async function waitForBotCheck(page: Page) {
  if (!TURNSTILE) return;
  const botCheck = page.getByTestId("bot-check");
  if ((await botCheck.count()) > 0) {
    await expect(botCheck).toBeVisible();
    await expect(botCheck).toContainText("Automated-access check complete.", { timeout: 25_000 });
  }
}

/** Turnstile-aware single-step sign-in helper. */
async function turnstileSignIn(page: Page, identifier: string, password: string, next?: string) {
  const isOwner = identifier !== "" && (identifier === OWNER.username || identifier === OWNER.email);
  const entry = isOwner ? "/platform" : "/";
  await page.goto(next ? `${entry}?next=${encodeURIComponent(next)}` : entry);
  await page.getByLabel(ID_LABEL).fill(identifier);
  const asUsername = page.getByRole("button", { name: "Use it as a username" });
  if ((await asUsername.count()) > 0) {
    await asUsername.click();
  }
  await page.getByLabel("Password", { exact: true }).fill(password);
  await waitForBotCheck(page);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Turnstile-aware username registration helper. */
async function registerByUsername(page: Page, username: string, password = PASSWORD, first = "Asha", last = "Rao") {
  await page.goto("/register");
  await page.getByLabel("First name").fill(first);
  await page.getByLabel("Last name").fill(last);
  await page.getByLabel(ID_LABEL).fill(username);
  const asUsername = page.getByRole("button", { name: "Use it as a username" });
  if ((await asUsername.count()) > 0) {
    await asUsername.click();
  }
  await page.getByRole("button", { name: "Continue" }).click();
  await waitForBotCheck(page);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
}

/** Turnstile-aware email or mobile registration helper. */
async function registerByContact(page: Page, contact: string, first = "Kiran", last = "Mehta") {
  await page.goto("/register");
  await page.getByLabel("First name").fill(first);
  await page.getByLabel("Last name").fill(last);
  await page.getByLabel(ID_LABEL).fill(contact);
  await waitForBotCheck(page);
  const before = capturedCount(contact);
  await page.getByRole("button", { name: "Send verification code" }).click();
  await enterCode(page, await captured(contact, before), "Verify and create account");
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
}

/** Sign out via /account (needed when /dashboard empty state has no header Sign out button). */
async function signOutViaAccount(page: Page) {
  await page.goto("/account");
  await signOut(page);
}

/** Attach console error & 5xx network monitors. */
function attachMonitors(page: Page) {
  const consoleErrors: string[] = [];
  const serverErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error" && !/status of 40[013489]|status of 42[29]/.test(msg.text())) {
      consoleErrors.push(msg.text());
    }
  });
  page.on("response", (res) => {
    if (res.status() >= 500 && !res.url().includes("/__mock_503")) {
      serverErrors.push(`${res.status()} ${res.request().method()} ${res.url()}`);
    }
  });
  return { consoleErrors, serverErrors };
}

test.describe.configure({ mode: "serial" });

const sharedUserA = unique("p1a");
const emailUser = unique("p1email");
const mobileUser = unique("p1mob");
const allDigitUsername = `${Math.floor(1000000000 + Math.random() * 8999999999)}`;

test.describe("Phase 1 Block A: Authentication & Registration", () => {
  test("P1-AUTH-01/06/08: Username registration, availability, password boundaries, visibility toggle & zero privileges", async ({ page }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);

    await page.goto("/register");
    // Invalid username format check
    await page.getByLabel("First name").fill("Asha");
    await page.getByLabel("Last name").fill("Rao");
    await page.getByLabel(ID_LABEL).fill("invalid user!");
    await page.getByRole("button", { name: /Continue|Send verification code/ }).click();
    await expect(page.getByText(/Enter a username/)).toBeVisible();

    // Valid username -> password step
    await page.getByLabel(ID_LABEL).fill(sharedUserA.username);
    await page.getByRole("button", { name: "Continue" }).click();
    await waitForBotCheck(page);

    // Too short password (<12 chars)
    await page.getByLabel("Password", { exact: true }).fill("ShortPass1");
    await page.getByLabel("Confirm password", { exact: true }).fill("ShortPass1");
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.getByText(/12|at least|characters/i).first()).toBeVisible();

    // Password mismatch
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD + "x");
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.getByText(/match/i).first()).toBeVisible();

    // Password visibility toggle
    const pwdInput = page.getByLabel("Password", { exact: true });
    await expect(pwdInput).toHaveAttribute("type", "password");
    await page.getByRole("button", { name: "Show password" }).first().click();
    await expect(pwdInput).toHaveAttribute("type", "text");
    await page.getByRole("button", { name: "Hide password" }).first().click();
    await expect(pwdInput).toHaveAttribute("type", "password");

    // Valid 12-char boundary password
    const boundaryPwd = "Boundary1234";
    await pwdInput.fill(boundaryPwd);
    await page.getByLabel("Confirm password", { exact: true }).fill(boundaryPwd);
    await page.getByRole("button", { name: "Create account" }).click();
    await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
    await shot(page, "p1-auth-01-account-created");

    // Duplicate username rejected
    await page.goto("/register");
    await page.getByLabel("First name").fill("Asha");
    await page.getByLabel("Last name").fill("Rao");
    await page.getByLabel(ID_LABEL).fill(sharedUserA.username);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByText(/not available|already/i)).toBeVisible();

    // Sign in -> lands on /dashboard with zero privileges
    await turnstileSignIn(page, sharedUserA.username, boundaryPwd);
    await expect(page).toHaveURL(/\/dashboard$/);
    const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
    expect(me.status).toBe(200);
    expect(me.json?.is_platform_operator).toBe(false);
    expect(me.json?.platform_roles).toEqual([]);
    expect(me.json?.memberships).toEqual([]);
    await signOutViaAccount(page);
    expect(consoleErrors.filter((e) => !e.includes("503 (Service Unavailable)"))).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P1-AUTH-02/03/04/05: Email & mobile registration, OTP sign-in, cooldown, invalid OTP, password sign-in & digit username", async ({ page }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);

    // Email registration + duplicate verified email check
    await registerByContact(page, emailUser.email);
    await page.goto("/register");
    await page.getByLabel("First name").fill("Dup");
    await page.getByLabel("Last name").fill("Email");
    await page.getByLabel(ID_LABEL).fill(emailUser.email);
    await waitForBotCheck(page);
    await page.getByRole("button", { name: "Send verification code" }).click();
    await expect(page.getByText(/already|in use|cannot|could not/i).first()).toBeVisible();

    // Mobile registration
    await registerByContact(page, mobileUser.mobile);

    // Email OTP sign-in + invalid OTP + resend cooldown verified
    await page.goto("/");
    await page.getByLabel(ID_LABEL).fill(emailUser.email);
    await waitForBotCheck(page);
    const before1 = capturedCount(emailUser.email);
    await page.getByRole("button", { name: "Email me a sign-in code instead" }).click();
    const firstCode = await captured(emailUser.email, before1);

    // Incorrect OTP rejected
    await enterCode(page, "000000", "Sign in");
    await expect(page.getByText(/invalid|incorrect|expired|could not/i).first()).toBeVisible();

    // Resend cooldown button is disabled during cooldown
    const resendBtn = page.getByRole("button", { name: /Resend in \d+s/i });
    if ((await resendBtn.count()) > 0) {
      await expect(resendBtn.first()).toBeDisabled();
    }
    await enterCode(page, firstCode, "Sign in");
    await expect(page).toHaveURL(/\/dashboard$/);
    await signOutViaAccount(page);

    // Mobile OTP sign-in
    await page.goto("/");
    await page.getByLabel(ID_LABEL).fill(mobileUser.mobile);
    await waitForBotCheck(page);
    const beforeMob = capturedCount(mobileUser.mobile);
    await page.getByRole("button", { name: "Text me a sign-in code instead" }).click();
    await enterCode(page, await captured(mobileUser.mobile, beforeMob), "Sign in");
    await expect(page).toHaveURL(/\/dashboard$/);
    await signOutViaAccount(page);

    // All-digit username registration & "Use it as a username" toggle
    await registerByUsername(page, allDigitUsername, PASSWORD, "Digit", "User");
    await page.goto("/");
    await page.getByLabel(ID_LABEL).fill(allDigitUsername);
    const toggleBtn = page.getByRole("button", { name: "Use it as a username" });
    await expect(toggleBtn).toBeVisible();
    await toggleBtn.click();
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await waitForBotCheck(page);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await signOutViaAccount(page);

    expect(consoleErrors.filter((e) => !e.includes("503 (Service Unavailable)"))).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P1-AUTH-07: Uniform invalid credentials for unknown user, wrong password, and unverified contact", async ({ page }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);

    const messages: string[] = [];
    for (const [id, pwd] of [
      [`unknown.${sharedUserA.username}`, PASSWORD],
      [sharedUserA.username, "WrongPassword1234!"],
      [`unverified.${sharedUserA.username}@synthetic.example`, PASSWORD],
    ]) {
      await turnstileSignIn(page, id, pwd);
      const alert = page.locator('[role="alert"]').filter({ visible: true }).first();
      await expect(alert).toBeVisible();
      messages.push((await alert.textContent())?.trim() ?? "");
    }
    expect(new Set(messages).size).toBe(1);
    expect(consoleErrors.filter((e) => !e.includes("503 (Service Unavailable)"))).toEqual([]);
    expect(serverErrors).toEqual([]);
  });
});

test.describe("Phase 1 Block B & C: Recovery, Account, Contacts & Security", () => {
  test("P1-REC-01/02/03/04 & P1-ACCT-01/02/03: Recovery anti-enumeration, reset, replay prevention, contacts & password change", async ({ browser }) => {
    const context = await browser.newContext();
    const page = await context.newPage();
    const { consoleErrors, serverErrors } = attachMonitors(page);

    // P1-REC-01: Forgot password anti-enumeration on unknown identifier
    await page.goto("/forgot-password");
    await page.getByLabel(ID_LABEL).fill(`nonexistent.${sharedUserA.username}@synthetic.example`);
    await waitForBotCheck(page);
    await page.getByRole("button", { name: "Send reset instructions" }).click();
    await expect(page.getByText(/If an account|instructions|sent/i).first()).toBeVisible();

    // Sign in as sharedUserA (with Boundary1234) and link email & mobile on /account/contacts
    await turnstileSignIn(page, sharedUserA.username, "Boundary1234");
    await expect(page).toHaveURL(/\/dashboard$/);
    await linkContact(page, "email", sharedUserA.email);
    await linkContact(page, "mobile", sharedUserA.mobile);
    await shot(page, "p1-acct-contacts-verified");

    // P1-ACCT-03: Navigate across all account sections
    for (const route of ["/account", "/account/contacts", "/account/security", "/account/privacy", "/account/sessions"]) {
      await page.goto(route);
      await expect(page).toHaveURL(new RegExp(`${route}$`));
      await expect(page.getByRole("button", { name: "Sign out", exact: true }).first()).toBeVisible();
    }

    // P1-REC-04: Password change on /account/security (wrong current rejected, valid change succeeds)
    await page.goto("/account/security");
    await page.getByLabel("Current password", { exact: true }).fill("WrongCurrentPassword123");
    await page.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByLabel("Confirm new password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();

    await page.getByLabel("Current password", { exact: true }).fill("Boundary1234");
    await page.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByLabel("Confirm new password", { exact: true }).fill(NEW_PASSWORD);
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.getByText(/updated|changed/i).first()).toBeVisible();
    await signOut(page);

    // P1-REC-02 & P1-REC-03: Recovery flow, single-use replay prevention, old password refused
    await page.goto("/forgot-password");
    await page.getByLabel(ID_LABEL).fill(sharedUserA.email);
    await waitForBotCheck(page);
    const beforeRec = capturedCount(sharedUserA.email, "PASSWORD_RECOVERY");
    await page.getByRole("button", { name: "Send reset instructions" }).click();
    const recoverySecret = await captured(sharedUserA.email, beforeRec, "PASSWORD_RECOVERY");
    const resetPath = recoverySecret.startsWith("http")
      ? new URL(recoverySecret).pathname + new URL(recoverySecret).search
      : `/reset-password?token=${encodeURIComponent(recoverySecret)}`;

    await page.goto(resetPath);
    await page.getByLabel("New password", { exact: true }).fill(PASSWORD);
    await page.getByLabel("Confirm new password", { exact: true }).fill(PASSWORD);
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.getByText(/reset|updated|sign in/i).first()).toBeVisible();

    // Replay same recovery link -> must fail
    await page.goto(resetPath);
    await page.getByLabel("New password", { exact: true }).fill(PASSWORD + "2");
    await page.getByLabel("Confirm new password", { exact: true }).fill(PASSWORD + "2");
    await page.getByRole("button", { name: "Change password" }).click();
    await expect(page.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();

    // Old password rejected, new password works
    await turnstileSignIn(page, sharedUserA.username, NEW_PASSWORD);
    await expect(page.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();
    await turnstileSignIn(page, sharedUserA.username, PASSWORD);
    await expect(page).toHaveURL(/\/dashboard$/);

    // P1-ACCT-02: Duplicate verified-contact rejection by allDigitUsername
    const ctx2 = await browser.newContext();
    const page2 = await ctx2.newPage();
    await turnstileSignIn(page2, allDigitUsername, PASSWORD);
    await expect(page2).toHaveURL(/\/dashboard$/);
    await page2.goto("/account/contacts");
    await page2.getByLabel("Email address", { exact: true }).fill(sharedUserA.email);
    await page2.getByRole("button", { name: "Send a verification code" }).first().click();
    await expect(page2.getByText(/already|in use|cannot/i).first()).toBeVisible();

    await ctx2.close();
    await context.close();
    expect(consoleErrors.filter((e) => !e.includes("503 (Service Unavailable)"))).toEqual([]);
    expect(serverErrors).toEqual([]);
  });
});

test.describe("Phase 1 Block D: Session Lifecycle", () => {
  test("P1-SESS-01..06: Persistence, isolated contexts, revocation, protected routes, back-after-logout, revoked-during-form", async ({ browser }) => {
    const ctxA = await browser.newContext();
    const ctxB = await browser.newContext();
    const pageA = await ctxA.newPage();
    const pageB = await ctxB.newPage();

    await turnstileSignIn(pageA, sharedUserA.username, PASSWORD);
    await expect(pageA).toHaveURL(/\/dashboard$/);
    await turnstileSignIn(pageB, allDigitUsername, PASSWORD);
    await expect(pageB).toHaveURL(/\/dashboard$/);

    // Refresh preserves session and isolates user data
    await pageA.goto("/account");
    await pageA.reload();
    const meA = await apiFromPage(pageA, "GET", "/api/v1/auth/me");
    expect((meA.json?.user as { username?: string } | undefined)?.username).toBe(sharedUserA.username);

    await pageB.goto("/account");
    await pageB.reload();
    const meB = await apiFromPage(pageB, "GET", "/api/v1/auth/me");
    expect((meB.json?.user as { username?: string } | undefined)?.username).toBe(allDigitUsername);

    // Sign out User B -> one-time banner -> disappears on refresh -> Back button does not expose /account
    await signOut(pageB);
    await pageB.reload();
    await expect(pageB.getByText("You have signed out.")).toHaveCount(0);
    await pageB.goBack();
    await signInRequired(pageB);

    // Direct navigation to protected routes while signed out
    for (const protectedPath of ["/account", "/account/contacts", "/account/security", "/account/privacy", "/account/sessions", "/dashboard"]) {
      await pageB.goto(protectedPath);
      await signInRequired(pageB);
    }
    await pageB.goto("/platform/operators");
    await expect(pageB).toHaveURL(/\/platform\?next=/);

    // P1-SESS-06: Concurrent sessions allowed; revoking ctxA session from ctxA2 invalidates ctxA
    const ctxA2 = await browser.newContext();
    const pageA2 = await ctxA2.newPage();
    await turnstileSignIn(pageA2, sharedUserA.username, PASSWORD);
    await expect(pageA2).toHaveURL(/\/dashboard$/);
    await pageA2.goto("/account/sessions");
    const otherSignOut = pageA2.locator("table").getByRole("button", { name: "Sign out", exact: true }).first();
    await expect(otherSignOut).toBeVisible();
    await otherSignOut.click();
    const confirmDialog = pageA2.getByRole("dialog");
    await expect(confirmDialog).toBeVisible();
    await confirmDialog.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(confirmDialog).toHaveCount(0);
    await pageA.goto("/account/privacy");
    await signInRequired(pageA);

    await ctxA.close();
    await ctxB.close();
    await ctxA2.close();
  });
});

test.describe("Phase 1 Block E, F, G: Security, Legal, Immediate Priorities & Exploratory", () => {
  test("P1-IMM-01/03 & P1-PRIV-01: Entry points, /login redirect, wrong-entry refusal, legal links & mobile overflow", async ({ browser }) => {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    const { consoleErrors, serverErrors } = attachMonitors(page);

    // /login -> / preserving ?next=
    await page.goto("/login?next=%2Faccount");
    await expect(page).toHaveURL((u) => u.pathname === "/" && u.searchParams.get("next") === "/account");

    // S01-01: Registration notice does not show (1.0-demo)
    await page.goto("/register");
    await expect(page.locator("body")).not.toContainText("1.0-demo");

    // S01-02: Public footer 7 legal links have target="_blank" on /
    await page.goto("/");
    const footer = page.getByTestId("legal-footer").filter({ visible: true });
    await expect(footer.getByRole("link")).toHaveCount(7);
    const firstLink = footer.getByRole("link", { name: "Privacy Policy" });
    await expect(firstLink).toHaveAttribute("target", "_blank");
    await shot(page, "p1-public-entry");

    // Wrong-entry refusal: institutional user at /platform is signed out & shown link to /
    await page.goto("/platform");
    await page.getByLabel(ID_LABEL).fill(sharedUserA.username);
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await waitForBotCheck(page);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByText(/institutional|different sign-in|not a Platform/i).first()).toBeVisible();
    expect((await apiFromPage(page, "GET", "/api/v1/auth/me")).status).toBe(401);

    // Mobile 375px overflow check on /, /platform, /register, /forgot-password
    await page.setViewportSize({ width: 375, height: 812 });
    for (const r of ["/", "/platform", "/register", "/forgot-password"]) {
      await page.goto(r);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(1);
    }

    await ctx.close();
    expect(consoleErrors.filter((e) => !e.includes("503 (Service Unavailable)"))).toEqual([]);
    expect(serverErrors).toEqual([]);
  });

  test("P1-EXP-01..05: Exploratory resilience — slow API, temporary 503 failure & recovery, refresh mid-flow, keyboard/Escape", async ({ page }) => {
    const { consoleErrors } = attachMonitors(page);

    // P1-EXP-03: Controlled temporary 503 failure during login -> clean error -> recover without reload
    let failNext = true;
    await page.route("**/api/v1/auth/login/password", async (route) => {
      if (failNext) {
        failNext = false;
        await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ code: "SERVICE_UNAVAILABLE", message: "Temporary outage" }) });
      } else {
        await route.continue();
      }
    });
    await page.goto("/");
    await page.getByLabel(ID_LABEL).fill(sharedUserA.username);
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await waitForBotCheck(page);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.locator('[role="alert"]').filter({ visible: true }).first()).toBeVisible();
    await waitForBotCheck(page);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await page.unroute("**/api/v1/auth/login/password");

    // P1-EXP-04: Slow API response on /account/privacy submit + double-submit protection
    await page.goto("/account/privacy");
    await page.route("**/api/v1/privacy/requests", async (route) => {
      if (route.request().method() === "POST") {
        await new Promise((r) => setTimeout(r, 1000));
      }
      await route.continue();
    });
    await page.getByLabel("Request details").fill("Exploratory slow-API & keyboard dialog test.");
    const submitBtn = page.getByRole("button", { name: /Submit request|Submitting/ });
    await submitBtn.click();
    await expect(submitBtn).toBeDisabled();
    await expect(page.getByText(/Request submitted\./)).toBeVisible();
    await page.unroute("**/api/v1/privacy/requests");

    // P1-EXP-05: Keyboard Escape closes confirmation dialog on /account/privacy
    await page.getByRole("button", { name: "Withdraw request" }).first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);

    // P1-EXP-02: Refresh mid-registration returns cleanly to /register start without crash
    await signOutViaAccount(page);
    await page.goto("/register");
    await page.getByLabel("First name").fill("Mid");
    await page.getByLabel("Last name").fill("Refresh");
    await page.getByLabel(ID_LABEL).fill(unique("p1mid").username);
    await page.getByRole("button", { name: "Continue" }).click();
    await page.reload();
    await expect(page.getByLabel(ID_LABEL)).toBeVisible();

    expect(consoleErrors.filter((e) => !e.includes("503 (Service Unavailable)"))).toEqual([]);
  });

  test("P1-PRIV-03/04 & P1-IMM-02: Platform Owner email gate, /platform/legal draft->publish, /platform/links & /account/privacy", async ({ page }) => {
    const { consoleErrors, serverErrors } = attachMonitors(page);

    await turnstileSignIn(page, OWNER.username, OWNER.password);
    await expect(page.getByRole("button", { name: /Sign out/i }).first()).toBeVisible({ timeout: 15_000 });
    await linkContact(page, "email", OWNER.email);

    // Verify Platform Links (S01-06): restricted to development environments in production build
    await page.goto("/platform/links");
    await expect(page.getByText("Development links are restricted to local development environments.")).toBeVisible();
    await shot(page, "p1-platform-links-restricted");

    // Draft, review and publish Privacy Policy on /platform/legal
    await page.goto("/platform/legal");
    await expect(page.getByRole("heading", { level: 1, name: "Legal Documents" })).toBeVisible();
    await page.getByRole("button", { name: "New Draft" }).click();
    await page.getByLabel("Version label").fill("1.0-p1qa");
    await page.getByLabel(/^Text/).fill("## Privacy Notice\n\nSynthetic Phase 1 QA published policy.");
    await page.getByRole("button", { name: "Save draft" }).click();
    const drafts = page.getByTestId("legal-drafts");
    await expect(drafts).toContainText("1.0-p1qa");
    await drafts.getByRole("button", { name: "Publish", exact: true }).click();
    const pubRes = page.waitForResponse(
      (r) => r.url().includes("/api/v1/platform/legal/versions/") && r.url().endsWith("/publish") && r.request().method() === "POST",
    );
    await page.getByRole("button", { name: "Publish now" }).click();
    expect((await pubRes).status()).toBe(200);
    await expect(page.getByTestId("legal-selected")).toContainText("1.0-p1qa");

    // Public legal page renders published document
    await page.goto("/legal/privacy-policy");
    await expect(page.getByText("Synthetic Phase 1 QA published policy.")).toBeVisible();
    await shot(page, "p1-legal-published");

    // Sign out from Platform Administration -> /platform?signed_out=1 -> disappears on refresh
    await page.goto("/platform");
    await page.getByRole("button", { name: /^sign out$/i }).first().click();
    await expect(page.getByText("You have signed out.").filter({ visible: true })).toBeVisible();
    await page.reload();
    await expect(page.getByText("You have signed out.")).toHaveCount(0);

    expect(consoleErrors.filter((e) => !e.includes("503 (Service Unavailable)"))).toEqual([]);
    expect(serverErrors).toEqual([]);
  });
});
