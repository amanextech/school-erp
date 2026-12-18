/**
 * Trust branding and official institutional identity (TRUST-019).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md ("Trust branding and official institutional identity").
 * Versions, effective dating, the logo's type/size/content checks and School fallback resolution are
 * all decided by the server; nothing is calculated here.
 */

import { request, type ApiResult } from "./client";

const base = (o: number) => `/organizations/${o}/trust-branding`;
const effective = (o: number, s: number) => `/organizations/${o}/schools/${s}/branding/effective`;
const qs = (params: Record<string, string | number | null | undefined>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
};

export type BrandingStatus = "DRAFT" | "ACTIVE" | "RETIRED";

export interface BrandingProfile {
  id: number;
  organization_id: number;
  version_number: number;
  display_name: string;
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
  /** Carries only the Trust's website (`{ website }`). */
  contact_override_json: Record<string, unknown> | null;
  effective_from: string;
  effective_to: string | null;
  status: BrandingStatus;
  change_reason: string;
  created_by_user_id: number | null;
  replaces_profile_id: number | null;
  created_at: string | null;
  updated_at: string | null;
  row_version: number;
}

export interface BrandingInput {
  display_name: string;
  secondary_display_name?: string | null;
  tagline?: string | null;
  primary_color_hex?: string | null;
  secondary_color_hex?: string | null;
  accent_color_hex?: string | null;
  logo_version_id?: number | null;
  website?: string | null;
  header_text?: string | null;
  footer_text?: string | null;
  effective_from: string;
  effective_to?: string | null;
  change_reason: string;
}

export interface BrandingUpdate extends Partial<BrandingInput> {
  expected_row_version: number;
}

export interface LogoVersion {
  document_id: number;
  version_id: number;
  version_number: number;
  media_type: string;
  file_size_bytes: number;
  scan_status: string;
  uploaded_at: string | null;
  change_reason: string | null;
  used_by_branding: boolean;
}

export interface TrustIdentity {
  as_of: string;
  branding_profile_id: number | null;
  branding_version_number: number | null;
  display_name: string;
  display_name_source: string;
  secondary_display_name: string | null;
  registered_name: string;
  registered_name_source: string;
  legal_profile_id: number | null;
  address_lines: string[];
  address_source: string;
  telephone: string | null;
  email: string | null;
  website: string | null;
  header_text: string | null;
  footer_text: string | null;
  letterhead: Record<string, unknown> | null;
  logo: { document_id: number; version_id: number; version_number: number; media_type: string } | null;
  primary_color_hex: string | null;
  secondary_color_hex: string | null;
  accent_color_hex: string | null;
  tagline: string | null;
}

export interface SchoolEffectiveBranding {
  as_of: string;
  school_profile_id: number | null;
  trust_profile_id: number | null;
  values: Record<string, unknown>;
  sources: Record<string, string>;
  identity: Record<string, unknown>;
}

export type LogoImage = { blob: Blob; filename: string };

export const listBranding = (o: number) => request<{ items: BrandingProfile[] }>("GET", base(o));

export const getBranding = (o: number, id: number) => request<BrandingProfile>("GET", `${base(o)}/${id}`);

export const createBranding = (o: number, body: BrandingInput) => request<BrandingProfile>("POST", base(o), { body });

export const updateBranding = (o: number, id: number, body: BrandingUpdate) =>
  request<BrandingProfile>("PATCH", `${base(o)}/${id}`, { body });

export const activateBranding = (o: number, id: number, body: { expected_row_version: number; replace_active: boolean }) =>
  request<BrandingProfile>("POST", `${base(o)}/${id}/activate`, { body });

export const retireBranding = (o: number, id: number, body: { expected_row_version: number }) =>
  request<BrandingProfile>("POST", `${base(o)}/${id}/retire`, { body });

export const getIdentity = (o: number, asOf?: string) =>
  request<TrustIdentity>("GET", `${base(o)}/identity${qs({ as_of: asOf })}`);

export const listLogoVersions = (o: number) => request<{ items: LogoVersion[] }>("GET", `${base(o)}/logo/versions`);

export function uploadLogo(o: number, input: { file: File; change_reason: string }): Promise<ApiResult<LogoVersion>> {
  const form = new FormData();
  form.set("file", input.file);
  form.set("change_reason", input.change_reason);
  return request<LogoVersion>("POST", `${base(o)}/logo`, { body: form });
}

/** The logo in effect today, or one chosen earlier version. */
export const downloadLogo = (o: number, versionId?: number) =>
  request<LogoImage>("GET", `${base(o)}/logo${qs({ version_id: versionId })}`, { as: "blob" });

export const getSchoolEffectiveBranding = (o: number, schoolId: number, asOf?: string) =>
  request<SchoolEffectiveBranding>("GET", `${effective(o, schoolId)}${qs({ as_of: asOf })}`);

export const downloadSchoolEffectiveLogo = (o: number, schoolId: number) =>
  request<LogoImage>("GET", `${effective(o, schoolId)}/logo`, { as: "blob" });
