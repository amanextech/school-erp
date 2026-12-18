/**
 * Trust institutional document register (TRUST-017).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md ("Trust document register").
 * Metadata, files, versions, validity and security checks are decided by the server.
 * `trust_document.view`, `.manage` and `.download` are separate permissions; a file is
 * only ever fetched through the protected download route and held in memory.
 */

import { request, type ApiResult, type Page } from "./client";

const base = (organizationId: number) => `/organizations/${organizationId}/trust-documents`;
const qs = (params: Record<string, string | number | boolean | null | undefined>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "" && value !== false) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
};

export interface TrustDocument {
  id: number;
  organization_id: number;
  category: string;
  category_label: string | null;
  title: string;
  description: string | null;
  reference_number: string | null;
  issuing_authority: string | null;
  issue_date: string | null;
  effective_from: string | null;
  expiry_date: string | null;
  renewal_due_on: string | null;
  renewal_reminder_days: number | null;
  conditions_text: string | null;
  responsible_membership_id: number | null;
  retention_classification: string;
  status: string;
  /** Resolved by the server from the dates and the Trust-local day. */
  renewal_state: string;
  verification_status: string;
  has_file: boolean;
  current_version_id: number | null;
  current_version_number: number;
  row_version: number;
}

export interface DocumentVersion {
  id: number;
  document_id: number;
  version_number: number;
  display_filename: string;
  media_type: string;
  file_size_bytes: number;
  sha256_hex: string;
  scan_status: string;
  verification_status: string;
  verified_at: string | null;
  change_reason: string;
  uploaded_by_user_id: number | null;
  created_at: string;
}

export interface ValidityEntry {
  id: number;
  document_id: number;
  entry_no: number;
  entry_kind: string;
  reason: string;
  recorded_on: string;
  renewed_on: string | null;
  renewal_reference: string | null;
  previous_reference_number: string | null;
  new_reference_number: string | null;
  previous_issue_date: string | null;
  new_issue_date: string | null;
  previous_effective_from: string | null;
  new_effective_from: string | null;
  previous_expiry_date: string | null;
  new_expiry_date: string | null;
  previous_renewal_due_on: string | null;
  new_renewal_due_on: string | null;
  previous_version_id: number | null;
  new_version_id: number | null;
  created_at: string;
}

export interface DocumentLink {
  id: number;
  document_id: number;
  document_version_id: number | null;
  resource_kind: string;
  link_role: string;
  legal_profile_id: number | null;
  body_id: number | null;
  person_id: number | null;
  appointment_id: number | null;
  created_at: string;
}

export interface DocumentDetail {
  document: TrustDocument;
  versions: DocumentVersion[];
  links: DocumentLink[];
  history: ValidityEntry[];
}

export interface DocOptions {
  categories: string[];
  validity_states: string[];
  link_kinds: string[];
  link_roles: string[];
  allowed_media_types: string[];
  max_upload_bytes: number;
}

export interface DocFilters {
  category?: string;
  status?: string;
  validity?: string;
  attention?: boolean;
  q?: string;
  has_file?: boolean | "";
  limit?: number;
  offset?: number;
}

export interface DocInput {
  category: string;
  category_label?: string | null;
  title: string;
  description?: string | null;
  reference_number?: string | null;
  issuing_authority?: string | null;
  issue_date?: string | null;
  effective_from?: string | null;
  expiry_date?: string | null;
  renewal_due_on?: string | null;
  renewal_reminder_days?: number | null;
  conditions_text?: string | null;
}

export interface DocUpdate extends Partial<DocInput> {
  expected_row_version: number;
  change_reason?: string | null;
}

export interface RenewalInput {
  renewed_on: string;
  reason: string;
  expected_row_version: number;
  renewal_reference?: string;
  reference_number?: string;
  issue_date?: string;
  effective_from?: string;
  expiry_date?: string;
  renewal_due_on?: string;
  file?: File | null;
}

export type DownloadedFile = { blob: Blob; filename: string };

export const getDocOptions = (o: number) => request<DocOptions>("GET", `${base(o)}/options`);

export const listDocuments = (o: number, f: DocFilters = {}) =>
  request<Page<TrustDocument>>("GET", `${base(o)}${qs({ ...f, has_file: f.has_file === "" ? undefined : f.has_file === false ? "false" : f.has_file })}`);

export const getDocument = (o: number, id: number) =>
  request<DocumentDetail>("GET", `${base(o)}/${id}`);

export const createDocument = (o: number, body: DocInput) =>
  request<TrustDocument>("POST", base(o), { body });

export const updateDocument = (o: number, id: number, body: DocUpdate) =>
  request<TrustDocument>("PATCH", `${base(o)}/${id}`, { body });

export const retireDocument = (o: number, id: number, body: { expected_row_version: number; change_reason: string }) =>
  request<TrustDocument>("POST", `${base(o)}/${id}/retire`, { body });

export function uploadVersion(
  o: number,
  id: number,
  input: { file: File; change_reason: string; expected_row_version: number },
): Promise<ApiResult<DocumentDetail>> {
  const form = new FormData();
  form.set("file", input.file);
  form.set("change_reason", input.change_reason);
  form.set("expected_row_version", String(input.expected_row_version));
  return request<DocumentDetail>("POST", `${base(o)}/${id}/versions`, { body: form });
}

export function recordRenewal(o: number, id: number, input: RenewalInput): Promise<ApiResult<DocumentDetail>> {
  const form = new FormData();
  const { file, ...rest } = input;
  for (const [key, value] of Object.entries(rest)) {
    if (value !== undefined && value !== "") form.set(key, String(value));
  }
  if (file) form.set("file", file);
  return request<DocumentDetail>("POST", `${base(o)}/${id}/renewals`, { body: form });
}

export const linkDocument = (
  o: number,
  id: number,
  body: { resource_kind: string; target_id: number; link_role?: string; document_version_id?: number | null },
) => request<DocumentLink>("POST", `${base(o)}/${id}/links`, { body });

export const downloadDocument = (o: number, id: number, versionId?: number) =>
  request<DownloadedFile>("GET", `${base(o)}/${id}/download${qs({ version_id: versionId })}`, { as: "blob" });
