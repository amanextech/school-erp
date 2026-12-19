import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DuplicateCases } from "@/components/students/duplicate-cases";
import { StudentCreate } from "@/components/students/student-create";
import { StudentList } from "@/components/students/student-list";
import { StudentProfile } from "@/components/students/student-profile";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const SCHOOL = 5;
const VIEW = ["student.view"];
const MANAGE = ["student.view", "student.manage"];

const identity = {
  version_number: 1, full_name: "Asha Rao", given_name: "Asha", family_name: "Rao", preferred_name: null,
  date_of_birth: "2015-06-01", change_kind: "INITIAL", correction_reason: null, valid_from: "2026-12-01T00:00:00Z", superseded_at: null,
};
const student = (over: Record<string, unknown> = {}) => ({
  id: 12, organization_id: 9001, status: "ACTIVE", record_status: "ACTIVE", origin_school_id: SCHOOL, row_version: 1,
  identity, personal: { gender: "FEMALE", contact_phone: "9000000000", contact_email: null, address_json: { city: "Pune" }, row_version: 2 }, ...over,
});
const person = (over: Record<string, unknown> = {}) => ({
  id: 3, full_name: "Mira Rao", status: "ACTIVE", mobile_number: "98*****10", email: "m***@example.test", alternate_number: null,
  address: null, origin_school_id: SCHOOL, row_version: 1, ...over,
});

type Write = { method: string; path: string; body: unknown };
let writes: Write[];
let reads: string[];
let overrides: Record<string, () => Response>;
let failNext: { status: number; code?: string; message: string } | null;
let candidates: unknown[];
let hits: unknown[];

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

function stubApi() {
  writes = [];
  reads = [];
  overrides = {};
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
      await new Promise((r) => setTimeout(r, 15));
      if (route === "/student-duplicate-checks") return reply(200, { candidates });
      if (route === "/students") return reply(201, student({ id: 99 }));
      if (route.endsWith("/identity-corrections")) return reply(201, { ...identity, version_number: 2, full_name: "Asha R. Rao", change_kind: "CORRECTION", correction_reason: "Spelling" });
      if (route.endsWith("/decision")) return reply(200, { id: 1, status: "NOT_DUPLICATE" });
      if (route.endsWith("/guardians")) return reply(201, { id: 8 });
      return reply(200, { id: 1, row_version: 2 });
    }
    reads.push(full);
    const override = overrides[route];
    if (override) return override();
    if (route === "/students/search") return reply(200, { total: hits.length, limit: 25, offset: 0, items: hits });
    if (route === "/academic-years") return reply(200, { items: [], total: 0, limit: 100, offset: 0 });
    if (route === "/student-duplicate-cases") {
      return reply(200, {
        total: 1, items: [{ id: 1, status: "OPEN", match_basis: "NAME_ONLY", similarity_permille: 980, row_version: 1, decided_by_user_id: null, decided_at: null, decision_reason: null,
          students: [{ student_id: 12, basis: "NAME_ONLY", similarity_permille: 980, name: "Asha Rao", masked: false, birth_year: null, date_of_birth: "2015-06-01" }, { student_id: 13, basis: "NAME_ONLY", similarity_permille: 980, name: "Asha Rao", masked: true, birth_year: 2014, date_of_birth: null }] }],
      });
    }
    if (route === "/students/12") return reply(200, student());
    if (route === "/students/12/guardians") return reply(200, { items: [{ id: 8, student_id: 12, person: person(), relationship_type: "MOTHER", status: "ACTIVE", is_primary: true, started_on: "2026-01-01", ended_on: null, verification_status: "UNVERIFIED", verified_by_user_id: null, verified_at: null, evidence_document_id: null, is_current: true, row_version: 1 }] });
    if (route === "/students/12/emergency-contacts") return reply(200, { items: [{ id: 9, student_id: 12, person: person({ id: 4, full_name: "Ravi Rao" }), relationship_label: "Uncle", priority: 1, is_authorized_pickup: true, status: "ACTIVE", started_on: "2026-01-01", ended_on: null, is_current: true, row_version: 1 }] });
    if (route === "/students/12/documents") return reply(200, { items: [{ id: 4, student_id: 12, category: "BIRTH_CERTIFICATE", title: "Birth certificate", status: "ACTIVE", current_version_number: 1, verification_status: "INSTITUTION_PROVIDED", verified_at: null, row_version: 1 }] });
    if (route === "/students/12/documents/4") return reply(200, { document: { id: 4, student_id: 12, category: "BIRTH_CERTIFICATE", title: "Birth certificate", status: "ACTIVE", current_version_number: 1, verification_status: "INSTITUTION_PROVIDED", verified_at: null, row_version: 1 }, versions: [{ id: 21, version_number: 1, display_filename: "bc.pdf", media_type: "application/pdf", file_size_bytes: 2048, scan_status: "CLEAN", change_reason: "Initial upload", created_at: "2026-12-01T00:00:00Z" }] });
    if (route === "/students/12/identity-versions") return reply(200, { items: [identity] });
    if (route === "/students/12/sensitive-details") return reply(200, { blood_group: "O+", special_needs_note: null, row_version: 1 });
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
  navigation.params = { schoolId: String(SCHOOL), studentId: "12" };
  navigation.search = new URLSearchParams();
  navigation.push.mockClear();
  navigation.replace.mockClear();
  candidates = [];
  hits = [{ student_id: 12, full_name: "Asha Rao", student_status: "ACTIVE", record_status: "ACTIVE", admission_no: "A-1", gr_no: "G-1", enrollment: null }];
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Student list (STU-007)", () => {
  it("shows nothing and calls nothing without view permission", async () => {
    mount(<StudentList />, []);
    expect(await screen.findByText("Not available to your account")).toBeTruthy();
    expect(reads.filter((r) => r.includes("/students"))).toEqual([]);
  });

  it("lists students from the server search, hides numbers and academic filters without their permissions", async () => {
    mount(<StudentList />, VIEW);
    expect(await screen.findByText("Asha Rao")).toBeTruthy();
    expect(screen.queryByText("A-1")).toBeNull();
    expect(screen.queryByLabelText("Admission number")).toBeNull();
    expect(screen.queryByLabelText("Academic year")).toBeNull();
    expect(screen.queryByRole("link", { name: "Register student" })).toBeNull();
    expect(reads.some((r) => r.includes("/students/search") && !r.includes("admission_no"))).toBe(true);
  });

  it("shows identifiers and sends the filters to the server, never filtering locally", async () => {
    mount(<StudentList />, [...MANAGE, "student_identifier.view"]);
    expect(await screen.findByText("A-1")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Register student" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Admission number"), { target: { value: "A-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(navigation.replace).toHaveBeenCalledWith(expect.stringContaining("adm=A-1"), expect.anything());
  });

  it("explains an empty result", async () => {
    hits = [];
    mount(<StudentList />, VIEW);
    expect(await screen.findByText("No students found")).toBeTruthy();
  });
});

describe("Register a student (STU-001)", () => {
  it("needs the manage permission", async () => {
    mount(<StudentCreate />, VIEW);
    expect(await screen.findByText("Not available to your account")).toBeTruthy();
  });

  it("validates, then registers once even when submitted twice, and opens the profile", async () => {
    mount(<StudentCreate />, MANAGE);
    fireEvent.click(screen.getByRole("button", { name: "Register student" }));
    expect(await screen.findByText("Enter the student’s full name.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Asha Rao" } });
    const submit = screen.getByRole("button", { name: "Register student" });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(navigation.push).toHaveBeenCalledWith("/trusts/9001/schools/5/students/99?created=1"));
    expect(writes.filter((w) => w.path === "/students")).toHaveLength(1);
    expect(writes.find((w) => w.path === "/students")?.body).toMatchObject({ full_name: "Asha Rao", date_of_birth: null });
  });

  it("stops on duplicate candidates, keeps the input, and needs a reason to continue", async () => {
    candidates = [{ student_id: 12, basis: "NAME_ONLY", similarity_permille: 980, name: "Asha Rao", masked: true, birth_year: 2015, date_of_birth: null }];
    mount(<StudentCreate />, [...MANAGE, "student_duplicate.review"]);
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Asha Rao" } });
    fireEvent.click(screen.getByRole("button", { name: "Register student" }));
    expect(await screen.findByText(/Possible duplicates were found/)).toBeTruthy();
    expect(screen.getByText(/details masked/)).toBeTruthy();
    expect(writes.some((w) => w.path === "/students")).toBe(false);
    expect((screen.getByLabelText("Full name") as HTMLInputElement).value).toBe("Asha Rao");
    fireEvent.click(screen.getByRole("button", { name: "Register as a different student" }));
    expect(await screen.findByText("Explain why this is a different student.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Why is this a different student?"), { target: { value: "Twin" } });
    fireEvent.click(screen.getByRole("button", { name: "Register as a different student" }));
    await waitFor(() => expect(writes.some((w) => w.path === "/students")).toBe(true));
    expect(writes.find((w) => w.path === "/students")?.body).toMatchObject({ duplicate_acknowledgement_reason: "Twin" });
  });

  it("does not let someone without review permission override a duplicate", async () => {
    candidates = [{ student_id: 12, basis: "NAME_ONLY", similarity_permille: 980, name: "Asha Rao", masked: false, birth_year: null, date_of_birth: "2015-06-01" }];
    mount(<StudentCreate />, MANAGE);
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Asha Rao" } });
    fireEvent.click(screen.getByRole("button", { name: "Register student" }));
    expect(await screen.findByText(/needs duplicate-review permission/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Register as a different student" })).toBeNull();
  });
});

describe("Student profile (STU-001, STU-002)", () => {
  it("is read-only without manage permission and hides sections the role lacks", async () => {
    mount(<StudentProfile />, VIEW);
    expect(await screen.findByText("Student ID 12")).toBeTruthy();
    expect(screen.queryByRole("tab", { name: "Guardians" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "Documents" })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Personal details" }));
    expect(await screen.findByText("9000000000")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Edit details" })).toBeNull();
    expect(screen.queryByText("Sensitive details")).toBeNull();
  });

  it("opens sensitive details only on request", async () => {
    mount(<StudentProfile />, [...VIEW, "student_sensitive.view"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Personal details" }));
    expect(reads.some((r) => r.includes("sensitive-details"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Show sensitive details" }));
    expect(await screen.findByText("O+")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(screen.queryByText("O+")).toBeNull();
  });

  it("treats “no sensitive details recorded yet” (JSON null) as empty, not as an error", async () => {
    overrides["/students/12/sensitive-details"] = () => reply(200, null);
    mount(<StudentProfile />, [...MANAGE, "student_sensitive.view", "student_sensitive.manage"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Personal details" }));
    await userEvent.click(screen.getByRole("button", { name: "Show sensitive details" }));
    expect(await screen.findByText("Blood group")).toBeTruthy();
    expect(screen.queryByText(/Something went wrong|not accepted/)).toBeNull();
    expect(screen.getByRole("button", { name: "Edit" })).toBeTruthy();
  });

  it("sends only the changed personal fields with the row version", async () => {
    mount(<StudentProfile />, MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Personal details" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit details" }));
    fireEvent.change(within(dlg()).getByLabelText(/Contact phone/), { target: { value: "9111111111" } });
    fireEvent.click(within(dlg()).getByRole("button", { name: "Save details" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "PATCH", path: "/students/12/personal-details", body: { contact_phone: "9111111111", expected_row_version: 2 } });
    expect(Object.keys(writes[0].body as object).sort()).toEqual(["contact_phone", "expected_row_version"]);
  });

  it("does not offer changes once the school record has ended", async () => {
    overrides["/students/12"] = () => reply(200, student({ record_status: "ENDED" }));
    mount(<StudentProfile />, MANAGE);
    expect(await screen.findByText(/record at this school has ended/)).toBeTruthy();
    await userEvent.click(screen.getByRole("tab", { name: "Personal details" }));
    expect(screen.queryByRole("button", { name: "Edit details" })).toBeNull();
  });

  it("says a missing or hidden student was not found without further detail", async () => {
    overrides["/students/12"] = () => reply(404, { code: "NOT_FOUND", message: "internal detail", details: null });
    mount(<StudentProfile />, VIEW);
    expect(await screen.findByText("Not found")).toBeTruthy();
    expect(screen.queryByText(/internal detail/)).toBeNull();
  });
});

describe("Guardians and emergency contacts (STU-003, STU-027)", () => {
  const REL = [...VIEW, "student_relationship.view"];

  it("lists guardians with masked contact details and no actions for a viewer", async () => {
    mount(<StudentProfile />, REL);
    await userEvent.click(await screen.findByRole("tab", { name: "Guardians" }));
    expect(await screen.findByText("Mira Rao")).toBeTruthy();
    expect(screen.getByText(/98\*\*\*\*\*10/)).toBeTruthy();
    expect(screen.getByText(/masked for your role/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add guardian" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Verify" })).toBeNull();
  });

  it("separates verification from management", async () => {
    mount(<StudentProfile />, [...REL, "student_relationship.manage"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Guardians" }));
    expect(await screen.findByRole("button", { name: "Add guardian" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Verify" })).toBeNull();
  });

  it("records a verification with the row version", async () => {
    mount(<StudentProfile />, [...REL, "student_relationship.verify"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Guardians" }));
    await userEvent.click(await screen.findByRole("button", { name: "Verify" }));
    fireEvent.click(within(dlg()).getByRole("button", { name: "Record" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/students/12/guardians/8/verify", body: { expected_row_version: 1, outcome: "VERIFIED" } });
  });

  it("links an existing person instead of creating a duplicate person", async () => {
    overrides["/related-persons"] = () => reply(200, { items: [{ id: 3, full_name: "Mira Rao", status: "ACTIVE" }] });
    mount(<StudentProfile />, [...REL, "student_relationship.manage"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Guardians" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add guardian" }));
    fireEvent.change(within(dlg()).getByLabelText("Find a person by name"), { target: { value: "Mira" } });
    fireEvent.click(within(dlg()).getByRole("button", { name: "Search" }));
    fireEvent.change(await within(dlg()).findByLabelText("Matching people"), { target: { value: "3" } });
    fireEvent.click(within(dlg()).getByRole("button", { name: "Add guardian" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ person_id: 3, new_person: null, relationship_type: "MOTHER", is_primary: false });
  });

  it("shows the server's priority conflict and keeps the form open", async () => {
    mount(<StudentProfile />, [...REL, "student_relationship.manage"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Emergency contacts" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(within(dlg()).getByLabelText(/^Priority/), { target: { value: "2" } });
    failNext = { status: 409, message: "Priority 2 is already used by another current contact." };
    fireEvent.click(within(dlg()).getByRole("button", { name: "Save" }));
    expect(await within(dlg()).findByText("Priority 2 is already used by another current contact.")).toBeTruthy();
    expect((within(dlg()).getByLabelText(/^Priority/) as HTMLInputElement).value).toBe("2");
  });

  it("validates the priority before sending anything", async () => {
    mount(<StudentProfile />, [...REL, "student_relationship.manage"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Emergency contacts" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(within(dlg()).getByLabelText(/^Priority/), { target: { value: "0" } });
    fireEvent.click(within(dlg()).getByRole("button", { name: "Save" }));
    expect(await within(dlg()).findByText("Enter a whole number from 1 to 99.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });
});

describe("Documents (STU-002)", () => {
  const DOCS = [...VIEW, "student_document.view"];

  it("shows metadata but no download without the separate download permission", async () => {
    mount(<StudentProfile />, DOCS);
    await userEvent.click(await screen.findByRole("tab", { name: "Documents" }));
    await userEvent.click(await screen.findByRole("button", { name: "Details" }));
    expect(await screen.findByText("bc.pdf")).toBeTruthy();
    expect(screen.getByText(/but not download its files/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Download version/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Upload document" })).toBeNull();
  });

  it("offers a protected download for each version when permitted", async () => {
    mount(<StudentProfile />, [...DOCS, "student_document.download"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Documents" }));
    await userEvent.click(await screen.findByRole("button", { name: "Details" }));
    expect(await screen.findByRole("button", { name: "Download version 1" })).toBeTruthy();
  });

  it("requires a title and a file before uploading", async () => {
    mount(<StudentProfile />, [...DOCS, "student_document.manage"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Documents" }));
    await userEvent.click(await screen.findByRole("button", { name: "Upload document" }));
    fireEvent.click(within(dlg()).getByRole("button", { name: "Upload" }));
    expect(await within(dlg()).findByText("Enter a title.")).toBeTruthy();
    expect(within(dlg()).getByText("Choose a file.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });
});

describe("Identity correction and duplicate review (STU-024)", () => {
  it("shows history without a correction button for a viewer", async () => {
    mount(<StudentProfile />, VIEW);
    await userEvent.click(await screen.findByRole("tab", { name: "Identity and corrections" }));
    expect(await screen.findByText("Current")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Correct identity" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Check for duplicates" })).toBeNull();
  });

  it("requires a reason and changed details, and sends only what changed", async () => {
    mount(<StudentProfile />, [...MANAGE, "student_identity.correct"]);
    await userEvent.click(await screen.findByRole("tab", { name: "Identity and corrections" }));
    await userEvent.click(await screen.findByRole("button", { name: "Correct identity" }));
    fireEvent.click(within(dlg()).getByRole("button", { name: "Record correction" }));
    expect(await within(dlg()).findByText("A reason is required for every correction.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    fireEvent.change(within(dlg()).getByLabelText("Full name"), { target: { value: "Asha R. Rao" } });
    fireEvent.change(within(dlg()).getByLabelText("Reason for the correction"), { target: { value: "Spelling" } });
    fireEvent.click(within(dlg()).getByRole("button", { name: "Record correction" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/students/12/identity-corrections", body: { expected_version_number: 1, reason: "Spelling", full_name: "Asha R. Rao" } });
    expect(Object.keys(writes[0].body as object).sort()).toEqual(["expected_version_number", "full_name", "reason"]);
  });

  it("records a duplicate decision with a reason and says nothing is merged", async () => {
    mount(<DuplicateCases />, ["student_duplicate.review"]);
    expect(await screen.findByText("Open cases")).toBeTruthy();
    expect(await screen.findByText(/details masked/)).toBeTruthy();
    await userEvent.click(await screen.findByRole("button", { name: "Record decision" }));
    expect(within(dlg()).getByText(/nothing is merged or deleted/)).toBeTruthy();
    fireEvent.click(within(dlg()).getByRole("button", { name: "Record decision" }));
    expect(await within(dlg()).findByText("A reason is required for every decision.")).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Reason"), { target: { value: "Different families" } });
    fireEvent.click(within(dlg()).getByRole("button", { name: "Record decision" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/student-duplicate-cases/1/decision", body: { outcome: "NOT_DUPLICATE", reason: "Different families", expected_row_version: 1 } });
  });

  it("refuses duplicate review without the permission", async () => {
    mount(<DuplicateCases />, VIEW);
    expect(await screen.findByText("Not available to your account")).toBeTruthy();
    expect(reads.some((r) => r.includes("duplicate-cases"))).toBe(false);
  });
});
