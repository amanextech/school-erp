/**
 * TRUST-FE-017 browser acceptance: Institutional Documents & Compliance Register.
 * Runs only inside infrastructure/e2e-environment.ps1 with seed-documents.py. Documents and
 * files are synthetic. Screenshots show only synthetic records.
 */
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
let trustOne = 0;
const day = (offset: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));

const pdf = (name: string, extra = "") => ({
  name,
  mimeType: "application/pdf",
  buffer: Buffer.from(`%PDF-1.4\n% synthetic ${extra}\n%%EOF\n`),
});

async function login(page: Page, who: string) {
  await signIn(page, who, PW);
  await expectSignedIn(page);
}
async function openRegister(page: Page) {
  await page.getByRole("link", { name: "Documents & Compliance" }).first().click();
  await expect(page).toHaveURL(/\/trusts\/\d+\/documents$/);
  trustOne = Number(/\/trusts\/(\d+)\//.exec(page.url())![1]);
  await expect(page.getByRole("heading", { name: "Documents & compliance" })).toBeVisible();
}
const dialog = (page: Page) => page.getByRole("dialog");
const row = (page: Page, name: string | RegExp) => page.getByRole("row", { name });
const openDoc = async (page: Page, title: string) => {
  await page.getByRole("button", { name: `View ${title}` }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
};

async function addDoc(page: Page, f: { title: string; category?: string; ref?: string; issue?: string; expiry?: string }) {
  await page.getByRole("button", { name: "Add document" }).first().click();
  if (f.category) await dialog(page).getByLabel("Category").selectOption(f.category);
  await dialog(page).getByLabel("Title").fill(f.title);
  if (f.ref) await dialog(page).getByLabel(/^Reference number/).fill(f.ref);
  if (f.issue) await dialog(page).getByLabel(/^Issue date/).fill(f.issue);
  if (f.expiry) await dialog(page).getByLabel(/^Expiry date/).fill(f.expiry);
  await dialog(page).getByRole("button", { name: "Record document" }).click();
  await expect(dialog(page)).toHaveCount(0);
}

test.describe("TRUST-FE-017 documents and compliance", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("AC-01/02/03/04/13: empty state, validation, metadata-only records, Backend validity", async ({ page }) => {
    await login(page, "doc.admin");
    await openRegister(page);
    // Only the seeded quarantined sample exists; filter it away to see the empty state.
    await page.getByLabel("Search").fill("zzz-no-match");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page.getByText("No documents")).toBeVisible();
    await page.getByLabel("Search").fill("");
    await page.getByRole("button", { name: "Apply filters" }).click();

    await page.getByRole("button", { name: "Add document" }).first().click();
    await dialog(page).getByRole("button", { name: "Record document" }).click();
    await expect(dialog(page).getByText("Enter the document title.")).toBeVisible();
    await dialog(page).getByLabel("Title").fill("Registration certificate");
    await dialog(page).getByLabel(/^Issue date/).fill("2026-01-01");
    await dialog(page).getByLabel(/^Expiry date/).fill("2025-01-01");
    await dialog(page).getByRole("button", { name: "Record document" }).click();
    await expect(dialog(page).getByText(/expiry date cannot be before the issue date/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    await addDoc(page, { title: "Registration certificate", category: "LEGAL_REGISTRATION", ref: "REG-001", issue: "2020-01-01", expiry: day(1000) });
    await expect(page.getByText(/Document recorded/)).toBeVisible();
    await addDoc(page, { title: "Fire safety licence", category: "REGULATORY_CERTIFICATE", ref: "FS-9", issue: "2020-01-01", expiry: day(-1) });
    const reg = row(page, /Registration certificate/);
    await expect(reg.getByText("Metadata only, no file")).toBeVisible();
    await expect(reg.getByText("Valid", { exact: true })).toBeVisible();
    await expect(row(page, /Fire safety licence/).getByText("Expired", { exact: true })).toBeVisible();

    await page.getByLabel("Validity").selectOption("EXPIRED");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(row(page, /Fire safety licence/)).toBeVisible();
    await expect(row(page, /Registration certificate/)).toHaveCount(0);
    await page.getByLabel("Validity").selectOption("");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await shot(page, "doc-register");
  });

  test("AC-05/06/07/08: upload, refuse invalid files, replace and keep earlier versions", async ({ page }) => {
    await login(page, "doc.admin");
    await openRegister(page);
    await openDoc(page, "Registration certificate");
    await expect(page.getByText("No file attached")).toBeVisible();

    await page.getByRole("button", { name: "Attach file" }).click();
    await expect(dialog(page).getByText(/Largest file: 5 MB/)).toBeVisible();
    await dialog(page).getByLabel("File").setInputFiles({ name: "tool.exe", mimeType: "application/x-msdownload", buffer: Buffer.from("MZ synthetic") });
    await dialog(page).getByLabel("Reason").fill("First scan");
    await dialog(page).getByRole("button", { name: "Upload file" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByLabel("File").setInputFiles({ name: "fake.png", mimeType: "image/png", buffer: Buffer.from("not really a png") });
    await dialog(page).getByRole("button", { name: "Upload file" }).click();
    await expect(dialog(page).getByRole("alert")).toBeVisible();
    await dialog(page).getByLabel("File").setInputFiles({ name: "big.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(6 * 1024 * 1024, 1) });
    await dialog(page).getByRole("button", { name: "Upload file" }).click();
    await expect(dialog(page).getByText(/larger than the 5 MB limit/)).toBeVisible();

    await dialog(page).getByLabel("File").setInputFiles(pdf("registration-v1.pdf", "one"));
    await dialog(page).getByRole("button", { name: "Upload file" }).click();
    await expect(page.getByText("File attached as version 1.")).toBeVisible();
    const versions = page.getByRole("table", { name: "Document versions" });
    await expect(versions.getByRole("row", { name: /registration-v1\.pdf/ })).toBeVisible();
    // The development scanner is a stub: the file is shown as not scanned, never as clean.
    await expect(versions.getByText("Scan: Not scanned")).toBeVisible();
    await expect(versions.getByText(/has not been checked for malware/)).toBeVisible();

    await page.getByRole("button", { name: "Replace file" }).click();
    await expect(dialog(page).getByText(/Version 1 and earlier are kept/)).toBeVisible();
    await dialog(page).getByLabel("File").setInputFiles(pdf("registration-v2.pdf", "two"));
    await dialog(page).getByLabel("Reason").fill("Clearer scan");
    await dialog(page).getByRole("button", { name: "Upload new version" }).click();
    await expect(page.getByText(/New version uploaded/)).toBeVisible();
    await expect(versions.getByRole("row", { name: /registration-v2\.pdf/ }).getByText("Current")).toBeVisible();
    await expect(versions.getByRole("row", { name: /registration-v1\.pdf/ })).toBeVisible();
    await shot(page, "doc-versions");
  });

  test("AC-10/11: download through the protected route; a rejected file is refused", async ({ page }) => {
    await login(page, "doc.admin");
    await openRegister(page);
    await openDoc(page, "Registration certificate");
    const [current] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download version 2" }).click(),
    ]);
    expect(current.suggestedFilename()).toBe("registration-v2.pdf");
    expect(readFileSync((await current.path())!).toString()).toContain("synthetic two");
    const [earlier] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download version 1" }).click(),
    ]);
    expect(readFileSync((await earlier.path())!).toString()).toContain("synthetic one");

    await page.getByRole("button", { name: "Back to documents" }).click();
    await openDoc(page, "Quarantined synthetic sample");
    await expect(page.getByText("Scan: Rejected by scan")).toBeVisible();
    await page.getByRole("button", { name: "Download version 1" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /cannot be used for download/ })).toBeVisible();
    await expect(page.getByText("Scan: Scanned clean")).toHaveCount(0);
    await shot(page, "doc-rejected");
  });

  test("AC-09: a manager without download permission sees details, not files", async ({ page }) => {
    await login(page, "doc.manager");
    await openRegister(page);
    await openDoc(page, "Registration certificate");
    await expect(page.getByText(/not download its files/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Download version/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Replace file" })).toBeVisible();
    // The server refuses a direct request as well.
    const status = await page.evaluate(async (id) => {
      const r = await fetch(`/api/v1/organizations/${id}/trust-documents/1/download`, { credentials: "include" });
      return r.status;
    }, trustOne);
    expect([401, 403, 404]).toContain(status);
  });

  test("AC-12/14: verification is not government verification; renewal keeps history", async ({ page }) => {
    await login(page, "doc.admin");
    await openRegister(page);
    await openDoc(page, "Fire safety licence");
    await expect(page.getByText(/Verification: Provided by the institution/)).toBeVisible();
    await expect(page.getByText(/not a government check/)).toBeVisible();

    await page.getByRole("button", { name: "Record renewal" }).click();
    await dialog(page).getByLabel("Renewed on").fill(day(0));
    await dialog(page).getByLabel("Reason").fill("Annual renewal");
    await dialog(page).getByLabel(/^New expiry date/).fill(day(-5));
    await dialog(page).getByRole("button", { name: "Record renewal" }).click();
    await expect(dialog(page).getByText(/must be later than the current one/)).toBeVisible();
    await dialog(page).getByLabel(/^New expiry date/).fill(day(400));
    await dialog(page).getByLabel("Renewal reference").fill("RN-2026");
    await dialog(page).getByRole("button", { name: "Record renewal" }).click();
    await expect(page.getByText(/Renewal recorded/)).toBeVisible();
    await expect(page.getByText("Valid", { exact: true }).first()).toBeVisible();
    const history = page.getByRole("table", { name: "Validity and renewal history" });
    await expect(history.getByRole("row", { name: /Renewal.*Annual renewal/ })).toBeVisible();
    await expect(history.getByText(/Renewal ref\. RN-2026/)).toBeVisible();
    await expect(history.getByRole("button")).toHaveCount(0); // history is not editable
    await shot(page, "doc-renewal");
  });

  test("AC-15/16: link a governing body of this Trust; correction reasons; retire keeps history", async ({ page }) => {
    await login(page, "doc.admin");
    await page.getByRole("link", { name: "Governance Register" }).first().click();
    await page.getByRole("button", { name: "Add governing body" }).first().click();
    await dialog(page).getByLabel("Code").fill("BOT");
    await dialog(page).getByLabel("Name").fill("Board of Trustees");
    await dialog(page).getByLabel("Type").selectOption("BOARD_OF_TRUSTEES");
    await dialog(page).getByRole("button", { name: "Create body" }).click();
    await expect(dialog(page)).toHaveCount(0);

    await openRegister(page);
    await openDoc(page, "Registration certificate");
    await page.getByRole("button", { name: "Link a record" }).click();
    await dialog(page).getByLabel("Record type").selectOption("GOVERNING_BODY");
    await dialog(page).getByLabel("Record", { exact: true }).selectOption({ label: "Board of Trustees" });
    await dialog(page).getByRole("button", { name: "Link record" }).click();
    await expect(page.getByText("Related record linked.")).toBeVisible();
    const links = page.getByRole("table", { name: "Related records" });
    await expect(links.getByRole("row", { name: /Governing body.*Board of Trustees/ })).toBeVisible();
    await links.getByRole("link", { name: "Open register" }).click();
    await expect(page).toHaveURL(/\/governance-register$/);
    await page.goBack();

    // Changing a validity date needs a reason, which is kept in the history. Coming back may
    // show the open document again or the register, depending on the browser's page cache.
    await expect(page).toHaveURL(/\/documents$/);
    const heading = page.getByRole("heading", { name: "Registration certificate" });
    const viewButton = page.getByRole("button", { name: "View Registration certificate" });
    await expect(heading.or(viewButton)).toBeVisible();
    if (!(await heading.isVisible())) await openDoc(page, "Registration certificate");
    await expect(heading).toBeVisible();
    await page.getByRole("button", { name: "Edit details" }).click();
    await dialog(page).getByLabel(/^Reference number/).fill("REG-001-A");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(page).getByText(/Say why the reference or a date is being corrected/)).toBeVisible();
    await dialog(page).getByLabel("Reason for the correction").fill("Typing error");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Document details saved.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Validity and renewal history" }).getByText(/Correction/)).toBeVisible();

    await page.getByRole("button", { name: "Retire", exact: true }).click();
    await expect(dialog(page).getByText(/Nothing is deleted/)).toBeVisible();
    await dialog(page).getByLabel("Reason").fill("Superseded");
    await dialog(page).getByRole("button", { name: "Retire document" }).click();
    await expect(page.getByText(/Document retired/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Edit details|Replace file|Record renewal/ })).toHaveCount(0);
    await expect(page.getByRole("table", { name: "Document versions" }).getByRole("row", { name: /registration-v1\.pdf/ })).toBeVisible();
    await page.getByRole("button", { name: "Back to documents" }).click();
    await expect(row(page, /Registration certificate/)).toHaveCount(0);
    await page.getByLabel("Record status").selectOption("RETIRED");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(row(page, /Registration certificate/).getByText("Retired")).toBeVisible();
  });

  test("AC-17: view-only user sees the register without management actions", async ({ page }) => {
    await login(page, "doc.viewer");
    await openRegister(page);
    await expect(page.getByText(/Changing it needs the document management permission/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Add document" })).toHaveCount(0);
    await openDoc(page, "Fire safety licence");
    await expect(page.getByRole("button", { name: /Edit details|Replace file|Attach file|Record renewal|Retire|Link a record/ })).toHaveCount(0);
    await expect(page.getByText(/not download its files/)).toBeVisible();
  });

  test("AC-18: a School-only user and another Trust's administrator see nothing", async ({ page, browser }) => {
    await login(page, "doc.school");
    await expect(page.getByRole("link", { name: "Documents & Compliance" })).toHaveCount(0);
    await page.goto(`/trusts/${trustOne}/documents`);
    await expect(page.getByRole("heading", { name: "Documents & compliance" })).toHaveCount(0);
    await expect(page.getByText("Fire safety licence")).toHaveCount(0);

    const other = await (await browser.newContext()).newPage();
    await login(other, "doc.other");
    await other.goto(`/trusts/${trustOne}/documents`);
    await expect(other.getByRole("heading", { name: "Documents & compliance" })).toHaveCount(0);
    for (const text of ["Fire safety licence", "Quarantined synthetic sample", "registration-v2.pdf"]) {
      await expect(other.getByText(text)).toHaveCount(0);
    }
    await other.context().close();
  });

  test("AC-19: switching workspace leaves no document data behind", async ({ page }) => {
    await login(page, "doc.choice");
    await page.getByTestId("workspace-picker").getByRole("button", { name: /Trust-wide/ }).click();
    await openRegister(page);
    await expect(page.getByText("Fire safety licence")).toBeVisible();
    await page.getByRole("combobox", { name: /switch workspace/i }).selectOption({ label: "Doc School Alpha — Doc Trust One" });
    await expect(page.getByTestId("school-shell")).toBeVisible();
    await expect(page.getByText("Fire safety licence")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Documents & compliance" })).toHaveCount(0);
  });

  test("AC-20: usable on mobile and tablet, keyboard operable", async ({ page }) => {
    await login(page, "doc.admin");
    await openRegister(page);
    for (const [w, h, name] of [[390, 844, "doc-mobile"], [768, 1024, "doc-tablet"]] as const) {
      await page.setViewportSize({ width: w, height: h });
      await expect(page.getByText("Fire safety licence")).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(1);
      await shot(page, name);
    }
    await page.setViewportSize({ width: 1280, height: 860 });
    await page.getByRole("button", { name: "Add document" }).first().focus();
    await page.keyboard.press("Enter");
    await expect(dialog(page)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
  });
});
