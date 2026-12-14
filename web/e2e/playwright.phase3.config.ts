/**
 * Phase 3 Comprehensive Trust & School Foundation Regression & Exploratory Config (FRONTEND-REGRESSION-003).
 * Explicitly enforces headless: true, isolated browser contexts, disposable storage,
 * and sanitized screenshot/result output. Run only against the disposable stack.
 */
import { defineConfig } from "@playwright/test";
import path from "node:path";

const reportDir = process.env.E2E_REPORT_DIR ?? path.join(process.cwd(), "e2e-report-phase3");
const outputDir = process.env.E2E_OUTPUT_DIR ?? path.join(reportDir, "test-output");

export default defineConfig({
  testDir: ".",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  outputDir,
  reporter: [
    ["list"],
    ["json", { outputFile: path.join(reportDir, "phase3-playwright-results.json") }],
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
      testMatch: /phase3-regression\.spec\.ts/,
      use: { viewport: { width: 1280, height: 860 }, headless: true },
    },
  ],
});
