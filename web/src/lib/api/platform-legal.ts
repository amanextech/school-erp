/**
 * Platform legal administration (docs/FOUNDATION-API-REFERENCE.md Part III; backend
 * app/api/legal.py platform_router). Field names follow the backend's OpenAPI schemas
 * AdminDocumentListOut / AdminVersionOut / AdminVersionDetailOut / DraftCreateIn / PublishIn.
 *
 * Reading the library needs PLATFORM_OWNER, PLATFORM_LEGAL_EDITOR or PLATFORM_LEGAL_PUBLISHER;
 * drafting and discarding need PLATFORM_OWNER or PLATFORM_LEGAL_EDITOR; publishing needs
 * PLATFORM_OWNER or PLATFORM_LEGAL_PUBLISHER (GROUP-B-LEGAL-AND-UX-001). The server enforces
 * all of it from the stored role assignments; the screens only decide what to offer.
 */

import { request } from "./client";

export const PLATFORM_OWNER = "PLATFORM_OWNER";
export const LEGAL_EDITOR = "PLATFORM_LEGAL_EDITOR";
export const LEGAL_PUBLISHER = "PLATFORM_LEGAL_PUBLISHER";

export type AdminVersionStatus = "DRAFT" | "PUBLISHED" | "DISCARDED";

export interface AdminLegalVersion {
  id: number;
  document_code: string;
  audience: string;
  version_label: string;
  language: string;
  title: string;
  content_sha256: string;
  material_change: boolean;
  status: AdminVersionStatus | string;
  effective_from: string | null;
  published_at: string | null;
  published_by_user_id: number | null;
  supersedes_version_id: number | null;
  created_by_user_id: number;
  created_at: string;
  row_version: number;
}

export interface AdminLegalDocument {
  document_code: string;
  audience: string;
  versions: AdminLegalVersion[];
}

export const listAdminLegalDocuments = () =>
  request<{ items: AdminLegalDocument[] }>("GET", "/platform/legal/documents");

/** One version with its full text, drafts included (GET /platform/legal/versions/{id}). */
export const getAdminLegalVersion = (versionId: number) =>
  request<AdminLegalVersion & { content: string }>("GET", `/platform/legal/versions/${versionId}`);

/** What a role set may do here; the server decides again on every request. */
export function legalAuthority(roles: readonly string[]) {
  const owner = roles.includes(PLATFORM_OWNER);
  return {
    owner,
    editor: owner || roles.includes(LEGAL_EDITOR),
    publisher: owner || roles.includes(LEGAL_PUBLISHER),
  };
}

export const createLegalDraft = (
  documentCode: string,
  body: {
    version_label: string;
    language: string;
    title: string;
    content: string;
    material_change: boolean;
  },
) =>
  request<AdminLegalVersion & { content: string }>(
    "POST",
    `/platform/legal/documents/${encodeURIComponent(documentCode)}/versions`,
    { body },
  );

export const publishLegalVersion = (
  versionId: number,
  body: { expected_row_version: number; effective_from: string | null },
) => request<AdminLegalVersion>("POST", `/platform/legal/versions/${versionId}/publish`, { body });

export const discardLegalDraft = (versionId: number, expected_row_version: number) =>
  request<AdminLegalVersion>("POST", `/platform/legal/versions/${versionId}/discard`, {
    body: { expected_row_version },
  });
