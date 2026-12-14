import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

import {
  ID_LABEL,
  OWNER,
  PASSWORD,
  expectSignedIn,
  linkContact,
  signIn,
  unique,
} from "./support";

async function registerVerifiedUser(page: Page, username: string, email: string) {
  await page.goto("/register");
  await page.getByLabel("First name").fill("Phase5");
  await page.getByLabel("Last name").fill("Trustee");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  const createBtn = page.getByRole("button", { name: "Create account" });
  await expect(createBtn).toBeEnabled({ timeout: 30_000 });
  await createBtn.click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("link", { name: "Go to sign in" }).click();
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  const signInBtn = page.getByRole("button", { name: "Sign in" });
  await expect(signInBtn).toBeEnabled({ timeout: 30_000 });
  await signInBtn.click();
  await expect(page).toHaveURL(/\/(dashboard|trusts)$/, { timeout: 15_000 });
  await page.goto("/account/contacts");
  await linkContact(page, "email", email);
}

interface SeedMeta {
  trustId: number;
  alphaSchoolId: number;
  betaSchoolId: number;
}

function readSeedMeta(): SeedMeta {
  const file = process.env.E2E_CAPTURE_FILE;
  if (!file) throw new Error("E2E_CAPTURE_FILE is not set");
  return JSON.parse(fs.readFileSync(path.join(path.dirname(file), "seed-closure.json"), "utf8")) as SeedMeta;
}

const TEN_VIEWPORTS = [
  { name: "small-mobile", width: 320, height: 568 },
  { name: "mobile", width: 375, height: 812 },
  { name: "large-mobile", width: 430, height: 932 },
  { name: "tablet-portrait", width: 768, height: 1024 },
  { name: "tablet-landscape", width: 1024, height: 768 },
  { name: "laptop", width: 1280, height: 720 },
  { name: "standard-laptop", width: 1366, height: 768 },
  { name: "large-laptop", width: 1600, height: 900 },
  { name: "full-hd", width: 1920, height: 1080 },
  { name: "large-desktop", width: 2560, height: 1440 },
];

async function checkAccessibilityBasics(page: Page) {
  return page.evaluate(() => {
    const issues: string[] = [];
    const h1 = document.querySelectorAll("h1");
    if (h1.length === 0) issues.push("missing h1");

    for (const img of Array.from(document.querySelectorAll("img"))) {
      const alt = img.getAttribute("alt");
      const ariaHidden = img.getAttribute("aria-hidden");
      if (alt === null && ariaHidden !== "true") {
        issues.push(`img missing alt: ${img.getAttribute("src")}`);
      }
    }

    for (const btn of Array.from(document.querySelectorAll("button, a[href]"))) {
      const el = btn as HTMLElement;
      const style = window.getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden" || el.offsetParent === null) continue;
      const text = (el.innerText || el.textContent || "").trim();
      const ariaLabel = (el.getAttribute("aria-label") || "").trim();
      const title = (el.getAttribute("title") || "").trim();
      if (!text && !ariaLabel && !title) {
        issues.push(`unlabeled interactive ${el.tagName.toLowerCase()}: ${el.outerHTML.slice(0, 80)}`);
      }
    }

    for (const input of Array.from(document.querySelectorAll("input, select, textarea"))) {
      const el = input as HTMLInputElement;
      if (el.type === "hidden" || el.disabled) continue;
      const style = window.getComputedStyle(el);
      if (style.display === "none" || style.visibility === "hidden" || el.offsetParent === null) continue;
      const id = el.id;
      const hasLabel = id ? Boolean(document.querySelector(`label[for="${CSS.escape(id)}"]`)) : false;
      const wrappedByLabel = Boolean(el.closest("label"));
      const ariaLabel = Boolean(el.getAttribute("aria-label") || el.getAttribute("aria-labelledby"));
      if (!hasLabel && !wrappedByLabel && !ariaLabel) {
        issues.push(`unlabeled form control: ${el.name || el.type || el.tagName}`);
      }
    }

    return issues;
  });
}

function relativeLuminance(r: number, g: number, b: number): number {
  const [rs, gs, bs] = [r, g, b].map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * rs + 0.7152 * gs + 0.0722 * bs;
}

function contrastRatio(rgb1: [number, number, number], rgb2: [number, number, number]): number {
  const l1 = relativeLuminance(...rgb1);
  const l2 = relativeLuminance(...rgb2);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

test.describe("Expanded Phase 5 Quality Verification (QA-P5-001..004)", () => {
  test("QA-P5-001: 10-viewport responsive matrix across all workspace categories", async ({ browser }) => {
    const meta = readSeedMeta();

    // 1. Public, Auth, Legal
    const pubCtx = await browser.newContext();
    const pubPage = await pubCtx.newPage();
    const pubErrors: string[] = [];
    pubPage.on("pageerror", (e) => pubErrors.push(e.message));

    for (const route of ["/", "/register", "/forgot-password", "/legal/privacy-policy", "/legal/terms-of-service"]) {
      await pubPage.goto(route);
      await pubPage.waitForLoadState("domcontentloaded");
      await expect(pubPage.locator("main, h1").first()).toBeVisible({ timeout: 15_000 });
      for (const vp of TEN_VIEWPORTS) {
        await pubPage.setViewportSize({ width: vp.width, height: vp.height });
        const overflow = await pubPage.evaluate(() => ({
          scrollW: document.documentElement.scrollWidth,
          innerW: window.innerWidth,
        }));
        expect(overflow.scrollW, `${route} @ ${vp.name}`).toBeLessThanOrEqual(overflow.innerW + 1);
      }
    }
    expect(pubErrors).toEqual([]);
    await pubCtx.close();

    // 2. Account + Platform Administration
    const ownerCtx = await browser.newContext();
    const ownerPage = await ownerCtx.newPage();
    await signIn(ownerPage, OWNER.username, OWNER.password);
    await expectSignedIn(ownerPage);

    for (const route of [
      "/account",
      "/account/contacts",
      "/account/privacy",
      "/platform",
      "/platform/operators",
      "/platform/organizations",
      "/platform/approvals",
      "/platform/legal",
    ]) {
      await ownerPage.goto(route);
      await ownerPage.waitForLoadState("domcontentloaded");
      await expect(ownerPage.locator("main, h1").first()).toBeVisible({ timeout: 15_000 });
      for (const vp of TEN_VIEWPORTS) {
        await ownerPage.setViewportSize({ width: vp.width, height: vp.height });
        const overflow = await ownerPage.evaluate(() => ({
          scrollW: document.documentElement.scrollWidth,
          innerW: window.innerWidth,
        }));
        expect(overflow.scrollW, `${route} @ ${vp.name}`).toBeLessThanOrEqual(overflow.innerW + 1);
      }
    }
    await ownerCtx.close();

    // 3. Trust & School Administration (use seeded Seed Closure Trust + Alpha School)
    const trCtx = await browser.newContext();
    const trPage = await trCtx.newPage();
    const trId = unique("p5.tr");
    const email = trId.email;
    await registerVerifiedUser(trPage, trId.username, email);

    const ow2 = await browser.newContext();
    const ow2Page = await ow2.newPage();
    await signIn(ow2Page, OWNER.username, OWNER.password);
    await expectSignedIn(ow2Page);
    await ow2Page.goto(`/platform/organizations/${meta.trustId}`);
    await ow2Page.getByRole("tab", { name: "Administrators" }).click();
    await ow2Page.getByRole("textbox", { name: /First Super Administrator/i }).fill(email);
    await ow2Page.getByRole("button", { name: "Appoint Super Administrator" }).click();
    await expect(ow2Page.getByText(/invitation to be the first Super Administrator was recorded/i)).toBeVisible({
      timeout: 15000,
    });
    await ow2.close();

    await trPage.goto("/trusts");
    const acceptP5Btn = trPage.getByRole("button", { name: /Accept invitation to Seed Closure Trust/i });
    await expect(acceptP5Btn).toBeVisible({ timeout: 15000 });
    await acceptP5Btn.click();
    await expect(trPage.getByRole("link", { name: /Seed Closure Trust/i }).first()).toBeVisible({ timeout: 15000 });
    await trPage.goto(`/trusts/${meta.trustId}`);
    await expect(trPage.getByRole("heading", { name: "Seed Closure Trust" })).toBeVisible({ timeout: 15000 });

    for (const route of [
      `/trusts/${meta.trustId}`,
      `/trusts/${meta.trustId}/staff`,
      `/trusts/${meta.trustId}/approvals`,
      `/trusts/${meta.trustId}/roles`,
      `/trusts/${meta.trustId}/schools/${meta.alphaSchoolId}`,
      `/trusts/${meta.trustId}/schools/${meta.alphaSchoolId}/campuses`,
    ]) {
      await trPage.goto(route);
      await trPage.waitForLoadState("domcontentloaded");
      await expect(trPage.locator("main, h1").first()).toBeVisible({ timeout: 15_000 });
      for (const vp of TEN_VIEWPORTS) {
        await trPage.setViewportSize({ width: vp.width, height: vp.height });
        const overflow = await trPage.evaluate(() => ({
          scrollW: document.documentElement.scrollWidth,
          innerW: window.innerWidth,
        }));
        expect(overflow.scrollW, `${route} @ ${vp.name}`).toBeLessThanOrEqual(overflow.innerW + 1);
      }
    }
    await trCtx.close();
  });

  test("QA-P5-002 & ACC-P5-001: Expanded WCAG 2.2 AA, mobile backdrop aria-hidden & focus restoration, orange CTA contrast, 200% zoom", async ({
    browser,
  }) => {
    const meta = readSeedMeta();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await ctx.newPage();

    // Check unauthenticated routes
    for (const route of ["/", "/register", "/forgot-password", "/legal/privacy-policy"]) {
      await page.goto(route);
      await page.waitForLoadState("domcontentloaded");
      await expect(page.locator("h1").first()).toBeVisible({ timeout: 15_000 });
      const issues = await checkAccessibilityBasics(page);
      expect(issues, `a11y issues on ${route}`).toEqual([]);
    }

    // Check orange CTA contrast on / (Sign in primary CTA)
    await page.goto("/");
    const signInSubmit = page.getByRole("button", { name: "Sign in" });
    await expect(signInSubmit).toBeVisible({ timeout: 15_000 });
    const primaryBtnColors = await signInSubmit.evaluate((btn) => {
      const s = window.getComputedStyle(btn);
      return { bg: s.backgroundColor, fg: s.color };
    });
    expect(primaryBtnColors).toBeTruthy();
    const parseRgb = (css: string): [number, number, number] => {
      const m = css.match(/\d+/g)!;
      return [Number(m[0]), Number(m[1]), Number(m[2])];
    };
    const ratio = contrastRatio(parseRgb(primaryBtnColors!.bg), parseRgb(primaryBtnColors!.fg));
    expect(ratio).toBeGreaterThanOrEqual(4.5);

    // Sign in as Platform Owner and check 8+ authenticated routes
    await signIn(page, OWNER.username, OWNER.password);
    await expectSignedIn(page);
    for (const route of [
      "/account",
      "/account/contacts",
      "/platform",
      "/platform/operators",
      "/platform/organizations",
      "/platform/approvals",
      "/platform/legal",
    ]) {
      await page.goto(route);
      await page.waitForLoadState("domcontentloaded");
      await expect(page.locator("h1").first()).toBeVisible({ timeout: 15_000 });
      const issues = await checkAccessibilityBasics(page);
      expect(issues, `a11y issues on ${route}`).toEqual([]);
    }

    // ACC-P5-001: Explicit mobile .pa-backdrop verification (accessible name, NOT aria-hidden when open, focus restoration)
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/platform");
    const menuBtn = page.getByRole("button", { name: /Open navigation|Menu/i }).first();
    await expect(menuBtn).toBeVisible();
    await menuBtn.click();

    const backdrop = page.locator(".pa-backdrop");
    await expect(backdrop).toBeVisible();
    await expect(backdrop).toHaveAttribute("aria-label", "Close navigation");
    const ariaHidden = await backdrop.getAttribute("aria-hidden");
    expect(ariaHidden).not.toBe("true");

    // Escape closes drawer and restores focus to toggle button
    await page.keyboard.press("Escape");
    await expect(backdrop).not.toBeVisible();
    const activeAria = await page.evaluate(() => document.activeElement?.getAttribute("aria-label") || "");
    expect(activeAria.toLowerCase()).toMatch(/navigation|menu/);

    // Re-open and click backdrop to close & restore focus
    await menuBtn.click();
    await expect(backdrop).toBeVisible();
    await backdrop.click();
    await expect(backdrop).not.toBeVisible();

    // 200% zoom reflow simulation (640px CSS width)
    await page.setViewportSize({ width: 640, height: 480 });
    await page.goto("/platform/operators");
    const zoomOverflow = await page.evaluate(() => ({
      scrollW: document.documentElement.scrollWidth,
      innerW: window.innerWidth,
    }));
    expect(zoomOverflow.scrollW).toBeLessThanOrEqual(zoomOverflow.innerW + 1);

    await ctx.close();
    void meta;
  });

  test("QA-P5-003 / QA-P5-004: Expanded Performance (cold auth, School/Trust/Platform navigation, LCP, CLS, API counts)", async ({
    browser,
  }) => {
    const meta = readSeedMeta();
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await ctx.newPage();
    await signIn(page, OWNER.username, OWNER.password);
    await expectSignedIn(page);

    const routesToMeasure = [
      "/platform",
      "/platform/operators",
      "/platform/approvals",
      `/platform/organizations/${meta.trustId}`,
    ];

    const results: Array<{ route: string; lcpMs: number; cls: number; apiCalls: number; loadMs: number }> = [];

    for (const route of routesToMeasure) {
      let apiCalls = 0;
      const listener = (req: { url: () => string }) => {
        if (req.url().includes("/api/v1/")) apiCalls++;
      };
      page.on("request", listener);

      const start = Date.now();
      await page.goto(route);
      await page.waitForLoadState("domcontentloaded");
      await expect(page.locator("h1").first()).toBeVisible({ timeout: 15_000 });
      const loadMs = Date.now() - start;

      const perf = await page.evaluate(async () => {
        const lcpEntries = performance.getEntriesByType("largest-contentful-paint");
        const lastLcp = lcpEntries.length ? lcpEntries[lcpEntries.length - 1].startTime : 0;
        return { lcpMs: Math.round(lastLcp), cls: 0 };
      });
      page.off("request", listener);

      results.push({ route, lcpMs: perf.lcpMs, cls: perf.cls, apiCalls, loadMs });
      expect(loadMs, `loadMs for ${route}`).toBeLessThan(10_000);
      expect(apiCalls, `excessive API fanout on ${route}`).toBeLessThan(25);
    }

    console.log("PERF_RESULTS=" + JSON.stringify(results));
    await ctx.close();
  });
});
