import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GeneralRegister } from "@/components/students/general-register";
import { StudentImportJob, StudentImports } from "@/components/students/student-imports";
import { NumberingRegistries } from "@/components/students/student-numbering";
import { StudentProfile } from "@/components/students/student-profile";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const SCHOOL = 5;
const identity = {
  version_number: 1, full_name: "Asha Rao", given_name: "Asha", family_name: "Rao", preferred_name: null,
  date_of_birth: "2015-06-01", change_kind: "INITIAL", correction_reason: null, valid_from: "2026-12-01T00:00:00Z", superseded_at: null,
};
const student = {
  id: 12, organization_id: 9001, status: "ACTIVE", record_status: "ACTIVE", origin_school_id: SCHOOL, row_version: 1,
  identity, personal: { gender: "FEMALE", contact_phone: null, contact_email: null, address_json: null, row_version: 1 },
};
const identifier = (over: Record<string, unknown> = {}) => ({
  id: 70, student_id: 12, student_school_record_id: 1, registry: "ADMISSION_NO", value: "ADM-0007", status: "CURRENT", source: "ALLOCATED",
  effective_on: "2026-04-01", superseded_on: null, replaces_identifier_id: null, reason: null, row_version: 1, ...over,
});
const scheme = (over: Record<string, unknown> = {}) => ({
  id: 3, organization_id: 9001, scope_type: "SCHOOL", school_id: SCHOOL, scheme_code: "ADM", reference_type: "ADMISSION_NO", version_number: 1, prefix: "A", suffix: "",
  padding_width: 4, start_number: 1, format_pattern: "{PREFIX}{SEQ}", reset_policy: "NEVER", effective_from: "2026-04-01", effective_to: null, status: "DRAFT", row_version: 1, ...over,
});
const job = (over: Record<string, unknown> = {}) => ({
  id: 9, school_id: SCHOOL, file_format: "CSV", status: "PREVIEWED", total_rows: 5, imported_count: 0, failed_count: 0, skipped_count: 0, created_at: "2026-12-19T05:00:00Z",
  executed_at: null, purged_at: null, row_version: 1, outcomes: { VALID: 2, INVALID: 1, POSSIBLE_DUPLICATE: 1, NUMBER_CONFLICT: 1 }, replayed: false,
  legacy_number_rows: 0, scheme_overlap_rows: 0, excluded_columns: [], date_format: "ISO", ...over,
});
const rows = [
  { row_number: 2, outcome: "VALID", reason_codes: [], decision: null, decision_reason: null, execution_status: "PENDING", execution_code: null, student_id: null },
  { row_number: 4, outcome: "INVALID", reason_codes: ["NAME_REQUIRED"], decision: null, decision_reason: null, execution_status: "PENDING", execution_code: null, student_id: null },
  { row_number: 7, outcome: "POSSIBLE_DUPLICATE", reason_codes: ["POSSIBLE_DUPLICATE_OF_EXISTING"], decision: null, decision_reason: null, execution_status: "PENDING", execution_code: null, student_id: null },
  { row_number: 9, outcome: "NUMBER_CONFLICT", reason_codes: ["ADMISSION_NO_SCHEME_OVERLAP"], decision: null, decision_reason: null, execution_status: "PENDING", execution_code: null, student_id: null },
];

type Write = { method: string; path: string; body: unknown };
let writes: Write[];
let state: { identifiers: unknown[]; gate: Record<string, unknown>; job: Record<string, unknown>; registryItems: unknown[] };
let withNumbers = true;
let failNext: { status: number; code?: string; message: string } | null;
const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

function stubApi() {
  writes = [];
  failNext = null;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+\/schools\/\d+/, "");
    if (method !== "GET") {
      const body = init.body instanceof FormData ? Object.fromEntries(init.body.entries()) : JSON.parse(String(init.body ?? "null"));
      writes.push({ method, path: route, body });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: f.code ?? "CONFLICT", message: f.message, details: null });
      }
      if (route === "/student-imports") return reply(201, job({ id: 31 }));
      if (route.endsWith("/execute")) return reply(200, job({ status: "COMPLETED", imported_count: 2, failed_count: 0, skipped_count: 2 }));
      if (route.endsWith("/identifiers/allocate")) return reply(201, { identifier: identifier({ id: 71, registry: "GR_NO", value: "GR-0001" }), allocated_now: true });
      if (route.endsWith("/register-decisions")) return reply(201, { id: 1 });
      if (route.endsWith("/numbering-schemes")) return reply(201, scheme());
      if (route.endsWith("/decision")) return reply(200, rows[2]);
      return reply(200, { id: 1, row_version: 2 });
    }
    if (route === "/student-registries") return reply(200, { items: state.registryItems });
    if (route === "/numbering-schemes") return reply(200, { items: path.includes("x") && full.includes("GR_NO") ? [] : full.includes("ADMISSION_NO") ? [scheme()] : [] });
    if (route === "/student-reports/REGISTER") {
      return reply(200, { kind: "REGISTER", columns: [], total: 1, limit: 50, offset: 0, rows: [{ student_id: 12, record_id: 1, record_status: "ACTIVE", record_origin: "ADMISSION", started_on: "2026-04-01", ended_on: null, register_status: "ACTIVE", full_name: "Asha Rao", ...(withNumbers ? { admission_number: "ADM-0007", gr_number: null } : {}) }] });
    }
    if (route === "/student-imports") return reply(200, { items: [job()] });
    if (route === "/student-imports/9") return reply(200, state.job);
    if (route === "/student-imports/9/rows") return reply(200, { items: rows });
    if (route === "/students/12") return reply(200, student);
    if (route === "/students/12/identifiers") return reply(200, { items: state.identifiers });
    if (route === "/students/12/register") return reply(200, { items: [] });
    if (route === "/students/12/register-readmission") return reply(200, state.gate);
    if (route === "/students/12/register-decisions") return reply(200, { items: [] });
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(ui: React.ReactElement, perms: string[]) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = [];
  me.memberships[0].school_permissions = { [String(SCHOOL)]: perms };
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}
const dlg = () => screen.getByRole("dialog");

beforeEach(() => {
  navigation.params = { schoolId: String(SCHOOL), studentId: "12", jobId: "9" };
  navigation.search = new URLSearchParams();
  navigation.push.mockClear();
  withNumbers = true;
  state = {
    identifiers: [identifier()],
    gate: { student_id: 12, state: "NOT_A_READMISSION", decision_required: false, resolved_rule: null, previous_entry_id: null, previous_admission_number: null, previous_gr_number: null, policy: null, decision: null, live_record_id: 1, live_record_has_entry: false },
    job: job(),
    registryItems: [
      { registry: "ADMISSION_NO", scheme: { id: 3, scheme_code: "ADM", version_number: 1, format_pattern: "{PREFIX}{SEQ}", reset_policy: "NEVER", effective_from: "2026-04-01", effective_to: null }, issued_count: 7 },
      { registry: "GR_NO", scheme: null, issued_count: 0 },
    ],
  };
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Numbering registries (STU-004, STU-018)", () => {
  it("shows the two registries separately and hides configuration without numbering.manage", async () => {
    mount(<NumberingRegistries />, ["student_identifier.view", "numbering.view"]);
    const adm = await screen.findByTestId("registry-ADMISSION_NO");
    expect(within(adm).getByText("{PREFIX}{SEQ}")).toBeTruthy();
    expect(within(adm).getByText("7")).toBeTruthy();
    expect(within(screen.getByTestId("registry-GR_NO")).getByText(/No active scheme/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /New admission scheme/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Activate" })).toBeNull();
    expect(screen.getByRole("button", { name: "Preview" })).toBeTruthy();
  });

  it("refuses a format without {SEQ} before asking the server, then creates the scheme as a draft", async () => {
    const user = userEvent.setup();
    mount(<NumberingRegistries />, ["student_identifier.view", "numbering.view", "numbering.manage"]);
    await user.click(await screen.findByRole("button", { name: "New admission scheme" }));
    await user.type(within(dlg()).getByLabelText("Scheme code"), "ADM2");
    const format = within(dlg()).getByLabelText(/^Format/);
    await user.clear(format);
    await user.type(format, "ADM-");
    await user.click(within(dlg()).getByRole("button", { name: "Create scheme" }));
    expect(await within(dlg()).findByText(/exactly once/)).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.clear(format);
    await user.type(format, "ADM-{{SEQ}");
    await user.click(within(dlg()).getByRole("button", { name: "Create scheme" }));
    await screen.findByText(/created as a draft/);
    expect(writes[0].path).toBe("/numbering-schemes");
    expect(writes[0].body).toMatchObject({ reference_type: "ADMISSION_NO", format_pattern: "ADM-{SEQ}" });
  });

  it("shows a concurrency conflict from activation clearly", async () => {
    const user = userEvent.setup();
    mount(<NumberingRegistries />, ["student_identifier.view", "numbering.view", "numbering.manage"]);
    await user.click(await screen.findByRole("button", { name: "Activate" }));
    failNext = { status: 409, message: "Numbering scheme was modified concurrently." };
    await user.click(within(dlg()).getByRole("button", { name: "Activate scheme" }));
    expect(await within(dlg()).findByText(/modified concurrently/)).toBeTruthy();
  });

  it("is not available without any numbering permission", async () => {
    mount(<NumberingRegistries />, ["student.view"]);
    expect(await screen.findByText("Not available to your account")).toBeTruthy();
  });
});

describe("Student numbers (STU-005, STU-018, STU-019)", () => {
  it("shows the admission number on the Overview and the numbers tab with allocation only for an allocator", async () => {
    const user = userEvent.setup();
    mount(<StudentProfile />, ["student.view", "student_identifier.view"]);
    await screen.findByRole("heading", { name: "Asha Rao" });
    expect(await screen.findByText("ADM-0007")).toBeTruthy();
    await user.click(screen.getByRole("tab", { name: "Numbers and register" }));
    expect(await screen.findByTestId("number-GR_NO")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Issue GR number" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Correct this number" })).toBeNull();
  });

  it("hides the numbers tab and masks the numbers without student_identifier.view", async () => {
    mount(<StudentProfile />, ["student.view"]);
    await screen.findByRole("heading", { name: "Asha Rao" });
    expect(screen.queryByRole("tab", { name: "Numbers and register" })).toBeNull();
    expect(screen.queryByText("ADM-0007")).toBeNull();
  });

  it("asks the server to issue a GR number and never sends a number of its own", async () => {
    const user = userEvent.setup();
    mount(<StudentProfile />, ["student.view", "student_identifier.view", "student_identifier.allocate"]);
    await user.click(await screen.findByRole("tab", { name: "Numbers and register" }));
    await user.click(await screen.findByRole("button", { name: "Issue GR number" }));
    await user.click(within(dlg()).getByRole("button", { name: "Issue number" }));
    await screen.findByText(/Issued GR-0001/);
    const write = writes.find((w) => w.path.endsWith("/identifiers/allocate"))!;
    expect(write.body).toEqual({ registry: "GR_NO" });
  });

  it("requires a reason to correct a number and keeps the old one in history", async () => {
    const user = userEvent.setup();
    mount(<StudentProfile />, ["student.view", "student_identifier.view", "student_identifier.correct"]);
    await user.click(await screen.findByRole("tab", { name: "Numbers and register" }));
    await user.click(await screen.findByRole("button", { name: "Correct this number" }));
    const field = within(dlg()).getByLabelText("Corrected number");
    await user.clear(field);
    await user.type(field, "ADM-0008");
    await user.click(within(dlg()).getByRole("button", { name: "Correct number" }));
    expect(await within(dlg()).findByText("A correction needs a reason.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.type(within(dlg()).getByLabelText("Reason"), "Typo");
    await user.click(within(dlg()).getByRole("button", { name: "Correct number" }));
    await screen.findByText(/earlier value stays in history/);
    expect(writes[0].body).toMatchObject({ expected_row_version: 1, new_value: "ADM-0008", reason: "Typo" });
  });

  it("shows the readmission gate and will not record a decision without a reason and a basis", async () => {
    state.gate = { ...state.gate, state: "DECISION_REQUIRED", decision_required: true, previous_entry_id: 4, previous_gr_number: "GR-0042" };
    const user = userEvent.setup();
    mount(<StudentProfile />, ["student.view", "student_identifier.view", "student_register.manage", "student_register.decide"]);
    await user.click(await screen.findByRole("tab", { name: "Numbers and register" }));
    expect(await screen.findByText(/A decision is required/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Record decision" }));
    await user.click(within(dlg()).getByRole("button", { name: "Record decision" }));
    expect(await within(dlg()).findByText("Choose the outcome.")).toBeTruthy();
    expect(within(dlg()).getByText("Give the reason for this decision.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.selectOptions(within(dlg()).getByLabelText("Outcome"), "REUSE_PREVIOUS");
    await user.type(within(dlg()).getByLabelText("Reason"), "Same child returning");
    await user.type(within(dlg()).getByLabelText(/^Basis/), "Trust resolution 4");
    await user.click(within(dlg()).getByRole("button", { name: "Record decision" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toEqual({ previous_entry_id: 4, decision: "REUSE_PREVIOUS", reason: "Same child returning", basis_reference: "Trust resolution 4" });
  });

  it("tells a person without student_register.decide that a decision is needed but cannot record it", async () => {
    state.gate = { ...state.gate, state: "DECISION_REQUIRED", decision_required: true, previous_entry_id: 4, previous_gr_number: "GR-0042" };
    const user = userEvent.setup();
    mount(<StudentProfile />, ["student.view", "student_identifier.view", "student_register.manage"]);
    await user.click(await screen.findByRole("tab", { name: "Numbers and register" }));
    expect(await screen.findByText(/A decision is required/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Record decision" })).toBeNull();
    expect(screen.getByText(/do not include deciding this/)).toBeTruthy();
  });
});

describe("General Register (STU-005)", () => {
  it("lists records with numbers, and offers export only with student_report.export", async () => {
    mount(<GeneralRegister />, ["student.view", "student_report.view", "student_identifier.view"]);
    expect(await screen.findByRole("link", { name: "Asha Rao" })).toBeTruthy();
    expect(screen.getByText("ADM-0007")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Export as CSV" })).toBeNull();
  });

  it("explains why numbers are not shown without student_identifier.view", async () => {
    withNumbers = false; // the server leaves the number columns out for this person
    mount(<GeneralRegister />, ["student.view", "student_report.view"]);
    await screen.findByRole("link", { name: "Asha Rao" });
    expect(screen.queryByText("ADM-0007")).toBeNull();
    expect(screen.getByText(/numbers are not shown because your permissions/)).toBeTruthy();
  });

  it("is not available without student_report.view", async () => {
    mount(<GeneralRegister />, ["student.view"]);
    expect(await screen.findByText("Not available to your account")).toBeTruthy();
  });
});

describe("Student imports (STU-008)", () => {
  it("uploads a CSV for preview only and opens the job", async () => {
    const user = userEvent.setup();
    mount(<StudentImports />, ["student_import.view", "student_import.upload"]);
    const input = await screen.findByLabelText(/^File/);
    await user.upload(input, new File(["full_name\nAsha"], "students.csv", { type: "text/csv" }));
    await user.click(screen.getByRole("button", { name: "Prepare preview" }));
    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith(expect.stringContaining("/imports/31")));
    expect(writes[0].path).toBe("/student-imports");
    expect(writes.some((w) => w.path.endsWith("/execute"))).toBe(false);
  });

  it("refuses a file that is not CSV or XLSX before uploading", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mount(<StudentImports />, ["student_import.view", "student_import.upload"]);
    const input = await screen.findByLabelText(/^File/);
    await user.upload(input, new File(["x"], "students.pdf", { type: "application/pdf" }));
    await user.click(screen.getByRole("button", { name: "Prepare preview" }));
    expect(await screen.findByText("Choose a .csv or .xlsx file.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });

  it("shows the preview with the file's own row numbers and never executes until confirmed", async () => {
    const user = userEvent.setup();
    mount(<StudentImportJob />, ["student_import.view", "student_import.execute"]);
    expect(await screen.findByText(/Preview only/)).toBeTruthy();
    expect(await screen.findByText("Row 7")).toBeTruthy();
    expect(screen.getByText("Row 4")).toBeTruthy();
    expect(screen.getByText("The name is missing.")).toBeTruthy();
    expect(screen.getByText(/range the school’s numbering scheme still issues/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Import students…" }));
    expect(writes).toHaveLength(0);
    await user.click(within(dlg()).getByRole("button", { name: "Import now" }));
    await screen.findByText(/Import finished: 2 imported, 0 not imported, 2 skipped/);
    expect(writes[0].path).toBe("/student-imports/9/execute");
  });

  it("cannot import without student_import.execute", async () => {
    mount(<StudentImportJob />, ["student_import.view"]);
    await screen.findByText(/Preview only/);
    expect(screen.queryByRole("button", { name: "Import students…" })).toBeNull();
    expect(screen.getByText(/allow viewing this preview but not importing/)).toBeTruthy();
  });

  it("blocks execution of a file with old-system admission numbers without student_identifier.correct", async () => {
    state.job = job({ legacy_number_rows: 3 });
    mount(<StudentImportJob />, ["student_import.view", "student_import.execute"]);
    expect(await screen.findByText(/do not include recording old-system admission numbers/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Import students…" })).toHaveProperty("disabled", true);
  });

  it("records a decision on a possible duplicate with a reason, and needs duplicate-review to create", async () => {
    const user = userEvent.setup();
    mount(<StudentImportJob />, ["student_import.view", "student_import.execute"]);
    await screen.findByText("Row 7");
    await user.click(screen.getByRole("button", { name: "Decide" }));
    expect(within(dlg()).queryByRole("option", { name: /create a new student/i })).toBeNull();
    expect(within(dlg()).getByText(/needs the duplicate-review permission/)).toBeTruthy();
    await user.selectOptions(within(dlg()).getByLabelText("Decision"), "SKIP");
    await user.click(within(dlg()).getByRole("button", { name: "Record decision" }));
    expect(await within(dlg()).findByText("Give the reason for this decision.")).toBeTruthy();
    await user.type(within(dlg()).getByLabelText("Reason"), "Not needed");
    await user.click(within(dlg()).getByRole("button", { name: "Record decision" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/student-imports/9/rows/7/decision", body: { decision: "SKIP", reason: "Not needed" } });
  });

  it("says when an upload was already received and shows the earlier job", async () => {
    navigation.search = new URLSearchParams("replayed=1");
    mount(<StudentImportJob />, ["student_import.view"]);
    expect(await screen.findByText(/does not create duplicate students/)).toBeTruthy();
  });
});
