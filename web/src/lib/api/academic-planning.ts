/**
 * Academic Campus and facility associations (SCH-035) and capacity plans (SCH-026). Mirrors
 * docs/FOUNDATION-API-REFERENCE.md. Dates are School-local calendar dates; an association's `effective_to` is the
 * first day it no longer applies. Capacity planning never changes enrolment, rosters or student history.
 */

import { request } from "./client";

const school = (o: number, s: number) => `/organizations/${o}/schools/${s}`;
const config = (o: number, s: number, c: number) => `${school(o, s)}/academic-configs/${c}`;

export type AssociationTarget = "CONFIG" | "LEVEL" | "CLASS" | "STREAM" | "SECTION";
export const ASSOCIATION_TARGETS: AssociationTarget[] = ["CONFIG", "LEVEL", "CLASS", "STREAM", "SECTION"];
export type AssociationStatus = "ACTIVE" | "RETIRED";

interface AssociationBase {
  id: number;
  organization_id: number;
  school_id: number;
  config_id: number;
  target_kind: AssociationTarget;
  level_id: number | null;
  class_id: number | null;
  stream_id: number | null;
  section_id: number | null;
  campus_id: number;
  is_primary: boolean;
  effective_from: string;
  /** Exclusive: the first day the association no longer applies. */
  effective_to: string | null;
  status: AssociationStatus;
  row_version: number;
}

export interface CampusAssociation extends AssociationBase {
  campus_code_snapshot: string | null;
  campus_name_snapshot: string;
}

export interface FacilityAssociation extends AssociationBase {
  facility_id: number;
  facility_code_snapshot: string;
  facility_name_snapshot: string;
  facility_type_snapshot: string;
  facility_capacity_snapshot: number | null;
}

export interface TargetFields {
  target_kind: AssociationTarget;
  level_id?: number | null;
  class_id?: number | null;
  stream_id?: number | null;
  section_id?: number | null;
}

export interface AssociationChanges {
  is_primary?: boolean;
  effective_from?: string;
  effective_to?: string;
  clear_effective_to?: boolean;
}

const retired = (includeRetired: boolean) => (includeRetired ? "?include_retired=true" : "");

// ── Campus associations ──────────────────────────────────────────────────────────────────
export const listCampusAssociations = (o: number, s: number, c: number, includeRetired = true) =>
  request<{ items: CampusAssociation[] }>("GET", `${config(o, s, c)}/campus-associations${retired(includeRetired)}`);

export const createCampusAssociation = (
  o: number,
  s: number,
  c: number,
  body: TargetFields & { campus_id: number; is_primary: boolean; effective_from: string; effective_to: string | null },
) => request<CampusAssociation>("POST", `${config(o, s, c)}/campus-associations`, { body });

export const updateCampusAssociation = (o: number, s: number, c: number, id: number, expected_row_version: number, changes: AssociationChanges) =>
  request<CampusAssociation>("PATCH", `${config(o, s, c)}/campus-associations/${id}`, { body: { expected_row_version, ...changes } });

export const endCampusAssociation = (o: number, s: number, c: number, id: number, expected_row_version: number, effective_to: string) =>
  request<CampusAssociation>("POST", `${config(o, s, c)}/campus-associations/${id}/end`, { body: { expected_row_version, effective_to } });

export const retireCampusAssociation = (o: number, s: number, c: number, id: number, expected_row_version: number) =>
  request<CampusAssociation>("POST", `${config(o, s, c)}/campus-associations/${id}/retire`, { body: { expected_row_version } });

// ── Facility associations ────────────────────────────────────────────────────────────────
export const listFacilityAssociations = (o: number, s: number, c: number, includeRetired = true) =>
  request<{ items: FacilityAssociation[] }>("GET", `${config(o, s, c)}/facility-associations${retired(includeRetired)}`);

export const createFacilityAssociation = (
  o: number,
  s: number,
  c: number,
  body: TargetFields & { campus_id: number; facility_id: number; is_primary: boolean; effective_from: string; effective_to: string | null },
) => request<FacilityAssociation>("POST", `${config(o, s, c)}/facility-associations`, { body });

export const updateFacilityAssociation = (o: number, s: number, c: number, id: number, expected_row_version: number, changes: AssociationChanges) =>
  request<FacilityAssociation>("PATCH", `${config(o, s, c)}/facility-associations/${id}`, { body: { expected_row_version, ...changes } });

export const endFacilityAssociation = (o: number, s: number, c: number, id: number, expected_row_version: number, effective_to: string) =>
  request<FacilityAssociation>("POST", `${config(o, s, c)}/facility-associations/${id}/end`, { body: { expected_row_version, effective_to } });

export const retireFacilityAssociation = (o: number, s: number, c: number, id: number, expected_row_version: number) =>
  request<FacilityAssociation>("POST", `${config(o, s, c)}/facility-associations/${id}/retire`, { body: { expected_row_version } });

// ── Capacity plans ───────────────────────────────────────────────────────────────────────
export type CapacityScope = "SCHOOL" | "CLASS" | "STREAM" | "SECTION";
export const CAPACITY_SCOPES: CapacityScope[] = ["SCHOOL", "CLASS", "STREAM", "SECTION"];
export type CapacityStatus = "DRAFT" | "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | "SUPERSEDED" | "RETIRED";

export interface CapacityPlan {
  id: number;
  organization_id: number;
  school_id: number;
  academic_year_id: number;
  config_id: number;
  scope_level: CapacityScope;
  class_id: number | null;
  stream_id: number | null;
  section_id: number | null;
  campus_id: number | null;
  revision_number: number;
  supersedes_plan_id: number | null;
  planned_capacity: number;
  approved_capacity: number | null;
  effective_from: string;
  /** Inclusive, unlike an association's end. */
  effective_to: string | null;
  remarks: string | null;
  status: CapacityStatus;
  approval_request_id: number | null;
  created_by_user_id: number;
  approved_by_user_id: number | null;
  approved_at: string | null;
  row_version: number;
  /** Set on the list read only; null on mutation responses. */
  may_approve?: boolean | null;
  may_reject?: boolean | null;
}

export interface CapacityPlanFields {
  academic_year_id: number;
  config_id: number;
  scope_level: CapacityScope;
  class_id: number | null;
  stream_id: number | null;
  section_id: number | null;
  campus_id: number | null;
  planned_capacity: number;
  effective_from: string | null;
  effective_to: string | null;
  remarks: string | null;
}

export const listCapacityPlans = (o: number, s: number, q: { academicYearId?: number; includeHistory?: boolean } = {}) => {
  const search = new URLSearchParams();
  if (q.academicYearId) search.set("academic_year_id", String(q.academicYearId));
  if (q.includeHistory) search.set("include_history", "true");
  const text = search.toString();
  return request<{ items: CapacityPlan[] }>("GET", `${school(o, s)}/capacity-plans${text ? `?${text}` : ""}`);
};

export const createCapacityPlan = (o: number, s: number, body: CapacityPlanFields) =>
  request<CapacityPlan>("POST", `${school(o, s)}/capacity-plans`, { body });

export const updateCapacityPlan = (
  o: number,
  s: number,
  id: number,
  expected_row_version: number,
  changes: Partial<{ planned_capacity: number; effective_from: string; effective_to: string; remarks: string }>,
) => request<CapacityPlan>("PATCH", `${school(o, s)}/capacity-plans/${id}`, { body: { expected_row_version, ...changes } });

const action = (o: number, s: number, id: number, verb: string, body: Record<string, unknown>) =>
  request<CapacityPlan>("POST", `${school(o, s)}/capacity-plans/${id}/${verb}`, { body });

export const submitCapacityPlan = (o: number, s: number, id: number, expected_row_version: number, reason: string | null) =>
  action(o, s, id, "submit", { expected_row_version, reason });
export const approveCapacityPlan = (o: number, s: number, id: number, expected_row_version: number) =>
  action(o, s, id, "approve", { expected_row_version });
export const rejectCapacityPlan = (o: number, s: number, id: number, expected_row_version: number, remarks: string | null) =>
  action(o, s, id, "reject", { expected_row_version, remarks });
export const retireCapacityPlan = (o: number, s: number, id: number, expected_row_version: number, reason: string | null) =>
  action(o, s, id, "retire", { expected_row_version, reason });
export const reviseCapacityPlan = (
  o: number,
  s: number,
  id: number,
  expected_row_version: number,
  body: { planned_capacity: number; remarks: string | null; effective_from: string | null },
) => action(o, s, id, "revise", { expected_row_version, ...body });

export interface CapacityResolution {
  academic_year_id: number;
  as_of_date: string;
  inherited_aggregate_capacity: number | null;
  resolved_capacity: number | null;
  source_kind: string;
  resolved_scope: string | null;
  approval_status: string | null;
  is_authoritative: boolean;
  is_inherited: boolean;
  plan_id: number | null;
  broader_approved_constraint: Record<string, unknown> | null;
  broader_approved_constraints: Record<string, unknown>[];
  aggregate_advisory: Record<string, unknown> | null;
  physical_advisory: Record<string, unknown> | null;
}

export const resolveCapacity = (
  o: number,
  s: number,
  q: { academicYearId: number; classId?: number; streamId?: number; sectionId?: number; campusId?: number; asOf?: string },
) => {
  const search = new URLSearchParams({ academic_year_id: String(q.academicYearId) });
  if (q.classId) search.set("class_id", String(q.classId));
  if (q.streamId) search.set("stream_id", String(q.streamId));
  if (q.sectionId) search.set("section_id", String(q.sectionId));
  if (q.campusId) search.set("campus_id", String(q.campusId));
  if (q.asOf) search.set("as_of_date", q.asOf);
  return request<CapacityResolution>("GET", `${school(o, s)}/capacity-resolution?${search}`);
};
