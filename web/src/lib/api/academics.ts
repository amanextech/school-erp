/**
 * Academic boards, templates, configurations (SCH-010) and academic years and calendars (SCH-011).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md. Lifecycle, date and clash rules are decided by the server.
 */

import { request, type ApiResult, type Page } from "./client";

const base = (o: number, s: number) => `/organizations/${o}/schools/${s}`;
const paged = (limit: number, offset: number) => `?limit=${limit}&offset=${offset}`;

export interface BoardTemplate {
  id: number;
  board_id: number;
  template_code: string;
  name: string;
  description: string | null;
  status: string;
  latest_version_id: number | null;
  latest_version_number: number | null;
  latest_version_label: string | null;
}

export interface Board {
  id: number;
  board_code: string;
  name: string;
  short_name: string;
  description: string | null;
  is_system: boolean;
  status: string;
  templates: BoardTemplate[];
}

export interface TemplateVersion {
  id: number;
  version_number: number;
  version_label: string;
  structure_json: Record<string, unknown>;
  disclaimer: string;
  status: string;
}

export type ConfigStatus = "DRAFT" | "ACTIVE" | "ARCHIVED";

export interface AcademicConfig {
  id: number;
  config_code: string;
  name: string;
  version_number: number;
  source_board_id: number | null;
  source_template_version_id: number | null;
  status: ConfigStatus;
  effective_from: string;
  /** Exclusive: the first day the configuration no longer applies. */
  effective_to: string | null;
  /** Set once the configuration has been used by a year or archived: its structure is then history. */
  is_locked_for_history: boolean;
  row_version: number;
}

export interface ConfigFields {
  config_code: string;
  name: string;
  effective_from: string;
  effective_to: string | null;
}

export const listBoards = (o: number, s: number) => request<{ items: Board[] }>("GET", `${base(o, s)}/academic-boards`);

export const listTemplateVersions = (o: number, s: number, templateId: number) =>
  request<{ items: TemplateVersion[] }>("GET", `${base(o, s)}/academic-templates/${templateId}/versions`);

export const listConfigs = (o: number, s: number, limit = 100, offset = 0): Promise<ApiResult<Page<AcademicConfig>>> =>
  request<Page<AcademicConfig>>("GET", `${base(o, s)}/academic-configs${paged(limit, offset)}`);

export const createConfig = (
  o: number,
  s: number,
  body: ConfigFields & { source_board_id: number | null; source_config_id: number | null },
) => request<AcademicConfig>("POST", `${base(o, s)}/academic-configs`, { body });

export const createConfigFromTemplate = (
  o: number,
  s: number,
  body: ConfigFields & { template_version_id: number; activate: boolean },
) => request<AcademicConfig>("POST", `${base(o, s)}/academic-configs/from-template`, { body });

export const activateConfig = (o: number, s: number, configId: number, expected_row_version: number) =>
  request<AcademicConfig>("POST", `${base(o, s)}/academic-configs/${configId}/activate`, { body: { expected_row_version } });

// --- Structure, departments and configuration history (SCH-012/017/018) ---

export type UnitStatus = "ACTIVE" | "INACTIVE";
interface Unit {
  id: number;
  name: string;
  display_order: number;
  status: UnitStatus;
  row_version: number;
}
/** Half-open: ``effective_to`` is the first day the unit no longer applies. */
interface Dated {
  effective_from: string | null;
  effective_to: string | null;
}

export interface Department extends Unit {
  department_code: string;
  description: string | null;
}
export interface Level extends Unit, Dated {
  level_code: string;
  parent_level_id: number | null;
}
export interface Stream extends Unit {
  stream_code: string;
  department_id: number | null;
  /** The department's name when it was linked, kept as history. */
  department_name_snapshot: string | null;
}
export interface SchoolClass extends Unit, Dated {
  class_code: string;
  level_id: number | null;
  department_id: number | null;
  department_name_snapshot: string | null;
  allows_streams: boolean;
}
export interface ClassSection extends Unit, Dated {
  section_code: string;
  class_id: number;
  stream_id: number | null;
  capacity: number | null;
}

export interface ConfigDetail {
  config: AcademicConfig;
  levels: Level[];
  streams: Stream[];
  classes: SchoolClass[];
  sections: ClassSection[];
}

export type UnitKind = "levels" | "streams" | "classes" | "sections";
/** Field values as the server names them; it validates relationships, codes and dates. */
export type UnitValues = Record<string, string | number | boolean | null>;

const configPath = (o: number, s: number, c: number) => `${base(o, s)}/academic-configs/${c}`;

export const getConfig = (o: number, s: number, configId: number, asOf?: string) =>
  request<ConfigDetail>("GET", `${configPath(o, s, configId)}${asOf ? `?as_of=${asOf}` : ""}`);

export const updateConfig = (
  o: number,
  s: number,
  configId: number,
  expected_row_version: number,
  changes: Partial<Pick<AcademicConfig, "name" | "effective_from" | "effective_to">>,
) => request<AcademicConfig>("PATCH", configPath(o, s, configId), { body: { expected_row_version, ...changes } });

export const archiveConfig = (o: number, s: number, configId: number, expected_row_version: number) =>
  request<AcademicConfig>("POST", `${configPath(o, s, configId)}/archive`, { body: { expected_row_version } });

export const listDepartments = (o: number, s: number) =>
  request<{ items: Department[] }>("GET", `${base(o, s)}/academic-departments`);

export const createDepartment = (o: number, s: number, body: UnitValues) =>
  request<Department>("POST", `${base(o, s)}/academic-departments`, { body });

export const updateDepartment = (o: number, s: number, departmentId: number, expected_row_version: number, changes: UnitValues) =>
  request<Department>("PATCH", `${base(o, s)}/academic-departments/${departmentId}`, { body: { expected_row_version, ...changes } });

export const createUnit = (o: number, s: number, configId: number, kind: UnitKind, body: UnitValues) =>
  request<{ id: number; name: string }>("POST", `${configPath(o, s, configId)}/${kind}`, { body });

export const updateUnit = (
  o: number,
  s: number,
  configId: number,
  kind: UnitKind,
  unitId: number,
  expected_row_version: number,
  changes: UnitValues,
) =>
  request<{ id: number; name: string }>("PATCH", `${configPath(o, s, configId)}/${kind}/${unitId}`, {
    body: { expected_row_version, ...changes },
  });

// --- Class progression and promotion rules (SCH-013) ----------------------

export type ProgressionOutcome = "PROMOTE" | "GRADUATE" | "RETAIN" | "ALTERNATIVE_PATHWAY";

/** A rule only describes a transition within one configuration. It moves no student. */
export interface ProgressionRule {
  id: number;
  config_id: number;
  rule_name: string;
  source_class_id: number;
  source_stream_id: number | null;
  outcome_type: ProgressionOutcome;
  target_class_id: number | null;
  target_stream_id: number | null;
  is_default: boolean;
  requires_approval: boolean;
  criteria_json: Record<string, unknown> | null;
  effective_from: string;
  /** Exclusive. */
  effective_to: string | null;
  status: "DRAFT" | "ACTIVE" | "RETIRED" | "CANCELLED";
  row_version: number;
}

export type ProgressionRuleFields = Pick<
  ProgressionRule,
  | "config_id"
  | "rule_name"
  | "source_class_id"
  | "source_stream_id"
  | "outcome_type"
  | "target_class_id"
  | "target_stream_id"
  | "is_default"
  | "requires_approval"
  | "effective_from"
  | "effective_to"
>;

const rules = (o: number, s: number) => `${base(o, s)}/academic-progression-rules`;

export const listProgressionRules = (o: number, s: number, configId: number) =>
  request<{ items: ProgressionRule[] }>("GET", `${rules(o, s)}?config_id=${configId}`);

export const createProgressionRule = (o: number, s: number, body: ProgressionRuleFields) =>
  request<ProgressionRule>("POST", rules(o, s), { body });

export const activateProgressionRule = (o: number, s: number, ruleId: number, expected_row_version: number) =>
  request<ProgressionRule>("POST", `${rules(o, s)}/${ruleId}/activate`, { body: { expected_row_version } });

/** The server cancels a rule that never applied and retires one that did. */
export const retireProgressionRule = (o: number, s: number, ruleId: number, expected_row_version: number) =>
  request<ProgressionRule>("POST", `${rules(o, s)}/${ruleId}/retire`, { body: { expected_row_version } });

export const previewProgression = (
  o: number,
  s: number,
  q: { config_id: number; source_class_id: number; source_stream_id: number | null; as_of: string },
) => {
  const query = new URLSearchParams({ config_id: String(q.config_id), source_class_id: String(q.source_class_id), as_of: q.as_of });
  if (q.source_stream_id !== null) query.set("source_stream_id", String(q.source_stream_id));
  return request<{ default_rule: ProgressionRule | null; available_pathways: ProgressionRule[] }>("GET", `${rules(o, s)}/preview?${query}`);
};

// --- Academic years, terms and calendar entries ---------------------------

export type YearStatus = "DRAFT" | "ACTIVE" | "CLOSED" | "ARCHIVED";
export type YearAction = "ACTIVATE" | "CLOSE" | "ARCHIVE";

export interface AcademicYear {
  id: number;
  year_code: string;
  name: string;
  starts_on: string;
  /** Inclusive. */
  ends_on: string;
  status: YearStatus;
  academic_config_id: number | null;
  effective_timezone: string;
  activated_at: string | null;
  row_version: number;
}

export interface YearFields {
  name: string;
  starts_on: string;
  ends_on: string;
  academic_config_id: number | null;
}

export const listYears = (o: number, s: number, limit = 20, offset = 0) =>
  request<Page<AcademicYear>>("GET", `${base(o, s)}/academic-years${paged(limit, offset)}`);

export const getYear = (o: number, s: number, yearId: number) =>
  request<AcademicYear>("GET", `${base(o, s)}/academic-years/${yearId}`);

export const createYear = (o: number, s: number, body: YearFields & { year_code: string }) =>
  request<AcademicYear>("POST", `${base(o, s)}/academic-years`, { body });

export const updateYear = (o: number, s: number, yearId: number, expected_row_version: number, changes: Partial<YearFields>) =>
  request<AcademicYear>("PATCH", `${base(o, s)}/academic-years/${yearId}`, { body: { expected_row_version, ...changes } });

export const transitionYear = (o: number, s: number, yearId: number, action: YearAction, expected_row_version: number) =>
  request<AcademicYear>("POST", `${base(o, s)}/academic-years/${yearId}/lifecycle`, { body: { action, expected_row_version } });

export interface Term {
  id: number;
  term_code: string;
  name: string;
  display_order: number;
  starts_on: string;
  ends_on: string;
  status: "ACTIVE" | "INACTIVE";
  row_version: number;
}

export interface TermFields {
  name: string;
  display_order: number;
  starts_on: string;
  ends_on: string;
}

export const listTerms = (o: number, s: number, yearId: number) =>
  request<{ items: Term[] }>("GET", `${base(o, s)}/academic-years/${yearId}/terms`);

export const createTerm = (o: number, s: number, yearId: number, body: TermFields & { term_code: string }) =>
  request<Term>("POST", `${base(o, s)}/academic-years/${yearId}/terms`, { body });

export const updateTerm = (
  o: number,
  s: number,
  yearId: number,
  termId: number,
  expected_row_version: number,
  changes: Partial<TermFields & { status: Term["status"] }>,
) => request<Term>("PATCH", `${base(o, s)}/academic-years/${yearId}/terms/${termId}`, { body: { expected_row_version, ...changes } });

export const ENTRY_TYPES = ["HOLIDAY", "VACATION", "ACADEMIC_EVENT", "TERM_BOUNDARY", "WORKING_DAY_EXCEPTION", "OTHER"] as const;
export type EntryType = (typeof ENTRY_TYPES)[number];

export interface CalendarEntry {
  id: number;
  academic_term_id: number | null;
  title: string;
  entry_type: EntryType;
  starts_on: string;
  ends_on: string;
  description: string | null;
  is_working_day: boolean | null;
  status: "ACTIVE" | "CANCELLED";
  row_version: number;
}

export interface EntryFields {
  title: string;
  entry_type: EntryType;
  starts_on: string;
  ends_on: string;
  description: string | null;
  is_working_day: boolean | null;
}

export const listEntries = (o: number, s: number, yearId: number) =>
  request<{ items: CalendarEntry[] }>("GET", `${base(o, s)}/academic-years/${yearId}/calendar-entries`);

export const createEntry = (o: number, s: number, yearId: number, body: EntryFields & { academic_term_id: number | null }) =>
  request<CalendarEntry>("POST", `${base(o, s)}/academic-years/${yearId}/calendar-entries`, { body });

export const updateEntry = (
  o: number,
  s: number,
  yearId: number,
  entryId: number,
  expected_row_version: number,
  changes: Partial<EntryFields & { status: CalendarEntry["status"] }>,
) =>
  request<CalendarEntry>("PATCH", `${base(o, s)}/academic-years/${yearId}/calendar-entries/${entryId}`, {
    body: { expected_row_version, ...changes },
  });
