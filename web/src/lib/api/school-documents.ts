/**
 * School institutional documents and their use as evidence (SCH-029, SCH-022).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md. `document.view`, `.manage`, `.verify` and
 * `.download` are separate permissions and the server decides each. The School routes
 * have no options endpoint, so the accepted categories, file types and size are repeated
 * here from the server, which still checks every upload.
 */

import { request, type ApiResult } from "./client";
import type { DownloadedFile } from "./trust-documents";

const base = (o: number, s: number) => `/organizations/${o}/schools/${s}`;

export const SCHOOL_DOCUMENT_CATEGORIES = [
  "RECOGNITION_CERTIFICATE",
  "AFFILIATION_EVIDENCE",
  "BUILDING_SAFETY",
  "FIRE_SAFETY",
  "SANITATION",
  "DRINKING_WATER",
  "APPOINTMENT_LETTER",
  "BRAND_LOGO",
  "COMPLIANCE_OTHER",
  "CUSTOM",
] as const;

export const SCHOOL_UPLOAD_RULES = {
  allowed_media_types: ["application/pdf", "image/png", "image/jpeg", "text/plain"],
  max_upload_bytes: 5 * 1024 * 1024,
};

export interface SchoolDocument {
  id: number;
  organization_id: number;
  school_id: number | null;
  category: string;
  title: string;
  issuing_authority: string | null;
  reference_number: string | null;
  issue_date: string | null;
  effective_from: string | null;
  expiry_date: string | null;
  renewal_due_on: string | null;
  renewal_reminder_days: number | null;
  responsible_membership_id: number | null;
  /** The officer's recorded name; never a contact detail. */
  responsible_officer_name?: string | null;
  retention_classification: string;
  current_version_id: number | null;
  current_version_number: number;
  verification_status: string;
  verified_at: string | null;
  verification_notes: string | null;
  conditions_text: string | null;
  status: string;
  row_version: number;
}

export interface SchoolDocumentVersion {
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
  created_at: string;
}

export interface SchoolDocumentItem {
  document: SchoolDocument;
  /** Worked out by the server from the dates and the School's own day. */
  renewal_state: string;
}

export interface SchoolDocumentDetail extends SchoolDocumentItem {
  versions: SchoolDocumentVersion[];
}

export interface DocumentEvidenceLink {
  id: number;
  document_title?: string | null;
  removed_by_name?: string | null;
  document_id: number;
  /** Null means whichever version is current. */
  document_version_id: number | null;
  affiliation_id: number | null;
  link_role: string;
  created_at: string;
  removed_at?: string | null;
  removal_reason?: string | null;
}

export interface SchoolDocumentCorrection {
  expected_row_version: number;
  change_reason: string;
  title?: string;
  category?: string;
  issuing_authority?: string | null;
  reference_number?: string | null;
  issue_date?: string | null;
  effective_from?: string | null;
  expiry_date?: string | null;
  renewal_due_on?: string | null;
  renewal_reminder_days?: number | null;
  responsible_membership_id?: number | null;
  retention_classification?: string;
  conditions_text?: string | null;
}

export interface SchoolDocumentInput {
  category: string;
  title: string;
  issuing_authority?: string;
  reference_number?: string;
  issue_date?: string;
  effective_from?: string;
  expiry_date?: string;
  renewal_due_on?: string;
  renewal_reminder_days?: string;
  responsible_membership_id?: string;
  conditions_text?: string;
  change_reason?: string;
  file: File;
}

const form = (input: Record<string, string | number | File | undefined>) => {
  const data = new FormData();
  for (const [key, value] of Object.entries(input)) {
    if (value !== undefined && value !== "") data.set(key, value instanceof File ? value : String(value));
  }
  return data;
};

export function listSchoolDocuments(o: number, s: number, filters: { category?: string; status?: string } = {}) {
  const query = new URLSearchParams();
  if (filters.category) query.set("category", filters.category);
  if (filters.status) query.set("status", filters.status);
  const text = query.toString();
  return request<{ items: SchoolDocumentItem[] }>("GET", `${base(o, s)}/documents${text ? `?${text}` : ""}`);
}

export const getSchoolDocument = (o: number, s: number, id: number) =>
  request<SchoolDocumentDetail>("GET", `${base(o, s)}/documents/${id}`);

export const createSchoolDocument = (o: number, s: number, input: SchoolDocumentInput) =>
  request<SchoolDocumentDetail>("POST", `${base(o, s)}/documents`, { body: form({ ...input }) });

export const uploadSchoolDocumentVersion = (
  o: number,
  s: number,
  id: number,
  input: { file: File; change_reason: string; expected_row_version: number; expiry_date?: string; renewal_due_on?: string },
) => request<SchoolDocumentDetail>("POST", `${base(o, s)}/documents/${id}/versions`, { body: form({ ...input }) });

export const verifySchoolDocument = (
  o: number,
  s: number,
  id: number,
  body: { expected_row_version: number; verification_status: string; verification_notes?: string | null },
) => request<SchoolDocument>("POST", `${base(o, s)}/documents/${id}/verify`, { body });

export const retireSchoolDocument = (
  o: number,
  s: number,
  id: number,
  body: { expected_row_version: number; change_reason: string },
) => request<SchoolDocument>("POST", `${base(o, s)}/documents/${id}/retire`, { body });

export const downloadSchoolDocument = (o: number, s: number, id: number, versionId?: number): Promise<ApiResult<DownloadedFile>> =>
  request<DownloadedFile>("GET", `${base(o, s)}/documents/${id}/download${versionId ? `?version_id=${versionId}` : ""}`, {
    as: "blob",
  });

export const updateSchoolDocument = (o: number, s: number, id: number, body: SchoolDocumentCorrection) =>
  request<SchoolDocumentDetail>("PATCH", `${base(o, s)}/documents/${id}`, { body });

export const listResponsibleOfficers = (o: number, s: number) =>
  request<{ items: { membership_id: number; display_name: string | null }[] }>(
    "GET",
    `${base(o, s)}/documents/responsible-officers`,
  );

export const listAffiliationDocuments = (o: number, s: number, affiliationId: number, includeRemoved = false) =>
  request<{ items: DocumentEvidenceLink[] }>(
    "GET",
    `${base(o, s)}/affiliations/${affiliationId}/documents${includeRemoved ? "?include_removed=true" : ""}`,
  );

export const removeAffiliationDocument = (o: number, s: number, affiliationId: number, linkId: number, body: { reason: string }) =>
  request<DocumentEvidenceLink>("POST", `${base(o, s)}/affiliations/${affiliationId}/documents/${linkId}/remove`, { body });

export const linkAffiliationDocument = (
  o: number,
  s: number,
  affiliationId: number,
  body: { document_id: number; document_version_id?: number | null; link_role?: string },
) => request<DocumentEvidenceLink>("POST", `${base(o, s)}/affiliations/${affiliationId}/documents`, { body });
