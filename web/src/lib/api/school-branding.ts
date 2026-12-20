/**
 * School branding profiles (SCH-030).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md ("School branding profiles"). Branding is presentation only:
 * the School's legal identity is never carried here. Which value applies today (the School's own or the
 * Trust's) is decided by the server's effective-branding answer (`getSchoolEffectiveBranding` in
 * ./trust-branding); nothing is resolved here.
 */

import { request } from "./client";

const base = (o: number, s: number) => `/organizations/${o}/schools/${s}/branding-profiles`;

export interface SchoolBrandingProfile {
  id: number;
  organization_id: number;
  scope_type: string;
  school_id: number | null;
  version_number: number;
  profile_name: string;
  allow_school_override: boolean;
  official_title_override: string | null;
  secondary_display_name: string | null;
  tagline: string | null;
  primary_color_hex: string | null;
  secondary_color_hex: string | null;
  accent_color_hex: string | null;
  logo_document_id: number | null;
  logo_version_id: number | null;
  header_text: string | null;
  footer_text: string | null;
  letterhead_json: Record<string, unknown> | null;
  contact_override_json: Record<string, unknown> | null;
  signatories_json: { name: string; designation: string; appointment_id?: number }[] | null;
  effective_from: string;
  effective_to: string | null;
  status: string;
  change_reason: string;
  row_version: number;
}

export interface SchoolBrandingInput {
  profile_name: string;
  official_title_override?: string | null;
  secondary_display_name?: string | null;
  tagline?: string | null;
  primary_color_hex?: string | null;
  secondary_color_hex?: string | null;
  accent_color_hex?: string | null;
  logo_document_id?: number | null;
  logo_version_id?: number | null;
  header_text?: string | null;
  footer_text?: string | null;
  letterhead_json?: Record<string, unknown> | null;
  contact_override_json?: Record<string, unknown> | null;
  signatories_json?: { name: string; designation: string; appointment_id?: number }[] | null;
  effective_from: string;
  effective_to?: string | null;
  change_reason: string;
}

export const listSchoolBrandingProfiles = (o: number, s: number) =>
  request<{ items: SchoolBrandingProfile[] }>("GET", base(o, s));

export const createSchoolBrandingProfile = (o: number, s: number, body: SchoolBrandingInput) =>
  request<SchoolBrandingProfile>("POST", base(o, s), { body });

export const activateSchoolBrandingProfile = (
  o: number,
  s: number,
  id: number,
  body: { expected_row_version: number; replace_active: boolean },
) => request<SchoolBrandingProfile>("POST", `${base(o, s)}/${id}/activate`, { body });

export const retireSchoolBrandingProfile = (o: number, s: number, id: number, body: { expected_row_version: number }) =>
  request<SchoolBrandingProfile>("POST", `${base(o, s)}/${id}/retire`, { body });
