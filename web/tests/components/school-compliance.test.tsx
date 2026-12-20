// SCH-021 / SCH-022 / SCH-029: School regulatory profile, affiliations and compliance documents.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { buildSchoolNav } from "@/components/dashboard/school-nav";
import { buildTrusteeNav } from "@/components/dashboard/trustee-nav";
import { Affiliations } from "@/components/school-compliance/affiliations";
import { complianceLinks } from "@/components/school-compliance/compliance-links";
import { SchoolRequirements } from "@/components/school-compliance/requirements";
import { RegulatoryProfile } from "@/components/school-compliance/regulatory-profile";
import { SchoolDocumentPage, SchoolDocuments } from "@/components/school-compliance/school-documents";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import type { SchoolDocument, SchoolDocumentVersion } from "@/lib/api/school-documents";
import type { Affiliation, SchoolIdentifier } from "@/lib/api/school-regulatory";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const ALL = [
  "school_regulatory.view", "school_regulatory.manage", "school_regulatory.verify",
  "document.view", "document.manage", "document.verify", "document.download", "document_requirement.manage",
];

const identifier = (over: Partial<SchoolIdentifier> = {}): SchoolIdentifier => ({
  id: 6, identifier_type: "UDISE_PLUS", identifier_value: "24000000001", issuing_authority: "Synthetic Authority",
  jurisdiction: null, verification_status: "INSTITUTION_PROVIDED", verified_at: null, verification_notes: null,
  effective_from: "2026-04-01", effective_to: null, status: "ACTIVE", effective_status: "ACTIVE",
  change_reason: "Recorded", row_version: 1, ...over,
});
const affiliation = (over: Partial<Affiliation> = {}): Affiliation => ({
  id: 3, school_id: 17, record_kind: "AFFILIATION", authority_name: "Synthetic Board", affiliation_number: "A-100",
  category: null, applicable_levels_json: ["Primary"], effective_from: "2025-04-01", valid_until: "2099-03-31",
  renewal_due_on: null, conditions_text: null, supporting_doc_ref: null, verification_status: "INSTITUTION_PROVIDED",
  verified_at: null, status: "ACTIVE", effective_status: "ACTIVE", superseded_by_id: null, change_reason: "Recorded",
  row_version: 2, ...over,
});
const doc = (over: Partial<SchoolDocument> = {}): SchoolDocument => ({
  id: 4, organization_id: 9001, school_id: 17, category: "FIRE_SAFETY", title: "Synthetic fire certificate",
  issuing_authority: "Fire office", reference_number: "R-1", issue_date: "2026-04-01", effective_from: null,
  expiry_date: "2027-03-31", renewal_due_on: null, renewal_reminder_days: null, responsible_membership_id: null,
  retention_classification: "STANDARD_INSTITUTIONAL", current_version_id: 12, current_version_number: 2,
  verification_status: "INSTITUTION_PROVIDED", verified_at: null, verification_notes: null, conditions_text: null,
  status: "ACTIVE", row_version: 3, ...over,
});
const version = (over: Partial<SchoolDocumentVersion> = {}): SchoolDocumentVersion => ({
  id: 12, document_id: 4, version_number: 2, display_filename: "fire-v2.pdf", media_type: "application/pdf",
  file_size_bytes: 2048, sha256_hex: "ab", scan_status: "UNSCANNED", verification_status: "INSTITUTION_PROVIDED",
  verified_at: null, change_reason: "Renewed certificate", created_at: "2026-12-01T10:00:00Z", ...over,
});

let identifiers: SchoolIdentifier[];
let affiliations: Affiliation[];
let documents: SchoolDocument[];
let versions: SchoolDocumentVersion[];
let profile: Record<string, unknown> | null;
let links: Record<string, unknown>[];
let compliance: Record<string, unknown>[];
let history: Record<string, unknown>[];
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
    if (method !== "GET") {
      const raw = init.body;
      writes.push({ method, path: route, body: raw instanceof FormData ? Object.fromEntries(raw.entries()) : JSON.parse(String(raw)) });
      if (failNext) {
        const refusal = failNext;
        failNext = null;
        return reply(refusal.status, { code: "X", message: refusal.message, details: null });
      }
      await new Promise((resolve) => setTimeout(resolve, 20));
      if (route === "/affiliations") return reply(201, affiliation({ id: 8, status: "DRAFT", effective_status: "DRAFT" }));
      return reply(200, { id: 1 });
    }
    reads.push(full);
    if (route === "/regulatory-profile") return reply(200, { profile, derived_academic_levels: ["Primary"], identifiers });
    if (route === "/regulatory-identifiers") return reply(200, { items: identifiers });
    if (route === "/affiliations") return reply(200, { items: affiliations });
    if (/^\/affiliations\/\d+\/documents$/.test(route)) return reply(200, { items: links });
    if (route === "/documents/responsible-officers")
      return reply(200, { items: [{ membership_id: 5, display_name: "Asha Synthetic" }, { membership_id: 6, display_name: null }] });
    if (/^\/document-requirements\/\d+\/evidence$/.test(route)) return reply(200, { items: history });
    if (route === "/document-compliance") return reply(200, { evaluated_on: "2026-12-19", items: compliance });
    if (route === "/document-requirements") return reply(200, { items: compliance.map((i) => i.requirement) });
    if (route === "/documents") return reply(200, { items: documents.map((d) => ({ document: d, renewal_state: "VALID" })) });
    if (route === "/documents/4") return reply(200, { document: documents[0], renewal_state: "VALID", versions });
    return reply(404, { code: "X", message: "Not found.", details: null });
  });
}

function mount(ui: React.ReactElement, permissions: string[] = ALL, schoolId = 17, extra: Record<string, string> = {}) {
  const data = createData();
  const trust = data.organizations[0] as Organization;
  const me = meFor(data);
  me.memberships = [
    { ...me.memberships[0], organization_id: trust.id, tenant_permissions: [], school_permissions: { [String(schoolId)]: permissions } },
  ];
  navigation.params = { trustId: String(trust.id), schoolId: String(schoolId), ...extra };
  navigation.pathname = `/trusts/${trust.id}/schools/${schoolId}/affiliations`;
  const tree = (node: React.ReactElement) => (
    <SessionContext.Provider
      value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}
    >
      <TrustProvider value={{ trust, reload: async () => {} }}>{node}</TrustProvider>
    </SessionContext.Provider>
  );
  return { ...render(tree(ui)), trust };
}

beforeEach(() => {
  identifiers = [identifier()];
  affiliations = [affiliation()];
  documents = [doc()];
  versions = [version(), version({ id: 11, version_number: 1, display_filename: "fire-v1.pdf", scan_status: "REJECTED" })];
  profile = null;
  links = [];
  compliance = [];
  history = [];
  failNext = null;
  stubApi();
});

const dialog = () => screen.getByRole("dialog");

describe("SCH-021 regulatory profile and identifiers", () => {
  it("records a profile once, with the backend's fields, and validates the year", async () => {
    const user = userEvent.setup();
    mount(<RegulatoryProfile />);
    await user.click(await screen.findByRole("button", { name: "Record regulatory profile" }));
    await user.click(within(dialog()).getByRole("button", { name: "Save profile" }));
    expect(within(dialog()).getByText("Enter a year between 1700 and 2200.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.type(within(dialog()).getByLabelText("Year of establishment"), "1990");
    await user.type(within(dialog()).getByLabelText(/Educational and regulatory authorities/), "Board A\nOffice B");
    await user.type(within(dialog()).getByLabelText("Reason for this change"), "First record");
    const save = within(dialog()).getByRole("button", { name: "Save profile" });
    fireEvent.click(save);
    fireEvent.click(save);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(writes).toHaveLength(1);
    expect(writes[0]).toMatchObject({
      method: "PUT",
      path: "/regulatory-profile",
      body: { establishment_precision: "YEAR_ONLY", establishment_year: 1990, regulatory_authorities: ["Board A", "Office B"], expected_row_version: null },
    });
  });

  it("sends the record version, keeps a refusal visible and never calls verification governmental", async () => {
    profile = {
      id: 1, school_id: 17, establishment_year: 1990, establishment_date: null, establishment_precision: "YEAR_ONLY",
      management_classification: "Private", school_classification: null, regulatory_authorities_json: ["Board A"],
      declared_grade_coverage: "1-10", verification_status: "INSTITUTION_PROVIDED", verified_at: null,
      verification_notes: "old note", change_reason: "Recorded", row_version: 4,
    };
    failNext = { status: 409, message: "Regulatory profile was modified concurrently." };
    const user = userEvent.setup();
    mount(<RegulatoryProfile />);
    await user.click(await screen.findByRole("button", { name: "Verify profile" }));
    expect(within(dialog()).getByText(/not verification by a government authority/)).toBeTruthy();
    await user.click(within(dialog()).getByRole("button", { name: "Record verification" }));
    expect(await within(dialog()).findByText("Regulatory profile was modified concurrently.")).toBeTruthy();
    expect(writes[0].body).toMatchObject({ expected_row_version: 4 });
    // A note left over from before an amendment is not shown as a current verification note.
    expect(screen.queryByText("old note")).toBeNull();
    expect(screen.getByText(/It is not affiliation or recognition/)).toBeTruthy();
  });

  it("offers identifier actions by permission and state, and filters on the server", async () => {
    identifiers = [identifier(), identifier({ id: 7, identifier_type: "RECOGNITION_NO", status: "RETIRED", effective_status: "RETIRED" })];
    const user = userEvent.setup();
    mount(<RegulatoryProfile />);
    expect(await screen.findByRole("button", { name: "Verify UDISE+ code" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retire UDISE+ code" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Retire Recognition number" })).toBeNull();
    await user.selectOptions(screen.getByLabelText("Show identifiers"), "EXPIRED");
    await waitFor(() => expect(reads.some((r) => r.endsWith("/regulatory-identifiers?status=EXPIRED"))).toBe(true));
  });

  it("gives a view-only person no management action", async () => {
    mount(<RegulatoryProfile />, ["school_regulatory.view"]);
    await screen.findByText("24000000001");
    expect(screen.queryByRole("button", { name: /Record|Verify|Retire|Add identifier/ })).toBeNull();
    expect(screen.queryByRole("link", { name: "Compliance documents" })).toBeNull();
  });
});

describe("SCH-022 affiliations and recognition", () => {
  it("groups current, draft and historical records and keeps history read-only", async () => {
    affiliations = [
      affiliation(),
      affiliation({ id: 4, affiliation_number: "A-OLD", status: "RENEWED", effective_status: "RENEWED", effective_from: "2020-04-01" }),
      affiliation({ id: 5, record_kind: "RECOGNITION", affiliation_number: "R-1", status: "DRAFT", effective_status: "DRAFT" }),
    ];
    const user = userEvent.setup();
    mount(<Affiliations />);
    expect(await screen.findByRole("table", { name: "Current and upcoming" })).toBeTruthy();
    expect(screen.getByRole("table", { name: "Drafts awaiting activation" })).toBeTruthy();
    await user.click(within(screen.getByRole("table", { name: "History" })).getByRole("button", { name: /A-OLD/ }));
    expect(screen.getByText("This record is historical and read-only.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Renew|Retire|Verify|Activate|Attach evidence/ })).toBeNull();
  });

  it("creates a draft record with its levels and reason", async () => {
    affiliations = [];
    const user = userEvent.setup();
    mount(<Affiliations />);
    await user.click(await screen.findByRole("button", { name: "Add record" }));
    await user.selectOptions(within(dialog()).getByLabelText("Record type"), "RECOGNITION");
    await user.type(within(dialog()).getByLabelText("Authority"), "Synthetic Office");
    await user.type(within(dialog()).getByLabelText("Affiliation or recognition number"), "R-9");
    await user.type(within(dialog()).getByLabelText(/Applicable levels/), "Primary, Secondary");
    fireEvent.change(within(dialog()).getByLabelText("Effective from"), { target: { value: "2026-04-01" } });
    await user.type(within(dialog()).getByLabelText("Reason for recording"), "New order");
    await user.click(within(dialog()).getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({
      path: "/affiliations",
      body: { record_kind: "RECOGNITION", applicable_levels: ["Primary", "Secondary"], valid_until: null },
    });
  });

  it("offers activation only for a draft and renewal only without a live successor", async () => {
    affiliations = [
      affiliation({ superseded_by_id: 9 }),
      affiliation({ id: 9, status: "DRAFT", effective_status: "DRAFT", effective_from: "2099-04-01" }),
    ];
    const user = userEvent.setup();
    mount(<Affiliations />);
    await user.click(await screen.findByRole("button", { name: /from 1 Apr 2025/ }));
    expect(screen.queryByRole("button", { name: "Renew" })).toBeNull();
    await user.click(screen.getByRole("button", { name: /Open the renewal/ }));
    await user.click(screen.getByRole("button", { name: "Activate" }));
    await user.click(within(dialog()).getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/affiliations/9/activate", body: { expected_row_version: 2 } });
  });

  it("attaches a chosen version as evidence, blocking a rejected file", async () => {
    const user = userEvent.setup();
    mount(<Affiliations />);
    await user.click(await screen.findByRole("button", { name: /View Affiliation A-100/ }));
    await user.click(await screen.findByRole("button", { name: "Attach evidence" }));
    await within(dialog()).findByRole("option", { name: /Synthetic fire certificate/ });
    await user.selectOptions(within(dialog()).getByLabelText("Document"), "4");
    const rejected = (await within(dialog()).findByRole("option", { name: "Version 1 (rejected by scan)" })) as HTMLOptionElement;
    expect(rejected.disabled).toBe(true);
    expect(within(dialog()).getByRole("option", { name: "Version 2 (not scanned)" })).toBeTruthy();
    await user.click(within(dialog()).getByRole("button", { name: "Attach document" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/affiliations/3/documents", body: { document_id: 4, document_version_id: null, link_role: "EVIDENCE" } });
  });

  it("does not offer evidence attachment without document access, nor download without that permission", async () => {
    links = [{ id: 1, document_id: 4, document_version_id: 12, affiliation_id: 3, link_role: "EVIDENCE", created_at: "2026-12-01T10:00:00Z" }];
    const user = userEvent.setup();
    mount(<Affiliations />, ["school_regulatory.view", "school_regulatory.manage"]);
    await user.click(await screen.findByRole("button", { name: /View Affiliation A-100/ }));
    expect(await screen.findByText("Download not permitted")).toBeTruthy();
    expect(screen.getByText("Document 4 (title not available)")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Attach evidence" })).toBeNull();
    expect(reads.some((r) => r.includes("/documents?") || r.endsWith("/schools/17/documents"))).toBe(false);
  });
});

describe("SCH-029 compliance documents", () => {
  it("shows scan and verification separately, never calls an unscanned file clean, and leaves a rejected download to the server", async () => {
    const user = userEvent.setup();
    mount(<SchoolDocuments />);
    await user.click(await screen.findByRole("button", { name: "View Synthetic fire certificate" }));
    const states = await screen.findByRole("group", { name: "Document states" });
    expect(within(states).getByText("Scan: Not scanned")).toBeTruthy();
    expect(within(states).getByText("Verification: Provided by the institution")).toBeTruthy();
    expect(screen.queryByText(/Scanned clean/)).toBeNull();
    expect(screen.getByRole("button", { name: "Download version 2" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Download version 1" })).toBeTruthy(); // rejected: the server refuses
  });

  it("separates viewing from downloading and managing", async () => {
    const user = userEvent.setup();
    mount(<SchoolDocuments />, ["document.view"]);
    await screen.findByRole("button", { name: "View Synthetic fire certificate" });
    expect(screen.queryByRole("button", { name: "Add document" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "View Synthetic fire certificate" }));
    expect(await screen.findAllByText("Download not permitted")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /Download version|Replace file|Verify|Retire/ })).toBeNull();
  });

  it("requires a file within the limit before uploading, then sends one multipart request", async () => {
    const user = userEvent.setup({ applyAccept: false });
    mount(<SchoolDocuments />);
    await user.click(await screen.findByRole("button", { name: "Add document" }));
    await user.type(within(dialog()).getByLabelText("Title"), "Sanitation certificate");
    await user.click(within(dialog()).getByRole("button", { name: "Upload document" }));
    expect(within(dialog()).getByText("Choose a file.")).toBeTruthy();
    await user.upload(within(dialog()).getByLabelText("File"), new File(["<html>"], "a.html", { type: "text/html" }));
    await user.click(within(dialog()).getByRole("button", { name: "Upload document" }));
    expect(within(dialog()).getByText("This file type is not accepted.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.upload(within(dialog()).getByLabelText("File"), new File(["%PDF-1.4"], "a.pdf", { type: "application/pdf" }));
    await user.click(within(dialog()).getByRole("button", { name: "Upload document" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ category: "RECOGNITION_CERTIFICATE", title: "Sanitation certificate" });
    expect(writes[0].body).not.toHaveProperty("expiry_date");
  });
});

describe("SCH-029-R1 closure", () => {
  const requirement = {
    id: 30, school_id: null, requirement_code: "FIRE_NOC", name: "Fire certificate", description: null,
    category: "FIRE_SAFETY", designation: "MANDATORY", verification_required: true, effective_from: "2026-04-01",
    effective_to: null, status: "ACTIVE", supersedes_id: null, change_reason: "Recorded", row_version: 2, state: "IN_FORCE",
  };

  it("names the officer without an email and says so when no name is recorded", async () => {
    documents = [doc({ responsible_membership_id: 5, responsible_officer_name: "Asha Synthetic" })];
    mount(<SchoolDocuments />);
    await userEvent.click(await screen.findByRole("button", { name: "View Synthetic fire certificate" }));
    expect(await screen.findByText("Asha Synthetic")).toBeTruthy();
    expect(reads.some((r) => r.includes("/members"))).toBe(false);
  });

  it("corrects only the changed fields with a reason and warns that verification is reset", async () => {
    documents = [doc({ verification_status: "INTERNALLY_REVIEWED", responsible_membership_id: 9, responsible_officer_name: null })];
    mount(<SchoolDocuments />);
    await userEvent.click(await screen.findByRole("button", { name: "View Synthetic fire certificate" }));
    await userEvent.click(await screen.findByRole("button", { name: "Correct details" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByText(/reset the verification/)).toBeNull();
    expect(await within(dialog).findByRole("option", { name: "Name not recorded (member 9)" })).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save correction" }));
    expect(within(dialog).getByText("Nothing has been changed.")).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText(/^Reference number/), { target: { value: "R-2" } });
    expect(within(dialog).getByText(/reset the verification/)).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText(/^Reason for the correction/), { target: { value: "Mistyped" } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Save correction" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toEqual({
      method: "PATCH", path: "/documents/4",
      body: { expected_row_version: 3, change_reason: "Mistyped", reference_number: "R-2" },
    });
  });

  it("removes affiliation evidence only with a reason, and shows the history on request", async () => {
    links = [{ id: 21, document_id: 4, document_version_id: 12, affiliation_id: 3, link_role: "EVIDENCE", created_at: "2026-12-01T10:00:00Z" }];
    mount(<Affiliations />);
    await userEvent.click((await screen.findAllByRole("button", { name: /View|Open/ }))[0]);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Synthetic fire certificate" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove evidence" }));
    expect(writes).toHaveLength(0);
    fireEvent.change(within(dialog).getByLabelText(/^Reason/), { target: { value: "Wrong file" } });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove evidence" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/affiliations/3/documents/21/remove", body: { reason: "Wrong file" } }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(await screen.findByRole("button", { name: "Show removed evidence" }));
    await waitFor(() => expect(reads.some((r) => r.includes("include_removed=true"))).toBe(true));
  });

  it("shows the server's requirement status and keeps definitions read-only without the permission", async () => {
    compliance = [{ requirement, overrides_trust: false, state: "MISSING", evidence: [] }];
    mount(<SchoolRequirements />, ["document.view"]);
    expect(await screen.findByText("Missing")).toBeTruthy();
    expect(screen.getByText(/1 of 1 need attention/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add requirement" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open Fire certificate" }));
    expect(screen.queryByRole("button", { name: "Link a document" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/reminder (sent|scheduled)/i);
  });

  it("links a document of the requirement's category explicitly", async () => {
    documents = [doc()];
    compliance = [{ requirement, overrides_trust: false, state: "MISSING", evidence: [] }];
    mount(<SchoolRequirements />);
    await userEvent.click(await screen.findByRole("button", { name: "Open Fire certificate" }));
    await userEvent.click(screen.getByRole("button", { name: "Link a document" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: "Synthetic fire certificate" });
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Document/), "4");
    await userEvent.click(within(dialog).getByRole("button", { name: "Link to requirement" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/document-requirements/30/evidence", body: { document_id: 4 } }));
    expect(reads.some((r) => r.includes("category=FIRE_SAFETY"))).toBe(true);
  });

  it("says when a sensitive identifier is partly hidden", async () => {
    identifiers = [identifier({ identifier_type: "TAX_PAN", identifier_value: "XXXXXX234F", value_masked: true })];
    mount(<RegulatoryProfile />, ["school_regulatory.view"]);
    expect(await screen.findByText("XXXXXX234F")).toBeTruthy();
    expect(screen.getByText(/Hidden in part or whole/)).toBeTruthy();
  });
});

describe("SCH-029-R2 final closure", () => {
  const requirement = {
    id: 30, school_id: null, requirement_code: "FIRE_NOC", name: "Fire certificate", description: null,
    category: "FIRE_SAFETY", designation: "MANDATORY", verification_required: true, effective_from: "2026-04-01",
    effective_to: null, status: "ACTIVE", supersedes_id: null, change_reason: "Recorded", row_version: 2, state: "IN_FORCE",
  };

  it("links evidence to the exact document and names it, and its remover, in the history", async () => {
    compliance = [{
      requirement, overrides_trust: false, state: "SATISFIED",
      evidence: [{ link_id: 1, document_id: 4, title: "Synthetic fire certificate", state: "SATISFIED", verification_status: "INSTITUTION_PROVIDED", expiry_date: null }],
    }];
    history = [
      { id: 2, document_id: 4, document_title: "Synthetic fire certificate", created_at: "2026-12-02T10:00:00Z", removed_at: null },
      { id: 1, document_id: 5, document_title: null, created_at: "2026-12-01T10:00:00Z", removed_at: "2026-12-02T09:00:00Z", removed_by_name: "Asha Synthetic", removal_reason: "Wrong year" },
    ];
    const view = mount(<SchoolRequirements />);
    await userEvent.click(await screen.findByRole("button", { name: "Open Fire certificate" }));
    const href = `/trusts/${view.trust.id}/schools/17/documents/4`;
    expect(screen.getByRole("link", { name: "Synthetic fire certificate" }).getAttribute("href")).toBe(href);
    await userEvent.click(screen.getByRole("button", { name: "Show history" }));
    const table = await screen.findByRole("table", { name: "Link history" });
    expect(within(table).getByRole("link", { name: "Synthetic fire certificate" }).getAttribute("href")).toBe(href);
    expect(within(table).getByText("Document 5 (title not available)")).toBeTruthy();
    expect(within(table).getByText("Asha Synthetic")).toBeTruthy();
    expect(within(table).getByText("Wrong year")).toBeTruthy();
  });

  it("opens one document by its own address", async () => {
    mount(<SchoolDocumentPage />, ALL, 17, { documentId: "4" });
    expect(await screen.findByRole("group", { name: "Document states" })).toBeTruthy();
    expect(reads.some((r) => r.endsWith("/schools/17/documents/4"))).toBe(true);
  });

  it("asks who may see an other identifier, hidden unless chosen as public", async () => {
    mount(<RegulatoryProfile />);
    await userEvent.click(await screen.findByRole("button", { name: "Add identifier" }));
    expect(within(dialog()).queryByLabelText("Who may see it")).toBeNull();
    await userEvent.selectOptions(within(dialog()).getByLabelText("Identifier type"), "OTHER_INSTITUTIONAL");
    const choice = within(dialog()).getByLabelText("Who may see it") as HTMLSelectElement;
    expect(choice.value).toBe("SENSITIVE");
    await userEvent.type(within(dialog()).getByLabelText("Identifier"), "REF-1");
    await userEvent.type(within(dialog()).getByLabelText("Issuing authority"), "Office");
    await userEvent.type(within(dialog()).getByLabelText("Reason for recording"), "First record");
    await userEvent.click(within(dialog()).getByRole("button", { name: "Record identifier" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/regulatory-identifiers", body: { sensitivity: "SENSITIVE" } }));
  });

  it("offers Trust requirement administration in the side navigation only with its permission", () => {
    const entry = (codes: string[]) =>
      buildTrusteeNav({ orgId: 1, permissions: codes, pathname: "/trusts/1/document-requirements" })
        .sideSections.flatMap((s) => s.items)
        .find((i) => i.label === "School Requirements");
    expect(entry(["document_requirement.manage"])).toMatchObject({ href: "/trusts/1/document-requirements", current: true });
    expect(entry(["trust_document.view"])).toBeUndefined();
  });
});

describe("navigation and School scope", () => {
  it("links each area at a stable address, only with its read permission", () => {
    expect(complianceLinks(1, 2, () => true).map((l) => l.href)).toEqual([
      "/trusts/1/schools/2/regulatory-profile",
      "/trusts/1/schools/2/affiliations",
      "/trusts/1/schools/2/documents",
      "/trusts/1/schools/2/requirements",
    ]);
    expect(complianceLinks(1, 2, (code) => code === "document.view").map((l) => l.label)).toEqual(["Compliance documents", "Required documents"]);
  });

  it("adds a School side section without marking School Profile as current", () => {
    const membership = { organization_id: 1, tenant_permissions: [], school_permissions: { "2": ["school.view", "document.view"] } };
    const nav = buildSchoolNav({ orgId: 1, membership: membership as never, pathname: "/trusts/1/schools/2/documents", schoolId: 2 });
    const section = nav.sideSections.find((s) => s.heading === "COMPLIANCE")!;
    expect(section.items.map((i) => [i.label, i.current])).toEqual([["Compliance Documents", true]]);
    expect(nav.topNav.find((i) => i.label === "School Profile")?.current).toBe(false);
  });

  it("keeps nothing from one School when the address changes to another", async () => {
    const view = mount(<SchoolDocuments />, ALL);
    await screen.findByRole("button", { name: "View Synthetic fire certificate" });
    documents = [];
    view.unmount();
    const before = reads.length;
    mount(<SchoolDocuments />, ALL, 18);
    expect(screen.queryByText("Synthetic fire certificate")).toBeNull();
    await screen.findByText("No documents");
    const after = reads.slice(before).filter((r) => r.includes("/documents"));
    expect(after.length).toBeGreaterThan(0);
    expect(after.every((r) => r.includes("/schools/18/documents"))).toBe(true);
  });
});
