/** Public legal document API calls (docs/FOUNDATION-API-REFERENCE.md Part III). */

import { request, type ApiResult } from "./client";

export interface LegalVersionSummary {
  id: number;
  document_code: string;
  version_label: string;
  language: string;
  title: string;
  content_sha256: string;
  material_change: boolean;
  effective_from: string;
  published_at: string;
  supersedes_version_id: number | null;
}

export interface LegalVersion extends LegalVersionSummary {
  content: string;
  content_format: "text/markdown";
}

export interface LegalDocumentSummary {
  document_code: string;
  current_versions: LegalVersionSummary[];
}

export interface LegalDocumentList {
  items: LegalDocumentSummary[];
}

export interface LegalVersionHistory {
  document_code: string;
  items: LegalVersionSummary[];
}

export const listPublicLegalDocuments = (): Promise<ApiResult<LegalDocumentList>> =>
  request<LegalDocumentList>("GET", "/legal/documents", { anonymousAllowed: true });

export const getPublicLegalDocument = (
  code: string,
  language = "en",
): Promise<ApiResult<LegalVersion>> =>
  request<LegalVersion>(
    "GET",
    `/legal/documents/${encodeURIComponent(code)}?language=${encodeURIComponent(language)}`,
    { anonymousAllowed: true },
  );

export const getPublicLegalDocumentVersions = (
  code: string,
): Promise<ApiResult<LegalVersionHistory>> =>
  request<LegalVersionHistory>(
    "GET",
    `/legal/documents/${encodeURIComponent(code)}/versions`,
    { anonymousAllowed: true },
  );

export const getPublicLegalVersion = (versionId: number): Promise<ApiResult<LegalVersion>> =>
  request<LegalVersion>("GET", `/legal/versions/${versionId}`, { anonymousAllowed: true });
