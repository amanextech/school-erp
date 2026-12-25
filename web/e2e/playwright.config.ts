/**
 * Browser acceptance for FOUNDATION-CLOSURE-002. Run only through
 * infrastructure/e2e-environment.ps1, which provisions a disposable database, the API
 * and this Next.js build, and sets the E2E_* variables. Uses the installed Microsoft
 * Edge (no browser download). Traces, videos and automatic screenshots are off so that
 * typed passwords and one-time codes are never written to artifacts; the specs take
 * deliberate screenshots only on screens that show no secret.
 */
import { defineConfig, devices } from "@playwright/test";
import path from "node:path";

const reportDir = process.env.E2E_REPORT_DIR ?? path.join(process.cwd(), "e2e-report");
// Per-test failure output (error-context snapshots can contain typed field values) goes to the
// run's work directory, which the harness deletes; only the JSON result and deliberate
// screenshots are kept in the report directory.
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
    ["json", { outputFile: path.join(reportDir, "playwright-results.json") }],
  ],
  use: {
    baseURL: process.env.E2E_BASE_URL,
    channel: "msedge",
    trace: "off",
    video: "off",
    screenshot: "off",
    actionTimeout: 15_000,
  },
  projects: [
    { name: "desktop", testMatch: /(auth|auth-pass-003|assisted-recovery|security|trust|veenakshara|legal-footer|dashboard-workspaces|platform-login|group-b|privacy-fe03-fe04|platform-completion|workspaces|legal-entity|governance-register|trust-documents|trust-templates|trust-branding|trust-acceptance|campuses|campus-assignments|school-ist|academics|academic-structure|progression|curriculum|lifecycle|compliance|committees-branding|planning|working-time|school-settings|school-operations|school-readiness-bulk-r1|students|student-registers|rbac-fe-001-r1|rbac-fe-batch-001|rbac-fe-batch-002|rbac-fe-batch-003|rbac-fe-remediation-001|rbac-fe-final-closure-001|approval-delegation|perf-navigation)\.spec\.ts/, use: { viewport: { width: 1280, height: 860 } } },
    {
      name: "mobile",
      testMatch: /responsive\.spec\.ts/,
      use: { ...devices["Pixel 7"], channel: "msedge", defaultBrowserType: "chromium" },
    },
  ],
});
