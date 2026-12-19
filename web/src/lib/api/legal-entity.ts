/**
 * Trust legal entity and registration profile (TRUST-015). Mirrors
 * docs/FOUNDATION-API-REFERENCE.md Part VIII: append-only profile revisions and the
 * Trust-scope statutory identifiers. Validation, lifecycle and masking stay on the server.
 */

import { request } from "./client";

const base = (organizationId: number) => `/organizations/${organizationId}/legal-entity`;

export interface LegalProfile {
  id: number;
  organization_id: number;
  revision_no: number;
  status: "CURRENT" | "SUPERSEDED" | string;
  effective_from: string;
  effective_to: string | null;
  legal_name: string;
  entity_type: string;
  entity_type_other: string | null;
  registration_status: string;
  registration_state: string | null;
  registration_number: string | null;
  registration_date: string | null;
  registering_authority: string | null;
  jurisdiction: string | null;
  registration_valid_until: string | null;
  office_line1: string | null;
  office_line2: string | null;
  office_city: string | null;
  office_state: string | null;
  office_postal_code: string | null;
  office_country_code: string | null;
  amendment_kind: string;
  amendment_date: string | null;
  amendment_reference: string | null;
  change_reason: string;
  verification_status: string;
  verified_by_user_id: number | null;
  verified_at: string | null;
  verification_notes: string | null;
  created_at: string;
  row_version: number;
}

export interface LegalOverview {
  current: LegalProfile | null;
  revision_count: number;
  registration_state: string | null;
}

export interface EntityType {
  code: string;
  registration_expected: boolean;
  suggested_identifier_types: string[];
}

export interface LegalOptions {
  items: EntityType[];
  registration_statuses: string[];
  amendment_kinds: string[];
}

/** The content a revision may set. Fields left out carry over; `null` clears. */
export const CONTENT_FIELDS = [
  "legal_name",
  "entity_type",
  "entity_type_other",
  "registration_status",
  "registration_number",
  "registration_date",
  "registering_authority",
  "jurisdiction",
  "registration_valid_until",
  "office_line1",
  "office_line2",
  "office_city",
  "office_state",
  "office_postal_code",
  "office_country_code",
] as const;

export type ContentField = (typeof CONTENT_FIELDS)[number];

export type RevisionInput = {
  amendment_kind: string;
  effective_from: string;
  change_reason: string;
  expected_revision_no?: number;
  amendment_date?: string | null;
  amendment_reference?: string | null;
} & Partial<Record<ContentField, string | null>>;

export interface Identifier {
  id: number;
  organization_id: number;
  identifier_type: string;
  identifier_value: string;
  value_masked: boolean;
  sensitivity?: string | null;
  issuing_authority: string;
  jurisdiction: string | null;
  verification_status: string;
  verified_by_user_id: number | null;
  verified_at: string | null;
  verification_notes: string | null;
  effective_from: string;
  effective_to: string | null;
  status: string;
  effective_status: string | null;
  change_reason: string;
  row_version: number;
}

export interface IdentifierInput {
  identifier_type: string;
  identifier_value: string;
  sensitivity?: string;
  issuing_authority: string;
  jurisdiction?: string | null;
  effective_from: string;
  effective_to?: string | null;
  change_reason: string;
}

export const getLegalOverview = (organizationId: number) =>
  request<LegalOverview>("GET", base(organizationId));

export const getLegalOptions = (organizationId: number) =>
  request<LegalOptions>("GET", `${base(organizationId)}/entity-types`);

export const listLegalRevisions = (organizationId: number) =>
  request<{ items: LegalProfile[] }>("GET", `${base(organizationId)}/revisions`);

export const recordLegalRevision = (organizationId: number, body: RevisionInput) =>
  request<LegalProfile>("POST", `${base(organizationId)}/revisions`, { body });

export const verifyLegalProfile = (
  organizationId: number,
  body: { expected_row_version: number; verification_status: string; verification_notes?: string | null },
) => request<LegalProfile>("POST", `${base(organizationId)}/verify`, { body });

export const listIdentifiers = (organizationId: number) =>
  request<{ items: Identifier[] }>("GET", `${base(organizationId)}/identifiers`);

export const createIdentifier = (organizationId: number, body: IdentifierInput) =>
  request<Identifier>("POST", `${base(organizationId)}/identifiers`, { body });

export const verifyIdentifier = (
  organizationId: number,
  identifierId: number,
  body: { expected_row_version: number; verification_status: string; verification_notes?: string | null },
) => request<Identifier>("POST", `${base(organizationId)}/identifiers/${identifierId}/verify`, { body });

export const retireIdentifier = (
  organizationId: number,
  identifierId: number,
  body: { expected_row_version: number; change_reason: string },
) => request<Identifier>("POST", `${base(organizationId)}/identifiers/${identifierId}/retire`, { body });
