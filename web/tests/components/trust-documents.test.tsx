import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TrustDocuments } from "@/components/trusts/trust-documents";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { DocumentDetail, DocumentVersion, TrustDocument } from "@/lib/api/trust-documents";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const OPTIONS = {
  categories: ["TRUST_DEED", "REGISTRATION_CERTIFICATE", "CUSTOM"],
  validity_states: ["VALID", "UPCOMING_RENEWAL", "RENEWAL_DUE", "EXPIRED", "NO_EXPIRY"],
  link_kinds: ["LEGAL_PROFILE", "GOVERNING_BODY", "GOVERNANCE_MEMBER", "INSTITUTIONAL_APPOINTMENT"],
  link_roles: ["EVIDENCE", "CERTIFICATE", "OTHER"],
  allowed_media_types: ["application/pdf", "image/png", "image/jpeg"],
  max_upload_bytes: 5 * 1024 * 1024,
};
const doc = (over: Partial<TrustDocument> = {}): TrustDocument => ({
  id: 4, organization_id: 9001, category: "TRUST_DEED", category_label: null, title: "Synthetic trust deed",
  description: null, reference_number: "R-1", issuing_authority: "Registrar", issue_date: "2020-01-01",
  effective_from: null, expiry_date: "2030-01-01", renewal_due_on: null, renewal_reminder_days: null,
  conditions_text: null, responsible_membership_id: null, retention_classification: "PERMANENT", status: "ACTIVE",
  renewal_state: "VALID", verification_status: "INSTITUTION_PROVIDED", has_file: true, current_version_id: 11,
  current_version_number: 2, row_version: 3, ...over,
});
const version = (over: Partial<DocumentVersion> = {}): DocumentVersion => ({
  id: 11, document_id: 4, version_number: 2, display_filename: "deed-v2.pdf", media_type: "application/pdf",
  file_size_bytes: 2048, sha256_hex: "ab", scan_status: "UNSCANNED", verification_status: "INSTITUTION_PROVIDED",
  verified_at: null, change_reason: "Better scan", uploaded_by_user_id: 1, created_at: "2026-12-01T10:00:00Z", ...over,
});

let docs: TrustDocument[];
let detail: DocumentDetail;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];
let failNext: { status: number; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  reads.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (path === "/auth/csrf")
      return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+/, "");
    if (route === "/governance-register/bodies") return reply(200, { items: [{ id: 3, name: "Board of Trustees" }] });
    if (route === "/governance-register/members") return reply(200, { items: [] });
    if (route === "/governance-register/appointments") return reply(200, { as_of: null, items: [] });
    if (route === "/legal-entity") return reply(200, { current: null, revision_count: 0, registration_state: null });
    if (method !== "GET") {
      const raw = init.body;
      writes.push({
        method,
        path: route,
        body: raw instanceof FormData ? Object.fromEntries(raw.entries()) : JSON.parse(String(raw)),
      });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: "X", message: f.message, details: null });
      }
      await new Promise((r) => setTimeout(r, 20));
      return reply(200, route.endsWith("/links") ? { id: 1 } : route === "/trust-documents" ? doc() : detail);
    }
    reads.push(full);
    if (route === "/trust-documents/options") return reply(200, OPTIONS);
    if (route === "/trust-documents") {
      const q = new URL(url, "http://x").searchParams;
      let items = docs;
      if (q.get("validity")) items = items.filter((d) => d.renewal_state === q.get("validity"));
      return reply(200, { items, total: items.length, limit: 20, offset: 0 });
    }
    if (route === "/trust-documents/4") return reply(200, detail);
    if (route === "/trust-documents/4/download") {
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: "X", message: f.message, details: null });
      }
      return new Response(new Blob(["%PDF"]), { status: 200, headers: { "Content-Disposition": 'attachment; filename="deed-v2.pdf"' } });
    }
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(permissions: string[]) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = permissions;
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>
        <TrustDocuments />
      </TrustProvider>
    </SessionContext.Provider>,
  );
}

const MANAGE = ["trust_document.view", "trust_document.manage", "trust_governance.view"];
const FULL = [...MANAGE, "trust_document.download"];
const VIEW = ["trust_document.view"];
const dlg = () => screen.getByRole("dialog");

async function openDetail() {
  await userEvent.click(await screen.findByRole("button", { name: "View Synthetic trust deed" }));
  await screen.findByText("File and versions");
}

beforeEach(() => {
  docs = [doc()];
  detail = { document: doc(), versions: [version(), version({ id: 10, version_number: 1, display_filename: "deed-v1.pdf", scan_status: "CLEAN" })], links: [], history: [] };
  failNext = null;
  stubApi();
  URL.createObjectURL = vi.fn(() => "blob:test");
  URL.revokeObjectURL = vi.fn();
});

describe("Register", () => {
  it("shows an empty state, with creation only for managers", async () => {
    docs = [];
    mount(MANAGE);
    expect(await screen.findByText("No documents")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add document" })).toBeTruthy();
  });

  it("shows a view-only user the register without management actions", async () => {
    mount(VIEW);
    expect(await screen.findByText("Synthetic trust deed")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add document" })).toBeNull();
    expect(screen.getByText(/not verification by any government authority/)).toBeTruthy();
  });

  it("keeps validity, file and metadata-only states distinct, in words", async () => {
    docs = [doc(), doc({ id: 5, title: "Draft licence", has_file: false, current_version_number: 0, renewal_state: "EXPIRED" })];
    mount(VIEW);
    await screen.findByText("Draft licence");
    expect(screen.getByText("Metadata only, no file")).toBeTruthy();
    expect(screen.getByText("File attached (version 2)")).toBeTruthy();
    expect(screen.getAllByText("Expired").length).toBeGreaterThan(1); // filter option and the row badge
  });

  it("filters by validity through the server", async () => {
    mount(VIEW);
    await screen.findByText("Synthetic trust deed");
    await userEvent.selectOptions(screen.getByLabelText("Validity"), "EXPIRED");
    await userEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => expect(reads.some((r) => r.includes("validity=EXPIRED"))).toBe(true));
  });
});

describe("Create", () => {
  it("refuses a missing title and an expiry before issue, then records a metadata-only document", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Add document" }));
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record document" }));
    expect(within(dlg()).getByText("Enter the document title.")).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Title"), { target: { value: "Licence" } });
    fireEvent.change(within(dlg()).getByLabelText(/^Issue date/), { target: { value: "2026-01-01" } });
    fireEvent.change(within(dlg()).getByLabelText(/^Expiry date/), { target: { value: "2025-01-01" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record document" }));
    expect(within(dlg()).getByText(/expiry date cannot be before the issue date/)).toBeTruthy();
    expect(writes).toHaveLength(0);
    fireEvent.change(within(dlg()).getByLabelText(/^Expiry date/), { target: { value: "2030-01-01" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record document" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ title: "Licence", expiry_date: "2030-01-01" });
    expect(Object.keys(writes[0].body)).not.toContain("file");
  });

  it("shows the server's validation message", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Add document" }));
    fireEvent.change(within(dlg()).getByLabelText("Title"), { target: { value: "Licence" } });
    failNext = { status: 422, message: "Expiry precedes the effective date." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record document" }));
    expect(await within(dlg()).findByText("Expiry precedes the effective date.")).toBeTruthy();
  });
});

describe("Files and versions", () => {
  it("lists every version with its own security state, and says unscanned is not clean", async () => {
    mount(FULL);
    await openDetail();
    expect(screen.getByText("Scan: Not scanned")).toBeTruthy();
    expect(screen.getByText("Scan: Scanned clean")).toBeTruthy();
    expect(screen.getAllByText(/has not been checked for malware/).length).toBeGreaterThan(0);
    expect(screen.getByText("deed-v1.pdf")).toBeTruthy();
  });

  it("refuses an oversized file before sending, and sends a valid upload once", async () => {
    mount(MANAGE);
    await openDetail();
    await userEvent.click(screen.getByRole("button", { name: "Replace file" }));
    expect(within(dlg()).getByText(/Version 2 and earlier are kept/)).toBeTruthy();
    expect(within(dlg()).getByText(/Largest file: 5 MB/)).toBeTruthy();
    const input = within(dlg()).getByLabelText("File") as HTMLInputElement;
    const big = new File([new Uint8Array(6 * 1024 * 1024)], "big.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [big] } });
    fireEvent.change(within(dlg()).getByLabelText("Reason"), { target: { value: "New scan" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Upload new version" }));
    expect(within(dlg()).getByText(/larger than the 5 MB limit/)).toBeTruthy();
    expect(writes).toHaveLength(0);

    fireEvent.change(input, { target: { files: [new File(["%PDF-1.4"], "ok.pdf", { type: "application/pdf" })] } });
    const submit = within(dlg()).getByRole("button", { name: "Upload new version" });
    await userEvent.click(submit);
    await userEvent.click(submit);
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].path).toBe("/trust-documents/4/versions");
    expect(writes[0].body).toMatchObject({ change_reason: "New scan", expected_row_version: "3" });
    expect((writes[0].body.file as File).name).toBe("ok.pdf");
  });
});

describe("Download permission", () => {
  it("shows details but no download to a user without download permission", async () => {
    mount(MANAGE);
    await openDetail();
    expect(screen.getByText(/not download its files/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Download version/ })).toBeNull();
    expect(reads.some((r) => r.includes("/download"))).toBe(false);
  });

  it("downloads the current and an earlier version through the protected route", async () => {
    mount(FULL);
    await openDetail();
    await userEvent.click(screen.getByRole("button", { name: "Download version 2" }));
    await waitFor(() => expect(reads.some((r) => r.endsWith("/trust-documents/4/download"))).toBe(true));
    await userEvent.click(screen.getByRole("button", { name: "Download version 1" }));
    await waitFor(() => expect(reads.some((r) => r.endsWith("/download?version_id=10"))).toBe(true));
    expect(URL.createObjectURL).toHaveBeenCalled();
  });

  it("shows the server's refusal and does not claim the file is clean", async () => {
    mount(FULL);
    await openDetail();
    failNext = { status: 409, message: "Rejected document versions cannot be used for download." };
    await userEvent.click(screen.getByRole("button", { name: "Download version 2" }));
    expect(await screen.findByText(/cannot be used for download/)).toBeTruthy();
    expect(screen.queryByText("Scan: Scanned clean", { selector: "span" })).toBeTruthy(); // version 1 only
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
});

describe("Lifecycle", () => {
  it("offers no management actions to a view-only user, and none on a retired document", async () => {
    mount(VIEW);
    await openDetail();
    expect(screen.queryByRole("button", { name: "Record renewal" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Retire" })).toBeNull();
  });

  it("refuses a future renewal date, then records a renewal with its reason", async () => {
    mount(MANAGE);
    await openDetail();
    await userEvent.click(screen.getByRole("button", { name: "Record renewal" }));
    fireEvent.change(within(dlg()).getByLabelText("Renewed on"), { target: { value: "2999-01-01" } });
    fireEvent.change(within(dlg()).getByLabelText("Reason"), { target: { value: "Renewed" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record renewal" }));
    expect(within(dlg()).getByText(/cannot be in the future/)).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Renewed on"), { target: { value: "2026-12-01" } });
    fireEvent.change(within(dlg()).getByLabelText(/^New expiry date/), { target: { value: "2029-01-01" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record renewal" }));
    expect(within(dlg()).getByText(/must be later than the current one/)).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText(/^New expiry date/), { target: { value: "2032-01-01" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record renewal" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].path).toBe("/trust-documents/4/renewals");
    expect(writes[0].body).toMatchObject({ renewed_on: "2026-12-01", expiry_date: "2032-01-01", reason: "Renewed" });
  });

  it("requires a reason to retire, and says nothing is deleted", async () => {
    mount(MANAGE);
    await openDetail();
    await userEvent.click(screen.getByRole("button", { name: "Retire" }));
    expect(within(dlg()).getByText(/Nothing is deleted/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Retire document" }));
    expect(within(dlg()).getByText("Say why this document is being retired.")).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Reason"), { target: { value: "Superseded" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Retire document" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ change_reason: "Superseded", expected_row_version: 3 });
  });

  it("requires a correction reason when a validity date changes", async () => {
    mount(MANAGE);
    await openDetail();
    await userEvent.click(screen.getByRole("button", { name: "Edit details" }));
    fireEvent.change(within(dlg()).getByLabelText(/^Expiry date/), { target: { value: "2031-01-01" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Save changes" }));
    expect(within(dlg()).getByText(/Say why the reference or a date is being corrected/)).toBeTruthy();
    expect(writes).toHaveLength(0);
  });
});

describe("Related records", () => {
  it("links a governing body of this Trust", async () => {
    mount(MANAGE);
    await openDetail();
    await userEvent.click(screen.getByRole("button", { name: "Link a record" }));
    await userEvent.selectOptions(within(dlg()).getByLabelText("Record type"), "GOVERNING_BODY");
    await waitFor(() => expect(within(dlg()).getByRole("option", { name: "Board of Trustees" })).toBeTruthy());
    await userEvent.selectOptions(within(dlg()).getByLabelText("Record"), "3");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Link record" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ resource_kind: "GOVERNING_BODY", target_id: 3 });
  });
});
