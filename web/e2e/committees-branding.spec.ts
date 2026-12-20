/**
 * SCH-FE-028-030 browser acceptance: School committees and membership, and School branding,
 * against the real backend. Runs only inside infrastructure/e2e-environment.ps1 with
 * seed-committees.py. Synthetic data only.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

import { apiFromPage, expectSignedIn, shot, signIn } from "./support";

const PW = process.env.E2E_WS_PASSWORD ?? "";

interface Ids { org: number; school: number }
const ids: Record<"A" | "B" | "O", Ids> = { A: { org: 0, school: 0 }, B: { org: 0, school: 0 }, O: { org: 0, school: 0 } };
const docs = { letterA: 0, letterB: 0, letterO: 0, logoPdfA: 0, apptB: 0 };

const dialog = (page: Page) => page.getByRole("dialog");
const apiPath = (s: Ids, rest: string) => `/api/v1/organizations/${s.org}/schools/${s.school}/${rest}`;
const api = (page: Page, method: string, s: Ids, rest: string, body?: unknown) => apiFromPage(page, method, apiPath(s, rest), body);
const route = (s: Ids, rest: string) => `/trusts/${s.org}/schools/${s.school}/${rest}`;
const field = (page: Page, label: string | RegExp) => dialog(page).getByLabel(label);

async function login(page: Page, who: string) {
  await page.context().clearCookies();
  await signIn(page, who, PW);
  await expectSignedIn(page);
}

async function learn(page: Page) {
  const listed = (await apiFromPage(page, "GET", "/api/v1/auth/workspaces")).json as unknown as {
    workspaces: { organization_id: number; school_id: number | null; school_name: string | null }[];
  };
  for (const w of listed.workspaces) {
    for (const [key, name] of [["A", "Alpha"], ["B", "Beta"], ["O", "Other"]] as const) {
      if (w.school_id && w.school_name?.endsWith(name)) ids[key] = { org: w.organization_id, school: w.school_id };
    }
  }
}

const PDF = (note: string) => `%PDF-1.4\n% synthetic ${note}\n%%EOF\n`;

/** A School document uploaded from the signed-in page, for fixtures the screens under test do not create. */
async function upload(page: Page, s: Ids, category: string, title: string) {
  return page.evaluate(
    async ({ url, category, title, body }) => {
      const token = await (await fetch("/api/v1/auth/csrf")).json();
      const form = new FormData();
      form.set("category", category);
      form.set("title", title);
      form.set("file", new File([body], "x.pdf", { type: "application/pdf" }));
      const r = await fetch(url, { method: "POST", headers: { "X-CSRF-Token": token.csrf_token }, body: form });
      const json = await r.json();
      return { status: r.status, id: (json?.document?.id ?? 0) as number };
    },
    { url: apiPath(s, "documents"), category, title, body: PDF(title) },
  );
}

/** Choose a School document in the attach dialog by its title (the option's label also carries its category). */
async function chooseDocument(page: Page, title: string) {
  const select = dialog(page).getByLabel("Document", { exact: true });
  const value = await select.locator("option", { hasText: title }).first().getAttribute("value");
  await select.selectOption(value!);
}

/** A committee, a person and an active appointment created by API, for fixtures the screens under test do not create. */
async function seedAppointment(page: Page, s: Ids, code: string, person: string, designation: string, bodyId?: number) {
  let body = bodyId;
  if (!body) {
    const created = await api(page, "POST", s, "committees", { body_code: code, name: `${code} committee`, body_type: "ADVISORY_BODY" });
    expect(created.status).toBe(201);
    body = (created.json as unknown as { id: number }).id;
  }
  const who = await api(page, "POST", s, "committee-people", { person_type: "EXTERNAL_PERSON", full_name: person });
  expect(who.status).toBe(201);
  const appt = await api(page, "POST", s, `committees/${body}/appointments`, {
    person_id: (who.json as unknown as { id: number }).id, designation, appointed_on: "2026-01-01", effective_from: "2026-01-01",
  });
  expect(appt.status).toBe(201);
  return (appt.json as unknown as { id: number }).id;
}

async function open(page: Page, name: "Committees" | "School Branding") {
  await page.getByRole("link", { name, exact: true }).filter({ visible: true }).first().click();
}

async function noOverflow(page: Page, name: string) {
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 860 });
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over, `${name} at ${width}px`).toBeLessThanOrEqual(0);
    await shot(page, `committees-branding-${name}-${width}`);
  }
  await page.setViewportSize({ width: 1280, height: 860 });
}

/** One dialog by keyboard alone: opens from its button, holds the focus, names every field, closes on Escape. */
async function keyboardDialog(page: Page, opener: Locator, invalid: { submit: string; message: string }) {
  await opener.focus();
  await page.keyboard.press("Enter");
  await expect(dialog(page)).toBeVisible();
  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 860 });
    const box = (await dialog(page).boundingBox())!;
    expect(box.x >= 0 && box.x + box.width <= width, `dialog at ${width}px`).toBe(true);
  }
  await page.setViewportSize({ width: 1280, height: 860 });
  const unnamed = await dialog(page).evaluate((node) =>
    [...node.querySelectorAll<HTMLInputElement>("input, select, textarea")].filter((e) => !e.labels?.length && !e.getAttribute("aria-label")).length,
  );
  expect(unnamed, "fields without a label").toBe(0);
  for (let i = 0; i < 30; i += 1) {
    await page.keyboard.press("Tab");
    const outside = await page.evaluate(() => {
      const at = document.activeElement;
      return !!at && at !== document.body && !at.closest("dialog");
    });
    expect(outside, "focus left the dialog").toBe(false);
  }
  await dialog(page).getByRole("button", { name: invalid.submit }).focus();
  await page.keyboard.press("Enter");
  await expect(dialog(page).getByText(invalid.message)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await expect(opener).toBeFocused();
}

test.describe("SCH-FE-028-030 committees and School branding", () => {
  test.skip(!PW, "E2E_WS_PASSWORD is not set");
  test.describe.configure({ mode: "serial" });

  test("fixtures: a letter in each School and in the other Trust, and a non-logo document in Alpha", async ({ page }) => {
    await login(page, "com.dual");
    await page.getByRole("button", { name: "Work in Com School Alpha" }).click();
    await expect(page.getByRole("link", { name: "Committees", exact: true }).filter({ visible: true }).first()).toBeVisible();
    await learn(page);
    expect(ids.A.school && ids.B.school).toBeTruthy();
    await login(page, "com.admin");
    await learn(page);
    await login(page, "com.managera");
    const a = await upload(page, ids.A, "APPOINTMENT_LETTER", "Alpha appointment letter");
    expect(a.status).toBe(201);
    docs.letterA = a.id;
    const plain = await upload(page, ids.A, "COMPLIANCE_OTHER", "Alpha non-logo document");
    expect(plain.status).toBe(201);
    docs.logoPdfA = plain.id;
    await login(page, "com.managerb");
    const b = await upload(page, ids.B, "APPOINTMENT_LETTER", "Beta appointment letter");
    expect(b.status).toBe(201);
    docs.letterB = b.id;
    await login(page, "com.other");
    const listed = (await apiFromPage(page, "GET", "/api/v1/auth/workspaces")).json as unknown as {
      workspaces: { organization_id: number; school_id: number | null }[];
    };
    const other = listed.workspaces.find((w) => w.school_id);
    if (other?.school_id) {
      ids.O = { org: other.organization_id, school: other.school_id };
      docs.letterO = (await upload(page, ids.O, "APPOINTMENT_LETTER", "Other trust letter")).id;
    }
  });

  test("AC-028-01..03, 06, 07: the committee is recorded, a person appointed and a letter attached once", async ({ page }) => {
    await login(page, "com.managera");
    await open(page, "Committees");
    await expect(page.getByRole("heading", { name: "Committees", exact: true })).toBeVisible();
    await noOverflow(page, "register");
    await keyboardDialog(page, page.getByRole("button", { name: "Add committee" }), { submit: "Record committee", message: "Enter a short code, for example SMC." });

    await page.getByRole("button", { name: "Add committee" }).click();
    await field(page, /^Committee code/).fill("SMC");
    await field(page, "Name").fill("School Management Committee");
    await dialog(page).getByRole("button", { name: "Record committee" }).click();
    await expect(page.getByText("Committee recorded. Appoint its members next.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "School Management Committee" })).toBeVisible();

    // A duplicate code in the same School is refused by the server and shown.
    await page.getByRole("button", { name: "Back to committees" }).click();
    await page.getByRole("button", { name: "Add committee" }).click();
    await field(page, /^Committee code/).fill("SMC");
    await field(page, "Name").fill("Another");
    await dialog(page).getByRole("button", { name: "Record committee" }).click();
    await expect(dialog(page).getByText(/already exists/i)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    await page.getByRole("button", { name: "Add person" }).click();
    await field(page, "Full name").fill("Asha Synthetic");
    await dialog(page).getByRole("button", { name: "Record person" }).click();
    await expect(page.getByText("Person recorded.")).toBeVisible();

    await page.getByRole("button", { name: "View committee School Management Committee" }).click();
    await page.getByRole("button", { name: "Appoint member" }).click();
    await field(page, "Person").selectOption({ label: "Asha Synthetic" });
    await field(page, /^Office or designation/).fill("Chairperson");
    await field(page, "Office bearer").check();
    await dialog(page).getByRole("button", { name: "Record appointment" }).click();
    await expect(page.getByRole("button", { name: "End appointment of Asha Synthetic, Chairperson" })).toBeVisible();
    await expect(page.getByText("Office bearer").first()).toBeVisible();

    await page.getByRole("button", { name: "Documents for Asha Synthetic, Chairperson" }).click();
    await page.getByRole("button", { name: "Attach document" }).click();
    await chooseDocument(page, "Alpha appointment letter");
    await dialog(page).getByRole("button", { name: "Attach document" }).click();
    await expect(page.getByRole("link", { name: "Alpha appointment letter" })).toBeVisible();
    await shot(page, "committees-appointment-documents");

    // AC-028-07: the same version again is refused.
    await page.getByRole("button", { name: "Attach document" }).click();
    await chooseDocument(page, "Alpha appointment letter");
    await dialog(page).getByRole("button", { name: "Attach document" }).click();
    await expect(dialog(page).getByText(/already attached/i)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
  });

  test("AC-028-02: a committee can be amended, made inactive and then takes no new appointment", async ({ page }) => {
    await login(page, "com.managera");
    await open(page, "Committees");
    await page.getByRole("button", { name: "View committee School Management Committee" }).click();
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await field(page, "Purpose").fill("Oversees the School");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByText("Oversees the School")).toBeVisible();
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await field(page, "Status").selectOption("INACTIVE");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByText(/This committee is inactive/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Appoint member" })).toHaveCount(0);
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await field(page, "Status").selectOption("ACTIVE");
    await dialog(page).getByRole("button", { name: "Save changes" }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Appoint member" })).toBeVisible();
  });

  test("AC-028-08: another School's and another Trust's documents are refused", async ({ page }) => {
    await login(page, "com.managera");
    const list = (await api(page, "GET", ids.A, "committees")).json as unknown as { items: { id: number }[] };
    const body = list.items[0].id;
    const appts = (await api(page, "GET", ids.A, `committees/${body}/appointments`)).json as unknown as { items: { id: number }[] };
    const attach = (documentId: number) =>
      api(page, "POST", ids.A, `committees/${body}/appointments/${appts.items[0].id}/documents`, { document_id: documentId, link_role: "APPOINTMENT_LETTER" });
    expect((await attach(docs.letterB)).status).toBe(404);
    if (docs.letterO) expect((await attach(docs.letterO)).status).toBe(404);
    expect([400, 409]).toContain((await attach(docs.letterA)).status);
  });

  test("AC-028-05, 09: ending keeps the record, and no account or access was created", async ({ page }) => {
    await login(page, "com.admin");
    await learn(page);
    const before = ((await apiFromPage(page, "GET", `/api/v1/organizations/${ids.A.org}/members`)).json as unknown as { items?: unknown[] } | unknown[]);
    const count = (v: unknown) => (Array.isArray(v) ? v.length : ((v as { items?: unknown[] })?.items?.length ?? -1));
    await login(page, "com.managera");
    await open(page, "Committees");
    await page.getByRole("button", { name: "View committee School Management Committee" }).click();
    await page.getByRole("button", { name: "End appointment of Asha Synthetic, Chairperson" }).click();
    await dialog(page).getByRole("button", { name: "End appointment" }).click();
    await expect(dialog(page).getByText("Say why the appointment is ending.")).toBeVisible();
    await field(page, "Reason").fill("Resigned");
    await dialog(page).getByRole("button", { name: "End appointment" }).click();
    await expect(page.getByRole("heading", { name: "History" })).toBeVisible();
    await expect(page.getByText("Resigned")).toBeVisible();
    await expect(page.getByRole("button", { name: /End appointment of/ })).toHaveCount(0);
    // The documents of an ended appointment stay readable.
    await page.getByRole("button", { name: "Documents for Asha Synthetic, Chairperson" }).click();
    await expect(page.getByRole("link", { name: "Alpha appointment letter" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Attach document" })).toHaveCount(0);
    // Ending it again is refused by the server.
    const list = (await api(page, "GET", ids.A, "committees")).json as unknown as { items: { id: number }[] };
    const body = list.items[0].id;
    const appts = (await api(page, "GET", ids.A, `committees/${body}/appointments`)).json as unknown as { items: { id: number; row_version: number }[] };
    const again = await api(page, "POST", ids.A, `committees/${body}/appointments/${appts.items[0].id}/end`, {
      expected_row_version: appts.items[0].row_version, effective_to: "2099-01-01", end_reason: "Again",
    });
    expect(again.status).toBe(409);
    await login(page, "com.admin");
    const after = (await apiFromPage(page, "GET", `/api/v1/organizations/${ids.A.org}/members`)).json;
    expect(count(after)).toBe(count(before));
  });

  test("AC-028-10, 11: view-only has no controls, and unauthorized or cross-School access is refused", async ({ page }) => {
    await login(page, "com.viewera");
    await open(page, "Committees");
    await expect(page.getByRole("button", { name: "View committee School Management Committee" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add committee" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Add person" })).toHaveCount(0);
    await page.getByRole("button", { name: "View committee School Management Committee" }).click();
    await expect(page.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Appoint member" })).toHaveCount(0);
    expect((await api(page, "POST", ids.A, "committees", { body_code: "X", name: "X", body_type: "PTA" })).status).toBe(403);
    expect((await api(page, "GET", ids.B, "committees")).status).toBe(403);

    await login(page, "com.plaina");
    expect((await api(page, "GET", ids.A, "committees")).status).toBe(403);
    await page.goto(route(ids.A, "committees"));
    await expect(page.getByRole("button", { name: "View committee School Management Committee" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Committees", exact: true })).toHaveCount(0);

    await login(page, "com.other");
    expect((await api(page, "GET", ids.A, "committees")).status).toBeGreaterThanOrEqual(403);
  });

  test("AC-028-12: switching Schools shows only that School's committees", async ({ page }) => {
    await login(page, "com.managerb");
    await open(page, "Committees");
    await expect(page.getByText("No committees recorded")).toBeVisible();
    await login(page, "com.dual");
    await page.getByRole("button", { name: "Work in Com School Alpha" }).click();
    await open(page, "Committees");
    await expect(page.getByRole("button", { name: "View committee School Management Committee" })).toBeVisible();
    await page.getByRole("button", { name: /Work in Com School Beta|Switch/ }).first().click().catch(() => undefined);
    await page.goto(route(ids.B, "committees"));
    await expect(page.getByRole("button", { name: "View committee School Management Committee" })).toHaveCount(0);
  });

  test("SCH-030: Trust branding is inherited, then a School override is created, activated and scheduled", async ({ page }) => {
    // The Trust sets its branding first, so the School's page can show it as the fallback.
    await login(page, "com.admin");
    const trust = `/api/v1/organizations/${ids.A.org}/trust-branding`;
    const draft = await apiFromPage(page, "POST", trust, {
      display_name: "Committee Trust One", tagline: "Trust tagline", primary_color_hex: "#102C59", effective_from: "2026-01-01", change_reason: "Trust identity",
    });
    expect(draft.status).toBe(201);
    const trustProfile = draft.json as unknown as { id: number; row_version: number };
    expect((await apiFromPage(page, "POST", `${trust}/${trustProfile.id}/activate`, { expected_row_version: trustProfile.row_version, replace_active: false })).status).toBe(200);

    await login(page, "com.managera");
    await open(page, "School Branding");
    await expect(page.getByRole("heading", { name: "Branding that applies today" })).toBeVisible();
    await expect(page.getByText("Trust fallback").first()).toBeVisible();
    await expect(page.getByText("Com School Alpha (Legal Name)")).toBeVisible();
    await shot(page, "school-branding-inherited");

    await keyboardDialog(page, page.getByRole("button", { name: "New branding version" }), { submit: "Create draft", message: "Enter a name for this version." });
    await page.getByRole("button", { name: "New branding version" }).click();
    await field(page, "Name of this version").fill("Alpha identity");
    await field(page, "Tagline").fill("Alpha tagline");
    await field(page, /^Primary colour/).fill("#1F4E79");
    await field(page, "Telephone").fill("0123456789");
    await field(page, "Reason for this version").fill("Alpha look");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Draft version 1 created/)).toBeVisible();

    await page.getByRole("tab", { name: "Branding History" }).click();
    await page.getByRole("button", { name: "Activate version 1" }).click();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/Version 1 activated/)).toBeVisible();
    await page.getByRole("tab", { name: "Current Branding" }).click();
    await expect(page.getByText("School’s own").first()).toBeVisible();
    await expect(page.getByText("Alpha tagline").first()).toBeVisible();
    await expect(page.getByText("Com School Alpha (Legal Name)")).toBeVisible();

    // A future-dated version is scheduled, not in effect, and an overlapping one is refused.
    await page.getByRole("button", { name: "New branding version" }).click();
    await field(page, "Name of this version").fill("Alpha 2099");
    await field(page, "Effective from").fill("2099-04-01");
    await field(page, "Reason for this version").fill("Future look");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Draft version 2 created/)).toBeVisible();
    await page.getByRole("tab", { name: "Branding History" }).click();
    await page.getByRole("button", { name: "Activate version 2" }).click();
    // AC-030-06: the open-ended current version overlaps it, so the server refuses until replacement is chosen.
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(dialog(page).getByText(/overlapping effective period/)).toBeVisible();
    await field(page, /End the current version/).check();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(page.getByText(/Version 2 activated/)).toBeVisible();
    await page.getByRole("tab", { name: "Current Branding" }).click();
    await expect(page.getByRole("heading", { name: "Scheduled branding" })).toBeVisible();
    await expect(page.getByText("starts 1 Apr 2099").or(page.getByText(/starts .*2099/))).toBeVisible();

    // AC-030-06: an overlapping activation is refused until the earlier version is replaced.
    await page.getByRole("button", { name: "New branding version" }).click();
    await field(page, "Name of this version").fill("Overlap");
    await field(page, "Effective from").fill("2026-12-20");
    await field(page, "Reason for this version").fill("Overlap");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await page.getByRole("tab", { name: "Branding History" }).click();
    await page.getByRole("button", { name: "Activate version 3" }).click();
    await dialog(page).getByRole("button", { name: "Activate" }).click();
    await expect(dialog(page).getByText(/overlapping effective period|cannot take effect in the past/)).toBeVisible();
    await dialog(page).getByRole("button", { name: "Cancel" }).click();

    // AC-030-08: a draft is retired and kept; a version already in effect cannot be retired.
    await page.getByRole("button", { name: "Retire version 3" }).click();
    await dialog(page).getByRole("button", { name: "Retire" }).click();
    await expect(page.getByText(/Version 3 retired/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Retire version 1" })).toHaveCount(0);
    const versions = (await api(page, "GET", ids.A, "branding-profiles")).json as unknown as { items: { id: number; version_number: number }[] };
    const inEffect = versions.items.find((p) => p.version_number === 1)!;
    expect((await api(page, "POST", ids.A, `branding-profiles/${inEffect.id}/retire`, { expected_row_version: 99 })).status).toBeGreaterThanOrEqual(400);
    await noOverflow(page, "branding");
  });

  test("SCH-030: signatories are picked from current committee appointments of this School only", async ({ page }) => {
    await login(page, "com.managerb");
    docs.apptB = await seedAppointment(page, ids.B, "BETA", "Beta Signer", "Beta Chair");
    await login(page, "com.managera");
    const bodies = (await api(page, "GET", ids.A, "committees")).json as unknown as { items: { id: number }[] };
    const live = await seedAppointment(page, ids.A, "", "Signer One", "Headmistress", bodies.items[0].id);
    const ended = ((await api(page, "GET", ids.A, `committees/${bodies.items[0].id}/appointments?status=ENDED`)).json as unknown as { items: { id: number }[] }).items[0];

    await open(page, "School Branding");
    await page.getByRole("button", { name: "New branding version" }).click();
    const pick = field(page, /Add from committee appointments/);
    await expect(pick.locator("option", { hasText: "Signer One, Headmistress" })).toHaveCount(1);
    // An ended appointment and another School's appointment are never offered.
    await expect(pick.locator("option", { hasText: "Asha Synthetic" })).toHaveCount(0);
    await expect(pick.locator("option", { hasText: "Beta Signer" })).toHaveCount(0);
    await pick.selectOption({ label: "Signer One, Headmistress (School Management Committee)" });
    await dialog(page).getByRole("button", { name: "Add signatory from appointment" }).click();
    await field(page, /^Signatory name/).fill("Typed Registrar");
    await field(page, /^Signatory designation/).fill("Registrar");
    await dialog(page).getByRole("button", { name: "Add typed signatory" }).click();
    await field(page, "Name of this version").fill("Signatory version");
    await field(page, "Effective from").fill("2098-01-01");
    await field(page, "Reason for this version").fill("Signatories");
    await dialog(page).getByRole("button", { name: "Create draft" }).click();
    await expect(page.getByText(/Draft version \d+ created/)).toBeVisible();

    await page.getByRole("tab", { name: "Branding History" }).click();
    const row = page.getByRole("row", { name: /Signatory version/ });
    await row.getByRole("button", { name: /^View version/ }).click();
    await expect(dialog(page).getByText(/Signer One, Headmistress \(linked to a committee appointment\)/)).toBeVisible();
    await expect(dialog(page).getByText(/Typed Registrar, Registrar/)).toBeVisible();
    await shot(page, "school-branding-signatories");
    await dialog(page).getByRole("button", { name: "Close", exact: true }).first().click();

    // The server refuses another School's appointment, an ended one and an unknown one.
    const create = (appointmentId: number) =>
      api(page, "POST", ids.A, "branding-profiles", {
        profile_name: "Bad signatory", effective_from: "2097-01-01", change_reason: "Bad",
        signatories_json: [{ name: "X", designation: "Y", appointment_id: appointmentId }],
      });
    expect((await create(docs.apptB)).status).toBe(422);
    expect((await create(ended.id)).status).toBe(422);
    expect((await create(999999)).status).toBe(422);
    expect((await create(live)).status).toBe(201);

    // View-only users see signatories but have no editor.
    await login(page, "com.viewera");
    await open(page, "School Branding");
    await page.getByRole("tab", { name: "Branding History" }).click();
    await expect(page.getByRole("button", { name: "New version from version 1" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^View version/ }).first()).toBeVisible();
  });

  test("AC-030-04, 05: a logo is uploaded as a School document, and a non-logo or foreign document is refused", async ({ page }) => {
    await login(page, "com.managera");
    await open(page, "School Branding");
    await page.getByRole("tab", { name: "School Logo" }).click();
    await page.getByRole("button", { name: "Upload logo" }).click();
    await field(page, "Title").fill("Alpha logo");
    await dialog(page).getByRole("button", { name: "Upload logo" }).click();
    await expect(dialog(page).getByText("Choose a file.")).toBeVisible();
    await field(page, "Logo file").setInputFiles({ name: "notes.pdf", mimeType: "application/pdf", buffer: Buffer.from(PDF("not an image")) });
    await dialog(page).getByRole("button", { name: "Upload logo" }).click();
    await expect(dialog(page).getByText("A logo must be a PNG or JPEG image.")).toBeVisible();
    const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==", "base64");
    await field(page, "Logo file").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: png });
    await dialog(page).getByRole("button", { name: "Upload logo" }).click();
    await expect(page.getByText(/Logo uploaded/)).toBeVisible();
    await expect(page.getByRole("link", { name: "Alpha logo" })).toBeVisible();

    // A document that is not a Brand logo, or one of another School, is refused as a logo.
    const create = (documentId: number) =>
      api(page, "POST", ids.A, "branding-profiles", {
        profile_name: "Bad logo", logo_document_id: documentId, effective_from: "2099-06-01", change_reason: "Bad",
      });
    expect((await create(docs.logoPdfA)).status).toBe(422);
    expect((await create(docs.letterB)).status).toBe(404);
  });

  test("AC-030-10, 11: view-only and unauthorized access, and School isolation", async ({ page }) => {
    await login(page, "com.viewera");
    await open(page, "School Branding");
    await expect(page.getByRole("heading", { name: "Branding that applies today" })).toBeVisible();
    await expect(page.getByRole("button", { name: "New branding version" })).toHaveCount(0);
    await page.getByRole("tab", { name: "Branding History" }).click();
    await expect(page.getByRole("button", { name: /Activate version|Retire version/ })).toHaveCount(0);
    expect((await api(page, "POST", ids.A, "branding-profiles", { profile_name: "x", effective_from: "2099-01-01", change_reason: "x" })).status).toBe(403);
    expect((await api(page, "GET", ids.B, "branding-profiles")).status).toBe(403);

    await login(page, "com.plaina");
    expect((await api(page, "GET", ids.A, "branding-profiles")).status).toBe(403);
    await expect(page.getByRole("link", { name: "School Branding", exact: true })).toHaveCount(0);

    await login(page, "com.managerb");
    await open(page, "School Branding");
    await page.getByRole("tab", { name: "Branding History" }).click();
    await expect(page.getByText("No School branding versions yet")).toBeVisible();
  });
});
