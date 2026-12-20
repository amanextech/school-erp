/**
 * School Foundation operations clients for SCH-032 (Academic Year Rollover) and
 * SCH-034 (Bulk Master Data Import & Export).
 * Mirrors backend/app/api/foundation_ops.py and backend/app/api/foundation_ops_schemas.py.
 *
 * Notice: the backend exposes lookup-by-id for rollover runs and import batches
 * (no list-all endpoint in this release). All validation, idempotency, and permissions
 * remain server-authoritative.
 */

import { request, type ApiResult } from "./client";
import type { DownloadedFile } from "./students";

const school = (o: number, s: number) => `/organizations/${o}/schools/${s}`;

// ── SCH-032: Academic Year Rollover ─────────────────────────────────────────

export const ROLLOVER_CATEGORIES = [
  { key: "CONFIG_HIERARCHY", label: "Academic configuration hierarchy (levels, classes, streams, sections)", required: true },
  { key: "MEDIUM_ASSIGNMENTS", label: "Teaching medium assignments", required: false },
  { key: "CURRICULUM_OFFERINGS", label: "Curriculum offerings", required: false },
  { key: "SUBJECT_GROUPS", label: "Subject groups", required: false },
  { key: "CAMPUS_ASSOCIATIONS", label: "Campus associations (active only; superseded excluded)", required: false },
  { key: "FACILITY_ASSOCIATIONS", label: "Facility associations (active only; superseded excluded)", required: false },
  { key: "ACADEMIC_TERMS", label: "Academic terms", required: false },
  { key: "WORKING_PATTERNS", label: "Working patterns (active only; superseded excluded)", required: false },
  { key: "CAPACITY_PLANS", label: "Capacity plans", required: false },
  { key: "PROGRESSION_RULES", label: "Class progression rules", required: false },
] as const;

export interface RolloverPreviewInput {
  source_academic_year_id: number;
  source_config_id?: number | null;
  destination_year_code: string;
  destination_year_name: string;
  destination_starts_on: string;
  destination_ends_on: string;
  destination_config_code: string;
  destination_config_name: string;
  selected_categories: string[];
  include_draft_capacity?: boolean;
}

export interface RolloverExecuteInput extends RolloverPreviewInput {
  idempotency_key: string;
}

export interface RolloverPreview {
  source_academic_year_id: number;
  source_config_id: number;
  destination_year_code: string;
  destination_config_code: string;
  selected_categories: string[];
  can_execute: boolean;
  conflicts: Array<Record<string, unknown>>;
  warnings: Array<Record<string, unknown>>;
  eligible_counts: Record<string, number>;
  skipped_associations: Array<Record<string, unknown>>;
  term_mapping_preview: Array<Record<string, unknown>>;
  capacity_inputs_preview: Array<Record<string, unknown>>;
}

export interface AcademicRolloverRun {
  id: number;
  organization_id: number;
  school_id: number;
  idempotency_key: string;
  source_academic_year_id: number;
  source_config_id: number;
  destination_academic_year_id: number;
  destination_config_id: number;
  selected_categories_json: string[];
  diagnostics_json: Record<string, unknown>;
  status: string;
  executed_by_user_id: number;
  executed_at: string;
  row_version: number;
}

export const previewAcademicRollover = (o: number, s: number, body: RolloverPreviewInput) =>
  request<RolloverPreview>("POST", `${school(o, s)}/academic-rollovers/preview`, { body });

export const executeAcademicRollover = (o: number, s: number, body: RolloverExecuteInput) =>
  request<AcademicRolloverRun>("POST", `${school(o, s)}/academic-rollovers`, { body });

export const getAcademicRolloverRun = (o: number, s: number, runId: number) =>
  request<AcademicRolloverRun>("GET", `${school(o, s)}/academic-rollovers/${runId}`);

// ── SCH-034: Bulk Master Data Import & Export ───────────────────────────────

export type BulkDuplicateMode = "FAIL_ON_DUPLICATE" | "SKIP_EXISTING";

export interface BulkEntitySpec {
  entity_type: string;
  template_version?: string;
  formats?: string[];
  required_columns?: string[];
  optional_columns?: string[];
  required_permission?: string;
  export_permission?: string;
  [key: string]: unknown;
}

export interface BulkEntityInventory {
  supported: BulkEntitySpec[];
  unsupported: Record<string, string>;
  limits: Record<string, unknown>;
}

export interface BulkTemplate {
  entity_type: string;
  template_version: string;
  formats: string[];
  required_columns: string[];
  optional_columns: string[];
  required_permission: string;
  export_permission: string;
  example_row: Record<string, unknown>;
  sample_csv: string;
}

export interface BulkImportPreview {
  entity_type: string;
  template_version: string;
  duplicate_mode: string;
  file_sha256: string;
  total_rows: number;
  valid_count: number;
  duplicate_count: number;
  error_count: number;
  can_execute: boolean;
  errors: Array<Record<string, unknown>>;
  duplicates: Array<Record<string, unknown>>;
}

export interface BulkImportBatch {
  id: number;
  organization_id: number;
  school_id: number;
  idempotency_key: string;
  entity_type: string;
  template_version: string;
  duplicate_mode: string;
  file_sha256: string;
  total_rows: number;
  created_count: number;
  updated_count: number;
  skipped_count: number;
  failed_count: number;
  result_summary_json: Record<string, unknown>;
  status: string;
  executed_by_user_id: number;
  executed_at: string;
  row_version: number;
}

export const listBulkEntities = (o: number, s: number) =>
  request<BulkEntityInventory>("GET", `${school(o, s)}/bulk-master-data/entities`);

export const getBulkTemplate = (o: number, s: number, entityType: string) =>
  request<BulkTemplate>("GET", `${school(o, s)}/bulk-master-data/templates/${encodeURIComponent(entityType)}`);

export function previewBulkImport(
  o: number,
  s: number,
  input: {
    entityType: string;
    file: File;
    duplicateMode?: BulkDuplicateMode;
    templateVersion?: string;
  },
): Promise<ApiResult<BulkImportPreview>> {
  const form = new FormData();
  form.set("entity_type", input.entityType);
  form.set("template_version", input.templateVersion ?? "1.0");
  form.set("duplicate_mode", input.duplicateMode ?? "FAIL_ON_DUPLICATE");
  form.set("file", input.file);
  return request<BulkImportPreview>("POST", `${school(o, s)}/bulk-master-data/import/preview`, {
    body: form,
  });
}

export function executeBulkImport(
  o: number,
  s: number,
  input: {
    idempotencyKey: string;
    entityType: string;
    file: File;
    duplicateMode?: BulkDuplicateMode;
    templateVersion?: string;
  },
): Promise<ApiResult<BulkImportBatch>> {
  const form = new FormData();
  form.set("idempotency_key", input.idempotencyKey);
  form.set("entity_type", input.entityType);
  form.set("template_version", input.templateVersion ?? "1.0");
  form.set("duplicate_mode", input.duplicateMode ?? "FAIL_ON_DUPLICATE");
  form.set("file", input.file);
  return request<BulkImportBatch>("POST", `${school(o, s)}/bulk-master-data/import/execute`, {
    body: form,
  });
}

export const getBulkImportBatch = (o: number, s: number, batchId: number) =>
  request<BulkImportBatch>("GET", `${school(o, s)}/bulk-master-data/imports/${batchId}`);

export const exportBulkMasterData = (o: number, s: number, entityType: string) =>
  request<DownloadedFile>(
    "GET",
    `${school(o, s)}/bulk-master-data/export/${encodeURIComponent(entityType)}`,
    { as: "blob" },
  );

// ── SCH-033: School Setup Readiness & Onboarding Checklist ──────────────────

export interface ReadinessRule {
  rule_id: string;
  category: string;
  description: string;
  applicability: "MANDATORY" | "RECOMMENDED" | "OPTIONAL" | "UNDETERMINED" | string;
  status: "COMPLETE" | "INCOMPLETE" | "RESTRICTED" | string;
  evidence_summary: string;
  missing_requirement: string | null;
  recommended_action: string | null;
  capability_id: string;
}

export interface ReadinessSummary {
  mandatory_total: number;
  mandatory_complete: number;
  recommended_total: number;
  recommended_complete: number;
  optional_total: number;
  optional_complete: number;
  undetermined_total: number;
  undetermined_complete: number;
  restricted_count: number;
  overall_mandatory_ready: boolean;
}

export interface SchoolReadiness {
  organization_id: number;
  school_id: number;
  summary: ReadinessSummary;
  rules: ReadinessRule[];
  future_modules: Record<string, { status: string; note: string }>;
}

export const getSchoolReadiness = (o: number, s: number, category?: string) => {
  const query = category ? `?category=${encodeURIComponent(category)}` : "";
  return request<SchoolReadiness>("GET", `${school(o, s)}/readiness${query}`);
};
