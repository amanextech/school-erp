/**
 * SCH-FE-021-022-029 browser acceptance: regulatory profile, affiliations and compliance documents
 * against the real backend. Runs only inside infrastructure/e2e-environment.ps1 with
 * seed-compliance.py. Synthetic data only.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

import { apiFromPage, expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";
const PDF = (note: string) => Buffer.from(`%PDF-1.4\n% synthetic ${note}\n%%EOF\n`);
const file = (name: string, buffer: Buffer, mimeType = "application/pdf") => ({ name, mimeType, buffer });

interface Ids { org: number; school: number }
const ids: Record<"A" | "B", Ids> = { A: { org: 0, school: 0 }, B: { org: 0, school: 0 } };
let documentA = 0;
let affiliationA = 0;

const dialog = (page: Page) => page.getByRole("dialog");
const route = (s: Ids, rest: string) => `/trusts/${s.org}/schools/${s.school}/${rest}`;
const apiPath = (s: Ids, rest: string) => `/api/v1/organizations/${s.org}/schools/${s.school}/${rest}`;
const api = (page: Page, method: string, s: Ids, rest: string, body?: unknown) =>
  apiFromPage(page, method, apiPath(s, rest), body);

async function login(page: Page, who: string) {
  await page.context().clearCookies();
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

/** The ids of the two Schools, read as the person who works in both. */
async function learn(page: Page) {
  const listed = (await apiFromPage(page, "GET", "/api/v1/auth/workspaces")).json as unknown as {
    workspaces: { organization_id: number; school_id: number | null; school_name: string | null }[];
  };
  for (const w of listed.workspaces) {
    for (const [key, name] of [["A", "Alpha"], ["B", "Beta"]] as const) {
      if (w.school_id && w.school_name?.endsWith(name)) ids[key] = { org: w.organization_id, school: w.school_id };
    }
  }
  expect(ids.A.school && ids.B.school).toBeTruthy();
}

/** Open one area through the School side navigation, as a person would. */
async function open(page: Page, name: "Regulatory Profile" | "Affiliations & Recognition" | "Compliance Documents") {
  await page.getByRole("link", { name, exact: true }).filter({ visible: true }).first().click();
}

const field = (page: Page, label: string) => dialog(page).getByLabel(label, { exact: true });

async function noOverflow(page: Page, name: string) {
  // Without animation, so that each width is measured and photographed in its settled layout.
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const [width, sidebar] of [[390, 57], [768, 72], [1280, 215]] as const) {
    await page.setViewportSize({ width, height: 860 });
    await expect
      .poll(async () => Math.round((await page.locator(".pa-sidebar").boundingBox())!.width), { message: `sidebar at ${width}px` })
      .toBeGreaterThanOrEqual(sidebar);
    if (width < 1280) expect((await page.locator(".pa-sidebar").boundingBox())!.width).toBeLessThanOrEqual(sidebar);
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over, `${name} at ${width}px`).toBeLessThanOrEqual(0);
    await shot(page, `compliance-${name}-${width}`);
  }
}

/**
 * One dialog by keyboard alone: it opens from its button, holds the focus, names every field,
 * fits each width, says what is wrong, closes on Escape and gives the focus back.
 */
async function keyboardDialog(page: Page, opener: Locator, invalid?: { submit: string; message: string; wholeForm?: boolean }) {
  await opener.focus();
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toBeVisible();
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 860 });
    const box = (await dialog(page).boundingBox())!;
    expect(box.x >= 0 && box.x + box.width <= width, `dialog at ${width}px`).toBe(true);
  }
  const unnamed = await dialog(page).evaluate((node) =>
    [...node.querySelectorAll<HTMLInputElement>("input, select, textarea")].filter(
      (e) => !e.labels?.length && !e.getAttribute("aria-label"),
    ).length,
  );
  expect(unnamed, "fields without a label").toBe(0);
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => !!document.activeElement?.closest("dialog"))).toBe(true);
  // A native modal dialog never lets the focus reach the page behind it.
  for (let i = 0; i < 25; i += 1) {
    await page.keyboard.press("Tab");
    const outside = await page.evaluate(() => {
      const at = document.activeElement;
      return !!at && at !== document.body && !at.closest("dialog");
    });
    expect(outside, "focus left the dialog").toBe(false);
  }
  if (invalid) {
    await dialog(page).getByRole("button", { name: invalid.submit }).focus();
    await page.keyboard.press("Enter");
    await expect(dialog(page).getByText(invalid.message)).toBeVisible();
    if (!invalid.wholeForm) await expect(dialog(page).locator("[aria-invalid='true']").first()).toBeVisible();
  }
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(opener).toBeFocused();
}

const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])";

/** Tab reaches every control of the open dialog once, in reading order, starting where it opens. */
async function tabsInOrder(page: Page) {
  const boxes = await dialog(page).evaluate(
    (node, selector) => [...node.querySelectorAll<HTMLElement>(selector)].map((e) => {
      const r = e.getBoundingClientRect();
      return { top: Math.round(r.top + node.scrollTop), left: Math.round(r.left) };
    }),
    FOCUSABLE,
  );
  const at = () => dialog(page).evaluate(
    (node, selector) => [...node.querySelectorAll(selector)].indexOf(document.activeElement!),
    FOCUSABLE,
  );
  const visited = [await at()];
  for (let i = 0; i < boxes.length * 4 && visited.at(-1) !== boxes.length - 1; i += 1) {
    await page.keyboard.press("Tab");
    const index = await at();
    if (index !== visited.at(-1)) visited.push(index); // a date field holds several stops
  }
  expect(visited, "tab sequence").toEqual(boxes.map((_, i) => i));
  for (let i = 1; i < boxes.length; i += 1) {
    const [a, b] = [boxes[i - 1], boxes[i]];
    expect(b.top > a.top + 8 || (Math.abs(b.top - a.top) <= 40 && b.left > a.left), `control ${i} follows ${i - 1}`).toBe(true);
  }
}

/** Tab forward, or back, until the control has the focus. */
async function tabTo(page: Page, target: Locator, key: "Tab" | "Shift+Tab" = "Tab") {
  for (let i = 0; i < 60; i += 1) {
    if (await target.evaluate((e) => e === document.activeElement)) return;
    await page.keyboard.press(key);
  }
  await expect(target).toBeFocused();
}

/** Open from the button by keyboard, check the order, then leave by the Cancel button. */
async function openCheckCancel(page: Page, opener: Locator) {
  await opener.focus();
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toBeVisible();
  await tabsInOrder(page);
  await tabTo(page, dialog(page).getByRole("button", { name: "Cancel" }), "Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toHaveCount(0);
  await expect(opener).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toBeVisible();
}

async function typeInto(page: Page, label: string, text: string) {
  await tabTo(page, field(page, label));
  await page.keyboard.type(text);
}

async function submitByKeyboard(page: Page, name: string) {
  await tabTo(page, dialog(page).getByRole("button", { name }));
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toHaveCount(0);
}

/** Where the focus is: never dropped to the page body after a dialog closes. */
const focusKept = (page: Page) =>
  expect.poll(() => page.evaluate(() => !!document.activeElement && document.activeElement !== document.body), {
    message: "focus after the dialog closed",
  }).toBe(true);

/** A multipart upload from the signed-in page, for requests the screens do not offer. */
async function rawUpload(page: Page, s: Ids, title: string) {
  return page.evaluate(
    async ({ url, title }) => {
      const token = await (await fetch("/api/v1/auth/csrf")).json();
      const form = new FormData();
      form.set("category", "FIRE_SAFETY");
      form.set("title", title);
      form.set("file", new File(["%PDF-1.4\n"], "x.pdf", { type: "application/pdf" }));
      return (await fetch(url, { method: "POST", headers: { "X-CSRF-Token": token.csrf_token }, body: form })).status;
    },
    { url: apiPath(s, "documents"), title },
  );
}

test.describe("SCH-FE-021-022-029 school regulatory and compliance", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("SCH-021: profile and identifiers are recorded, amended, verified and retired", async ({ page }) => {
    await login(page, "reg.dual");
    await page.getByRole("button", { name: "Work in Reg School Alpha" }).click();
    await expect(page.getByRole("link", { name: "Compliance Documents" }).filter({ visible: true }).first()).toBeVisible();
    await learn(page);
    await login(page, "reg.managera");
    await open(page, "Regulatory Profile");
    await expect(page).toHaveURL(new RegExp(`${route(ids.A, "regulatory-profile")}$`));
    await expect(page.getByText("No regulatory profile recorded")).toBeVisible();

    await page.getByRole("button", { name: "Record regulatory profile" }).click();
    await dialog(page).getByRole("button", { name: "Save profile" }).click();
    await expect(dialog(page).getByText("Enter a year between 1700 and 2200.")).toBeVisible();
    await field(page, "Year of establishment").fill("1987");
    await dialog(page).getByLabel(/Management classification/).fill("Private unaided");
    await dialog(page).getByLabel(/Educational and regulatory authorities/).fill("Synthetic Board\nSynthetic Education Office");
    await dialog(page).getByLabel(/Declared grade coverage/).fill("1 to 10");
    await field(page, "Reason for this change").fill("First record");
    await dialog(page).getByRole("button", { name: "Save profile" }).click();
    await expect(page.getByText("Regulatory profile saved.")).toBeVisible();
    await expect(page.getByText("Synthetic Education Office")).toBeVisible();

    await page.getByRole("button", { name: "Verify profile" }).click();
    await expect(dialog(page).getByText(/not verification by a government authority/)).toBeVisible();
    await field(page, "Verification status").selectOption("INTERNALLY_REVIEWED");
    await dialog(page).getByLabel(/Notes/).fill("Checked against the file");
    await dialog(page).getByRole("button", { name: "Record verification" }).click();
    await expect(page.getByText("Verification recorded.")).toBeVisible();
    await expect(page.getByText("Reviewed internally").first()).toBeVisible();
    await expect(page.getByText("Checked against the file")).toBeVisible();

    await page.getByRole("button", { name: "Edit regulatory profile" }).click();
    await field(page, "Establishment").selectOption("EXACT_DATE");
    await field(page, "Date of establishment").fill("1987-06-15");
    await field(page, "Reason for this change").fill("Exact date found");
    await dialog(page).getByRole("button", { name: "Save profile" }).click();
    await expect(page.getByText("15 Jun 1987")).toBeVisible();
    await expect(page.getByText("Provided by the institution").first()).toBeVisible();
    await expect(page.getByText("Checked against the file")).toHaveCount(0);

    const addIdentifier = async (type: string, value: string) => {
      await page.getByRole("button", { name: "Add identifier" }).click();
      await field(page, "Identifier type").selectOption(type);
      await field(page, "Identifier").fill(value);
      await field(page, "Issuing authority").fill("Synthetic Education Office");
      await field(page, "Effective from").fill("2026-04-01");
      await field(page, "Reason for recording").fill("Issued");
      await dialog(page).getByRole("button", { name: "Record identifier" }).click();
    };
    await addIdentifier("UDISE_PLUS", "24070100101");
    await expect(page.getByText("Identifier recorded.")).toBeVisible();
    // The same identifier for an overlapping period is refused by the server, visibly.
    await addIdentifier("UDISE_PLUS", "24070100101");
    await expect(dialog(page).getByText(/already covers an overlapping period/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await addIdentifier("BOARD_SCHOOL_CODE", "BSC-7781");
    await expect(page.getByText("BSC-7781")).toBeVisible();

    await page.getByRole("button", { name: "Verify UDISE+ code" }).click();
    await field(page, "Verification status").selectOption("EXTERNALLY_VERIFIED");
    await dialog(page).getByRole("button", { name: "Record verification" }).click();
    await expect(page.getByText("Verified against an external record").first()).toBeVisible();

    await page.getByRole("button", { name: "Retire Board school code" }).click();
    await field(page, "Reason").fill("Superseded");
    await dialog(page).getByRole("button", { name: "Retire identifier" }).click();
    await expect(page.getByText(/It stays on record/)).toBeVisible();
    await page.getByLabel("Show identifiers").selectOption("RETIRED");
    await expect(page.getByText("BSC-7781")).toBeVisible();
    await expect(page.getByText("24070100101")).toHaveCount(0);
    await page.getByLabel("Show identifiers").selectOption("ACTIVE");
    await expect(page.getByText("24070100101")).toBeVisible();
    await noOverflow(page, "profile");
  });

  test("SCH-029: documents are uploaded, versioned, verified, downloaded and retired", async ({ page }) => {
    await login(page, "reg.managera");
    await open(page, "Compliance Documents");
    await expect(page.getByText("No documents", { exact: true })).toBeVisible();

    const add = async (title: string, category: string, expiry: string, upload: ReturnType<typeof file>) => {
      await page.getByRole("button", { name: "Add document" }).click();
      await field(page, "Category").selectOption(category);
      await field(page, "Title").fill(title);
      if (expiry) await dialog(page).getByLabel(/Expiry date/).fill(expiry);
      await field(page, "File").setInputFiles(upload);
    };
    const submit = () => dialog(page).getByRole("button", { name: "Upload document" }).click();

    // Content that does not match its declared type is refused by the server.
    await add("Fire safety certificate", "FIRE_SAFETY", "2030-03-31", file("fake.pdf", Buffer.from("not a pdf")));
    await submit();
    await expect(dialog(page).getByText(/does not match declared media_type/)).toBeVisible();
    await field(page, "File").setInputFiles(file("big.pdf", Buffer.concat([PDF("big"), Buffer.alloc(5 * 1024 * 1024)])));
    await submit();
    await expect(dialog(page).getByText(/larger than the/)).toBeVisible();
    await field(page, "File").setInputFiles(file("fire-v1.pdf", PDF("version one")));
    await dialog(page).getByLabel(/Responsible officer/).selectOption({ index: 1 });
    await submit();
    await expect(page.getByText("Document recorded.")).toBeVisible();

    await add("Old sanitation certificate", "SANITATION", "2020-01-31", file("old.pdf", PDF("old")));
    await submit();
    await expect(page.getByText("Old sanitation certificate")).toBeVisible();
    await page.getByLabel(/Needs attention/).check();
    await expect(page.getByText("Fire safety certificate")).toHaveCount(0);
    await expect(page.getByText("Expired", { exact: true }).first()).toBeVisible();
    await page.getByRole("button", { name: "View Old sanitation certificate" }).click();
    await expect(page.getByRole("button", { name: "Retire" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Verify" })).toHaveCount(0);
    await page.getByRole("button", { name: "Back to documents" }).click();
    await page.getByLabel(/Needs attention/).uncheck();

    await page.getByRole("button", { name: "View Fire safety certificate" }).click();
    const states = page.getByRole("group", { name: "Document states" });
    await expect(states.getByText("Scan: Not scanned")).toBeVisible();
    await expect(page.getByText("Scanned clean")).toHaveCount(0);
    await page.getByRole("button", { name: "Verify" }).click();
    await field(page, "Verification status").selectOption("INTERNALLY_REVIEWED");
    await dialog(page).getByRole("button", { name: "Record verification" }).click();
    await expect(states.getByText("Verification: Reviewed internally")).toBeVisible();
    await expect(states.getByText("Scan: Not scanned")).toBeVisible();

    await page.getByRole("button", { name: "Replace file" }).click();
    await field(page, "File").setInputFiles(file("fire-v2.pdf", PDF("version two")));
    await field(page, "Reason").fill("Renewed certificate");
    await dialog(page).getByRole("button", { name: "Upload new version" }).click();
    await expect(page.getByText("The earlier versions are kept.")).toBeVisible();
    await expect(states.getByText("Verification: Provided by the institution")).toBeVisible();
    const versions = page.getByRole("table", { name: "Document versions" });
    await expect(versions.getByText("fire-v1.pdf")).toBeVisible();
    await expect(versions.getByText("fire-v2.pdf")).toBeVisible();

    for (const [number, note] of [[2, "version two"], [1, "version one"]] as const) {
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        page.getByRole("button", { name: `Download version ${number}` }).click(),
      ]);
      expect(download.suggestedFilename()).toBe(`fire-v${number}.pdf`);
      expect(readFileSync(await download.path()).equals(PDF(note)), `version ${number} bytes`).toBe(true);
    }
    await noOverflow(page, "document");

    const listed = (await api(page, "GET", ids.A, "documents")).json as { items: { document: { id: number; title: string } }[] };
    documentA = listed.items.find((i) => i.document.title === "Fire safety certificate")!.document.id;

    await page.getByRole("button", { name: "Back to documents" }).click();
    await page.getByRole("button", { name: "View Old sanitation certificate" }).click();
    await page.getByRole("button", { name: "Retire" }).click();
    await field(page, "Reason").fill("No longer applicable");
    await dialog(page).getByRole("button", { name: "Retire document" }).click();
    await expect(page.getByText("Document retired. Its history is kept.")).toBeVisible();
    await expect(page.getByRole("table", { name: "Document versions" }).getByText("old.pdf")).toBeVisible();
    await expect(page.getByRole("button", { name: /^(Replace file|Verify|Retire)$/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Back to documents" }).click();
    await expect(page.getByRole("button", { name: "View Fire safety certificate" })).toBeVisible();
    await expect(page.getByText("Old sanitation certificate")).toHaveCount(0);
    await page.getByLabel("Record status").selectOption("RETIRED");
    await expect(page.getByText("Old sanitation certificate")).toBeVisible();
    await page.getByLabel("Record status").selectOption("ACTIVE");
    await noOverflow(page, "documents");
  });

  test("SCH-022: affiliation lifecycle, renewal history and evidence", async ({ page }) => {
    await login(page, "reg.managera");
    await open(page, "Affiliations & Recognition");
    await expect(page.getByText("No affiliation or recognition records")).toBeVisible();

    const record = async (kind: string, authority: string, number: string) => {
      await page.getByRole("button", { name: "Add record" }).click();
      await field(page, "Record type").selectOption(kind);
      await field(page, "Authority").fill(authority);
      await field(page, "Affiliation or recognition number").fill(number);
      await dialog(page).getByLabel(/Applicable levels/).fill("Primary, Secondary");
      await field(page, "Effective from").fill("2025-04-01");
      await dialog(page).getByLabel(/Valid until/).fill("2030-03-31");
      await field(page, "Reason for recording").fill("Order received");
      await dialog(page).getByRole("button", { name: "Save draft" }).click();
      await expect(page.getByText("A draft is not in force until it is activated.")).toBeVisible();
    };
    const back = () => page.getByRole("button", { name: "Back to affiliations and recognition" }).click();
    const activate = async () => {
      await page.getByRole("button", { name: "Activate" }).click();
      await dialog(page).getByRole("button", { name: "Activate" }).click();
      await expect(page.getByText("Record activated.")).toBeVisible();
    };
    const states = page.getByRole("group", { name: "Record states" });

    await record("AFFILIATION", "Synthetic Board", "AFF-1001");
    await activate();
    await expect(states.getByText("Current")).toBeVisible();
    await page.getByRole("button", { name: "Verify" }).click();
    await field(page, "Verification status").selectOption("INTERNALLY_REVIEWED");
    await dialog(page).getByRole("button", { name: "Record verification" }).click();
    await expect(states.getByText("Verification: Reviewed internally")).toBeVisible();

    // Evidence: a chosen earlier version of a School document.
    await page.getByRole("button", { name: "Attach evidence" }).click();
    await field(page, "Document").selectOption(String(documentA));
    await expect(dialog(page).getByRole("option", { name: "Version 1 (not scanned)" })).toBeAttached();
    await expect(dialog(page).getByRole("option", { name: /Old sanitation/ })).toHaveCount(0);
    await field(page, "Version").selectOption({ label: "Version 1 (not scanned)" });
    await dialog(page).getByRole("button", { name: "Attach document" }).click();
    const evidence = page.getByRole("table", { name: "Supporting evidence" });
    await expect(evidence.getByText("Fire safety certificate")).toBeVisible();
    await expect(evidence.getByText("An earlier version")).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      evidence.getByRole("button", { name: "Download Fire safety certificate" }).click(),
    ]);
    expect(readFileSync(await download.path()).equals(PDF("version one"))).toBe(true);
    await noOverflow(page, "affiliation");

    // Evidence is ended with a reason, kept in history, and can be attached again.
    await evidence.getByRole("button", { name: "Remove Fire safety certificate" }).click();
    await dialog(page).getByRole("button", { name: "Remove evidence" }).click();
    await expect(dialog(page).getByText("Say why this evidence is being removed.")).toBeVisible();
    await field(page, "Reason").fill("Wrong version attached");
    await dialog(page).getByRole("button", { name: "Remove evidence" }).click();
    await expect(page.getByText("No evidence attached")).toBeVisible();
    await page.getByRole("button", { name: "Show removed evidence" }).click();
    await expect(evidence.getByText(/Wrong version attached/)).toBeVisible();
    await page.getByRole("button", { name: "Attach evidence" }).click();
    await field(page, "Document").selectOption(String(documentA));
    await dialog(page).getByRole("button", { name: "Attach document" }).click();
    await expect(evidence.getByText("Fire safety certificate")).toBeVisible();
    await page.getByRole("button", { name: "Show removed evidence" }).click();
    await expect(evidence.getByText("Still attached")).toBeVisible();
    await expect(evidence.getByText(/Wrong version attached/)).toBeVisible();
    await page.getByRole("button", { name: "Hide removed evidence" }).click();

    // Renewal starts as a draft; the present record keeps its own dates and stays current.
    await page.getByRole("button", { name: "Renew", exact: true }).click();
    await field(page, "Effective from").fill("2025-01-01");
    await field(page, "Reason for recording").fill("Renewal order");
    await dialog(page).getByRole("button", { name: "Save draft" }).click();
    await expect(dialog(page).getByText(/The renewal must start after/)).toBeVisible();
    await field(page, "Effective from").fill("2030-04-01");
    await dialog(page).getByLabel(/Valid until/).fill("2035-03-31");
    await dialog(page).getByRole("button", { name: "Save draft" }).click();
    await expect(page.getByText(/Renewal saved as a draft/)).toBeVisible();
    await activate();
    await expect(states.getByText("Upcoming")).toBeVisible();
    await page.getByRole("button", { name: /Open the earlier term/ }).click();
    await expect(states.getByText("Current")).toBeVisible();
    await expect(page.getByText("31 Mar 2030")).toBeVisible();
    await expect(page.getByRole("button", { name: "Renew", exact: true })).toHaveCount(0);
    await back();

    await record("RECOGNITION", "Synthetic Education Office", "REC-2002");
    await activate();
    await page.getByRole("button", { name: "Retire" }).click();
    await field(page, "Reason").fill("Withdrawn by the office");
    await dialog(page).getByRole("button", { name: "Retire record" }).click();
    await expect(page.getByText("Record retired. Its history is kept.")).toBeVisible();
    await expect(page.getByText("This record is historical and read-only.")).toBeVisible();
    await expect(page.getByRole("button", { name: /^(Renew|Retire|Verify|Activate|Attach evidence)$/ })).toHaveCount(0);
    await back();
    await expect(page.getByRole("table", { name: "History" }).getByText("REC-2002", { exact: false })).toBeVisible();
    await expect(page.getByRole("table", { name: "Current and upcoming" }).getByText("AFF-1001", { exact: false })).toHaveCount(2);
    await noOverflow(page, "affiliations");

    const rows = (await api(page, "GET", ids.A, "affiliations")).json as { items: { id: number; effective_status: string }[] };
    expect(rows.items.map((r) => r.effective_status).sort()).toEqual(["ACTIVE", "FUTURE", "RETIRED"]);
    affiliationA = rows.items.find((r) => r.effective_status === "ACTIVE")!.id;
  });

  test("SCH-029-R1: requirements, correction, masking and officer names", async ({ page }) => {
    await login(page, "reg.admin");
    await page.goto(`/trusts/${ids.A.org}/document-requirements`);
    await page.getByRole("button", { name: "Add requirement" }).click();
    await field(page, "Code").fill("FIRE_NOC");
    await field(page, "Name").fill("Fire no-objection certificate");
    await field(page, "Document category").selectOption("FIRE_SAFETY");
    await field(page, "Applies from").fill("2026-01-01");
    await dialog(page).getByLabel(/must be verified/).check();
    await field(page, "Reason").fill("Trust board direction");
    await dialog(page).getByRole("button", { name: "Save draft" }).click();
    await expect(page.getByText("Saved as a draft. Activate it to apply it.")).toBeVisible();
    await page.getByRole("button", { name: "Activate Fire no-objection certificate" }).click();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText("Requirement activated.")).toBeVisible();
    await noOverflow(page, "trust-requirements");

    await login(page, "reg.managera");
    await open(page, "Compliance Documents");
    const tabs = page.getByRole("navigation", { name: "Regulatory and compliance" });
    await tabs.getByRole("link", { name: "Required documents" }).click();
    const required = page.getByRole("table", { name: "Required documents" });
    await expect(required.getByText("Missing")).toBeVisible();
    // A School cannot weaken what the Trust made mandatory.
    const weaker = await api(page, "POST", ids.A, "document-requirements", {
      requirement_code: "FIRE_NOC", name: "x", category: "FIRE_SAFETY", designation: "NOT_APPLICABLE",
      effective_from: "2026-01-01", change_reason: "x",
    });
    expect(weaker.status).toBe(409);
    await page.getByRole("button", { name: "Open Fire no-objection certificate" }).click();
    await page.getByRole("button", { name: "Link a document" }).click();
    await field(page, "Document").selectOption(String(documentA));
    await dialog(page).getByRole("button", { name: "Link to requirement" }).click();
    const linked = page.getByRole("table", { name: "Linked documents" });
    await expect(linked.getByText("Awaiting verification")).toBeVisible();

    await tabs.getByRole("link", { name: "Compliance documents" }).click();
    await page.getByRole("button", { name: "View Fire safety certificate" }).click();
    await expect(page.getByText("ManagerA Brand").or(page.getByText("Dual Brand")).or(page.getByText("Admin Brand")).first()).toBeVisible();
    const states = page.getByRole("group", { name: "Document states" });
    const verify = async () => {
      await page.getByRole("button", { name: "Verify" }).click();
      await field(page, "Verification status").selectOption("INTERNALLY_REVIEWED");
      await dialog(page).getByRole("button", { name: "Record verification" }).click();
      await expect(states.getByText("Verification: Reviewed internally")).toBeVisible();
    };
    await verify();
    await page.getByRole("button", { name: "Correct details" }).click();
    await dialog(page).getByLabel(/^Reference number/).fill("FIRE/2026/7");
    await expect(dialog(page).getByText(/reset the verification/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Save correction" }).click();
    await expect(dialog(page).getByText("Say what was wrong.")).toBeVisible();
    await field(page, "Reason for the correction").fill("Number was missing");
    await dialog(page).getByRole("button", { name: "Save correction" }).click();
    await expect(page.getByText(/verification was reset/)).toBeVisible();
    await expect(states.getByText("Verification: Provided by the institution")).toBeVisible();
    await verify();
    await noOverflow(page, "corrected-document");

    await tabs.getByRole("link", { name: "Required documents" }).click();
    // The visited screen keeps its open item (as the document register does); its status is read afresh.
    await expect(page.getByText("Present and valid").first()).toBeVisible();
    await page.getByRole("button", { name: "Back to required documents" }).click();
    await expect(required.getByText("Present and valid")).toBeVisible();
    await noOverflow(page, "requirements");
    await page.getByRole("button", { name: "Open Fire no-objection certificate" }).click();
    await linked.getByRole("button", { name: "Remove Fire safety certificate" }).click();
    await field(page, "Reason").fill("Linked in error");
    await dialog(page).getByRole("button", { name: "Remove evidence" }).click();
    await expect(page.getByText("No document linked")).toBeVisible();
    await page.getByRole("button", { name: "Show history" }).click();
    await expect(page.getByRole("table", { name: "Link history" }).getByText("Linked in error")).toBeVisible();

    const pan = await api(page, "POST", ids.A, "regulatory-identifiers", {
      identifier_type: "TAX_PAN", identifier_value: "ABCDE1234F", issuing_authority: "Synthetic authority",
      effective_from: "2026-04-01", change_reason: "x",
    });
    expect(pan.status).toBe(201);
    await login(page, "reg.viewera");
    await open(page, "Regulatory Profile");
    await expect(page.getByText(/Hidden in part or whole/)).toBeVisible();
    await expect(page.getByText("ABCDE1234F")).toHaveCount(0);
    await expect(page.getByText("24070100101")).toBeVisible();
    for (const rest of ["regulatory-profile", "regulatory-identifiers"]) {
      expect(JSON.stringify((await api(page, "GET", ids.A, rest)).json), rest).not.toContain("ABCDE1234F");
    }
    expect((await api(page, "PATCH", ids.A, `documents/${documentA}`, { expected_row_version: 1, change_reason: "x", title: "x" })).status).toBe(403);
    expect((await api(page, "POST", ids.A, "document-requirements", {
      requirement_code: "OWN", name: "x", category: "FIRE_SAFETY", designation: "MANDATORY",
      effective_from: "2026-01-01", change_reason: "x",
    })).status).toBe(403);
    await page.goto(route(ids.A, "requirements"));
    await expect(page.getByRole("table", { name: "Required documents" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add requirement" })).toHaveCount(0);
  });

  test("SCH-029-R2: exact documents, history, hidden identifiers, keyboard dialogs and Trust reset", async ({ page }) => {
    await login(page, "reg.managera");
    await open(page, "Compliance Documents");
    const tabs = page.getByRole("navigation", { name: "Regulatory and compliance" });
    await tabs.getByRole("link", { name: "Required documents" }).click();
    await page.getByRole("button", { name: "Open Fire no-objection certificate" }).click();

    // Linking evidence by keyboard, then opening exactly that document.
    const linkButton = page.getByRole("button", { name: "Link a document" });
    await keyboardDialog(page, linkButton, { submit: "Link to requirement", message: "Choose a document." });
    await linkButton.focus();
    await page.keyboard.press("Enter");
    await field(page, "Document").focus();
    await field(page, "Document").selectOption(String(documentA));
    await dialog(page).getByRole("button", { name: "Link to requirement" }).focus();
    await page.keyboard.press("Enter");
    const linked = page.getByRole("table", { name: "Linked documents" });
    await keyboardDialog(page, linked.getByRole("button", { name: "Remove Fire safety certificate" }), {
      submit: "Remove evidence", message: "Say why this evidence is being removed.",
    });
    await page.getByRole("button", { name: "Show history" }).click();
    const history = page.getByRole("table", { name: "Link history" });
    await expect(history.getByText("ManagerA Brand")).toBeVisible();
    await expect(history.getByText("Linked in error")).toBeVisible();
    await expect(history.getByRole("link", { name: "Fire safety certificate" })).toHaveCount(2);
    await noOverflow(page, "link-history");
    await linked.getByRole("link", { name: "Fire safety certificate" }).click();
    await expect(page).toHaveURL(new RegExp(`${route(ids.A, `documents/${documentA}`)}$`));
    await expect(page.getByRole("group", { name: "Document states" })).toBeVisible();
    await keyboardDialog(page, page.getByRole("button", { name: "Correct details" }), {
      submit: "Save correction", message: "Nothing has been changed.", wholeForm: true,
    });
    await noOverflow(page, "document-by-address");
    await page.getByRole("button", { name: /^Back/ }).click();
    await expect(page).toHaveURL(new RegExp(`${route(ids.A, "documents")}$`));

    // Affiliation evidence: the removal dialog.
    // Attached now, or still attached from the affiliation journey.
    expect([201, 409]).toContain((await api(page, "POST", ids.A, `affiliations/${affiliationA}/documents`, { document_id: documentA })).status);
    await open(page, "Affiliations & Recognition");
    await page.getByRole("button", { name: /View Affiliation AFF-1001 from 1 Apr 2025/ }).click();
    const evidence = page.getByRole("table", { name: "Supporting evidence" });
    await keyboardDialog(page, evidence.getByRole("button", { name: "Remove Fire safety certificate" }), {
      submit: "Remove evidence", message: "Say why this evidence is being removed.",
    });
    await expect(evidence.getByRole("link", { name: "Fire safety certificate" })).toBeVisible();

    // An "other" identifier is hidden unless it was recorded as public.
    await open(page, "Regulatory Profile");
    const addIdentifier = page.getByRole("button", { name: "Add identifier" });
    await keyboardDialog(page, addIdentifier, { submit: "Record identifier", message: "Enter the identifier." });
    await addIdentifier.click();
    await field(page, "Identifier type").selectOption("OTHER_INSTITUTIONAL");
    await expect(field(page, "Who may see it")).toHaveValue("SENSITIVE");
    await field(page, "Identifier").fill("PRIVATE-REF-4321");
    await field(page, "Issuing authority").fill("Synthetic authority");
    await field(page, "Reason for recording").fill("Keyboard journey");
    await dialog(page).getByRole("button", { name: "Record identifier" }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByText("PRIVATE-REF-4321")).toBeVisible();

    await login(page, "reg.viewera");
    await open(page, "Regulatory Profile");
    await expect(page.getByText(/4321$/).first()).toBeVisible();
    await expect(page.getByText("PRIVATE-REF-4321")).toHaveCount(0);
    for (const rest of ["regulatory-profile", "regulatory-identifiers"]) {
      expect(JSON.stringify((await api(page, "GET", ids.A, rest)).json), rest).not.toContain("PRIVATE-REF");
    }

    // The exact address is refused without the permission, and for another School's person.
    for (const who of ["reg.plaina", "reg.managerb"]) {
      await login(page, who);
      await page.goto(route(ids.A, `documents/${documentA}`));
      await expect(page.getByText("Fire safety certificate")).toHaveCount(0);
      expect([403, 404], who).toContain((await api(page, "GET", ids.A, `documents/${documentA}`)).status);
    }

    // Trust: administration from the side navigation, requirement dialogs, and the verification reset.
    await login(page, "reg.admin");
    await page.goto(`/trusts/${ids.A.org}`);
    await page.getByRole("link", { name: "School Requirements" }).filter({ visible: true }).first().click();
    await expect(page).toHaveURL(new RegExp(`/trusts/${ids.A.org}/document-requirements$`));
    await keyboardDialog(page, page.getByRole("button", { name: "Add requirement" }), { submit: "Save draft", message: "Enter a name." });
    await keyboardDialog(page, page.getByRole("button", { name: "Change Fire no-objection certificate" }), {
      submit: "Save draft", message: "Choose when it starts to apply.",
    });
    await page.goto(`/trusts/${ids.A.org}/documents`);
    await page.getByRole("button", { name: "View Reviewed trust deed" }).click();
    const states = page.getByLabel("Document states");
    await expect(states.getByText("Verification: Reviewed internally")).toBeVisible();
    await page.getByRole("button", { name: "Edit details" }).click();
    await expect(dialog(page).getByText(/reset the verification/)).toHaveCount(0);
    await field(page, "Title").fill("Reviewed trust deed (amended)");
    await expect(dialog(page).getByText(/reset the verification/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(states.getByText("Verification: Provided by the institution")).toBeVisible();
    await noOverflow(page, "trust-reset");
  });

  test("SCH-029-R3: correction, requirements and evidence removal work by keyboard alone", async ({ page }) => {
    // Requirement creation and amendment, by the Trust administrator.
    await login(page, "reg.admin");
    await page.goto(`/trusts/${ids.A.org}/document-requirements`);
    const add = page.getByRole("button", { name: "Add requirement" });
    await openCheckCancel(page, add);
    await typeInto(page, "Code", "GAS_SAFETY");
    await typeInto(page, "Name", "Gas safety certificate");
    await typeInto(page, "Applies from", "01012026");
    await tabTo(page, dialog(page).getByLabel(/must be verified/));
    await page.keyboard.press("Space");
    await typeInto(page, "Reason", "Keyboard creation");
    await submitByKeyboard(page, "Save draft");
    await expect(page.getByText("Saved as a draft. Activate it to apply it.")).toBeVisible();
    await expect(add).toBeFocused();

    await page.getByRole("button", { name: "Activate Gas safety certificate" }).focus();
    await page.keyboard.press("Enter");
    await submitByKeyboard(page, "Activate");
    await expect(page.getByText("Requirement activated.")).toBeVisible();
    await focusKept(page);

    const change = page.getByRole("button", { name: "Change Gas safety certificate" });
    await openCheckCancel(page, change);
    await typeInto(page, "Applies from", "01012027");
    await tabTo(page, field(page, "Reason"));
    await page.keyboard.type("Keyboard amendment");
    await submitByKeyboard(page, "Save draft");
    await expect(page.getByText("Saved as a draft. Activate it to apply it.")).toBeVisible();
    await focusKept(page);

    // Metadata correction.
    await login(page, "reg.managera");
    await page.goto(route(ids.A, `documents/${documentA}`));
    const correct = page.getByRole("button", { name: "Correct details" });
    await openCheckCancel(page, correct);
    await tabTo(page, field(page, "Reason for the correction"));
    await page.keyboard.type("Keyboard correction");
    await tabTo(page, dialog(page).getByLabel(/^Reference number/), "Shift+Tab");
    await page.keyboard.press("Control+A");
    await page.keyboard.type("FIRE/2026/KB");
    await submitByKeyboard(page, "Save correction");
    await expect(page.getByText(/^Correction saved/)).toBeVisible();
    await expect(page.getByText("FIRE/2026/KB").first()).toBeVisible();
    await focusKept(page);

    // Affiliation evidence removal.
    await open(page, "Affiliations & Recognition");
    await page.getByRole("button", { name: /View Affiliation AFF-1001 from 1 Apr 2025/ }).focus();
    await page.keyboard.press("Enter");
    const evidence = page.getByRole("table", { name: "Supporting evidence" });
    const remove = evidence.getByRole("button", { name: "Remove Fire safety certificate" });
    await openCheckCancel(page, remove);
    await typeInto(page, "Reason", "Keyboard removal");
    await submitByKeyboard(page, "Remove evidence");
    await expect(remove).toHaveCount(0);
    await focusKept(page);
    // Attached again for the journeys that follow.
    expect((await api(page, "POST", ids.A, `affiliations/${affiliationA}/documents`, { document_id: documentA })).status).toBe(201);
  });

  test("view-only and unpermitted people cannot manage, verify or download", async ({ page }) => {
    await login(page, "reg.viewera");
    await open(page, "Regulatory Profile");
    await expect(page.getByText("24070100101")).toBeVisible();
    await expect(page.getByRole("button", { name: /Edit regulatory|Verify|Retire|Add identifier/ })).toHaveCount(0);
    await open(page, "Affiliations & Recognition");
    await page.getByRole("button", { name: /View Affiliation AFF-1001 from 1 Apr 2025/ }).click();
    await expect(page.getByText("Download not permitted")).toBeVisible();
    await expect(page.getByRole("button", { name: /^(Renew|Retire|Verify|Activate|Attach evidence)$/ })).toHaveCount(0);
    await open(page, "Compliance Documents");
    await page.getByRole("button", { name: "View Fire safety certificate" }).click();
    await expect(page.getByRole("table", { name: "Document versions" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Download version|Replace file|^Verify$|^Retire$/ })).toHaveCount(0);

    const refused: [string, string, unknown?][] = [
      ["PUT", "regulatory-profile", { establishment_precision: "UNKNOWN", change_reason: "x", expected_row_version: 3 }],
      ["POST", "regulatory-profile/verify", { expected_row_version: 3, verification_status: "INTERNALLY_REVIEWED" }],
      ["POST", "affiliations", { record_kind: "AFFILIATION", authority_name: "x", affiliation_number: "y", effective_from: "2026-04-01", change_reason: "x" }],
      ["POST", `affiliations/${affiliationA}/documents`, { document_id: documentA }],
      ["POST", `documents/${documentA}/retire`, { expected_row_version: 3, change_reason: "x" }],
      ["GET", `documents/${documentA}/download`],
    ];
    for (const [method, rest, body] of refused) {
      expect((await api(page, method, ids.A, rest, body)).status, `${method} ${rest}`).toBe(403);
    }
    expect(await rawUpload(page, ids.A, "Viewer upload")).toBe(403);

    await login(page, "reg.plaina");
    await expect(page.getByRole("link", { name: "School Profile" }).filter({ visible: true }).first()).toBeVisible();
    await expect(page.getByRole("link", { name: /Compliance Documents|Regulatory Profile/ })).toHaveCount(0);
    for (const rest of ["regulatory-profile", "affiliations", "documents"]) {
      expect((await api(page, "GET", ids.A, rest)).status, rest).toBe(403);
    }
    await page.goto(route(ids.A, "documents"));
    await expect(page.getByText("Not available to your account")).toBeVisible();
    await expect(page.getByText("Fire safety certificate")).toHaveCount(0);
  });

  test("another School and another Trust are refused, including evidence across them", async ({ page }) => {
    await login(page, "reg.managerb");
    for (const rest of ["regulatory-profile", "affiliations", "documents", `documents/${documentA}`, `documents/${documentA}/download`]) {
      expect([403, 404], rest).toContain((await api(page, "GET", ids.A, rest)).status);
    }
    // Alpha's records through Beta's own address.
    expect((await api(page, "GET", ids.B, `documents/${documentA}`)).status).toBe(404);
    expect((await api(page, "GET", ids.B, `documents/${documentA}/download`)).status).toBe(404);
    expect((await api(page, "GET", ids.B, `affiliations/${affiliationA}/documents`)).status).toBe(404);

    await open(page, "Compliance Documents");
    await expect(page.getByText("No documents", { exact: true })).toBeVisible();
    expect(await rawUpload(page, ids.B, "Beta fire certificate")).toBe(201);
    const documentB = ((await api(page, "GET", ids.B, "documents")).json as { items: { document: { id: number } }[] }).items[0].document.id;
    const made = await api(page, "POST", ids.B, "affiliations", {
      record_kind: "AFFILIATION", authority_name: "Synthetic Board", affiliation_number: "B-1",
      effective_from: "2026-04-01", change_reason: "x",
    });
    expect(made.status).toBe(201);
    expect((await api(page, "POST", ids.B, `affiliations/${made.json!.id}/documents`, { document_id: documentA })).status).toBe(404);
    await page.goto(route(ids.A, "documents"));
    await expect(page.getByText("Fire safety certificate")).toHaveCount(0);

    await login(page, "reg.managera");
    expect((await api(page, "POST", ids.A, `affiliations/${affiliationA}/documents`, { document_id: documentB })).status).toBe(404);

    await login(page, "reg.other");
    for (const rest of ["regulatory-profile", "affiliations", "documents", `documents/${documentA}/download`]) {
      expect([403, 404], rest).toContain((await api(page, "GET", ids.A, rest)).status);
    }
    await page.goto(route(ids.A, "documents"));
    await expect(page.getByText("Fire safety certificate")).toHaveCount(0);
  });

  test("switching workspace shows nothing of the previous School; Trust administrator uses the same pages", async ({ page }) => {
    await login(page, "reg.dual");
    await page.getByRole("button", { name: "Work in Reg School Alpha" }).click();
    await open(page, "Compliance Documents");
    await expect(page.getByText("Fire safety certificate")).toBeVisible();
    const switcher = page.getByRole("combobox", { name: /switch workspace/i });
    await switcher.selectOption((await switcher.locator("option", { hasText: "Beta" }).getAttribute("value"))!);
    await expect(page.getByTestId("workspace-identity").locator("option:checked")).toContainText("Beta");
    await expect(page.getByText("Fire safety certificate")).toHaveCount(0);
    await open(page, "Compliance Documents");
    await expect(page.getByText("Beta fire certificate")).toBeVisible();
    await expect(page.getByText("Fire safety certificate")).toHaveCount(0);

    await login(page, "reg.admin");
    await page.goto(route(ids.A, "affiliations"));
    await expect(page.getByRole("table", { name: "Current and upcoming" })).toBeVisible();
    await page.goto(`/trusts/${ids.A.org}/schools/${ids.A.school}`);
    await page.getByRole("link", { name: "Compliance documents" }).filter({ visible: true }).first().click();
    await expect(page.getByText("Fire safety certificate")).toBeVisible();
  });

  test("keyboard: section links, dialog opening, closing and focus", async ({ page }) => {
    await login(page, "reg.managera");
    await open(page, "Compliance Documents");
    const addButton = page.getByRole("button", { name: "Add document" });
    await addButton.focus();
    await page.keyboard.press("Enter");
    await expect(dialog(page)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await expect(addButton).toBeFocused();
    const tab = page.getByRole("navigation", { name: "Regulatory and compliance" }).getByRole("link", { name: "Affiliations and recognition" });
    await tab.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`${route(ids.A, "affiliations")}$`));
    await page.getByRole("button", { name: /View Affiliation AFF-1001 from 1 Apr 2025/ }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("group", { name: "Record states" })).toBeVisible();
  });
});
