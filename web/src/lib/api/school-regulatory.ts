/**
 * School regulatory profile, identifiers, affiliations and recognitions (SCH-021, SCH-022).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md. Lifecycle, effective state and record versions
 * are decided by the server. A verification is the institution's own record.
 */

import { request } from "./client";

const base = (o: number, s: number) => `/organizations/${o}/schools/${s}`;

export interface RegulatoryProfile {
  id: number;
  school_id: number;
  establishment_year: number | null;
  establishment_date: string | null;
  establishment_precision: string;
  management_classification: string | null;
  school_classification: string | null;
  regulatory_authorities_json: string[] | null;
  declared_grade_coverage: string | null;
  verification_status: string;
  verified_at: string | null;
  verification_notes: string | null;
  change_reason: string;
  row_version: number;
}

export interface SchoolIdentifier {
  id: number;
  identifier_type: string;
  identifier_value: string;
  /** True when the server has hidden part of a sensitive value. */
  value_masked?: boolean;
  sensitivity?: string | null;
  issuing_authority: string;
  jurisdiction: string | null;
  verification_status: string;
  verified_at: string | null;
  verification_notes: string | null;
  effective_from: string;
  effective_to: string | null;
  status: string;
  effective_status: string | null;
  change_reason: string;
  row_version: number;
}

export interface RegulatoryOverview {
  profile: RegulatoryProfile | null;
  /** Levels of the active academic configuration; not a statement of recognition. */
  derived_academic_levels: string[];
  identifiers: SchoolIdentifier[];
}

export interface RegulatoryProfileInput {
  establishment_precision: string;
  establishment_year: number | null;
  establishment_date: string | null;
  management_classification: string | null;
  school_classification: string | null;
  regulatory_authorities: string[] | null;
  declared_grade_coverage: string | null;
  change_reason: string;
  expected_row_version: number | null;
}

export interface Verification {
  expected_row_version: number;
  verification_status: string;
  verification_notes?: string | null;
}

export interface Affiliation {
  id: number;
  school_id: number;
  record_kind: string;
  authority_name: string;
  affiliation_number: string;
  category: string | null;
  applicable_levels_json: string[] | null;
  effective_from: string;
  valid_until: string | null;
  renewal_due_on: string | null;
  conditions_text: string | null;
  supporting_doc_ref: string | null;
  verification_status: string;
  verified_at: string | null;
  status: string;
  effective_status: string | null;
  superseded_by_id: number | null;
  change_reason: string;
  row_version: number;
}

export interface AffiliationTerm {
  effective_from: string;
  valid_until: string | null;
  renewal_due_on: string | null;
  conditions_text: string | null;
  change_reason: string;
}

export interface AffiliationInput extends AffiliationTerm {
  record_kind: string;
  authority_name: string;
  affiliation_number: string;
  category: string | null;
  applicable_levels: string[] | null;
}

export const getRegulatoryProfile = (o: number, s: number) =>
  request<RegulatoryOverview>("GET", `${base(o, s)}/regulatory-profile`);

export const saveRegulatoryProfile = (o: number, s: number, body: RegulatoryProfileInput) =>
  request<RegulatoryProfile>("PUT", `${base(o, s)}/regulatory-profile`, { body });

export const verifyRegulatoryProfile = (o: number, s: number, body: Verification) =>
  request<RegulatoryProfile>("POST", `${base(o, s)}/regulatory-profile/verify`, { body });

export const listSchoolIdentifiers = (o: number, s: number, status?: string) =>
  request<{ items: SchoolIdentifier[] }>(
    "GET",
    `${base(o, s)}/regulatory-identifiers${status ? `?status=${encodeURIComponent(status)}` : ""}`,
  );

export const createSchoolIdentifier = (
  o: number,
  s: number,
  body: {
    identifier_type: string;
    identifier_value: string;
    sensitivity?: string;
    issuing_authority: string;
    jurisdiction: string | null;
    effective_from: string;
    effective_to: string | null;
    change_reason: string;
  },
) => request<SchoolIdentifier>("POST", `${base(o, s)}/regulatory-identifiers`, { body });

export const verifySchoolIdentifier = (o: number, s: number, id: number, body: Verification) =>
  request<SchoolIdentifier>("POST", `${base(o, s)}/regulatory-identifiers/${id}/verify`, { body });

export const retireSchoolIdentifier = (
  o: number,
  s: number,
  id: number,
  body: { expected_row_version: number; change_reason: string },
) => request<SchoolIdentifier>("POST", `${base(o, s)}/regulatory-identifiers/${id}/retire`, { body });

export const listAffiliations = (o: number, s: number) =>
  request<{ items: Affiliation[] }>("GET", `${base(o, s)}/affiliations`);

export const createAffiliation = (o: number, s: number, body: AffiliationInput) =>
  request<Affiliation>("POST", `${base(o, s)}/affiliations`, { body });

export const activateAffiliation = (o: number, s: number, id: number, body: { expected_row_version: number }) =>
  request<Affiliation>("POST", `${base(o, s)}/affiliations/${id}/activate`, { body });

export const renewAffiliation = (
  o: number,
  s: number,
  id: number,
  body: AffiliationTerm & { expected_row_version: number },
) => request<Affiliation>("POST", `${base(o, s)}/affiliations/${id}/renew`, { body });

export const verifyAffiliation = (o: number, s: number, id: number, body: { expected_row_version: number; verification_status: string }) =>
  request<Affiliation>("POST", `${base(o, s)}/affiliations/${id}/verify`, { body });

export const retireAffiliation = (o: number, s: number, id: number, body: { expected_row_version: number; change_reason: string }) =>
  request<Affiliation>("POST", `${base(o, s)}/affiliations/${id}/retire`, { body });
