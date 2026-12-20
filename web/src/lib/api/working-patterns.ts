/**
 * Working patterns and School shifts (SCH-027). Mirrors docs/FOUNDATION-API-REFERENCE.md. Dates are School-local
 * calendar dates and `effective_to` is the first day a record no longer applies. Times are IST wall-clock HH:MM.
 * Which record governs a date is decided by the server (`getWorkingDay`), never here.
 */

import { request } from "./client";

export const WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"] as const;
export type Weekday = (typeof WEEKDAYS)[number];
export type PatternType = "WEEKLY" | "ALTERNATING_WEEKS" | "WEEK_OF_MONTH";
export type WorkingTimeStatus = "DRAFT" | "ACTIVE" | "RETIRED" | "CANCELLED";

export interface EffectiveRecord {
  id: number;
  campus_id: number | null;
  name: string;
  revision_number: number;
  effective_from: string;
  /** Exclusive: the first day the record no longer applies. */
  effective_to: string | null;
  status: WorkingTimeStatus;
  is_historical: boolean;
  historical_reason: string | null;
  row_version: number;
  /** Campus records only, on list responses: the assignment the record was set up under (L-6). */
  assignment_id?: number | null;
  assignment_state?: "CURRENT" | "UPCOMING" | "ENDED" | "NONE" | null;
  assignment_ends_on?: string | null;
  superseded_by_reassignment?: boolean;
}

export interface WorkingPattern extends EffectiveRecord {
  pattern_code: string;
  pattern_type: PatternType;
  academic_year_id: number | null;
  weekdays_json: Weekday[];
  anchor_date: string | null;
  alternate_weekdays_json: Weekday[] | null;
  week_of_month_rules_json: Partial<Record<Weekday, number[]>> | null;
}

export interface SchoolShift extends EffectiveRecord {
  shift_code: string;
  start_time_local: string;
  end_time_local: string;
}

export interface PatternRules {
  pattern_type: PatternType;
  weekdays: Weekday[];
  anchor_date?: string;
  alternate_weekdays?: Weekday[];
  week_of_month_rules?: Partial<Record<Weekday, number[]>>;
}

interface Applies {
  campus_id: number | null;
  effective_from: string;
  effective_to: string | null;
  historical: boolean;
  historical_reason?: string;
}

export type PatternFields = PatternRules & Applies & { pattern_code: string; name: string; academic_year_id: number | null };
export type ShiftFields = Applies & { shift_code: string; name: string; start_time_local: string; end_time_local: string };

interface DraftChanges {
  name?: string;
  campus_id?: number;
  clear_campus?: boolean;
  effective_from?: string;
  effective_to?: string;
  clear_effective_to?: boolean;
}
export type PatternChanges = DraftChanges & Partial<PatternRules> & { academic_year_id?: number; clear_academic_year?: boolean };
export type ShiftChanges = DraftChanges & { start_time_local?: string; end_time_local?: string };

const school = (o: number, s: number) => `/organizations/${o}/schools/${s}`;
const patternPath = (o: number, s: number, id: number) => `${school(o, s)}/working-patterns/${id}`;
const shiftPath = (o: number, s: number, id: number) => `${school(o, s)}/shifts/${id}`;

export const listWorkingPatterns = (o: number, s: number) => request<{ items: WorkingPattern[] }>("GET", `${school(o, s)}/working-patterns`);
export const createWorkingPattern = (o: number, s: number, body: PatternFields) =>
  request<WorkingPattern>("POST", `${school(o, s)}/working-patterns`, { body });
export const updateWorkingPattern = (o: number, s: number, id: number, expected_row_version: number, changes: PatternChanges) =>
  request<WorkingPattern>("PATCH", patternPath(o, s, id), { body: { expected_row_version, ...changes } });
export const activateWorkingPattern = (o: number, s: number, id: number, expected_row_version: number) =>
  request<WorkingPattern>("POST", `${patternPath(o, s, id)}/activate`, { body: { expected_row_version } });
export const retireWorkingPattern = (o: number, s: number, id: number, expected_row_version: number, effective_to: string | null) =>
  request<WorkingPattern>("POST", `${patternPath(o, s, id)}/retire`, { body: { expected_row_version, effective_to } });
export const voidWorkingPattern = (o: number, s: number, id: number, expected_row_version: number, change_reason: string) =>
  request<WorkingPattern>("POST", `${patternPath(o, s, id)}/void-historical`, { body: { expected_row_version, change_reason } });

export const listShifts = (o: number, s: number) => request<{ items: SchoolShift[] }>("GET", `${school(o, s)}/shifts`);
export const createShift = (o: number, s: number, body: ShiftFields) => request<SchoolShift>("POST", `${school(o, s)}/shifts`, { body });
export const updateShift = (o: number, s: number, id: number, expected_row_version: number, changes: ShiftChanges) =>
  request<SchoolShift>("PATCH", shiftPath(o, s, id), { body: { expected_row_version, ...changes } });
export const activateShift = (o: number, s: number, id: number, expected_row_version: number) =>
  request<SchoolShift>("POST", `${shiftPath(o, s, id)}/activate`, { body: { expected_row_version } });
export const retireShift = (o: number, s: number, id: number, expected_row_version: number, effective_to: string | null) =>
  request<SchoolShift>("POST", `${shiftPath(o, s, id)}/retire`, { body: { expected_row_version, effective_to } });
export const voidShift = (o: number, s: number, id: number, expected_row_version: number, change_reason: string) =>
  request<SchoolShift>("POST", `${shiftPath(o, s, id)}/void-historical`, { body: { expected_row_version, change_reason } });
