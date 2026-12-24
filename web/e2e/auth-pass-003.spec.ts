/**
 * AUTH-PASS-003: developer smoke of the final authentication corrections against the real
 * API, with capture-only email and SMS. Not independent verification, and not evidence of
 * live delivery. Needs the same stack as assisted-recovery.spec.ts, and may share it: it signs
 * in only with accounts that spec never changes (rec.admin1, rec.observer, the Owner).
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

import {
  apiFromPage,
  captured,
  capturedCount,
  expectSignedIn,
  ID_LABEL,
  OWNER,
  PASSWORD,
  shot,
  signIn,
  unique,
} from "./support";

test.skip(process.env.NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED !== "true", "needs the seeded stack");
test.describe.configure({ mode: "serial" });

const fresh = async (browser: Browser) => (await browser.newContext()).newPage();

async function actor(browser: Browser, username: string, password = PASSWORD): Promise<Page> {
  const page = await fresh(browser);
  await signIn(page, username, password);
  await expectSignedIn(page);
  return page;
}

async function invite(admin: Page, by: "email" | "mobile", value: string) {
  await admin.goto("/trusts/1/staff");
  await admin.getByRole("button", { name: "Invite staff member" }).click();
  const dialog = admin.getByRole("dialog");
  if (by === "mobile") {
    await dialog.getByLabel("Role").selectOption({ label: "Recovery staff" });
    await dialog.getByLabel("Applies to").selectOption("SCHOOL");
    await dialog.getByLabel("School", { exact: true }).selectOption({ label: "Recovery School" });
    await dialog.getByLabel("Invite by").selectOption("mobile");
    await dialog.getByLabel("Mobile number").fill(value);
  } else {
    await dialog.getByLabel("Email", { exact: true }).fill(value);
    await dialog.getByLabel("Role").selectOption({ label: "Recovery staff" });
    await dialog.getByLabel("Applies to").selectOption("SCHOOL");
    await dialog.getByLabel("School", { exact: true }).selectOption({ label: "Recovery School" });
  }
  await dialog.getByRole("button", { name: "Create invitation" }).click();
  await expect(dialog).toBeHidden();
}

/** What the server granted, and what the person sees once the session has been re-read. */
async function expectMember(page: Page, name: string) {
  await expect
    .poll(async () => {
      const me = await apiFromPage(page, "GET", "/api/v1/auth/me", undefined, "none");
      const memberships = (me.json?.memberships ?? []) as { membership_status: string }[];
      return memberships.filter((m) => m.membership_status === "ACTIVE").length;
    })
    .toBe(1);
  await page.waitForLoadState("networkidle");
  await shot(page, `accepted-${name}`);
}

async function fillAccount(page: Page) {
  await page.getByLabel("First name").fill("Nila");
  await page.getByLabel("Last name").fill("Shah");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  for (const box of await page.getByRole("checkbox").all()) await box.check();
  await page.getByRole("button", { name: "Activate account" }).click();
  await expect(page.getByText(/Your account is active/)).toBeVisible();
}

test("capabilities are non-sensitive, and an unavailable channel is not offered", async ({ page }) => {
  const answer = await page.request.get("/api/v1/auth/capabilities");
  expect(await answer.json()).toEqual({
    email_codes: true,
    mobile_codes: true,
    sms_recovery: false,
    assisted_recovery: true,
  });
  // MOCKED ANSWER: how the screen behaves when the server says text messages are off.
  await page.route("**/api/v1/auth/capabilities", (route) =>
    route.fulfill({ json: { email_codes: true, mobile_codes: false, sms_recovery: false, assisted_recovery: false } }),
  );
  await page.goto("/");
  await page.getByLabel(ID_LABEL).fill("+919800000000");
  await expect(page.getByText(/Text message sign-in codes are not available/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Text me a sign-in code/ })).toHaveCount(0);
});

test("an invited email address activates from a fragment link and accepts", async ({ browser }) => {
  const email = unique("act").email;
  const admin = await actor(browser, "rec.admin1");
  await invite(admin, "email", email);

  const page = await fresh(browser);
  await page.goto("/activate");
  const before = capturedCount(email, "ACTIVATION_LINK" as never);
  await page.getByLabel(/^Invited/).fill(email);
  await page.getByRole("button", { name: "Send activation instructions" }).click();
  const token = await captured(email, before, "ACTIVATION_LINK" as never);
  await page.goto("about:blank");
  await page.goto(`/activate#token=${token}`);
  await expect(page.getByLabel("First name")).toBeVisible();
  expect(page.url()).not.toContain("token");
  await fillAccount(page);

  await signIn(page, email, PASSWORD);
  await expectSignedIn(page);
  await page.goto("/trusts");
  await page.getByRole("button", { name: /^Accept invitation to/ }).click();
  await expectMember(page, "email");
});

test("an invited mobile number: activation, generic discovery, fresh code, acceptance", async ({ browser }) => {
  const mobile = unique("mob").mobile;
  const admin = await actor(browser, "rec.admin1");
  await invite(admin, "mobile", mobile);

  const page = await fresh(browser);
  await page.goto("/activate");
  let before = capturedCount(mobile);
  await page.getByLabel(/^Invited/).fill(mobile);
  await page.getByRole("button", { name: "Send activation instructions" }).click();
  await page.getByLabel("6-digit code").fill(await captured(mobile, before));
  await fillAccount(page);

  await signIn(page, mobile, PASSWORD);
  await expectSignedIn(page);
  await page.goto("/trusts");
  await expect(page.getByText("You have an invitation. Verify your number to see it.")).toBeVisible();
  await expect(page.getByText("Recovery staff")).toHaveCount(0);
  before = capturedCount(mobile);
  await page.getByRole("button", { name: "Send a code to my number" }).click();
  await page.getByLabel("6-digit code").fill(await captured(mobile, before));
  await page.getByRole("button", { name: "Show invitation" }).click();
  await expect(page.getByText("Recovery staff")).toBeVisible();
  await shot(page, "mobile-invitation");
  await page.getByRole("button", { name: "Accept invitation" }).click();
  await expectMember(page, "mobile");
});

test("alerts and maintenance show recorded data", async ({ browser }) => {
  test.setTimeout(120_000);
  const staff = await actor(browser, "rec.observer");
  for (let i = 0; i < 6; i++) {
    const refused = await apiFromPage(staff, "POST", "/api/v1/auth/reauthenticate", {
      password: "not the synthetic passphrase",
    });
    expect(refused.status).toBeGreaterThanOrEqual(400);
  }
  const owner = await actor(browser, OWNER.username, OWNER.password);
  // Repeated refusals are counted in batches and written on a timer (about 15 seconds).
  await expect(async () => {
    await owner.goto("/platform/security");
    await owner.getByRole("tab", { name: "Alerts" }).click();
    await expect(owner.getByTestId("security-alerts")).toContainText("STEP_UP_REFUSALS", { timeout: 3_000 });
  }).toPass({ timeout: 60_000, intervals: [5_000] });
  await shot(owner, "alerts");
  await owner.getByRole("tab", { name: "Maintenance" }).click();
  await expect(owner.getByTestId("maintenance-runs")).toContainText("ROWS=");
  await shot(owner, "maintenance");
});

test("link credentials leave the address bar, in the new form and the old", async ({ browser }) => {
  const page = await fresh(browser);
  for (const url of [
    "/reset-password#token=synthetic-fragment-credential-000000000000",
    "/reset-password?token=synthetic-query-credential-0000000000000",
    "/invitations/accept#token=synthetic-fragment-credential-000000000000",
    "/invitations/accept?token=synthetic-query-credential-0000000000000",
  ]) {
    await page.goto("about:blank");
    await page.goto(url);
    await expect.poll(() => page.url(), { message: url }).not.toContain("credential");
  }
  const owner = await actor(browser, OWNER.username, OWNER.password);
  await owner.goto("/platform/invitations/accept#token=synthetic-operator-credential");
  await expect(owner.locator("input, textarea").first()).toHaveValue("synthetic-operator-credential");
  expect(owner.url()).not.toContain("credential");
});

test("the wrong sign-in page signs the account out again", async ({ browser }) => {
  for (const [entry, username, password, text] of [
    ["/", OWNER.username, OWNER.password, /signs in through Platform Administration/],
    ["/platform", "rec.observer", PASSWORD, /does not have Platform Administration access/],
  ] as const) {
    const page = await fresh(browser);
    await page.goto(entry);
    await page.getByLabel(ID_LABEL).fill(username);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByText(text)).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign out", exact: true })).toHaveCount(0);
    const session = await page.request.get("/api/v1/auth/session");
    expect(session.status()).toBe(401);
  }
});

test("new screens fit at phone, tablet and desktop widths", async ({ browser }) => {
  test.setTimeout(300_000);
  const repeated: string[] = [];
  const visitor = await fresh(browser);
  const admin = await actor(browser, "rec.admin1");
  const owner = await actor(browser, OWNER.username, OWNER.password);
  const overflowing: string[] = [];
  for (const [who, page, url] of [
    ["activate", visitor, "/activate"],
    ["assisted", visitor, "/account-recovery"],
    ["forgot", visitor, "/forgot-password"],
    ["contacts", admin, "/account/contacts"],
    ["account", admin, "/account"],
    ["cases", admin, "/trusts/1/recovery-cases"],
    ["invitations", admin, "/trusts/1/staff"],
    ["platform-security", owner, "/platform/security"],
  ] as const) {
    for (const width of [390, 768, 1280]) {
      await page.setViewportSize({ width, height: 860 });
      const calls = new Map<string, number>();
      const count = (request: { url: () => string }) => {
        const { pathname } = new URL(request.url());
        if (pathname.startsWith("/api/")) calls.set(pathname, (calls.get(pathname) ?? 0) + 1);
      };
      page.on("request", count);
      await page.goto(url);
      await expect(page.getByRole("heading").filter({ visible: true }).first()).toBeVisible();
      // A settle time rather than network silence, then check nothing is asking in a loop.
      await page.waitForTimeout(2_000);
      page.off("request", count);
      for (const [path, times] of calls) if (times > 4) repeated.push(`${who}@${width}:${path} x${times}`);
      const extra = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      if (extra > 1) overflowing.push(`${who}@${width}:+${extra}px`);
      await shot(page, `w${width}-${who}`);
    }
  }
  expect(repeated).toEqual([]);
  expect(overflowing).toEqual([]);
});
