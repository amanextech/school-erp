/**
 * PERF-FIX-001: navigation measurements (not acceptance). Records wall-clock time to a
 * quiet network and every /api/v1 request for each journey, so two production builds can
 * be compared. Runs only inside infrastructure/e2e-environment.ps1 with seed-workspaces.py;
 * writes perf.json to the run's report directory. Local timings are not production figures.
 */
import { test, type Page } from "@playwright/test";
import { writeFileSync } from "node:fs";
import path from "node:path";

import { expectSignedIn, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
const QUIET_MS = 400;

type Sample = { ms: number; total: number; calls: Record<string, number> };
const results: Record<string, Sample[]> = {};

function tracker(page: Page) {
  let open = 0;
  let last = Date.now();
  let calls: string[] = [];
  const api = (url: string) => new URL(url).pathname.startsWith("/api/v1/");
  page.on("request", (r) => {
    if (!api(r.url())) return;
    open += 1;
    last = Date.now();
    calls.push(`${r.method()} ${new URL(r.url()).pathname.replace("/api/v1", "").replace(/\/\d+/g, "/{id}")}`);
  });
  const done = (r: { url: () => string }) => {
    if (!api(r.url())) return;
    open -= 1;
    last = Date.now();
  };
  page.on("requestfinished", done);
  page.on("requestfailed", done);

  return async function measure(name: string, action: () => Promise<unknown>) {
    calls = [];
    const start = Date.now();
    last = start;
    await action();
    while (open > 0 || Date.now() - last < QUIET_MS) await page.waitForTimeout(25);
    const counts: Record<string, number> = {};
    for (const call of calls) counts[call] = (counts[call] ?? 0) + 1;
    (results[name] ??= []).push({ ms: last - start, total: calls.length, calls: counts });
  };
}

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
  await page.waitForLoadState("networkidle");
}

test.describe("PERF-FIX-001 measurements", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");

  test.afterAll(() => {
    const dir = process.env.E2E_REPORT_DIR;
    if (dir) writeFileSync(path.join(dir, "perf.json"), JSON.stringify(results, null, 1));
  });

  test("trust administrator: cold entry, menus, save, focus", async ({ page }) => {
    const measure = tracker(page);
    await login(page, "ws.trust");

    for (let i = 0; i < 3; i++) await measure("cold entry (trust)", () => page.goto("/dashboard"));

    const nav = page.getByTestId("trustee-shell-sidebar");
    for (let round = 0; round < 2; round++) {
      for (const item of ["Schools", "Staff & Invitations", "Roles", "Campuses", "Overview"]) {
        await measure("menu navigation", () => nav.getByRole("link", { name: item, exact: true }).click());
      }
    }

    await nav.getByRole("link", { name: "Campuses", exact: true }).click();
    await page.waitForLoadState("networkidle");
    for (let i = 0; i < 3; i++) {
      await page.getByRole("button", { name: "Add campus" }).first().click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Campus name").fill(`Perf Campus ${i}`);
      await dialog.getByLabel(/Campus code/).fill(`PERF${i}`);
      await measure("routine save (create campus)", () =>
        dialog.getByRole("button", { name: "Create campus" }).click(),
      );
    }

    const focus = () => page.evaluate(() => void window.dispatchEvent(new Event("focus")));
    await measure("focus: burst of 5", async () => {
      for (let i = 0; i < 5; i++) await focus();
    });
    await measure("focus: once, shortly after", focus);
  });

  test("two-organization user: cold entry", async ({ page }) => {
    const measure = tracker(page);
    await login(page, "ws.cross");
    for (let i = 0; i < 3; i++) await measure("cold entry (two organizations)", () => page.goto("/dashboard"));
  });

  test("two-School user: workspace switching", async ({ page }) => {
    const measure = tracker(page);
    await login(page, "ws.multi");
    await page.getByRole("button", { name: "Work in Workspace School Alpha" }).click();
    await page.waitForLoadState("networkidle");
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    for (const name of ["Beta", "Alpha", "Beta", "Alpha"]) {
      await measure("workspace switch", () => switcher.selectOption({ label: `Workspace School ${name} — Workspace Trust One` }));
    }
  });
});
