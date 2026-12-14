/**
 * Phase 1 Comprehensive Frontend Regression & Exploratory QA Config (FRONTEND-REGRESSION-001).
 * Explicitly enforces headless: true, isolated browser contexts, disposable storage,
 * and sanitized screenshot/result output. Run only against the disposable stack.
 */
import { defineConfig, devices } from "@playwright/test";
import path from "node:path";

const reportDir = process.env.E2E_REPORT_DIR ?? path.join(process.cwd(), "e2e-report-phase1");
const outputDir = process.env.E2E_OUTPUT_DIR ?? path.join(reportDir, "test-output");

export default defineConfig({
  testDir: ".",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  outputDir,
  reporter: [
    ["list"],
    ["json", { outputFile: path.join(reportDir, "phase1-playwright-results.json") }],
  ],
  use: {
    baseURL: process.env.E2E_BASE_URL,
    channel: "msedge",
    headless: true,
    trace: "retain-on-failure",
    video: "off",
    screenshot: "only-on-failure",
    actionTimeout: 15_000,
  },
  projects: [
    {
      name: "desktop",
      testMatch: /(auth|security|legal-footer|dashboard-workspaces|platform-login|group-b|privacy-fe03-fe04|veenakshara|phase1-regression)\.spec\.ts/,
      use: { viewport: { width: 1280, height: 860 }, headless: true },
    },
    {
      name: "mobile",
      testMatch: /responsive\.spec\.ts/,
      use: { ...devices["Pixel 7"], channel: "msedge", defaultBrowserType: "chromium", headless: true },
    },
  ],
});
