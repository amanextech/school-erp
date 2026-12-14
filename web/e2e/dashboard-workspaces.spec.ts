import { expect, test, type Page } from "@playwright/test";

import {
  ID_LABEL,
  OWNER,
  PASSWORD,
  apiFromPage,
  entryFor,
  expectSignedIn,
  linkContact,
  shot,
  signOut,
  unique,
} from "./support";

const trustee = unique("qatrustee");
const principal = unique("qaprincipal");

async function noHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

async function waitForTurnstile(page: Page) {
  if (process.env.E2E_TURNSTILE === "1") {
    const botCheck = page.getByTestId("bot-check");
    await expect(botCheck).toBeVisible();
    await expect(botCheck).toContainText("Automated-access check complete.", { timeout: 20_000 });
  }
}

async function registerUsername(page: Page, username: string, first: string, last: string) {
  await page.goto("/register");
  await page.getByLabel("First name").fill(first);
  await page.getByLabel("Last name").fill(last);
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await waitForTurnstile(page);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
}

async function signInReady(page: Page, username: string, password: string) {
  // AUTH-ROUTING-001-R2: the owner at /platform, institutional accounts at "/".
  await page.goto(entryFor(username));
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await waitForTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expectSignedIn(page);
}

/** Sign in at an entry point the account does not belong to: refused, no session left. */
async function refusedAt(page: Page, entry: "/" | "/platform", username: string, password: string) {
  await page.goto(entry);
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await waitForTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/so you have not been signed in here/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out", exact: true })).toHaveCount(0);
  const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
  expect(me.status).toBe(401);
}

test("Turnstile login, Platform Owner, Trustee and Principal workspaces on desktop and mobile", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 860 });

  // 0. AUTH-ROUTING-001-R2: exactly two sign-in entry points; /login is retired.
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Institutional Sign In" })).toBeVisible();
  await expect(page.getByLabel(ID_LABEL)).toBeVisible();
  await page.goto("/platform");
  await expect(page.getByRole("heading", { name: "Platform Administration Sign In" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toHaveCount(0);
  await page.goto("/login");
  await expect(page).toHaveURL((url) => url.pathname === "/");
  await expect(page.getByRole("heading", { name: "Institutional Sign In" })).toBeVisible();
  await page.goto("/dashboard");
  await expect(page).toHaveURL((url) => url.pathname === "/" && url.searchParams.get("next") === "/dashboard");
  await expect(page.getByRole("heading", { name: "Institutional Sign In" })).toBeVisible();
  await shot(page, "entry-institutional");

  // 1. Verify refined legal footer attribution on public home
  await page.goto("/");
  const footer = page.getByTestId("legal-footer");
  await expect(footer).toContainText("VEENAKSHARA is a product of AMANEX Tech Services LLP.");
  await expect(footer).toContainText("AMANEX Tech Services LLP. All rights reserved.");

  // 2. Register synthetic Trustee and Principal accounts
  await registerUsername(page, trustee.username, "QA", "Trustee");
  await signInReady(page, trustee.username, PASSWORD);
  await linkContact(page, "email", trustee.email);
  await signOut(page);

  await registerUsername(page, principal.username, "QA", "Principal");
  await signInReady(page, principal.username, PASSWORD);
  await linkContact(page, "email", principal.email);
  await signOut(page);

  // 3. Verify Turnstile widget on the entry points + Platform Owner verification gate & -> /platform
  await signInReady(page, OWNER.username, OWNER.password);
  await expect(page).toHaveURL(/\/account\/contacts$/);
  await linkContact(page, "email", OWNER.email);
  await signOut(page);
  // The platform owner is refused at the institutional entry, then signs in at /platform.
  await refusedAt(page, "/", OWNER.username, OWNER.password);
  await signInReady(page, OWNER.username, OWNER.password);
  await expect(page).toHaveURL(/\/platform$/);
  // PLATFORM-ADMIN-UI-013: /platform is the Platform Overview inside the shared shell.
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Quick Actions" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Register Trust" })).toBeVisible();
  await noHorizontalOverflow(page);
  await shot(page, "dash-desktop-platform");

  // An already signed-in platform owner at "/" gets only a route to /platform.
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Open Platform Administration" })).toBeVisible();
  await expect(page).toHaveURL((url) => url.pathname === "/");

  // Platform Owner denied institutional /dashboard
  await page.goto("/dashboard");
  await expect(
    page.getByText("Platform operators do not hold institutional dashboards. Use Platform Administration."),
  ).toBeVisible();

  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/platform");
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible();
  await noHorizontalOverflow(page);
  await shot(page, "dash-mobile-platform");
  await page.setViewportSize({ width: 1280, height: 860 });

  // 4. Platform Owner registers QA Trust & appoints Trustee
  await page.goto("/trusts/new");
  await page.getByLabel("Legal name").fill("VEENAKSHARA QA Education Trust");
  await page.getByLabel("Display name").fill("VEENAKSHARA QA Education Trust");
  await page.getByRole("button", { name: "Register Trust" }).click();
  await expect(page.getByRole("heading", { name: "Trust registered" })).toBeVisible();
  const idText = await page.getByText(/Trust ID\s+\d+/).textContent();
  const trustId = /\d+/.exec(idText ?? "")?.[0] ?? "";
  expect(trustId).not.toBe("");

  await page.getByLabel("First Super Administrator’s email").fill(trustee.email);
  await page.getByRole("button", { name: "Appoint Super Administrator" }).click();
  await expect(page.getByText(/was recorded/)).toBeVisible();
  // Platform owner sign-out returns to the Platform Administration entry.
  await signOut(page);
  await expect(page).toHaveURL((url) => url.pathname === "/platform");

  // 5. Trustee accepts invitation, signs in -> /dashboard (Trust Administration), adds QA School
  await signInReady(page, trustee.username, PASSWORD);
  await page.goto("/trusts");
  await page.getByRole("button", { name: /Accept invitation to VEENAKSHARA QA Education Trust/ }).click();
  await expect(page.getByRole("link", { name: /VEENAKSHARA QA Education Trust/ }).first()).toBeVisible();
  await signOut(page);

  // The trustee is refused at /platform, then signs in at "/".
  await refusedAt(page, "/platform", trustee.username, PASSWORD);
  await signInReady(page, trustee.username, PASSWORD);
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole("heading", { level: 1, name: "Trust Overview" })).toBeVisible();
  await expect(page.getByText("VEENAKSHARA QA Education Trust").first()).toBeVisible();
  await expect(page.getByText("Trust Administration").first()).toBeVisible();

  await page.goto(`/trusts/${trustId}/schools`);
  await page.getByRole("button", { name: "Add a school" }).click();
  const schoolDialog = page.getByRole("dialog");
  await schoolDialog.getByLabel("School code").fill("QAS01");
  await schoolDialog.getByLabel("Legal name").fill("VEENAKSHARA QA School");
  await schoolDialog.getByLabel("Display name").fill("VEENAKSHARA QA School");
  await schoolDialog.getByRole("button", { name: "Add school" }).click();
  await expect(page.getByText("VEENAKSHARA QA School was added.")).toBeVisible();

  const schoolsRes = await apiFromPage(
    page,
    "GET",
    `/api/v1/organizations/${trustId}/schools?limit=25&offset=0`,
  );
  const qaSchoolId = (schoolsRes.json?.items as { id: number; school_code: string }[])?.find(
    (s) => s.school_code === "QAS01",
  )?.id;
  expect(qaSchoolId).toBeTruthy();

  await page.goto("/dashboard");
  await expect(page.getByText("VEENAKSHARA QA School").first()).toBeVisible();
  await noHorizontalOverflow(page);
  await shot(page, "dash-desktop-trustee");

  await page.setViewportSize({ width: 375, height: 812 });
  await noHorizontalOverflow(page);
  await shot(page, "dash-mobile-trustee");
  await page.setViewportSize({ width: 1280, height: 860 });

  // Trustee denied /platform
  await page.goto("/platform");
  await expect(
    page.getByText(/Platform Administration is restricted to platform operators/),
  ).toBeVisible();

  // Invite Principal with school-scoped role
  await page.goto(`/trusts/${trustId}/roles/new`);
  await page.getByLabel("Role name").fill("School Administrator");
  await page.getByRole("checkbox", { name: "View schools" }).check();
  await page.getByRole("button", { name: "Create role" }).click();
  await expect(page.getByRole("heading", { name: "School Administrator" })).toBeVisible();

  await page.goto(`/trusts/${trustId}/staff`);
  await page.getByRole("button", { name: "Invite staff member" }).click();
  const staffDialog = page.getByRole("dialog");
  await staffDialog.getByLabel("Email").fill(principal.email);
  await staffDialog.getByLabel("Role").selectOption({ label: "School Administrator" });
  await staffDialog.getByLabel("Applies to").selectOption("SCHOOL");
  await staffDialog.getByLabel("School").selectOption({ value: String(qaSchoolId) });
  await staffDialog.getByRole("button", { name: "Create invitation" }).click();
  await expect(
    page.getByRole("table", { name: "Staff invitations" }).getByText(principal.email),
  ).toBeVisible();
  await signOut(page);

  // 6. Principal accepts invitation & signs in -> /dashboard (School Administration)
  await signInReady(page, principal.username, PASSWORD);
  await page.goto("/trusts");
  const acceptBtn = page.getByRole("button", {
    name: /Accept invitation to VEENAKSHARA QA Education Trust/,
  });
  await acceptBtn.click();
  await expect(acceptBtn).toHaveCount(0);
  await signOut(page);

  await signInReady(page, principal.username, PASSWORD);
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole("heading", { level: 1, name: "School Overview" })).toBeVisible();
  await expect(page.getByText("VEENAKSHARA QA School").first()).toBeVisible();
  await expect(page.getByText("School Administration").first()).toBeVisible();
  await expect(page.getByText("Authorized School Scope")).toBeVisible();
  await expect(page.getByText("Super Admins")).toHaveCount(0);
  await noHorizontalOverflow(page);
  await shot(page, "dash-desktop-principal");

  await page.setViewportSize({ width: 375, height: 812 });
  await noHorizontalOverflow(page);
  await shot(page, "dash-mobile-principal");

  // Principal denied /platform
  await page.goto("/platform");
  await expect(
    page.getByText(/Platform Administration is restricted to platform operators/),
  ).toBeVisible();

  // Institutional sign-out returns to "/".
  await page.goto("/dashboard");
  await signOut(page);
  await expect(page).toHaveURL((url) => url.pathname === "/");
});
