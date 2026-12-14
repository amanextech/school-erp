/**
 * Phase 4 Cross-Workspace Security, Authorization & Negative Scenarios Config (FRONTEND-REGRESSION-004).
 * Explicitly enforces headless: true, channel: "msedge", isolated contexts,
 * and sanitized screenshot/result output. Run only against the disposable stack.
 */
import { defineConfig } from "@playwright/test";
import path from "node:path";

const reportDir = process.env.E2E_REPORT_DIR ?? path.join(process.cwd(), "e2e-report-phase4");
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
    ["json", { outputFile: path.join(reportDir, "phase4-playwright-results.json") }],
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
      testMatch: /phase4-security\.spec\.ts/,
      use: { viewport: { width: 1280, height: 860 }, headless: true },
    },
  ],
});
