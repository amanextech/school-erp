/**
 * STU-FE-002 browser acceptance: admission-number configuration (STU-004), General Register (STU-005), existing-student
 * imports (STU-008), independent numbering registries (STU-018) and the readmission decision gate (STU-019). Runs only
 * inside infrastructure/e2e-environment.ps1 with seed-student-registers.py. Synthetic data only.
 */
import os from "node:os";
import path from "node:path";
import fs from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn, signOut } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
const FIXTURES = path.join(os.tmpdir(), "stu-fe-002-fixtures");
const fixture = (name: string) => path.join(FIXTURES, name);
const dialog = (page: Page) => page.getByRole("dialog");
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

function ids(page: Page) {
  const m = /\/trusts\/(\d+)\/schools\/(\d+)\//.exec(page.url())!;
  return { trust: Number(m[1]), school: Number(m[2]), path: `/trusts/${m[1]}/schools/${m[2]}/students` };
}

async function openStudents(page: Page) {
  await page.getByRole("link", { name: "Students", exact: true }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/schools\/\d+\/students/);
  await expect(page.getByRole("heading", { name: "Students", exact: true })).toBeVisible();
}

async function openFromList(page: Page, linkName: string, heading: string) {
  await page.getByRole("link", { name: linkName, exact: true }).first().click();
  await expect(page.getByRole("heading", { name: heading })).toBeVisible();
}

async function openNumbers(page: Page, name: string) {
  const { path: base } = ids(page);
  await page.goto(base);
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByRole("link", { name, exact: true }).first().click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await tab(page, "Numbers and register").click();
  await expect(page.getByRole("heading", { name: "Admission and GR numbers" })).toBeVisible();
}

const noOverflow = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);

async function searchCount(page: Page, q: string) {
  const { trust, school } = ids(page);
  const r = await apiFromPage(page, "GET", `/api/v1/organizations/${trust}/schools/${school}/students/search?q=${encodeURIComponent(q)}`);
  return ((r.json as { items: unknown[] } | null)?.items ?? []).length;
}

async function upload(page: Page, name: string) {
  const { path: base } = ids(page);
  await page.goto(`${base}/imports`);
  await expect(page.getByRole("heading", { name: "Import existing students" })).toBeVisible();
  await page.getByLabel(/^File/).setInputFiles(fixture(name));
  await page.getByRole("button", { name: "Prepare preview" }).click();
}

async function createScheme(page: Page, kind: "admission" | "GR", code: string, prefix: string) {
  await page.getByRole("button", { name: `New ${kind} scheme` }).click();
  await dialog(page).getByLabel("Scheme code").fill(code);
  await dialog(page).getByLabel("Prefix").fill(prefix);
  await dialog(page).getByRole("button", { name: "Create scheme" }).click();
  await expect(page.getByText(/Scheme created as a draft/)).toBeVisible();
}

test.afterAll(() => {
  fs.rmSync(FIXTURES, { recursive: true, force: true });
});

test.describe("STU-FE-002 registration, numbering and imports", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01..04, 20: configure admission and GR numbering independently", async ({ page }) => {
    await login(page, "reg.admin");
    await openStudents(page);
    await openFromList(page, "Numbering", "Numbering registries");
    await expect(page.getByTestId("registry-ADMISSION_NO").getByText(/No active scheme/)).toBeVisible();
    await expect(page.getByTestId("registry-GR_NO").getByText(/No active scheme/)).toBeVisible();

    // A format without {SEQ} is refused before it reaches the server.
    await page.getByRole("button", { name: "New admission scheme" }).click();
    await dialog(page).getByLabel("Scheme code").fill("ADM");
    await dialog(page).getByLabel("Format", { exact: true }).fill("ADM-");
    await dialog(page).getByRole("button", { name: "Create scheme" }).click();
    await expect(dialog(page).getByText(/exactly once/)).toBeVisible();
    await page.keyboard.press("Escape");

    await createScheme(page, "admission", "ADM", "ADM-");
    const admRow = page.getByRole("table", { name: "Admission number schemes" }).getByRole("row", { name: /ADM \(v1\)/ });
    await expect(admRow).toContainText("Draft");
    await admRow.getByRole("button", { name: "Preview" }).click();
    await dialog(page).getByRole("button", { name: "Show preview" }).click();
    await expect(dialog(page).getByText("ADM-0001")).toBeVisible();
    await page.keyboard.press("Escape");
    await admRow.getByRole("button", { name: "Activate" }).click();
    await dialog(page).getByRole("button", { name: "Activate scheme" }).click();
    await expect(page.getByText("Scheme activated.")).toBeVisible();
    await expect(page.getByTestId("registry-ADMISSION_NO").getByText("{PREFIX}{SEQ}")).toBeVisible();
    // The GR registry is still unconfigured: the two registries are independent.
    await expect(page.getByTestId("registry-GR_NO").getByText(/No active scheme/)).toBeVisible();

    await createScheme(page, "GR", "GR", "GR-");
    const grRow = page.getByRole("table", { name: "General Register (GR) number schemes" }).getByRole("row", { name: /GR \(v1\)/ });
    await grRow.getByRole("button", { name: "Activate" }).click();
    await dialog(page).getByRole("button", { name: "Activate scheme" }).click();
    await expect(page.getByText("Scheme activated.")).toBeVisible();
    await expect(page.getByTestId("registry-GR_NO").getByText("GR (version 1)")).toBeVisible();
    await expect(page.getByTestId("registry-ADMISSION_NO").getByText("ADM (version 1)")).toBeVisible();
    await shot(page, "reg-numbering");
  });

  test("AC-03, 05..08, 21, 22: issue, correct and register numbers; concurrent issue is safe", async ({ page, context }) => {
    await login(page, "reg.admin");
    await openStudents(page);
    await openNumbers(page, "Asha Rao");
    await page.getByRole("button", { name: "Issue admission number" }).click();
    await dialog(page).getByRole("button", { name: "Issue number" }).click();
    await expect(page.getByText("Issued ADM-0001.")).toBeVisible();
    // A GR number is issued only once the register entry exists: the server refuses it before then.
    await page.getByRole("button", { name: "Issue GR number" }).click();
    await dialog(page).getByRole("button", { name: "Issue number" }).click();
    await expect(dialog(page).getByRole("alert")).toContainText(/register entry/i);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Establish register entry" }).click();
    await expect(page.getByText("Register entry established.")).toBeVisible();
    const entries = page.getByRole("table", { name: "General Register entries" });
    await expect(entries).toContainText("ADM-0001");
    await page.getByRole("button", { name: "Issue GR number" }).click();
    await dialog(page).getByRole("button", { name: "Issue number" }).click();
    await expect(page.getByText("Issued GR-0001.")).toBeVisible();
    await expect(page.getByTestId("number-ADMISSION_NO")).toContainText("ADM-0001");
    await expect(page.getByTestId("number-GR_NO")).toContainText("GR-0001");
    await expect(entries).toContainText("GR-0001");

    // A correction needs a reason and keeps the earlier value in history; the issued number is never rewritten.
    await page.getByTestId("number-ADMISSION_NO").getByRole("button", { name: "Correct this number" }).click();
    await dialog(page).getByLabel("Corrected number").fill("ADM-0099");
    await dialog(page).getByRole("button", { name: "Correct number" }).click();
    await expect(dialog(page).getByText("A correction needs a reason.")).toBeVisible();
    await dialog(page).getByLabel("Reason").fill("Transcription error");
    await dialog(page).getByRole("button", { name: "Correct number" }).click();
    await expect(page.getByText(/earlier value stays in history/)).toBeVisible();
    await expect(page.getByTestId("number-ADMISSION_NO")).toContainText("ADM-0099");
    const history = page.getByRole("table", { name: "Number history" });
    await expect(history).toContainText("ADM-0001");
    await expect(history).toContainText("Replaced");
    await tab(page, "Overview").click();
    await expect(page.getByText("ADM-0099")).toBeVisible();
    await shot(page, "reg-student-numbers");

    // A number another student already holds is refused, not silently taken.
    await openNumbers(page, "Priya Menon");
    await page.getByRole("button", { name: "Enter an existing number" }).first().click();
    await dialog(page).getByLabel("Number").fill("ADM-0099");
    await dialog(page).getByLabel("Reason").fill("From the old register");
    await dialog(page).getByRole("button", { name: "Record number" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await page.keyboard.press("Escape");

    // Two people issue the same student's GR number at once: one number is issued, the other is told so.
    await openNumbers(page, "Ravi Kumar");
    await page.getByRole("button", { name: "Establish register entry" }).click();
    await expect(page.getByText("Register entry established.")).toBeVisible();
    const second = await context.newPage();
    await second.goto(page.url());
    await second.getByRole("tab", { name: "Numbers and register", exact: true }).click();
    await page.getByRole("button", { name: "Issue GR number" }).click();
    await second.getByRole("button", { name: "Issue GR number" }).click();
    await second.getByRole("dialog").getByRole("button", { name: "Issue number" }).click();
    await expect(second.getByText("Issued GR-0002.")).toBeVisible();
    await dialog(page).getByRole("button", { name: "Issue number" }).click();
    await expect(page.getByText(/already holds GR-0002; nothing new was issued/)).toBeVisible();
    await second.close();
  });

  test("AC-05, 09: the General Register lists records and exports", async ({ page }) => {
    await login(page, "reg.admin");
    await openStudents(page);
    await openFromList(page, "General Register", "General Register");
    const table = page.getByRole("table", { name: "General Register", exact: true });
    await expect(table.getByRole("link", { name: "Asha Rao" })).toBeVisible();
    await expect(table).toContainText("ADM-0099");
    await expect(table).toContainText("GR-0001");
    await expect(table).toContainText("Not established");
    await page.getByLabel("Record status").selectOption("ENDED");
    await expect(table.getByRole("link", { name: "Meera Joshi" }).first()).toBeVisible();
    await expect(table.getByRole("link", { name: "Asha Rao" })).toHaveCount(0);
    await page.getByLabel("Record status").selectOption("");
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export as CSV" }).click();
    const file = await download;
    expect(file.suggestedFilename()).toMatch(/\.csv$/i);
    await expect(page.getByText(/The register was exported/)).toBeVisible();
    await table.getByRole("link", { name: "Asha Rao" }).click();
    await expect(page.getByRole("heading", { name: "Asha Rao" })).toBeVisible();
  });

  test("AC-23..25: the readmission gate cannot be bypassed and captures the reason", async ({ page }) => {
    await login(page, "reg.admin");
    await openStudents(page);
    await openNumbers(page, "Meera Joshi");
    await expect(page.getByTestId("readmission-gate")).toContainText("A decision is required");
    await expect(page.getByTestId("readmission-gate")).toContainText("GR-0042");
    // The register entry is refused until the decision exists; nothing is assumed.
    await page.getByRole("button", { name: "Establish register entry" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /decision/i })).toBeVisible();
    await expect(page.getByText("Register entry established.")).toHaveCount(0);

    await page.getByRole("button", { name: "Record decision" }).click();
    await dialog(page).getByRole("button", { name: "Record decision" }).click();
    await expect(dialog(page).getByText("Choose the outcome.")).toBeVisible();
    await expect(dialog(page).getByText("Give the reason for this decision.")).toBeVisible();
    await expect(dialog(page).getByText(/Name the circular/)).toBeVisible();
    await dialog(page).getByLabel("Outcome").selectOption("REUSE_PREVIOUS");
    await dialog(page).getByLabel("Reason").fill("Same child returning after a year");
    await dialog(page).getByLabel(/^Basis/).fill("Trust resolution 12/2026");
    await shot(page, "reg-gate-dialog");
    await dialog(page).getByRole("button", { name: "Record decision" }).click();
    await expect(page.getByTestId("readmission-gate")).toContainText("a recorded decision applies");
    await expect(page.getByTestId("readmission-gate")).toContainText("Same child returning after a year");
    await expect(page.getByTestId("readmission-gate")).toContainText("Trust resolution 12/2026");

    await page.getByRole("button", { name: "Establish register entry" }).click();
    await expect(page.getByText("Register entry established.")).toBeVisible();
    const entries = page.getByRole("table", { name: "General Register entries" });
    await expect(entries).toContainText("GR-0042");
    await expect(entries).toContainText("earlier GR reused");
    // The earlier entry has an exit, so it can be finalized; it then stays as history.
    await entries.getByRole("row", { name: /Withdrawn/ }).getByRole("button", { name: "Finalize" }).click();
    await dialog(page).getByRole("button", { name: "Finalize entry" }).click();
    await expect(page.getByText("Register entry finalized.")).toBeVisible();
  });

  test("AC-10, 12..15, 17, 18: CSV import previews first, flags problems, then imports once", async ({ page }) => {
    await login(page, "reg.admin");
    await openStudents(page);
    await upload(page, "students.csv");
    await expect(page).toHaveURL(/\/imports\/\d+$/);
    const jobUrl = page.url();
    await expect(page.getByText(/Preview only/)).toBeVisible();
    const rows = page.getByRole("table", { name: "Import rows" });
    // Original row numbers are kept: the header is line 1, the nameless row is line 4, the look-alike line 5.
    await expect(rows.getByRole("row", { name: /Row 2/ })).toContainText("Ready");
    await expect(rows.getByRole("row", { name: /Row 4/ })).toContainText("Rejected");
    await expect(rows.getByRole("row", { name: /Row 4/ })).toContainText("The name is missing.");
    await expect(rows.getByRole("row", { name: /Row 5/ })).toContainText("Possible duplicate");
    await expect(rows.getByRole("row", { name: /Row 5/ })).toContainText("Nothing is merged");
    await shot(page, "reg-import-preview");

    // Previewing created no student.
    expect(await searchCount(page, "Nikhil")).toBe(0);
    expect(await searchCount(page, "Rahul")).toBe(0);

    // The look-alike needs a recorded decision.
    await rows.getByRole("row", { name: /Row 5/ }).getByRole("button", { name: "Decide" }).click();
    await dialog(page).getByRole("button", { name: "Record decision" }).click();
    await expect(dialog(page).getByText("Choose what to do with this row.")).toBeVisible();
    await dialog(page).getByLabel("Decision").selectOption({ label: "Skip this row" });
    await dialog(page).getByLabel("Reason").fill("Already enrolled");
    await dialog(page).getByRole("button", { name: "Record decision" }).click();
    await expect(page.getByText("Decision recorded for row 5.")).toBeVisible();

    // Nothing is imported until the confirmation.
    await page.getByRole("button", { name: "Import students…" }).click();
    expect(await searchCount(page, "Nikhil")).toBe(0);
    await dialog(page).getByRole("button", { name: "Import now" }).click();
    await expect(page.getByText(/Import finished: 2 imported, 0 not imported, 2 skipped/)).toBeVisible();
    await expect(page.getByTestId("import-result")).toContainText("2");
    expect(await searchCount(page, "Nikhil")).toBe(1);
    expect(await searchCount(page, "Rahul")).toBe(1);
    await expect(rows.getByRole("row", { name: /Row 2/ })).toContainText("Imported");
    await expect(rows.getByRole("row", { name: /Row 4/ })).toContainText("Skipped");

    // The same file again returns the earlier job; no duplicate students appear.
    await upload(page, "students.csv");
    await expect(page).toHaveURL(new RegExp(`${jobUrl.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(\\?replayed=1)?$`));
    await expect(page.getByText(/does not create duplicate students/)).toBeVisible();
    expect(await searchCount(page, "Nikhil")).toBe(1);

    // A file that is not CSV or XLSX is refused before upload.
    await page.goto(`${ids(page).path}/imports`);
    await page.getByLabel(/^File/).setInputFiles(fixture("notes.pdf"));
    await page.getByRole("button", { name: "Prepare preview" }).click();
    await expect(page.getByText("Choose a .csv or .xlsx file.")).toBeVisible();
  });

  test("AC-11, 19: XLSX imports; legacy admission numbers need separate authority", async ({ page }) => {
    // The clerk may upload and import, but may not record numbers from an old system.
    await login(page, "reg.clerk");
    await openStudents(page);
    await upload(page, "legacy.csv");
    await expect(page.getByRole("alert").filter({ hasText: /permission/i })).toBeVisible();
    await expect(page).toHaveURL(/\/imports$/);
    await upload(page, "students.xlsx");
    await expect(page).toHaveURL(/\/imports\/\d+$/);
    const rows = page.getByRole("table", { name: "Import rows" });
    await expect(rows.getByRole("row", { name: /Row 2/ })).toContainText("Ready");
    await page.getByRole("button", { name: "Import students…" }).click();
    await dialog(page).getByRole("button", { name: "Import now" }).click();
    await expect(page.getByText(/Import finished: 1 imported/)).toBeVisible();
    expect(await searchCount(page, "Sanjay")).toBe(1);

    // The clerk cannot create a student from a look-alike: that needs the duplicate-review permission.
    await upload(page, "dups.csv");
    await expect(page).toHaveURL(/\/imports\/\d+$/);
    await rows.getByRole("row", { name: /Row 2/ }).getByRole("button", { name: "Decide" }).click();
    await expect(dialog(page).getByText(/needs the duplicate-review permission/)).toBeVisible();
    await expect(dialog(page).getByRole("option", { name: /create a new student/i })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await signOut(page);

    // The administrator may: the old number is recorded exactly as given and is never renumbered.
    await login(page, "reg.admin");
    await openStudents(page);
    await upload(page, "legacy.csv");
    await expect(page.getByText(/carry an admission number from an old system/)).toBeVisible();
    await page.getByRole("button", { name: "Import students…" }).click();
    await dialog(page).getByRole("button", { name: "Import now" }).click();
    await expect(page.getByText(/Import finished: 1 imported/)).toBeVisible();
    await openNumbers(page, "Vikram Desai");
    await expect(page.getByTestId("number-ADMISSION_NO")).toContainText("OLD-100");
    await expect(page.getByTestId("number-ADMISSION_NO")).toContainText("Entered manually");
  });

  test("AC-13, 16, 24, 29: read-only and partial roles are limited", async ({ page }) => {
    await login(page, "reg.viewer");
    await openStudents(page);
    await openFromList(page, "General Register", "General Register");
    await expect(page.getByRole("button", { name: "Export as CSV" })).toHaveCount(0);
    await page.goBack();
    await openFromList(page, "Numbering", "Numbering registries");
    await expect(page.getByRole("button", { name: /New (admission|GR) scheme/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Activate" })).toHaveCount(0);
    await page.goBack();
    await openFromList(page, "Imports", "Import history");
    await expect(page.getByRole("heading", { name: "Import existing students" })).toHaveCount(0);
    await page.getByRole("link", { name: /^Import \d+$/ }).first().click();
    await expect(page.getByRole("button", { name: "Import students…" })).toHaveCount(0);
    await openNumbers(page, "Priya Menon");
    await expect(page.getByRole("button", { name: /Issue (admission|GR) number/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Enter an existing number" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Establish register entry" })).toHaveCount(0);
    await signOut(page);

    // The clerk sees the pending decision but cannot make it.
    await login(page, "reg.clerk");
    await openStudents(page);
    await openNumbers(page, "Kavya Pillai");
    await expect(page.getByTestId("readmission-gate")).toContainText("A decision is required");
    await expect(page.getByRole("button", { name: "Record decision" })).toHaveCount(0);
    await expect(page.getByText(/do not include deciding this/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Correct this number" })).toHaveCount(0);
    await page.getByRole("button", { name: "Establish register entry" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /decision/i })).toBeVisible();
    await expect(page.getByText("Register entry established.")).toHaveCount(0);
  });

  test("AC-04, 27, 28: School and Trust isolation", async ({ page }) => {
    await login(page, "reg.admin");
    await openStudents(page);
    const alpha = ids(page);
    await signOut(page);
    const api = (p: string) => `/api/v1/organizations/${alpha.trust}/schools/${alpha.school}${p}`;
    const probes = ["/student-registries", "/numbering-schemes", "/student-imports", "/student-register-policy", "/student-reports/REGISTER", "/students/1/identifiers", "/students/1/register"];

    // The Beta administrator holds no permission at Alpha.
    await login(page, "reg.beta");
    for (const p of probes) {
      const r = await apiFromPage(page, "GET", api(p));
      expect([403, 404], p).toContain(r.status);
    }
    await page.goto(`${alpha.path}/register`);
    await expect(page.getByText("Asha Rao")).toHaveCount(0);
    await page.goto(`${alpha.path}/numbering`);
    await expect(page.getByText("ADM (version 1)")).toHaveCount(0);
    await signOut(page);

    // Another Trust's administrator reaches nothing of this Trust.
    await login(page, "reg.other");
    for (const p of probes) {
      const r = await apiFromPage(page, "GET", api(p));
      expect([403, 404], p).toContain(r.status);
    }
    const write = await apiFromPage(page, "POST", api("/students/1/identifiers/allocate"), { registry: "GR_NO" });
    expect([403, 404]).toContain(write.status);
  });

  test("AC-36, 37: tablet and mobile layouts, keyboard and labelled controls", async ({ page }) => {
    await login(page, "reg.admin");
    await openStudents(page);
    const { path: base } = ids(page);
    for (const [name, size] of [["tablet", { width: 768, height: 1024 }], ["mobile", { width: 390, height: 844 }]] as const) {
      await page.setViewportSize(size);
      for (const [route, heading] of [["numbering", "Numbering registries"], ["register", "General Register"], ["imports", "Import existing students"]] as const) {
        await page.goto(`${base}/${route}`);
        await expect(page.getByRole("heading", { name: heading })).toBeVisible();
        await noOverflow(page);
        await shot(page, `reg-${route}-${name}`);
      }
      await page.getByRole("link", { name: /^Import \d+$/ }).first().click();
      await expect(page.getByRole("heading", { name: /^Import \d+$/ })).toBeVisible();
      await noOverflow(page);
      await openNumbers(page, "Asha Rao");
      await noOverflow(page);
      await shot(page, `reg-numbers-${name}`);
    }
    await page.setViewportSize({ width: 1280, height: 860 });
    // Dialog controls are labelled and reachable by keyboard; Escape closes.
    await page.goto(`${base}/numbering`);
    await page.getByRole("button", { name: "New admission scheme" }).click();
    const unlabeled = await dialog(page).locator("input, select, textarea").evaluateAll((els) =>
      els.filter((el) => !(el as HTMLInputElement).labels?.length && !el.getAttribute("aria-label")).length,
    );
    expect(unlabeled).toBe(0);
    await page.keyboard.press("Tab");
    await expect(dialog(page)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await page.goto(`${base}/imports`);
    const fileInput = page.getByLabel(/^File/);
    await expect(fileInput).toBeVisible();
    await expect(page.getByLabel("Date format")).toBeVisible();
    await expect(page.getByLabel(/^Columns to leave out/)).toBeVisible();
  });
});
