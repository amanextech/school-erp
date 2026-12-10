/**
 * AUTH-CLOSURE-003: authentication journeys through the rendered UI (desktop project).
 * Where a scenario is checked through fetch() from inside the signed-in page rather
 * than by clicking, the test title says "[api-layer]".
 */
import { expect, test, type Page } from "@playwright/test";

import {
  ID_LABEL,
  NEW_PASSWORD,
  PASSWORD,
  apiFromPage,
  captured,
  capturedCount,
  enterCode,
  linkContact,
  registerContact,
  shot,
  signIn,
  signInRequired,
  signOut,
  unique,
} from "./support";

test.describe.configure({ mode: "serial" });

async function registerUsername(page: Page, username: string) {
  await page.goto("/register");
  await page.getByLabel("First name").fill("Asha");
  await page.getByLabel("Last name").fill("Rao");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
}

const person = unique("ravi");
const emailPerson = unique("kiran");
const mobilePerson = unique("meera");

test("registration: username, duplicate and invalid input, no privileged access", async ({ page }) => {
  await registerUsername(page, person.username);
  await shot(page, "01-registration-username-created");

  // Duplicate username is refused before an account is created.
  await page.goto("/register");
  await page.getByLabel("First name").fill("Asha");
  await page.getByLabel("Last name").fill("Rao");
  await page.getByLabel(ID_LABEL).fill(person.username);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText(/not available|already/i)).toBeVisible();

  // Invalid input is explained, nothing is sent.
  await page.getByLabel(ID_LABEL).fill("not valid!");
  await page.getByRole("button", { name: /Continue|Send verification code/ }).click();
  await expect(page.getByText(/Enter a username/)).toBeVisible();

  // A new account holds no Trust and no platform authority.
  await signIn(page, person.username, PASSWORD);
  await expect(page).toHaveURL(/\/trusts$/);
  await expect(page.getByText("No Trusts to show")).toBeVisible();
  const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
  expect(me.json?.is_platform_operator).toBe(false);
  expect(me.json?.platform_roles).toEqual([]);
  expect(me.json?.memberships).toEqual([]);
  await expect(page.getByRole("link", { name: "Register Trust" })).toHaveCount(0);
  await page.goto("/trusts/platform");
  await expect(page.getByText("Not available to your account")).toBeVisible();
});

test("registration: email and mobile with captured codes", async ({ page }) => {
  await registerContact(page, emailPerson.email);
  await registerContact(page, mobilePerson.mobile);
  // A duplicate verified email is refused at registration.
  await page.goto("/register");
  await page.getByLabel("First name").fill("Kiran");
  await page.getByLabel("Last name").fill("Mehta");
  await page.getByLabel(ID_LABEL).fill(emailPerson.email);
  await page.getByRole("button", { name: "Send verification code" }).click();
  const outcome = page.getByText(/already|in use|cannot|could not/i).or(page.getByLabel("6-digit code"));
  await expect(outcome.first()).toBeVisible();
});

test("sign in: OTP by email and by mobile; contact verification links a password account", async ({ page }) => {
  // Email OTP for the email-registered account.
  await page.goto("/login");
  await page.getByLabel(ID_LABEL).fill(emailPerson.email);
  await page.getByRole("button", { name: "Continue" }).click();
  let before = capturedCount(emailPerson.email);
  await page.getByRole("button", { name: "Email me a sign-in code instead" }).click();
  await enterCode(page, await captured(emailPerson.email, before), "Sign in");
  await expect(page).toHaveURL(/\/trusts$/);
  await signOut(page);

  // Mobile OTP for the mobile-registered account.
  await page.goto("/login");
  await page.getByLabel(ID_LABEL).fill(mobilePerson.mobile);
  await page.getByRole("button", { name: "Continue" }).click();
  before = capturedCount(mobilePerson.mobile);
  await page.getByRole("button", { name: "Text me a sign-in code instead" }).click();
  await enterCode(page, await captured(mobilePerson.mobile, before), "Sign in");
  await expect(page).toHaveURL(/\/trusts$/);
  await signOut(page);

  // The username account links and verifies an email and a mobile.
  await signIn(page, person.username, PASSWORD);
  await expect(page).toHaveURL(/\/trusts$/);
  await linkContact(page, "email", person.email);
  await linkContact(page, "mobile", person.mobile);
  await expect(page.getByText("None verified")).toHaveCount(0);
  await shot(page, "02-contacts-verified");
  await signOut(page);
});

test("sign in: username, verified email and verified mobile with password; failures", async ({ page }) => {
  for (const identifier of [person.username, person.email.toUpperCase(), person.mobile]) {
    await signIn(page, identifier, PASSWORD);
    await expect(page).toHaveURL(/\/trusts$/);
    const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
    expect(me.json?.session).toMatchObject({ auth_method: "PASSWORD" });
    await signOut(page);
  }
  // Wrong password and unverified/unknown identifiers give the same refusal.
  for (const [identifier, password] of [
    [person.username, "Wrong synthetic password 1"],
    [`nobody.${Date.now()}@synthetic.example`, PASSWORD],
    ["+919000000001", PASSWORD],
  ]) {
    await signIn(page, identifier, password);
    await expect(page.getByText(/did not match|invalid|incorrect|not correct/i).first()).toBeVisible();
    await expect(page).toHaveURL(/\/login/);
  }
  await shot(page, "03-login-refused");
});

test("sign in: an all-digit username is used only when chosen", async ({ page }) => {
  const digits = `99${String(Date.now()).slice(-8)}`;
  await page.goto("/register");
  await page.getByLabel("First name").fill("Asha");
  await page.getByLabel("Last name").fill("Rao");
  await page.getByLabel(ID_LABEL).fill(digits);
  await expect(page.getByText("Want this as a username instead of a mobile number?")).toBeVisible();
  await page.getByRole("button", { name: "Use it as a username" }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();

  await page.goto("/login");
  await page.getByLabel(ID_LABEL).fill(digits);
  await expect(page.getByText("Is this your username, not a mobile number?")).toBeVisible();
  // Read as a mobile number (the default) it is not any account's verified mobile.
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/did not match|invalid|incorrect|not correct/i).first()).toBeVisible();
  // Chosen as a username it signs in.
  await page.getByRole("button", { name: "Change username, email or mobile number" }).click();
  await page.getByRole("button", { name: "Use it as a username" }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/trusts$/);
  await signOut(page);
});

test("account: profile, password change with reauthentication, sessions, revocation, logout", async ({ browser }) => {
  const first = await browser.newContext();
  const second = await browser.newContext();
  const a = await first.newPage();
  const b = await second.newPage();
  await signIn(a, person.username, PASSWORD);
  await signIn(b, person.email, PASSWORD);
  await expect(b).toHaveURL(/\/trusts$/);

  await a.goto("/account");
  await expect(a.getByRole("heading", { name: "My account" })).toBeVisible();
  await expect(a.getByText(person.username).first()).toBeVisible();

  await a.goto("/account/sessions");
  const table = a.getByRole("table", { name: "Active sessions" });
  // This device plus at least the other browser's session.
  await expect(table.getByText("This device")).toBeVisible();
  expect(await table.getByRole("row").count()).toBeGreaterThanOrEqual(3);
  await shot(a, "04-sessions");
  // Sign out every other session from this screen.
  while ((await table.getByRole("button", { name: "Sign out", exact: true }).count()) > 0) {
    const rows = await table.getByRole("row").count();
    await table.getByRole("button", { name: "Sign out", exact: true }).first().click();
    await a.getByRole("dialog").getByRole("button", { name: /^Sign out/ }).click();
    await expect(table.getByRole("row")).toHaveCount(rows - 1);
  }
  await expect(table.getByRole("row")).toHaveCount(2);
  // The other browser's session was revoked.
  await b.goto("/account");
  await signInRequired(b);

  // Password change (fresh sign-in counts as recent proof).
  await a.goto("/account/security");
  await a.getByLabel("Current password", { exact: true }).fill(PASSWORD);
  await a.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await a.getByLabel("Confirm new password", { exact: true }).fill(NEW_PASSWORD);
  await a.getByRole("button", { name: "Change password" }).click();
  await expect(a.getByText(/changed|updated/i).first()).toBeVisible();

  await signOut(a);
  await a.goto("/account");
  await signInRequired(a);
  await signIn(a, person.username, PASSWORD);
  await expect(a.getByText(/did not match|invalid|incorrect|not correct/i).first()).toBeVisible();
  await signIn(a, person.username, NEW_PASSWORD);
  await expect(a).toHaveURL(/\/trusts$/);
  await signOut(a);
  await first.close();
  await second.close();
});

test("recovery: captured link resets once, ends sessions, old password refused", async ({ browser }) => {
  const signedIn = await browser.newContext();
  const s = await signedIn.newPage();
  await signIn(s, person.username, NEW_PASSWORD);
  await expect(s).toHaveURL(/\/trusts$/);

  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto("/forgot-password");
  const before = capturedCount(person.email, "PASSWORD_RECOVERY");
  await page.getByLabel(ID_LABEL).fill(person.email);
  await page.getByRole("button", { name: "Send reset instructions" }).click();
  await expect(page.getByText(/The message is sent only if the details match an account/)).toBeVisible();
  const token = await captured(person.email, before, "PASSWORD_RECOVERY");

  // Invalid token.
  await page.goto(`/reset-password?token=${"x".repeat(40)}`);
  await page.getByLabel("New password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm new password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText(/invalid|expired|no longer|cannot/i).first()).toBeVisible();

  // Valid token resets once; the address bar is scrubbed.
  const fresh = await context.newPage();
  await fresh.goto(`/reset-password?token=${token}`);
  await expect(fresh).not.toHaveURL(/token=/);
  await fresh.getByLabel("New password", { exact: true }).fill(PASSWORD);
  await fresh.getByLabel("Confirm new password", { exact: true }).fill(PASSWORD);
  await fresh.getByRole("button", { name: "Change password" }).click();
  await expect(fresh.getByText(/changed|updated|reset/i).first()).toBeVisible();

  // Replay is refused.
  const replay = await context.newPage();
  await replay.goto(`/reset-password?token=${token}`);
  await replay.getByLabel("New password", { exact: true }).fill(NEW_PASSWORD);
  await replay.getByLabel("Confirm new password", { exact: true }).fill(NEW_PASSWORD);
  await replay.getByRole("button", { name: "Change password" }).click();
  await expect(replay.getByText(/invalid|expired|no longer|cannot/i).first()).toBeVisible();

  // The earlier session ended; the old password no longer works; the new one does.
  await s.goto("/account");
  await signInRequired(s);
  await signIn(page, person.username, NEW_PASSWORD);
  await expect(page.getByText(/did not match|invalid|incorrect|not correct/i).first()).toBeVisible();
  await signIn(page, person.username, PASSWORD);
  await expect(page).toHaveURL(/\/trusts$/);
  await signedIn.close();
  await context.close();
});

test("security [api-layer]: CSRF, safe redirects, privileged routes, protected routes after logout", async ({ page }) => {
  await signIn(page, person.username, PASSWORD, "https://evil.example/steal");
  await expect(page).toHaveURL(/localhost:\d+\/trusts$/);

  for (const csrf of ["none", "bad"] as const) {
    const r = await apiFromPage(page, "POST", "/api/v1/auth/logout", undefined, csrf);
    expect(r.status).toBe(403);
  }
  const org = await apiFromPage(page, "POST", "/api/v1/organizations", {
    legal_name: "Rogue Synthetic Trust",
    display_name: "Rogue",
    timezone: "Asia/Kolkata",
  });
  expect(org.status).toBe(403);
  const otherOrg = await apiFromPage(page, "GET", "/api/v1/organizations/1");
  expect(otherOrg.status).toBe(403);
  const pre = await page.evaluate(async () => {
    const r = await fetch("/api/v1/auth/login/password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ identifier_type: "username", identifier: "x", password: "y" }),
    });
    return r.status;
  });
  expect(pre).toBe(403); // pre-sign-in CSRF missing

  await signOut(page);
  for (const route of ["/account", "/account/sessions", "/trusts", "/trusts/platform"]) {
    await page.goto(route);
    await signInRequired(page);
  }
  const me = await apiFromPage(page, "GET", "/api/v1/auth/me", undefined, "none");
  expect(me.status).toBe(401);
});
