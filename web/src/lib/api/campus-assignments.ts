/**
 * School–Campus assignments (SCH-008, SCH-009, SCH-016). Mirrors docs/FOUNDATION-API-REFERENCE.md ("Campuses",
 * "School–Campus Assignments"). Whether a row is current, scheduled or ended is decided by the server through the
 * `timeframe` filter; dates are never compared here. A Campus record is never changed by these calls.
 */

import { request, type Page } from "./client";
import type { Campus } from "./organizations";

export type AssignmentTimeframe = "CURRENT" | "FUTURE" | "HISTORICAL" | "ALL";

export interface CampusAssignment {
  id: number;
  organization_id: number;
  school_id: number;
  campus_id: number;
  starts_on: string;
  /** The first day the School no longer uses the Campus; `null` while open-ended. */
  ends_on: string | null;
  status: "ACTIVE" | "CANCELLED";
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface AssignmentQuery {
  school_id?: number;
  campus_id?: number;
  status?: "ACTIVE" | "CANCELLED";
  timeframe?: AssignmentTimeframe;
  limit?: number;
  offset?: number;
}

/** Lists assignments; with `school_id` it uses the School-scoped route a School user may call. */
export const listAssignments = (organizationId: number, query: AssignmentQuery = {}) => {
  const search = new URLSearchParams();
  if (query.campus_id) search.set("campus_id", String(query.campus_id));
  if (query.status) search.set("status", query.status);
  if (query.timeframe) search.set("timeframe", query.timeframe);
  search.set("limit", String(query.limit ?? 100));
  search.set("offset", String(query.offset ?? 0));
  const base =
    query.school_id !== undefined
      ? `/organizations/${organizationId}/schools/${query.school_id}/campus-assignments`
      : `/organizations/${organizationId}/campus-assignments`;
  return request<Page<CampusAssignment>>("GET", `${base}?${search}`);
};

export const assignCampus = (
  organizationId: number,
  schoolId: number,
  body: { campus_id: number; starts_on: string; ends_on: string | null },
) =>
  request<CampusAssignment>("POST", `/organizations/${organizationId}/schools/${schoolId}/campus-assignments`, { body });

export const endAssignment = (
  organizationId: number,
  schoolId: number,
  assignmentId: number,
  body: { ends_on: string; expected_row_version: number },
) =>
  request<CampusAssignment>(
    "POST",
    `/organizations/${organizationId}/schools/${schoolId}/campus-assignments/${assignmentId}/end`,
    { body },
  );

export const cancelAssignment = (
  organizationId: number,
  schoolId: number,
  assignmentId: number,
  body: { expected_row_version: number },
) =>
  request<CampusAssignment>(
    "POST",
    `/organizations/${organizationId}/schools/${schoolId}/campus-assignments/${assignmentId}/cancel`,
    { body },
  );

/** One atomic request: creates the Campus and its first assignment to the School. */
export const createSchoolCampus = (
  organizationId: number,
  schoolId: number,
  body: {
    name: string;
    campus_code: string | null;
    address: Record<string, unknown> | null;
    starts_on: string | null;
    ends_on: string | null;
  },
) => request<Campus>("POST", `/organizations/${organizationId}/schools/${schoolId}/campuses`, { body });
