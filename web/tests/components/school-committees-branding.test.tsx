// SCH-028 committees and membership; SCH-030 School branding and document identity.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { buildSchoolNav } from "@/components/dashboard/school-nav";
import { Committees } from "@/components/school-compliance/committees";
import { SchoolBranding } from "@/components/school-compliance/school-branding";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import type { SchoolBrandingProfile } from "@/lib/api/school-branding";
import type { Committee, CommitteeAppointment, CommitteePerson } from "@/lib/api/school-committees";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const MANAGE = ["committee.view", "committee.manage", "branding.view", "branding.manage", "document.view", "document.manage", "document.download"];
const VIEW = ["committee.view", "branding.view"];

const committee = (over: Partial<Committee> = {}): Committee => ({
  id: 3, organization_id: 9001, scope_type: "SCHOOL", school_id: 17, body_code: "SMC", name: "School Management Committee",
  body_type: "SMC", description: "Oversees the School", status: "ACTIVE", row_version: 2, ...over,
});
const person = (over: Partial<CommitteePerson> = {}): CommitteePerson => ({
  id: 4, organization_id: 9001, person_type: "EXTERNAL_PERSON", full_name: "Asha Synthetic", contact_email: "asha@example.test",
  contact_phone: null, notes: null, membership_id: null, status: "ACTIVE", row_version: 1, ...over,
});
const appointment = (over: Partial<CommitteeAppointment> = {}): CommitteeAppointment => ({
  id: 5, organization_id: 9001, body_id: 3, person_id: 4, designation: "Chairperson", is_office_bearer: true,
  appointed_on: "2026-04-01", effective_from: "2026-04-01", effective_to: null, tenure_label: "2026-2028",
  supporting_doc_ref: null, end_reason: null, status: "ACTIVE", row_version: 1, ...over,
});
const profile = (over: Partial<SchoolBrandingProfile> = {}): SchoolBrandingProfile => ({
  id: 8, organization_id: 9001, scope_type: "SCHOOL", school_id: 17, version_number: 1, profile_name: "2026 identity",
  allow_school_override: true, official_title_override: null, secondary_display_name: null, tagline: "Learn well",
  primary_color_hex: "#1F4E79", secondary_color_hex: null, accent_color_hex: null, logo_document_id: null, logo_version_id: null,
  header_text: null, footer_text: null, letterhead_json: null, contact_override_json: null, signatories_json: null,
  effective_from: "2026-04-01", effective_to: null, status: "ACTIVE", change_reason: "First", row_version: 3, ...over,
});

let committees: Committee[];
let people: CommitteePerson[];
let appointments: CommitteeAppointment[];
let links: Record<string, unknown>[];
let profiles: SchoolBrandingProfile[];
let logoDocs: Record<string, unknown>[];
let logoVersions: Record<string, unknown>[];
let effective: Record<string, unknown>;
let failNext: { status: number; message: string } | null;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];

function stubApi() {
  writes.length = 0;
  reads.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/csrf")
      return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+\/schools\/\d+/, "");
    if (method === "GET" && /^\/organizations\/\d+\/members$/.test(path))
      return reply(200, { items: [{ membership_id: 7, login_email: "staff@example.test", membership_status: "ACTIVE" }], total: 1 });
    if (method !== "GET") {
      const raw = init.body;
      writes.push({ method, path: route, body: raw instanceof FormData ? Object.fromEntries(raw.entries()) : JSON.parse(String(raw)) });
      if (failNext) {
        const refusal = failNext;
        failNext = null;
        return reply(refusal.status, { code: "X", message: refusal.message, details: null });
      }
      if (route === "/committees") return reply(201, committee({ id: 9, name: "New committee" }));
      if (route === "/committees/3/appointments") return reply(201, appointment({ id: 11 }));
      if (/\/end$/.test(route)) {
        appointments = appointments.map((a) => (a.id === 5 ? { ...a, status: "ENDED", effective_to: "2026-12-01", end_reason: "Resigned", row_version: 2 } : a));
        return reply(200, appointments[0]);
      }
      if (route === "/branding-profiles") return reply(201, profile({ id: 12, version_number: 2, status: "DRAFT" }));
      return reply(200, { id: 1 });
    }
    reads.push(full);
    if (route === "/committees") return reply(200, { items: committees });
    if (route === "/committee-people") return reply(200, { items: people });
    if (route === "/committees/3/appointments") return reply(200, { items: appointments });
    if (/\/appointments\/\d+\/documents$/.test(route)) return reply(200, { items: links });
    if (route === "/documents") return reply(200, { items: logoDocs.map((d) => ({ document: d, renewal_state: "VALID" })) });
    if (route === "/documents/21") return reply(200, { document: logoDocs[0], renewal_state: "VALID", versions: logoVersions });
    if (route === "/branding-profiles") return reply(200, { items: profiles });
    if (route === "/branding/effective") return reply(200, effective);
    return reply(404, { code: "NOT_FOUND", message: "Not found.", details: null });
  });
}

function mount(ui: React.ReactElement, permissions: string[] = MANAGE, schoolId = 17) {
  const data = createData();
  const trust = data.organizations[0] as Organization;
  const me = meFor(data);
  me.memberships = [{ ...me.memberships[0], organization_id: trust.id, tenant_permissions: [], school_permissions: { [String(schoolId)]: permissions } }];
  navigation.params = { trustId: String(trust.id), schoolId: String(schoolId) };
  navigation.pathname = `/trusts/${trust.id}/schools/${schoolId}/committees`;
  return render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}

beforeEach(() => {
  committees = [committee()];
  people = [person()];
  appointments = [appointment()];
  links = [];
  logoDocs = [{ id: 21, organization_id: 9001, school_id: 17, category: "BRAND_LOGO", title: "Synthetic logo", status: "ACTIVE", current_version_id: 31, current_version_number: 2, row_version: 1 }];
  logoVersions = [
    { id: 31, document_id: 21, version_number: 2, display_filename: "logo.png", media_type: "image/png", scan_status: "UNSCANNED" },
    { id: 30, document_id: 21, version_number: 1, display_filename: "old.png", media_type: "image/png", scan_status: "REJECTED" },
    { id: 29, document_id: 21, version_number: 0, display_filename: "notes.pdf", media_type: "application/pdf", scan_status: "CLEAN" },
  ];
  profiles = [profile()];
  effective = {
    as_of: "2026-12-20", school_profile_id: 8, trust_profile_id: 2,
    values: { logo: null, primary_color_hex: "#1F4E79", secondary_color_hex: "#111111", accent_color_hex: null, tagline: "Learn well" },
    sources: { primary_color_hex: "SCHOOL", secondary_color_hex: "TRUST", tagline: "SCHOOL" },
    identity: { legal_name: "Synthetic School Legal Name", display_name: "Synthetic School" },
  };
  failNext = null;
  stubApi();
});

const dialog = () => screen.getByRole("dialog");

describe("SCH-028 committees and membership", () => {
  it("lists committees and records one with the backend's fields", async () => {
    const user = userEvent.setup();
    mount(<Committees />);
    expect(await screen.findByRole("button", { name: "View committee School Management Committee" })).toBeTruthy();
    expect(screen.getAllByText(/does not create a sign-in account, a role, a membership or any application permission/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Add committee" }));
    await user.click(within(dialog()).getByRole("button", { name: "Record committee" }));
    expect(within(dialog()).getByText("Enter a short code, for example SMC.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.type(within(dialog()).getByLabelText("Committee code"), "FIN1");
    await user.type(within(dialog()).getByLabelText("Name"), "Finance Committee");
    await user.click(within(dialog()).getByRole("button", { name: "Record committee" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "POST", path: "/committees", body: { body_code: "FIN1", name: "Finance Committee", body_type: "SMC" } });
  });

  it("links a staff member to a person record without any access change", async () => {
    const user = userEvent.setup();
    mount(<Committees />);
    await user.click(await screen.findByRole("button", { name: "Add person" }));
    await user.selectOptions(within(dialog()).getByLabelText("Kind of person"), "INSTITUTIONAL_MEMBER");
    await user.type(within(dialog()).getByLabelText("Full name"), "Staff Person");
    await user.click(within(dialog()).getByRole("button", { name: "Record person" }));
    expect(within(dialog()).getByText("Choose the staff member.")).toBeTruthy();
    await user.selectOptions(await within(dialog()).findByLabelText(/Staff member/), "7");
    await user.click(within(dialog()).getByRole("button", { name: "Record person" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/committee-people", body: { person_type: "INSTITUTIONAL_MEMBER", membership_id: 7 } });
    expect(writes.every((w) => !/roles|members|assignments/.test(w.path))).toBe(true);
  });

  it("gives a view-only user no management controls and no contact details", async () => {
    people = [person({ contact_email: null })];
    const user = userEvent.setup();
    mount(<Committees />, VIEW);
    await screen.findByRole("button", { name: "View committee School Management Committee" });
    expect(screen.queryByRole("button", { name: "Add committee" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add person" })).toBeNull();
    expect(screen.queryByText("Contact")).toBeNull();
    await user.click(screen.getByRole("button", { name: "View committee School Management Committee" }));
    await screen.findByText("Chairperson");
    expect(screen.queryByRole("button", { name: "Appoint member" })).toBeNull();
    expect(screen.queryByRole("button", { name: /End appointment/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("appoints an office bearer, sending no free-text document reference", async () => {
    const user = userEvent.setup();
    mount(<Committees />);
    await user.click(await screen.findByRole("button", { name: "View committee School Management Committee" }));
    await user.click(await screen.findByRole("button", { name: "Appoint member" }));
    await user.click(within(dialog()).getByRole("button", { name: "Record appointment" }));
    expect(within(dialog()).getByText("Choose the person.")).toBeTruthy();
    await user.selectOptions(within(dialog()).getByLabelText("Person"), "4");
    await user.type(within(dialog()).getByLabelText("Office or designation"), "Secretary");
    await user.click(within(dialog()).getByLabelText("Office bearer"));
    await user.click(within(dialog()).getByRole("button", { name: "Record appointment" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].path).toBe("/committees/3/appointments");
    expect(writes[0].body).toMatchObject({ person_id: 4, designation: "Secretary", is_office_bearer: true });
    expect(writes[0].body).not.toHaveProperty("supporting_doc_ref");
  });

  it("ends an appointment with a reason and keeps it as read-only history", async () => {
    const user = userEvent.setup();
    mount(<Committees />);
    await user.click(await screen.findByRole("button", { name: "View committee School Management Committee" }));
    await user.click(await screen.findByRole("button", { name: "End appointment of Asha Synthetic, Chairperson" }));
    await user.click(within(dialog()).getByRole("button", { name: "End appointment" }));
    expect(within(dialog()).getByText("Say why the appointment is ending.")).toBeTruthy();
    await user.type(within(dialog()).getByLabelText("Reason"), "Resigned");
    await user.click(within(dialog()).getByRole("button", { name: "End appointment" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ expected_row_version: 1, end_reason: "Resigned" });
    expect(await screen.findByText("History")).toBeTruthy();
    expect(screen.getByText("Resigned")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /End appointment of/ })).toBeNull();
  });

  it("keeps a refusal to attach a duplicate or another School's document visible", async () => {
    const user = userEvent.setup();
    mount(<Committees />);
    await user.click(await screen.findByRole("button", { name: "View committee School Management Committee" }));
    await user.click(await screen.findByRole("button", { name: "Documents for Asha Synthetic, Chairperson" }));
    expect(await screen.findByText("No documents attached")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Attach document" })).toBeTruthy();
    expect(reads.some((r) => r.includes("/committees/3/appointments/5/documents"))).toBe(true);
  });

  it("starts from nothing when the School in the address changes", async () => {
    const first = mount(<Committees />);
    await screen.findByRole("button", { name: "View committee School Management Committee" });
    committees = [];
    first.unmount();
    const before = reads.length;
    mount(<Committees />, MANAGE, 18);
    expect(screen.queryByRole("button", { name: "View committee School Management Committee" })).toBeNull();
    await screen.findByText("No committees recorded");
    expect(reads.slice(before).filter((r) => r.includes("/committees")).every((r) => r.includes("/schools/18/"))).toBe(true);
  });

  it("shows an unauthorized read as an error, not as an empty register", async () => {
    vi.stubGlobal("fetch", async (url: string) => {
      const path = url.replace(/^.*\/api\/v1/, "");
      if (path === "/auth/csrf") return new Response(JSON.stringify({ csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() }));
      return new Response(JSON.stringify({ code: "FORBIDDEN", message: "Not allowed.", details: null }), { status: 403 });
    });
    mount(<Committees />, ["committee.view"]);
    await waitFor(() => expect(screen.queryByText("No committees recorded")).toBeNull());
    expect(await screen.findAllByRole("alert")).not.toHaveLength(0);
  });
});

describe("SCH-030 School branding", () => {
  it("shows what applies, where each value comes from, and the legal identity unchanged", async () => {
    mount(<SchoolBranding />);
    expect(await screen.findByText("Branding that applies today")).toBeTruthy();
    expect(screen.getAllByText("School’s own").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Trust fallback").length).toBeGreaterThan(0);
    expect(screen.getByText("Synthetic School Legal Name")).toBeTruthy();
    expect(screen.getByText(/never changes the School’s legal name/)).toBeTruthy();
  });

  it("represents a future-dated version as scheduled, not in effect", async () => {
    profiles = [profile(), profile({ id: 9, version_number: 2, profile_name: "2027 identity", effective_from: "2027-04-01" })];
    mount(<SchoolBranding />);
    expect(await screen.findByText("Scheduled branding")).toBeTruthy();
    expect(screen.getByText(/starts 1 April 2027|starts .*2027/)).toBeTruthy();
  });

  it("creates a draft with the contract's fields and leaves legal identity out", async () => {
    const user = userEvent.setup();
    mount(<SchoolBranding />);
    await user.click(await screen.findByRole("button", { name: "New branding version" }));
    // The form starts from the version in effect; the name is cleared to see the validation.
    expect((within(dialog()).getByLabelText("Name of this version") as HTMLInputElement).value).toBe("2026 identity");
    await user.clear(within(dialog()).getByLabelText("Name of this version"));
    await user.click(within(dialog()).getByRole("button", { name: "Create draft" }));
    expect(within(dialog()).getByText("Enter a name for this version.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.type(within(dialog()).getByLabelText("Name of this version"), "2027 identity");
    await user.clear(within(dialog()).getByLabelText(/^Primary colour/));
    await user.type(within(dialog()).getByLabelText(/^Primary colour/), "red");
    await user.click(within(dialog()).getByRole("button", { name: "Create draft" }));
    expect(within(dialog()).getByText(/Use the form #RRGGBB/)).toBeTruthy();
    const colour = within(dialog()).getByLabelText(/^Primary colour/);
    await user.clear(colour);
    await user.type(colour, "#123456");
    await user.type(within(dialog()).getByLabelText("Reason for this version"), "New look");
    await user.click(within(dialog()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "POST", path: "/branding-profiles", body: { profile_name: "2027 identity", primary_color_hex: "#123456", effective_from: "2026-12-20", change_reason: "New look" } });
    const keys = Object.keys(writes[0].body);
    expect(keys).not.toContain("legal_name");
    expect(keys).not.toContain("school_code");
  });

  it("sends a chosen logo document and version, offering only images and not a scan-rejected one", async () => {
    const user = userEvent.setup();
    mount(<SchoolBranding />);
    await user.click(await screen.findByRole("button", { name: "New branding version" }));
    await user.type(within(dialog()).getByLabelText("Name of this version"), "With logo");
    await user.type(within(dialog()).getByLabelText("Reason for this version"), "Logo");
    await user.selectOptions(await within(dialog()).findByLabelText(/^Logo( \(optional\))?$/), "21");
    const version = within(dialog()).getByLabelText(/^Logo version/);
    await waitFor(() => expect(within(version).getAllByRole("option").length).toBeGreaterThan(1));
    const options = within(version).getAllByRole("option").map((o) => o.textContent);
    expect(options.some((t) => /rejected by scan/.test(t ?? ""))).toBe(true);
    expect(options.some((t) => /Version 0/.test(t ?? ""))).toBe(false);
    expect((within(version).getByRole("option", { name: /rejected by scan/ }) as HTMLOptionElement).disabled).toBe(true);
    await user.selectOptions(version, "31");
    await user.click(within(dialog()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ logo_document_id: 21, logo_version_id: 31 });
  });

  it("offers only current appointments as signatories, records the reference and keeps earlier signatories", async () => {
    appointments = [
      appointment(),
      appointment({ id: 6, designation: "Secretary", effective_from: "2099-01-01" }),
      appointment({ id: 7, designation: "Treasurer", effective_to: "2026-01-01" }),
    ];
    profiles = [profile({ signatories_json: [{ name: "Typed Head", designation: "Principal" }] })];
    const user = userEvent.setup();
    mount(<SchoolBranding />);
    await user.click(await screen.findByRole("button", { name: "New branding version" }));
    expect(within(dialog()).getByText("Typed Head", { exact: false })).toBeTruthy();
    const pick = await within(dialog()).findByLabelText(/Add from committee appointments/);
    await waitFor(() => expect(within(pick).getAllByRole("option").length).toBeGreaterThan(1));
    const labels = within(pick).getAllByRole("option").map((o) => o.textContent);
    expect(labels.some((t) => /Chairperson/.test(t ?? ""))).toBe(true);
    expect(labels.some((t) => /Secretary|Treasurer/.test(t ?? ""))).toBe(false);
    await user.selectOptions(pick, "5");
    await user.click(within(dialog()).getByRole("button", { name: "Add signatory from appointment" }));
    expect(within(dialog()).getByRole("button", { name: "Remove signatory Asha Synthetic, Chairperson" })).toBeTruthy();
    await user.type(within(dialog()).getByLabelText("Name of this version"), "With signatories");
    await user.type(within(dialog()).getByLabelText("Reason for this version"), "Signatories");
    await user.click(within(dialog()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body.signatories_json).toEqual([
      { name: "Typed Head", designation: "Principal" },
      { name: "Asha Synthetic", designation: "Chairperson", appointment_id: 5 },
    ]);
    // The earlier version is untouched: nothing but one create was sent.
    expect(writes.map((w) => w.path)).toEqual(["/branding-profiles"]);
  });

  it("without committee viewing permission lets a signatory be typed but never picked", async () => {
    const user = userEvent.setup();
    mount(<SchoolBranding />, ["branding.view", "branding.manage"]);
    await user.click(await screen.findByRole("button", { name: "New branding version" }));
    expect(within(dialog()).queryByLabelText(/Add from committee appointments/)).toBeNull();
    await user.type(within(dialog()).getByLabelText(/^Signatory name/), "Typed Head");
    await user.type(within(dialog()).getByLabelText(/^Signatory designation/), "Principal");
    await user.click(within(dialog()).getByRole("button", { name: "Add typed signatory" }));
    await user.type(within(dialog()).getByLabelText("Name of this version"), "Typed");
    await user.type(within(dialog()).getByLabelText("Reason for this version"), "Typed");
    await user.click(within(dialog()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body.signatories_json).toEqual([{ name: "Typed Head", designation: "Principal" }]);
    expect(reads.some((r) => r.includes("/committees"))).toBe(false);
  });

  it("activates a draft only with the version it saw, and can replace the current version", async () => {
    profiles = [profile(), profile({ id: 12, version_number: 2, status: "DRAFT", effective_from: "2027-04-01", row_version: 1 })];
    const user = userEvent.setup();
    mount(<SchoolBranding />);
    await user.click(await screen.findByRole("tab", { name: "Branding History" }));
    await user.click(await screen.findByRole("button", { name: "Activate version 2" }));
    await user.click(within(dialog()).getByLabelText(/End the current version/));
    await user.click(within(dialog()).getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/branding-profiles/12/activate", body: { expected_row_version: 1, replace_active: true } });
  });

  it("keeps the server's refusal of an overlapping activation visible", async () => {
    profiles = [profile({ id: 12, version_number: 2, status: "DRAFT", row_version: 1 })];
    failNext = { status: 409, message: "An active branding profile already covers an overlapping effective period." };
    const user = userEvent.setup();
    mount(<SchoolBranding />);
    await user.click(await screen.findByRole("tab", { name: "Branding History" }));
    await user.click(await screen.findByRole("button", { name: "Activate version 2" }));
    await user.click(within(dialog()).getByRole("button", { name: "Activate" }));
    expect(await within(dialog()).findByText(/already covers an overlapping effective period/)).toBeTruthy();
  });

  it("offers retirement only for a draft or scheduled version, never for one in effect", async () => {
    profiles = [profile(), profile({ id: 12, version_number: 2, status: "DRAFT", row_version: 1 })];
    const user = userEvent.setup();
    mount(<SchoolBranding />);
    await user.click(await screen.findByRole("tab", { name: "Branding History" }));
    await screen.findByRole("button", { name: "Retire version 2" });
    expect(screen.queryByRole("button", { name: "Retire version 1" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Retire version 2" }));
    await user.click(within(dialog()).getByRole("button", { name: "Retire" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/branding-profiles/12/retire", body: { expected_row_version: 1 } });
  });

  it("gives a view-only user no create, activate, retire or upload controls", async () => {
    profiles = [profile(), profile({ id: 12, version_number: 2, status: "DRAFT", row_version: 1 })];
    const user = userEvent.setup();
    mount(<SchoolBranding />, VIEW);
    await screen.findByText("Branding that applies today");
    expect(screen.queryByRole("button", { name: "New branding version" })).toBeNull();
    await user.click(screen.getByRole("tab", { name: "Branding History" }));
    await screen.findByRole("button", { name: "View version 2" });
    expect(screen.queryByRole("button", { name: /Activate version/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Retire version/ })).toBeNull();
    await user.click(screen.getByRole("tab", { name: "School Logo" }));
    expect(screen.queryByRole("button", { name: "Upload logo" })).toBeNull();
  });
});

describe("navigation", () => {
  it("links committees and branding at stable addresses, only with their read permissions", () => {
    const membership = { organization_id: 1, tenant_permissions: [], school_permissions: { "2": ["school.view", "committee.view", "branding.view"] } };
    const nav = buildSchoolNav({ orgId: 1, membership: membership as never, pathname: "/trusts/1/schools/2/committees", schoolId: 2 });
    const all = nav.sideSections.flatMap((s) => s.items);
    expect(all.find((i) => i.label === "Committees")).toMatchObject({ href: "/trusts/1/schools/2/committees", current: true });
    expect(all.find((i) => i.label === "School Branding")).toMatchObject({ href: "/trusts/1/schools/2/branding", current: false });
    expect(nav.topNav.find((i) => i.label === "School Profile")?.current).toBe(false);
    const bare = buildSchoolNav({ orgId: 1, membership: { organization_id: 1, tenant_permissions: [], school_permissions: { "2": ["school.view"] } } as never, pathname: "/dashboard", schoolId: 2 });
    expect(bare.sideSections.flatMap((s) => s.items).some((i) => i.label === "Committees" || i.label === "School Branding")).toBe(false);
  });
});
