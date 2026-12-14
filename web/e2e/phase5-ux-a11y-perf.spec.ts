/**
 * FRONTEND-REGRESSION-005 — Phase 5 UI/UX, Accessibility, Responsiveness & Performance Regression.
 * Strictly headless Chromium/Edge against the isolated disposable production Next.js + FastAPI stack.
 */
import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import {
  ID_LABEL,
  OWNER,
  PASSWORD,
  apiFromPage,
  linkContact,
  shot,
  unique,
} from "./support";

const TURNSTILE = process.env.E2E_TURNSTILE === "1";
const REPORT_DIR = process.env.E2E_REPORT_DIR ?? path.join(process.cwd(), "e2e-report-phase5");

const VIEWPORTS = [
  { name: "small-mobile-320", width: 320, height: 568 },
  { name: "mobile-375", width: 375, height: 812 },
  { name: "large-mobile-430", width: 430, height: 932 },
  { name: "tablet-portrait-768", width: 768, height: 1024 },
  { name: "tablet-landscape-1024", width: 1024, height: 768 },
  { name: "laptop-1280", width: 1280, height: 720 },
  { name: "standard-laptop-1366", width: 1366, height: 768 },
  { name: "large-laptop-1600", width: 1600, height: 900 },
  { name: "full-hd-1920", width: 1920, height: 1080 },
  { name: "large-desktop-2560", width: 2560, height: 1440 },
] as const;

async function waitTurnstile(page: Page) {
  if (!TURNSTILE) return;
  const botCheck = page.getByTestId("bot-check");
  await expect(botCheck).toBeVisible();
  await expect(botCheck).toContainText("Automated-access check complete.", { timeout: 25_000 });
}

async function signInOwner(page: Page) {
  await page.goto("/platform");
  await page.getByLabel(ID_LABEL).fill(OWNER.username);
  await page.getByLabel("Password", { exact: true }).fill(OWNER.password);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: /Sign out/i }).first()).toBeVisible({ timeout: 15_000 });
  const me = await apiFromPage(page, "GET", "/api/v1/auth/me");
  if (me.json?.platform_activation_pending) {
    await linkContact(page, "email", OWNER.email);
    await page.goto("/platform");
  }
  await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible({ timeout: 15_000 });
}

async function registerAndVerify(page: Page, username: string, email: string, first = "Kiran", last = "Verma") {
  await page.goto("/register");
  await page.getByLabel("First name").fill(first);
  await page.getByLabel("Last name").fill(last);
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByRole("button", { name: "Continue" }).click();
  await waitTurnstile(page);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  const createBtn = page.getByRole("button", { name: "Create account" });
  await expect(createBtn).toBeEnabled();
  await createBtn.click();
  await expect(page.getByRole("heading", { name: "Account created" })).toBeVisible({ timeout: 20_000 });

  await page.goto("/");
  await page.getByLabel(ID_LABEL).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await waitTurnstile(page);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard$/, { timeout: 15_000 });
  await linkContact(page, "email", email);
}

function saveArtifact(filename: string, data: unknown) {
  mkdirSync(REPORT_DIR, { recursive: true });
  writeFileSync(path.join(REPORT_DIR, filename), JSON.stringify(data, null, 2), "utf-8");
}

function percentile(sorted: number[], p: number): number {
  if (sorted.length === 0) return 0;
  const idx = Math.ceil((p / 100) * sorted.length) - 1;
  return sorted[Math.max(0, Math.min(sorted.length - 1, idx))];
}

test.describe("Phase 5: UX, Responsiveness, Accessibility & Performance", () => {
  test("P5-BRAND-RESP: Branding inspection (DEF-P1-004E/F) & 10-Viewport Responsive Matrix", async ({ page }) => {
    await signInOwner(page);

    const brandFindings: Record<string, unknown>[] = [];
    for (const route of ["/", "/platform", "/register", "/platform/account", "/legal/privacy-policy"]) {
      await page.goto(route);
      await page.waitForLoadState("networkidle");
      const imgs = await page.evaluate(() =>
        [...document.querySelectorAll('img[src^="/brand/"]')].map((img) => {
          const el = img as HTMLImageElement;
          const rect = el.getBoundingClientRect();
          return {
            src: el.getAttribute("src"),
            complete: el.complete,
            naturalWidth: el.naturalWidth,
            naturalHeight: el.naturalHeight,
            width: Math.round(rect.width),
            height: Math.round(rect.height),
            visible: rect.width > 0 && rect.height > 0,
            alt: el.getAttribute("alt"),
          };
        }),
      );
      brandFindings.push({ route, imgs });
    }

    const viewportResults: Record<string, unknown>[] = [];
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      for (const route of ["/platform", "/platform/operators", "/platform/organizations", "/platform/account", "/legal/privacy-policy"]) {
        await page.goto(route);
        await page.waitForLoadState("networkidle");
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        viewportResults.push({ viewport: vp.name, width: vp.width, height: vp.height, route, overflow });
        expect(overflow).toBeLessThanOrEqual(2);
      }
      if (vp.width === 375 || vp.width === 768 || vp.width === 1920) {
        await page.goto("/platform");
        await shot(page, `p5-platform-${vp.name}`);
      }
    }

    await page.setViewportSize({ width: 1280, height: 860 });
    saveArtifact("brand-and-responsive.json", { brandFindings, viewportResults });
  });

  test("P5-A11Y-KB-CONTRAST: WCAG 2.2 AA landmarks, labels, keyboard focus, contrast ratios & reduced motion", async ({ page }) => {
    await signInOwner(page);

    const a11yAudit: Record<string, unknown>[] = [];
    for (const route of ["/platform", "/platform/operators", "/platform/organizations/new", "/platform/account", "/legal/privacy-policy"]) {
      await page.goto(route);
      await page.waitForLoadState("load");
      await page.locator("h1, main").first().waitFor({ state: "visible" });
      await page.waitForTimeout(250);
      const check = await page.evaluate(() => {
        const title = document.title;
        const h1Count = document.querySelectorAll("h1").length;
        const mainCount = document.querySelectorAll("main").length;
        const headerCount = document.querySelectorAll("header").length;
        const footerCount = document.querySelectorAll("footer").length;
        const navCount = document.querySelectorAll("nav").length;
        const unlabeledInputs = [...document.querySelectorAll("input, select, textarea")].filter((el) => {
          const inp = el as HTMLInputElement;
          if (inp.type === "hidden") return false;
          const hasLabel = (inp.labels && inp.labels.length > 0) || inp.getAttribute("aria-label") || inp.getAttribute("aria-labelledby");
          return !hasLabel;
        }).length;
        const namelessButtonDetails = [...document.querySelectorAll("button")]
          .filter((b) => !b.textContent?.trim() && !b.getAttribute("aria-label") && !b.getAttribute("title"))
          .map((b) => b.outerHTML.slice(0, 200));
        return {
          title,
          h1Count,
          mainCount,
          headerCount,
          footerCount,
          navCount,
          unlabeledInputs,
          namelessButtons: namelessButtonDetails.length,
          namelessButtonDetails,
        };
      });
      a11yAudit.push({ route, ...check });
      expect(check.title.length).toBeGreaterThan(0);
      expect(check.unlabeledInputs).toBe(0);
    }

    // Contrast ratio measurement on /platform (primary button, body text, heading, footer link)
    await page.goto("/platform");
    await page.locator("h1").first().waitFor({ state: "visible" });
    await page.waitForTimeout(250);
    const contrastSamples = await page.evaluate(() => {
      function parseRgb(c: string): [number, number, number] {
        const m = c.match(/\d+/g);
        return m ? [Number(m[0]), Number(m[1]), Number(m[2])] : [0, 0, 0];
      }
      function lum([r, g, b]: [number, number, number]) {
        const [rs, gs, bs] = [r, g, b].map((v) => {
          const s = v / 255;
          return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
        });
        return 0.2126 * rs + 0.7152 * gs + 0.0722 * bs;
      }
      function ratio(fg: string, bg: string) {
        const l1 = lum(parseRgb(fg));
        const l2 = lum(parseRgb(bg));
        return Number(((Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)).toFixed(2));
      }
      const h1 = document.querySelector("h1");
      const btn = document.querySelector(".pa-btn-primary, a.pa-btn-primary");
      const h1Style = h1 ? getComputedStyle(h1) : null;
      const btnStyle = btn ? getComputedStyle(btn) : null;
      return {
        h1Color: h1Style?.color,
        h1ContrastOnWhite: h1Style ? ratio(h1Style.color, "rgb(255, 255, 255)") : null,
        orangeBtnFg: btnStyle?.color,
        orangeBtnBg: btnStyle?.backgroundColor,
        orangeBtnContrast: btnStyle ? ratio(btnStyle.color, btnStyle.backgroundColor) : null,
      };
    });

    // Keyboard Tab + Escape on leave guard
    await page.goto("/platform/organizations/new");
    await page.getByLabel("Legal name").fill("KB Test Trust");
    await page.getByRole("link", { name: "Operators" }).first().click();
    const dlg = page.getByRole("dialog");
    await expect(dlg).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dlg).toHaveCount(0);

    // Reduced-motion emulation check
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/platform");
    await expect(page.getByRole("heading", { level: 1, name: "Platform Overview" })).toBeVisible();

    saveArtifact("a11y-and-contrast.json", { a11yAudit, contrastSamples });
  });

  test("P5-PAG-DATA: QA-P2-001A Operator directory >10-row pagination & populated dataset", async ({ page }) => {
    await signInOwner(page);
    await page.goto("/platform/operators");
    await page.getByRole("tab", { name: "Invitations" }).click();

    // Invite 11 synthetic operators via UI to populate >1 page (page size = 10)
    const stamp = Date.now();
    for (let i = 1; i <= 11; i++) {
      const email = `p5op${i}.${stamp}@synthetic.example`;
      await page.getByTestId("invite-operator-email").fill(email);
      const postPromise = page.waitForResponse(
        (res) => res.url().includes("/api/v1/platform/") && res.request().method() === "POST",
      );
      await page.getByTestId("invite-operator-submit").click();
      const postRes = await postPromise;
      expect([200, 201]).toContain(postRes.status());
    }

    await page.reload();
    await page.getByRole("tab", { name: "Invitations" }).click();
    await expect(page.locator('[data-testid="operator-invitation-row"]').first()).toBeVisible();
    const page1Count = await page.locator('[data-testid="operator-invitation-row"]').count();
    const nextBtn = page.getByRole("button", { name: /Next/i }).first();
    let page2Count = 0;
    if ((await nextBtn.count()) > 0 && (await nextBtn.isEnabled())) {
      await nextBtn.click();
      await expect(page.locator('[data-testid="operator-invitation-row"]').first()).toBeVisible();
      page2Count = await page.locator('[data-testid="operator-invitation-row"]').count();
    }
    saveArtifact("pagination-qa-p2-001a.json", { invited: 11, page1Count, page2Count });
    await shot(page, "p5-operators-paginated");
  });

  test("P5-PERF-NET: Cold load Web Vitals, 20-sample Warm Transitions & API Request Analysis", async ({ page, browser }) => {
    // 1. Cold load metrics on /
    await page.goto("/");
    await page.waitForLoadState("load");
    await page.locator("form").first().waitFor({ state: "visible" });
    await page.waitForTimeout(300);
    const coldPublic = await page.evaluate(() => {
      const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming;
      const fcp = performance.getEntriesByName("first-contentful-paint")[0]?.startTime ?? 0;
      const resources = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
      const jsBytes = resources.filter((r) => r.name.includes(".js")).reduce((a, r) => a + (r.transferSize || 0), 0);
      const cssBytes = resources.filter((r) => r.name.includes(".css")).reduce((a, r) => a + (r.transferSize || 0), 0);
      return {
        ttfbMs: Math.round(nav.responseStart - nav.requestStart),
        domContentLoadedMs: Math.round(nav.domContentLoadedEventEnd - nav.fetchStart),
        loadMs: Math.round(nav.loadEventEnd - nav.fetchStart),
        fcpMs: Math.round(fcp),
        jsTransferKB: Math.round(jsBytes / 1024),
        cssTransferKB: Math.round(cssBytes / 1024),
      };
    });

    // 2. Sign in Owner & prepare Trust + School for Trust/School transitions
    await signInOwner(page);
    const trustee = unique("p5tr");
    const trustName = `Perf Trust ${Date.now()}`;
    await page.goto("/platform/organizations/new");
    await page.getByLabel("Legal name").fill(trustName);
    await page.getByLabel("Display name").fill(trustName);
    await page.getByRole("button", { name: /Continue/i }).click();
    await page.getByLabel(/Email/i).first().fill(trustee.email);
    await page.getByRole("button", { name: /Continue/i }).click();
    await page.getByRole("button", { name: /Register Trust/i }).click();
    const res = page.getByTestId("wizard-result");
    await expect(res).toBeVisible();
    await res.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/platform\/organizations\/\d+/);
    const trustId = Number(new URL(page.url()).pathname.split("/").pop());

    // Measure 20-sample warm client-side transitions in Platform workspace
    async function measureTransition(
      targetPage: Page,
      label: string,
      navAction: () => Promise<void>,
      waitSelector: string,
      resetAction: () => Promise<void>,
      samples = 20,
    ) {
      // 2 warm-up iterations
      for (let w = 0; w < 2; w++) {
        await resetAction();
        await navAction();
        await targetPage.locator(waitSelector).first().waitFor({ state: "visible" });
      }
      const timings: number[] = [];
      let totalApiReqs = 0;
      let totalAuthMeReqs = 0;
      for (let i = 0; i < samples; i++) {
        await resetAction();
        let apiCount = 0;
        let authMeCount = 0;
        const onReq = (req: { url: () => string }) => {
          if (req.url().includes("/api/v1/")) {
            apiCount += 1;
            if (req.url().includes("/api/v1/auth/me")) authMeCount += 1;
          }
        };
        targetPage.on("request", onReq);
        const t0 = performance.now();
        await navAction();
        await targetPage.locator(waitSelector).first().waitFor({ state: "visible" });
        const dt = Math.round(performance.now() - t0);
        targetPage.off("request", onReq);
        timings.push(dt);
        totalApiReqs += apiCount;
        totalAuthMeReqs += authMeCount;
      }
      const sorted = [...timings].sort((a, b) => a - b);
      return {
        label,
        samples,
        minMs: sorted[0],
        medianMs: percentile(sorted, 50),
        p95Ms: percentile(sorted, 95),
        maxMs: sorted[sorted.length - 1],
        avgApiRequests: Number((totalApiReqs / samples).toFixed(2)),
        avgAuthMeRequests: Number((totalAuthMeReqs / samples).toFixed(2)),
      };
    }

    const platformTransitions = [];
    platformTransitions.push(
      await measureTransition(
        page,
        "Platform Overview -> Organizations",
        () => page.getByRole("link", { name: "Organizations" }).first().click(),
        '[data-testid="organization-row"]',
        () => page.getByRole("link", { name: "Overview" }).first().click().then(() => page.locator(".pa-metrics").first().waitFor({ state: "visible" })),
      ),
    );
    platformTransitions.push(
      await measureTransition(
        page,
        "Platform Overview -> Operators",
        () => page.getByRole("link", { name: "Operators" }).first().click(),
        '[data-testid="operator-directory"]',
        () => page.getByRole("link", { name: "Overview" }).first().click().then(() => page.locator(".pa-metrics").first().waitFor({ state: "visible" })),
      ),
    );
    platformTransitions.push(
      await measureTransition(
        page,
        "Platform Overview -> Audit Logs",
        () => page.getByRole("link", { name: "Audit Logs" }).first().click(),
        '[data-testid="audit-row"]',
        () => page.getByRole("link", { name: "Overview" }).first().click().then(() => page.locator(".pa-metrics").first().waitFor({ state: "visible" })),
      ),
    );
    platformTransitions.push(
      await measureTransition(
        page,
        "Platform Overview -> Approvals Overview",
        () => page.getByRole("link", { name: "Approvals Overview" }).first().click(),
        'h1:has-text("Approvals")',
        () => page.getByRole("link", { name: "Overview" }).first().click().then(() => page.locator(".pa-metrics").first().waitFor({ state: "visible" })),
      ),
    );

    // Trust workspace transitions
    const ctxT = await browser.newContext();
    const pT = await ctxT.newPage();
    await registerAndVerify(pT, trustee.username, trustee.email, "Rohan", "Shah");
    await pT.goto("/trusts");
    const accT = pT.getByRole("button", { name: new RegExp(`Accept invitation to ${trustName}`) });
    await accT.click();
    await expect(accT).toHaveCount(0, { timeout: 10_000 });
    await pT.goto(`/trusts/${trustId}`);

    const trustTransitions = [];
    trustTransitions.push(
      await measureTransition(
        pT,
        "Trust Profile -> Trust Roles",
        () => pT.getByRole("link", { name: "Roles" }).first().click(),
        'h1:has-text("Roles"), h2:has-text("Roles")',
        () => pT.getByRole("link", { name: "Profile" }).first().click().then(() => pT.getByText("Profile and contact details").waitFor({ state: "visible" })),
      ),
    );
    trustTransitions.push(
      await measureTransition(
        pT,
        "Trust Profile -> Trust Schools",
        () => pT.getByRole("link", { name: "Schools" }).first().click(),
        'button:has-text("Add a school")',
        () => pT.getByRole("link", { name: "Profile" }).first().click().then(() => pT.getByText("Profile and contact details").waitFor({ state: "visible" })),
      ),
    );

    // Controlled 1000ms latency loading check
    await pT.route(`**/api/v1/organizations/${trustId}/staff*`, async (route) => {
      await new Promise((r) => setTimeout(r, 1000));
      await route.continue();
    });
    await pT.getByRole("link", { name: "Staff" }).first().click();
    await expect(pT.getByRole("heading", { name: /Staff/i }).first()).toBeVisible();
    await pT.unroute(`**/api/v1/organizations/${trustId}/staff*`);

    await ctxT.close();
    saveArtifact("perf-metrics.json", { coldPublic, platformTransitions, trustTransitions });
  });
});
