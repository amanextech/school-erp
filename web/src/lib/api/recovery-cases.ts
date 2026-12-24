/**
 * Administrator-assisted account recovery (AUTH-034): the institution and Platform views.
 * No call here returns a secret: the device that started the request keeps it.
 *
 * The server keeps the feature off until it is independently accepted. The screens are
 * built only when NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED=true, for disposable environments.
 */

import { request } from "./client";

export const assistedRecoveryEnabled = () =>
  process.env.NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED === "true";

export interface RecoveryCaseView {
  case_number: string;
  status: "REQUESTED" | "VERIFIED" | "APPROVED" | string;
  expires_at: string;
  organization_id: number;
  organization_name: string | null;
  membership_id: number;
  first_name: string | null;
  last_name: string | null;
  school_ids: number[];
  platform_approval_required: boolean;
  identity_method: string | null;
  evidence_reference: string | null;
}

export interface RecoveryCaseResult {
  case_number: string;
  status: string;
  expires_at: string;
}

export type IdentityMethod = "IN_PERSON_PHOTO_ID" | "EMPLOYMENT_RECORD";

const cases = (organizationId: number) => `/organizations/${organizationId}/recovery-cases`;
const one = (organizationId: number, caseNumber: string) =>
  `${cases(organizationId)}/${encodeURIComponent(caseNumber)}`;

export const listOrganizationRecoveryCases = (organizationId: number) =>
  request<{ items: RecoveryCaseView[] }>("GET", cases(organizationId));

export const getOrganizationRecoveryCase = (organizationId: number, caseNumber: string) =>
  request<RecoveryCaseView>("GET", one(organizationId, caseNumber));

export const verifyRecoveryIdentity = (
  organizationId: number,
  caseNumber: string,
  body: { membership_id: number; identity_method: IdentityMethod; evidence_reference: string },
) => request<RecoveryCaseResult>("POST", `${one(organizationId, caseNumber)}/verify`, { body });

export const approveRecoveryCase = (
  organizationId: number,
  caseNumber: string,
  membership_id: number,
) =>
  request<RecoveryCaseResult>("POST", `${one(organizationId, caseNumber)}/approve`, {
    body: { membership_id },
  });

export const cancelRecoveryCase = (organizationId: number, caseNumber: string) =>
  request<RecoveryCaseResult>("POST", `${one(organizationId, caseNumber)}/cancel`);

// --- Platform Owner and Security operators ------------------------------------
const platformCase = (caseNumber: string) =>
  `/platform/assisted-recovery-cases/${encodeURIComponent(caseNumber)}`;

export const listPlatformAssistedCases = () =>
  request<{ items: RecoveryCaseView[] }>("GET", "/platform/assisted-recovery-cases");

export const getPlatformAssistedCase = (caseNumber: string) =>
  request<RecoveryCaseView>("GET", platformCase(caseNumber));

/** The approve path differs from the other Platform assisted-recovery paths. */
export const approvePlatformAssistedCase = (caseNumber: string, membership_id: number) =>
  request<RecoveryCaseResult>(
    "POST",
    `/platform/recovery-cases/${encodeURIComponent(caseNumber)}/approve`,
    { body: { membership_id } },
  );

export const cancelPlatformAssistedCase = (caseNumber: string) =>
  request<RecoveryCaseResult>("POST", `${platformCase(caseNumber)}/cancel`);
