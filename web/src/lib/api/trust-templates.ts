/**
 * Trust-wide master templates and School adoption (TRUST-018).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md ("Trust templates and adoption").
 * Validation, lifecycle, immutability of published versions and adoption conflicts are all
 * decided by the server. Everything in a template is addressed by business code.
 */

import { request, type Page } from "./client";

const base = (o: number) => `/organizations/${o}/trust-templates`;
const school = (o: number, s: number) => `/organizations/${o}/schools/${s}/trust-templates`;
const qs = (params: Record<string, string | number | boolean | null | undefined>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "" && value !== false) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
};

export type Row = Record<string, unknown>;
export type Structure = Record<string, Row[]>;

export interface Template {
  id: number;
  organization_id: number | null;
  template_code: string;
  name: string;
  description: string | null;
  board_id: number | null;
  status: string;
  has_draft: boolean;
  latest_version_number: number | null;
  latest_published_version_id: number | null;
  latest_published_version_number: number | null;
  retired_at: string | null;
  created_by_user_id: number | null;
  row_version: number;
}

export interface VersionSummary {
  id: number;
  version_number: number;
  version_label: string;
  lifecycle: string;
  origin_kind: string;
  origin_version_id: number | null;
  change_note: string | null;
  published_at: string | null;
  published_by_user_id: number | null;
  created_by_user_id: number | null;
  row_version: number;
}

export interface TemplateDetail {
  template: Template;
  versions: VersionSummary[];
  validation_errors: string[];
  /** Present for a School snapshot: what the snapshot left out. */
  excluded?: Record<string, number> | null;
}

export interface VersionDetail extends VersionSummary {
  structure: Structure;
  validation_errors: string[];
  disclaimer: string;
}

export interface ProductTemplate {
  template_id: number;
  template_code: string;
  name: string;
  board_id: number | null;
  version_id: number | null;
  version_number: number | null;
}

export interface PublishedTemplate {
  template_id: number;
  template_code: string;
  name: string;
  description: string | null;
  version_id: number | null;
  version_number: number | null;
  version_label: string | null;
}

export interface Adoption {
  school_id: number;
  template_id: number;
  template_code: string;
  template_name: string;
  template_origin: string;
  template_version_id: number;
  template_version_number: number;
  config_id: number;
  config_code: string;
  config_status: string;
  config_version_number: number;
  outcome: string;
  adopted_at: string;
  adopted_by_user_id: number | null;
}

export interface AdoptionInput {
  template_version_id: number;
  config_code: string;
  name?: string;
  effective_from: string;
  effective_to?: string | null;
  activate?: boolean;
}

export interface Conflict {
  kind: string;
  code: string;
  reason: string;
}

export interface AdoptionPlan {
  template_id: number;
  template_code: string;
  template_name: string;
  template_version_id: number;
  template_version_number: number;
  origin: string;
  can_adopt: boolean;
  next_config_version: number | null;
  will_create: Record<string, number>;
  will_reuse: Record<string, number>;
  conflicts: Conflict[];
  validation_errors: string[];
}

export interface AdoptionResult {
  config_id: number;
  config_code: string;
  version_number: number;
  status: string;
  source_template_version_id: number | null;
  created: Record<string, number>;
  reused: Record<string, number>;
}

export interface TemplateFilters {
  status?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export const listProductTemplates = (o: number) =>
  request<{ items: ProductTemplate[] }>("GET", `${base(o)}/product-templates`);

export const listTemplates = (o: number, f: TemplateFilters = {}) =>
  request<Page<Template>>("GET", `${base(o)}${qs({ ...f })}`);

export const createTemplate = (
  o: number,
  body: {
    template_code: string;
    name: string;
    description?: string | null;
    source_kind: "BLANK" | "PRODUCT_COPY" | "SCHOOL_SNAPSHOT";
    product_version_id?: number | null;
    school_id?: number | null;
    config_id?: number | null;
    structure?: Structure | null;
    version_label?: string | null;
    change_note?: string | null;
  },
) => request<TemplateDetail>("POST", base(o), { body });

export const getTemplate = (o: number, id: number) => request<TemplateDetail>("GET", `${base(o)}/${id}`);

export const updateTemplate = (
  o: number,
  id: number,
  body: { expected_row_version: number; name?: string | null; description?: string | null },
) => request<Template>("PATCH", `${base(o)}/${id}`, { body });

export const retireTemplate = (o: number, id: number, body: { expected_row_version: number; reason: string }) =>
  request<Template>("POST", `${base(o)}/${id}/retire`, { body });

export const newDraftVersion = (
  o: number,
  id: number,
  body: { from_version_id: number; version_label?: string | null; change_note?: string | null },
) => request<VersionDetail>("POST", `${base(o)}/${id}/versions`, { body });

export const getVersion = (o: number, id: number, versionId: number) =>
  request<VersionDetail>("GET", `${base(o)}/${id}/versions/${versionId}`);

export const updateDraft = (
  o: number,
  id: number,
  versionId: number,
  body: { expected_row_version: number; structure?: Structure | null; version_label?: string | null; change_note?: string | null },
) => request<VersionDetail>("PATCH", `${base(o)}/${id}/versions/${versionId}`, { body });

export const publishVersion = (o: number, id: number, versionId: number, expectedRowVersion: number) =>
  request<VersionDetail>("POST", `${base(o)}/${id}/versions/${versionId}/publish`, {
    body: { expected_row_version: expectedRowVersion },
  });

export const listTrustAdoptions = (
  o: number,
  f: { school_id?: number; template_id?: number; limit?: number; offset?: number } = {},
) => request<Page<Adoption>>("GET", `${base(o)}/adoptions${qs(f)}`);

// School workspace: published templates only, and adoption into that School.
export const listPublishedForSchool = (o: number, s: number, f: { limit?: number; offset?: number } = {}) =>
  request<Page<PublishedTemplate>>("GET", `${school(o, s)}${qs(f)}`);

export const previewAdoption = (o: number, s: number, body: AdoptionInput) =>
  request<AdoptionPlan>("POST", `${school(o, s)}/preview`, { body });

export const adoptTemplate = (o: number, s: number, body: AdoptionInput) =>
  request<AdoptionResult>("POST", `${school(o, s)}/adopt`, { body });

export const listSchoolAdoptions = (o: number, s: number, f: { limit?: number; offset?: number } = {}) =>
  request<Page<Adoption>>("GET", `${school(o, s)}/adoptions${qs(f)}`);

/** A School's own academic configuration, offered only as the source of a SCHOOL_SNAPSHOT template. */
export type SchoolConfigChoice = {
  id: number;
  config_code: string;
  name: string;
  version_number: number;
  status: string;
};

export const listSchoolConfigs = (o: number, schoolId: number) =>
  request<Page<SchoolConfigChoice>>("GET", `/organizations/${o}/schools/${schoolId}/academic-configs?limit=100`);
