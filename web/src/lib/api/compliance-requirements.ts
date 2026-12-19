/**
 * Configurable compliance document requirements (SCH-029). `schoolId === null` addresses the
 * Trust's definitions, which apply to every School. Status is worked out by the server.
 */

import { request } from "./client";
import type { DocumentEvidenceLink } from "./school-documents";

const scope = (o: number, s: number | null) =>
  s === null ? `/organizations/${o}` : `/organizations/${o}/schools/${s}`;

export interface Requirement {
  id: number;
  school_id: number | null;
  requirement_code: string;
  name: string;
  description: string | null;
  category: string;
  designation: string;
  verification_required: boolean;
  effective_from: string;
  effective_to: string | null;
  status: string;
  supersedes_id: number | null;
  change_reason: string;
  row_version: number;
  /** DRAFT, SCHEDULED, IN_FORCE, ENDED or RETIRED on the School's (or Trust's) own day. */
  state: string | null;
}

export interface RequirementFields {
  name: string;
  description?: string;
  category: string;
  designation: string;
  verification_required: boolean;
  effective_from: string;
  effective_to?: string;
  change_reason: string;
}

export interface ComplianceEvidence {
  link_id: number;
  document_id: number;
  title: string;
  renewal_state: string;
  verification_status: string;
  expiry_date: string | null;
  state: string | null;
  ineligible_reason: string | null;
}

export interface ComplianceItem {
  requirement: Requirement;
  overrides_trust: boolean;
  state: string;
  evidence: ComplianceEvidence[];
}

export const listRequirements = (o: number, s: number | null) =>
  request<{ items: Requirement[] }>("GET", `${scope(o, s)}/document-requirements`);

export const createRequirement = (o: number, s: number | null, body: RequirementFields & { requirement_code: string }) =>
  request<Requirement>("POST", `${scope(o, s)}/document-requirements`, { body });

export const supersedeRequirement = (o: number, s: number | null, id: number, body: RequirementFields) =>
  request<Requirement>("POST", `${scope(o, s)}/document-requirements/${id}/supersede`, { body });

export const activateRequirement = (o: number, s: number | null, id: number, body: { expected_row_version: number }) =>
  request<Requirement>("POST", `${scope(o, s)}/document-requirements/${id}/activate`, { body });

export const retireRequirement = (
  o: number,
  s: number | null,
  id: number,
  body: { expected_row_version: number; change_reason: string },
) => request<Requirement>("POST", `${scope(o, s)}/document-requirements/${id}/retire`, { body });

export const getSchoolCompliance = (o: number, s: number) =>
  request<{ evaluated_on: string; items: ComplianceItem[] }>("GET", `${scope(o, s)}/document-compliance`);

export const listRequirementEvidence = (o: number, s: number, id: number) =>
  request<{ items: DocumentEvidenceLink[] }>("GET", `${scope(o, s)}/document-requirements/${id}/evidence`);

export const addRequirementEvidence = (o: number, s: number, id: number, body: { document_id: number }) =>
  request<DocumentEvidenceLink>("POST", `${scope(o, s)}/document-requirements/${id}/evidence`, { body });

export const removeRequirementEvidence = (o: number, s: number, linkId: number, body: { reason: string }) =>
  request<DocumentEvidenceLink>("POST", `${scope(o, s)}/document-requirement-evidence/${linkId}/remove`, { body });
