/**
 * Student Foundation clients for STU-004, 005, 008, 018 and 019: numbering schemes and registries,
 * admission and GR numbers, the General Register, the readmission gate and existing-student imports.
 * They mirror `tests/contract/openapi.json`. Every number is issued by the server; this module never
 * calculates, reserves or guesses one, and holds no permission logic.
 */

import { request, type ApiResult } from "./client";
import type { DownloadedFile } from "./students";

const school = (o: number, s: number) => `/organizations/${o}/schools/${s}`;
const students = (o: number, s: number) => `${school(o, s)}/students`;

function qs(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

// --- registries and numbering schemes (STU-004, STU-018) ---------------------------------------

export type Registry = "ADMISSION_NO" | "GR_NO";
/** All reference types supported by backend/app/numbering/models.py (SCH-031). */
export const ALL_REFERENCE_TYPES = [
  "ADMISSION_NO",
  "GR_NO",
  "STUDENT_ID",
  "FEE_RECEIPT",
  "CERTIFICATE",
  "CUSTOM",
] as const;
export type InstitutionalReferenceType = (typeof ALL_REFERENCE_TYPES)[number];
export const REFERENCE_TYPE_LABELS: Record<InstitutionalReferenceType, string> = {
  ADMISSION_NO: "Admission number",
  GR_NO: "General Register (GR) number",
  STUDENT_ID: "Student ID",
  FEE_RECEIPT: "Fee receipt number",
  CERTIFICATE: "Certificate number",
  CUSTOM: "Custom reference",
};
export const REGISTRY_LABELS: Record<Registry, string> = { ADMISSION_NO: "Admission number", GR_NO: "General Register (GR) number" };

export interface SchemeSummary {
  id: number;
  scheme_code: string;
  version_number: number;
  format_pattern: string;
  reset_policy: string;
  effective_from: string;
  effective_to: string | null;
}

export interface RegistryStatus {
  registry: Registry;
  scheme: SchemeSummary | null;
  issued_count: number;
}

export const getRegistries = (o: number, s: number) =>
  request<{ items: RegistryStatus[] }>("GET", `${school(o, s)}/student-registries`);

export interface NumberingScheme {
  id: number;
  organization_id: number;
  scope_type: string;
  school_id: number | null;
  scheme_code: string;
  reference_type: string;
  version_number: number;
  prefix: string;
  suffix: string;
  padding_width: number;
  start_number: number;
  format_pattern: string;
  reset_policy: string;
  effective_from: string;
  effective_to: string | null;
  status: string;
  row_version: number;
}

export interface NumberingSchemeInput {
  scheme_code: string;
  reference_type: InstitutionalReferenceType;
  prefix: string;
  suffix: string;
  padding_width: number;
  start_number: number;
  format_pattern: string;
  reset_policy: string;
  effective_from: string;
  effective_to?: string | null;
}

export interface NumberingPreview {
  scheme_id: number;
  reset_scope_key: string;
  next_sequence_number: number;
  preview_value: string;
}

export const RESET_POLICIES: [string, string][] = [
  ["NEVER", "Never restart"],
  ["ACADEMIC_YEAR", "Restart each academic year"],
  ["CALENDAR_YEAR", "Restart each calendar year"],
];

export const listNumberingSchemes = (o: number, s: number, referenceType?: InstitutionalReferenceType) =>
  request<{ items: NumberingScheme[] }>("GET", `${school(o, s)}/numbering-schemes${qs({ reference_type: referenceType })}`);

export const createNumberingScheme = (o: number, s: number, input: NumberingSchemeInput) =>
  request<NumberingScheme>("POST", `${school(o, s)}/numbering-schemes`, { body: input });

export const activateNumberingScheme = (o: number, s: number, schemeId: number, expectedRowVersion: number) =>
  request<NumberingScheme>("POST", `${school(o, s)}/numbering-schemes/${schemeId}/activate`, {
    body: { expected_row_version: expectedRowVersion },
  });

export const retireNumberingScheme = (o: number, s: number, schemeId: number, expectedRowVersion: number, effectiveTo?: string) =>
  request<NumberingScheme>("POST", `${school(o, s)}/numbering-schemes/${schemeId}/retire`, {
    body: { expected_row_version: expectedRowVersion, effective_to: effectiveTo || null },
  });

export const previewNumberingScheme = (
  o: number,
  s: number,
  schemeId: number,
  asOf: string,
  academicYearCode?: string,
) =>
  request<NumberingPreview>(
    "GET",
    `${school(o, s)}/numbering-schemes/${schemeId}/preview${qs({ as_of: asOf, academic_year_code: academicYearCode })}`,
  );

// --- student numbers (STU-004, STU-005, STU-018) -----------------------------------------------

export interface StudentIdentifier {
  id: number;
  student_id: number;
  student_school_record_id: number;
  registry: Registry;
  value: string;
  status: string;
  source: string;
  effective_on: string;
  superseded_on: string | null;
  replaces_identifier_id: number | null;
  reason: string | null;
  row_version: number;
}

export const listIdentifiers = (o: number, s: number, studentId: number, includeHistory = true) =>
  request<{ items: StudentIdentifier[] }>("GET", `${students(o, s)}/${studentId}/identifiers${qs({ include_history: includeHistory ? "true" : undefined })}`);

export const allocateIdentifier = (o: number, s: number, studentId: number, registry: Registry) =>
  request<{ identifier: StudentIdentifier; allocated_now: boolean }>("POST", `${students(o, s)}/${studentId}/identifiers/allocate`, {
    body: { registry },
  });

export const issueManualIdentifier = (o: number, s: number, studentId: number, input: { registry: Registry; value: string; reason: string }) =>
  request<StudentIdentifier>("POST", `${students(o, s)}/${studentId}/identifiers/manual`, { body: input });

export const correctIdentifier = (
  o: number,
  s: number,
  studentId: number,
  identifierId: number,
  input: { expected_row_version: number; new_value: string; reason: string },
) => request<StudentIdentifier>("POST", `${students(o, s)}/${studentId}/identifiers/${identifierId}/correct`, { body: input });

// --- the General Register (STU-005) ------------------------------------------------------------

export interface RegisterEntry {
  id: number;
  student_id: number;
  student_school_record_id: number;
  registered_on: string;
  status: string;
  exit_on: string | null;
  exit_reference: string | null;
  admission_number: string | null;
  gr_number: string | null;
  admission_identifier_id: number | null;
  gr_identifier_id: number | null;
  previous_entry_id: number | null;
  readmission_rule: string | null;
  readmission_basis: string | null;
  readmission_policy_id: number | null;
  finalized: boolean;
  finalized_at: string | null;
  row_version: number;
}

export const listRegisterEntries = (o: number, s: number, studentId: number) =>
  request<{ items: RegisterEntry[] }>("GET", `${students(o, s)}/${studentId}/register`);

export const establishRegisterEntry = (o: number, s: number, studentId: number) =>
  request<RegisterEntry>("POST", `${students(o, s)}/${studentId}/register`, { body: {} });

export const finalizeRegisterEntry = (o: number, s: number, studentId: number, entryId: number, expectedRowVersion: number) =>
  request<RegisterEntry>("POST", `${students(o, s)}/${studentId}/register/${entryId}/finalize`, {
    body: { expected_row_version: expectedRowVersion },
  });

/** The school-wide register is the server's REGISTER report: one row per school record. */
export interface RegisterReport {
  kind: string;
  columns: string[];
  rows: RegisterReportRow[];
  total: number;
  limit: number;
  offset: number;
}

export interface RegisterReportRow {
  student_id: number;
  record_id: number;
  record_status: string;
  record_origin: string;
  started_on: string | null;
  ended_on: string | null;
  register_status: string | null;
  full_name?: string;
  date_of_birth?: string | null;
  gender?: string | null;
  admission_number?: string | null;
  gr_number?: string | null;
}

export const runRegisterReport = (o: number, s: number, f: { status?: string; limit: number; offset: number }) =>
  request<RegisterReport>("GET", `${school(o, s)}/student-reports/REGISTER${qs({ status: f.status, limit: f.limit, offset: f.offset })}`);

export const exportRegisterReport = (o: number, s: number, f: { status?: string }) =>
  request<DownloadedFile>("GET", `${school(o, s)}/student-reports/REGISTER/export${qs({ status: f.status })}`, { as: "blob" });

// --- the GR rule and the readmission gate (STU-019) --------------------------------------------

export type GrRule = "REUSE_PREVIOUS" | "ALLOCATE_NEW" | "CASE_BY_CASE";
export const GR_RULES: [GrRule, string, string][] = [
  ["REUSE_PREVIOUS", "Reuse the earlier GR number", "A returning student gets the GR number they held before."],
  ["ALLOCATE_NEW", "Issue a new GR number", "A returning student gets a new GR number; the earlier one stays in history."],
  ["CASE_BY_CASE", "Decide each case", "No standing rule: an authorized person decides for each returning student, with a reason."],
];

export interface RegisterPolicy {
  id: number;
  readmission_gr_rule: GrRule;
  basis_reference: string;
  effective_from: string;
  status: string;
  retired_on: string | null;
  row_version: number;
}

export const getRegisterPolicies = (o: number, s: number, includeHistory = true) =>
  request<{ items: RegisterPolicy[] }>("GET", `${school(o, s)}/student-register-policy${qs({ include_history: includeHistory ? "true" : undefined })}`);

export const setRegisterPolicy = (o: number, s: number, input: { readmission_gr_rule: GrRule; basis_reference: string }) =>
  request<RegisterPolicy>("PUT", `${school(o, s)}/student-register-policy`, { body: input });

export interface ReadmissionDecision {
  id: number;
  student_id: number;
  previous_entry_id: number;
  decision: string;
  reason: string;
  basis_reference: string;
  status: string;
  consumed_by_entry_id: number | null;
  decided_by_user_id: number | null;
  created_at: string;
}

export interface ReadmissionEvaluation {
  student_id: number;
  state: string;
  decision_required: boolean;
  resolved_rule: string | null;
  previous_entry_id: number | null;
  previous_admission_number: string | null;
  previous_gr_number: string | null;
  policy: RegisterPolicy | null;
  decision: ReadmissionDecision | null;
  live_record_id: number | null;
  live_record_has_entry: boolean;
}

export const evaluateReadmission = (o: number, s: number, studentId: number) =>
  request<ReadmissionEvaluation>("GET", `${students(o, s)}/${studentId}/register-readmission`);

export const listReadmissionDecisions = (o: number, s: number, studentId: number) =>
  request<{ items: ReadmissionDecision[] }>("GET", `${students(o, s)}/${studentId}/register-decisions`);

export const decideReadmission = (
  o: number,
  s: number,
  studentId: number,
  input: { previous_entry_id: number; decision: "REUSE_PREVIOUS" | "ALLOCATE_NEW"; reason: string; basis_reference: string },
) => request<ReadmissionDecision>("POST", `${students(o, s)}/${studentId}/register-decisions`, { body: input });

// --- existing-student imports (STU-008) --------------------------------------------------------

export interface ImportJob {
  id: number;
  school_id: number;
  file_format: string;
  status: string;
  total_rows: number;
  imported_count: number;
  failed_count: number;
  skipped_count: number;
  created_at: string;
  executed_at: string | null;
  purged_at: string | null;
  row_version: number;
  outcomes: Record<string, number>;
  replayed: boolean;
  legacy_number_rows: number;
  scheme_overlap_rows: number;
  excluded_columns: string[];
  date_format: string;
}

export interface ImportRow {
  row_number: number;
  outcome: string;
  reason_codes: string[];
  decision: string | null;
  decision_reason: string | null;
  execution_status: string;
  execution_code: string | null;
  student_id: number | null;
}

/** The fields the server accepts, in the order it documents them. */
export const IMPORT_FIELDS: { key: string; label: string; note: string }[] = [
  { key: "full_name", label: "Full name", note: "Required, unless both given and family name are mapped." },
  { key: "given_name", label: "Given name", note: "With family name, instead of full name." },
  { key: "family_name", label: "Family name", note: "With given name, instead of full name." },
  { key: "date_of_birth", label: "Date of birth", note: "YYYY-MM-DD, or DD/MM/YYYY when that date format is chosen." },
  { key: "admission_number", label: "Admission number", note: "A number from the old system. Needs the identifier-correction permission." },
  { key: "gr_number", label: "GR number", note: "Reported only: a register entry is created through its own workflow." },
  { key: "joined_on", label: "Joined on", note: "Date the student joined the school." },
  { key: "academic_year", label: "Academic year", note: "A placement is reported for review; this import does not create enrollments." },
  { key: "class_name", label: "Class", note: "As above." },
];

export const listImports = (o: number, s: number, limit = 50, offset = 0) =>
  request<{ items: ImportJob[] }>("GET", `${school(o, s)}/student-imports${qs({ limit, offset })}`);

export const getImport = (o: number, s: number, jobId: number) => request<ImportJob>("GET", `${school(o, s)}/student-imports/${jobId}`);

export function uploadImport(
  o: number,
  s: number,
  input: { file: File; dateFormat: "ISO" | "DMY"; mapping?: Record<string, string>; excludedColumns?: string[] },
): Promise<ApiResult<ImportJob>> {
  const form = new FormData();
  form.set("file", input.file);
  form.set("date_format", input.dateFormat);
  if (input.mapping) form.set("mapping", JSON.stringify(input.mapping));
  if (input.excludedColumns?.length) form.set("excluded_columns", JSON.stringify(input.excludedColumns));
  return request<ImportJob>("POST", `${school(o, s)}/student-imports`, { body: form });
}

export const listImportRows = (o: number, s: number, jobId: number, f: { outcome?: string; limit: number; offset: number }) =>
  request<{ items: ImportRow[] }>("GET", `${school(o, s)}/student-imports/${jobId}/rows${qs({ outcome: f.outcome, limit: f.limit, offset: f.offset })}`);

export const decideImportRow = (o: number, s: number, jobId: number, rowNumber: number, input: { decision: "CREATE_NEW" | "SKIP"; reason: string }) =>
  request<ImportRow>("POST", `${school(o, s)}/student-imports/${jobId}/rows/${rowNumber}/decision`, { body: input });

export const executeImport = (o: number, s: number, jobId: number) =>
  request<ImportJob>("POST", `${school(o, s)}/student-imports/${jobId}/execute`);

export const cancelImport = (o: number, s: number, jobId: number) =>
  request<ImportJob>("POST", `${school(o, s)}/student-imports/${jobId}/cancel`);
