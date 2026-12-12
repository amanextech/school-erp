/**
 * Legal document, registration-requirement, consent and privacy-request API calls
 * (docs/FOUNDATION-API-REFERENCE.md Part III).
 */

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

export type LegalAcceptanceAction = "ACKNOWLEDGED" | "ACCEPTED";

export interface LegalAcceptanceIn {
  document_version_id: number;
  action: LegalAcceptanceAction;
}

export interface RegistrationRequirement {
  document_code: string;
  action: LegalAcceptanceAction;
  version: LegalVersionSummary | null;
}

export type LegalActivationState =
  | "BACKEND_CAPABILITY_AVAILABLE"
  | "FRONTEND_INTEGRATION_PENDING"
  | "LEGAL_PUBLICATION_PENDING"
  | "ENFORCEMENT_ENABLED";

export interface RegistrationRequirements {
  activation_state: LegalActivationState;
  enforced: boolean;
  publication_complete: boolean;
  frontend_integrated: boolean;
  requirements: RegistrationRequirement[];
}

export interface ProcessingPurpose {
  purpose_code: string;
  description: string;
  data_categories: string[];
  processing_context: string;
  legal_basis: string;
  legal_basis_note: string | null;
  notice_document_code: string;
  consent_required: boolean;
  optional: boolean;
}

export interface ProcessingPurposeList {
  items: ProcessingPurpose[];
}

export interface LegalStatusDocument {
  document_code: string;
  action: LegalAcceptanceAction;
  current_version: LegalVersionSummary | null;
  confirmed_current: boolean;
  last_confirmed_version_id: number | null;
  last_confirmed_at: string | null;
  action_required: boolean;
  reason: "NOT_YET_CONFIRMED" | "MATERIAL_CHANGE" | null;
}

export interface LegalStatus {
  enforced: boolean;
  action_required: boolean;
  documents: LegalStatusDocument[];
}

export interface LegalAcceptanceRecord {
  document_version_id: number;
  action: string;
  context: string;
  occurred_at: string;
}

export interface ConsentStatus {
  purpose_code: string;
  description: string;
  optional: boolean;
  status: "GRANTED" | "WITHDRAWN" | "NOT_GIVEN";
  notice_version_id: number | null;
  changed_at: string | null;
  current_notice_version_id: number | null;
  notice_updated: boolean;
}

export interface ConsentHistoryItem {
  purpose_code: string;
  event_type: "GRANTED" | "WITHDRAWN";
  notice_version_id: number;
  context: string;
  occurred_at: string;
}

export type PrivacyRequestCategory =
  | "ACCESS"
  | "CORRECTION"
  | "COMPLETION_UPDATE"
  | "ERASURE"
  | "CONSENT"
  | "GRIEVANCE"
  | "NOMINATION";

export type PrivacyRequestStatus =
  | "SUBMITTED"
  | "IN_REVIEW"
  | "AWAITING_REQUESTER"
  | "RESOLVED"
  | "REJECTED"
  | "WITHDRAWN";

export type PrivacyProcessingContext = "PLATFORM_ACCOUNT" | "INSTITUTIONAL";

export interface PrivacyRequestSummary {
  id: number;
  reference: string;
  category: PrivacyRequestCategory;
  processing_context: PrivacyProcessingContext;
  organization_id: number | null;
  status: PrivacyRequestStatus;
  created_at: string;
  closed_at: string | null;
  row_version: number;
}

export interface PrivacyRequestEvent {
  actor_type: "REQUESTER" | "TENANT_USER" | "PLATFORM_OPERATOR";
  from_status: PrivacyRequestStatus | null;
  to_status: PrivacyRequestStatus;
  note: string | null;
  occurred_at: string;
}

export interface PrivacyRequestDetail extends PrivacyRequestSummary {
  details: string;
  history: PrivacyRequestEvent[];
}

export interface PrivacyRequestHandlerDetail extends PrivacyRequestDetail {
  requester: {
    user_id: number;
    first_name: string | NoneOrString;
    last_name: string | NoneOrString;
    login_email: string | NoneOrString;
  };
}

type NoneOrString = string | null;

export interface PrivacyRequestList {
  items: PrivacyRequestSummary[];
  total: number;
  limit: number;
  offset: number;
}

// --- Public legal endpoints --------------------------------------------------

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

export const getRegistrationRequirements = (
  language = "en",
): Promise<ApiResult<RegistrationRequirements>> =>
  request<RegistrationRequirements>(
    "GET",
    `/legal/registration-requirements?language=${encodeURIComponent(language)}`,
    { anonymousAllowed: true },
  );

export const listProcessingPurposes = (): Promise<ApiResult<ProcessingPurposeList>> =>
  request<ProcessingPurposeList>("GET", "/legal/purposes", { anonymousAllowed: true });

// --- Signed-in account legal & privacy endpoints -----------------------------

export const getAccountLegalStatus = (language = "en"): Promise<ApiResult<LegalStatus>> =>
  request<LegalStatus>("GET", `/account/legal-status?language=${encodeURIComponent(language)}`);

export const confirmAccountLegalAcceptances = (acceptances: LegalAcceptanceIn[]) =>
  request<{ recorded: LegalAcceptanceRecord[] }>("POST", "/account/legal-acceptances", {
    body: { acceptances },
  });

export const listAccountConsents = () =>
  request<{ items: ConsentStatus[] }>("GET", "/account/consents");

export const listAccountConsentHistory = () =>
  request<{ items: ConsentHistoryItem[] }>("GET", "/account/consents/history");

export const grantAccountConsent = (purpose_code: string, notice_version_id: number) =>
  request<ConsentStatus>("POST", "/account/consents", {
    body: { purpose_code, notice_version_id },
  });

export const withdrawAccountConsent = (purpose_code: string) =>
  request<ConsentStatus>(
    "POST",
    `/account/consents/${encodeURIComponent(purpose_code)}/withdraw`,
  );

export const submitAccountPrivacyRequest = (body: {
  category: PrivacyRequestCategory;
  processing_context: PrivacyProcessingContext;
  organization_id?: number | null;
  details: string;
  request_key?: string | null;
}) => request<PrivacyRequestSummary>("POST", "/account/privacy-requests", { body });

export const listAccountPrivacyRequests = () =>
  request<PrivacyRequestList>("GET", "/account/privacy-requests");

export const getAccountPrivacyRequest = (requestId: number) =>
  request<PrivacyRequestDetail>("GET", `/account/privacy-requests/${requestId}`);

export const withdrawAccountPrivacyRequest = (requestId: number, expected_row_version: number) =>
  request<PrivacyRequestSummary>("POST", `/account/privacy-requests/${requestId}/withdraw`, {
    body: { expected_row_version },
  });

export const replyToAccountPrivacyRequest = (
  requestId: number,
  note: string,
  expected_row_version: number,
) =>
  request<PrivacyRequestSummary>("POST", `/account/privacy-requests/${requestId}/reply`, {
    body: { note, expected_row_version },
  });

// --- Organization privacy-request handler endpoints --------------------------

export const listOrganizationPrivacyRequests = (
  organizationId: number,
  options: { status?: string; limit?: number; offset?: number } = {},
) => {
  const params = new URLSearchParams();
  if (options.status) params.set("status", options.status);
  if (options.limit !== undefined) params.set("limit", String(options.limit));
  if (options.offset !== undefined) params.set("offset", String(options.offset));
  const query = params.toString();
  return request<PrivacyRequestList>(
    "GET",
    `/organizations/${organizationId}/privacy-requests${query ? `?${query}` : ""}`,
  );
};

export const getOrganizationPrivacyRequest = (organizationId: number, requestId: number) =>
  request<PrivacyRequestHandlerDetail>(
    "GET",
    `/organizations/${organizationId}/privacy-requests/${requestId}`,
  );

export const transitionOrganizationPrivacyRequest = (
  organizationId: number,
  requestId: number,
  body: {
    to_status: "IN_REVIEW" | "AWAITING_REQUESTER" | "RESOLVED" | "REJECTED";
    note?: string | null;
    expected_row_version: number;
  },
) =>
  request<PrivacyRequestSummary>(
    "POST",
    `/organizations/${organizationId}/privacy-requests/${requestId}/transition`,
    { body },
  );
