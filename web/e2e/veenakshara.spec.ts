/**
 * BRAND-001: the VEENAKSHARA identity through the rendered UI (desktop project). Runs after
 * trust.spec.ts (files run in name order), which activates the synthetic Platform Owner.
 * Every organization, school and person here is synthetic and created in this run.
 */
import { expect, test, type Page } from "@playwright/test";

import { ID_LABEL, OWNER, PASSWORD, expectSignedIn, linkContact, shot, signIn, signOut, unique } from "./support";

test.describe.configure({ mode: "serial" });

const admin = unique("brandadmin");
const LONG_TRUST = "Shree Saraswati Synthetic Vidya Mandir Higher Secondary Education Trust";
const SCHOOL = "Synthetic Riverside Public School";
const LOGO = { name: "VEENAKSHARA — वीणाक्षर" };
const state: { trust?: number; school?: number } = {};

// SEC-BOT-001: the Turnstile widget's own requests and frame logs belong to Cloudflare, not
// to this site's assets (Cloudflare documents a harmless 401 from its widget). Only that
// origin is excluded; every request and console error of this site is still checked.
const TURNSTILE_ORIGIN = "https://challenges.cloudflare.com";

/** Broken non-API requests and unexpected console errors seen on a page. */
function watch(page: Page) {
  const problems: string[] = [];
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (url.origin === TURNSTILE_ORIGIN) return;
    if (response.status() >= 400 && !url.pathname.startsWith("/api/")) {
      problems.push(`${response.status()} ${url.pathname}`);
    }
  });
  page.on("requestfailed", (request) => {
    const url = new URL(request.url());
    if (url.origin === TURNSTILE_ORIGIN) return;
    // Navigations cancel prefetches; that is not a broken asset.
    if (!url.pathname.startsWith("/api/") && !request.failure()?.errorText.includes("ERR_ABORTED")) {
      problems.push(`failed ${url.pathname}`);
    }
  });
  page.on("console", (message) => {
    if (message.location().url.startsWith(TURNSTILE_ORIGIN)) return;
    // Refusals from the API (signed-out /auth/me, denied records) are expected outcomes.
    if (message.type() === "error" && !/status of 40[13489]/.test(message.text())) {
      problems.push(`console: ${message.text()}`);
    }
  });
  page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
  return problems;
}

/** Every brand image on the page has loaded and is drawn at its own proportions. */
async function brandImagesIntact(page: Page) {
  const images = page.locator('img[src^="/brand/"]');
  await expect(images.first()).toBeVisible();
  await expect
    .poll(() =>
      images.evaluateAll((list) =>
        (list as HTMLImageElement[])
          .filter((img) => {
            if (!img.complete || img.naturalWidth === 0) return true;
            const box = img.getBoundingClientRect();
            if (box.width === 0) return false; // hidden copy
            const drawn = box.width / box.height;
            const own = img.naturalWidth / img.naturalHeight;
            return Math.abs(drawn - own) / own > 0.03;
          })
          .map((img) => img.getAttribute("src")),
      ),
    )
    .toEqual([]);
}

async function noHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
}

// Next.js keeps a previous route's layout mounted but hidden after client navigation, so
// only the visible application bar is checked here.
const context = (page: Page) => page.getByTestId("brand-context").filter({ visible: true });
const identity = (page: Page) => page.getByTestId("brand-identity").filter({ visible: true });

async function acceptInvitation(page: Page, name: string) {
  await page.goto("/trusts");
  await page.getByRole("button", { name: `Accept invitation to ${name}` }).click();
  await expect(page.getByRole("link", { name: new RegExp(name) }).first()).toBeVisible();
}

test("unauthenticated screens show the full logo, the product title and the favicon", async ({ page }) => {
  const problems = watch(page);
  for (const [route, title] of [
    ["/", "Institutional Sign In · VEENAKSHARA"],
    ["/platform", "Platform Administration · VEENAKSHARA"],
    ["/register", "Create an account · VEENAKSHARA"],
    ["/forgot-password", "Forgot password · VEENAKSHARA"],
  ]) {
    await page.goto(route);
    await expect(page.getByRole("img", LOGO)).toBeVisible();
    await expect(page).toHaveTitle(title);
    await brandImagesIntact(page);
    await expect(identity(page)).toHaveText("VEENAKSHARA");
    await expect(context(page)).toHaveCount(0);
    await noHorizontalOverflow(page);
    if (route === "/") await shot(page, "40-brand-login");
  }

  // AUTH-ROUTING-001-R2: "/" is the institutional sign-in entry, not a module menu.
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Institutional Sign In" })).toBeVisible();
  await shot(page, "41-brand-home");

  // Icons declared in <head>, each served as an image.
  const icons = await page
    .locator('link[rel="icon"], link[rel="apple-touch-icon"]')
    .evaluateAll((links) => links.map((link) => link.getAttribute("href") ?? ""));
  expect(icons.some((href) => href.startsWith("/favicon.ico"))).toBe(true);
  expect(icons.some((href) => href.startsWith("/icon.svg"))).toBe(true);
  expect(icons.some((href) => href.startsWith("/apple-icon.png"))).toBe(true);
  for (const href of icons) {
    const response = await page.request.get(href);
    expect(response.status(), href).toBe(200);
    expect(response.headers()["content-type"], href).toMatch(/^image\//);
  }
  expect(problems).toEqual([]);

  // Browser chrome (the tab strip) is not part of a page screenshot, so this is a
  // demonstration: the served icons at tab sizes beside the document title.
  const title = await page.title();
  await page.setContent(`<!doctype html><body style="font:14px system-ui;margin:24px">
    <p>Document title: <b id="t"></b></p>
    <div style="display:flex;gap:24px;align-items:end">
      <figure><img src="${new URL("/favicon.ico", page.url()).href}" width="16" height="16"><figcaption>16 px .ico</figcaption></figure>
      <figure><img src="${new URL("/favicon.ico", page.url()).href}" width="32" height="32"><figcaption>32 px .ico</figcaption></figure>
      <figure><img src="${new URL(icons.find((h) => h.startsWith("/icon.svg"))!, page.url()).href}" width="48" height="48"><figcaption>icon.svg</figcaption></figure>
      <figure><img src="${new URL(icons.find((h) => h.startsWith("/apple-icon.png"))!, page.url()).href}" width="90" height="90"><figcaption>apple-icon</figcaption></figure>
    </div></body>`);
  await page.locator("#t").evaluate((node, text) => (node.textContent = text), title);
  await shot(page, "42-brand-favicon-and-title-demo");
});

test("Platform Administration branding; synthetic Trust and school set up for context checks", async ({ page }) => {
  const problems = watch(page);
  await signIn(page, OWNER.username, OWNER.password);
  await expectSignedIn(page);
  await page.goto("/trusts/platform");
  await expect(context(page)).toHaveText("Platform Administration");
  await brandImagesIntact(page);
  await shot(page, "43-brand-platform-administration");

  await page.goto("/trusts/new");
  await expect(context(page)).toHaveText("Platform Administration");
  await page.getByLabel("Legal name").fill(`${LONG_TRUST} ${admin.username}`);
  await page.getByLabel("Display name").fill(LONG_TRUST);
  await page.getByRole("button", { name: "Register Trust" }).click();
  await expect(page.getByRole("heading", { name: "Trust registered" })).toBeVisible();
  const notice = await page.getByText(/Trust ID \d+/).textContent();
  state.trust = Number(/Trust ID (\d+)/.exec(notice ?? "")![1]);
  await page.getByLabel("First Super Administrator’s email").fill(admin.email);
  await page.getByRole("button", { name: "Appoint Super Administrator" }).click();
  await expect(page.getByText(/was recorded/)).toBeVisible();

  await page.goto("/trusts/onboard-school");
  await page.getByLabel("School code").fill(`BRD${String(Date.now()).slice(-5)}`);
  await page.getByLabel("Legal name").fill(`${SCHOOL} ${admin.username}`);
  await page.getByLabel("Display name").fill(SCHOOL);
  await page.getByLabel("Contact email").fill(`office.${admin.email}`);
  await page.getByRole("button", { name: "Onboard school" }).click();
  await expect(page.getByRole("heading", { name: "School onboarded" })).toBeVisible();
  const open = await page.getByRole("link", { name: "Open the school" }).getAttribute("href");
  state.school = Number(/\/trusts\/(\d+)/.exec(open ?? "")![1]);
  await page.getByLabel("First Super Administrator’s email").fill(admin.email);
  await page.getByRole("button", { name: "Appoint Super Administrator" }).click();
  await expect(page.getByText(/was recorded/)).toBeVisible();

  // The operator is not working inside a customer organization: no customer name is shown.
  await page.goto(`/trusts/${state.trust}`);
  await expect(context(page)).toHaveText("Platform Administration");
  await signOut(page);
  await expect(context(page)).toHaveCount(0);
  expect(problems).toEqual([]);
});

test("Trust and school context: real names, long-name handling, switching, viewports, sign-out", async ({ page }) => {
  const problems = watch(page);
  // Username and password registration, then one captured code to verify the invited email.
  await page.goto("/register");
  await page.getByLabel("First name").fill("Meera");
  await page.getByLabel("Last name").fill("Joshi");
  await page.getByLabel(ID_LABEL).fill(admin.username);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible();
  await signIn(page, admin.username, PASSWORD);
  await expect(page).toHaveURL(/\/trusts$/);
  // No organization chosen yet: the product name alone.
  await expect(identity(page)).toHaveText("VEENAKSHARA");
  await linkContact(page, "email", admin.email);
  await acceptInvitation(page, LONG_TRUST);
  await acceptInvitation(page, SCHOOL);

  // Trust context: the whole name is kept for assistive technology and the tooltip,
  // and shortened on screen rather than pushing the header wider.
  await page.goto(`/trusts/${state.trust}`);
  await expect(page.getByRole("heading", { name: LONG_TRUST })).toBeVisible();
  await expect(context(page)).toHaveText(LONG_TRUST);
  await expect(context(page)).toHaveAttribute("title", LONG_TRUST);
  expect(await context(page).evaluate((node) => node.scrollWidth > node.clientWidth)).toBe(true);
  await brandImagesIntact(page);
  await shot(page, "44-brand-trust-context-long-name");

  // School context (a standalone school is its own organization).
  await page.goto(`/trusts/${state.school}`);
  await expect(page.getByRole("heading", { name: SCHOOL })).toBeVisible();
  await expect(context(page)).toHaveText(SCHOOL);
  await shot(page, "45-brand-school-context");

  // Switching organization replaces the name; nothing of the previous one remains.
  await page.getByLabel("Switch organization").selectOption(String(state.trust));
  await expect(page).toHaveURL(new RegExp(`/trusts/${state.trust}$`));
  await expect(context(page)).toHaveText(LONG_TRUST);
  await expect(identity(page).getByText(SCHOOL)).toHaveCount(0);

  for (const width of [1440, 1280, 768, 390, 375]) {
    await page.setViewportSize({ width, height: 860 });
    await expect(context(page)).toBeVisible();
    await noHorizontalOverflow(page);
    await brandImagesIntact(page);
    const name = await identity(page).getByText(/^VEENAKSHARA/).boundingBox();
    const below = await context(page).boundingBox();
    const tile = await identity(page).locator("img").boundingBox();
    const header = await page.locator("header").boundingBox();
    expect(name && below && tile && header).toBeTruthy();
    expect(below!.y).toBeGreaterThanOrEqual(name!.y + name!.height - 1); // no overlap
    expect(below!.x + below!.width).toBeLessThanOrEqual(width); // not clipped off-screen
    expect(tile!.width).toBeGreaterThanOrEqual(30);
    // One row on desktop; on tablets and phones the navigation may wrap onto further rows.
    expect(header!.height).toBeLessThanOrEqual(width >= 1024 ? 72 : 200);
    if (width === 1440) await shot(page, "46-brand-desktop-1440");
    if (width === 768) await shot(page, "47-brand-tablet-768");
    if (width === 390) await shot(page, "48-brand-mobile-390");
    if (width === 375) await shot(page, "49-brand-mobile-375");
  }
  await page.setViewportSize({ width: 1280, height: 860 });

  // Sign-out removes the organization name at once, and it does not come back.
  await signOut(page);
  await expect(context(page)).toHaveCount(0);
  await expect(identity(page)).toHaveText("VEENAKSHARA");
  await page.goto(`/trusts/${state.trust}`);
  await expect(page.getByRole("heading", { name: "Sign in required" })).toBeVisible();
  // Not even a hidden copy of an earlier screen keeps the name.
  await expect(page.getByTestId("brand-context")).toHaveCount(0);
  await expect(page.getByText(LONG_TRUST)).toHaveCount(0);
  await shot(page, "50-brand-after-sign-out");
  expect(problems).toEqual([]);
});
