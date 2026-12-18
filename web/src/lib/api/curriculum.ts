/**
 * Teaching mediums (SCH-023) and subjects, curriculum offerings and subject groups (SCH-024).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md. Eligibility, duplicates and history are decided by the server.
 */

import { request } from "./client";

const school = (o: number, s: number) => `/organizations/${o}/schools/${s}`;
const config = (o: number, s: number, c: number) => `${school(o, s)}/academic-configs/${c}`;

export type MasterStatus = "ACTIVE" | "INACTIVE" | "RETIRED";

export interface Medium {
  id: number;
  medium_code: string;
  name: string;
  description: string | null;
  is_default: boolean;
  status: MasterStatus;
  row_version: number;
}

export const listMediums = (o: number, s: number) => request<{ items: Medium[] }>("GET", `${school(o, s)}/teaching-mediums`);
export const createMedium = (o: number, s: number, body: { medium_code: string; name: string; description: string | null; is_default: boolean }) =>
  request<Medium>("POST", `${school(o, s)}/teaching-mediums`, { body });
/** An empty description clears it; omitted fields are unchanged. */
export const updateMedium = (
  o: number,
  s: number,
  mediumId: number,
  body: { expected_row_version: number; name?: string; description?: string; is_default?: boolean; status?: MasterStatus },
) => request<Medium>("PATCH", `${school(o, s)}/teaching-mediums/${mediumId}`, { body });

export type MediumTarget = "CONFIG" | "CLASS" | "STREAM" | "SECTION";

export interface MediumAssignment {
  id: number;
  medium_id: number;
  medium_code_snapshot: string | null;
  medium_name_snapshot: string | null;
  target_kind: MediumTarget;
  class_id: number | null;
  stream_id: number | null;
  section_id: number | null;
  is_primary: boolean;
  status: "ACTIVE" | "RETIRED";
  row_version: number;
}

export const listMediumAssignments = (o: number, s: number, c: number) =>
  request<{ items: MediumAssignment[] }>("GET", `${config(o, s, c)}/medium-assignments`);
export const createMediumAssignment = (
  o: number,
  s: number,
  c: number,
  body: Pick<MediumAssignment, "medium_id" | "target_kind" | "class_id" | "stream_id" | "section_id" | "is_primary">,
) => request<MediumAssignment>("POST", `${config(o, s, c)}/medium-assignments`, { body });
export const retireMediumAssignment = (o: number, s: number, c: number, assignmentId: number, expected_row_version: number) =>
  request<MediumAssignment>("POST", `${config(o, s, c)}/medium-assignments/${assignmentId}/retire`, { body: { expected_row_version } });

export const effectiveMediums = (o: number, s: number, c: number, q: { class_id?: number; stream_id?: number; section_id?: number }) => {
  const query = new URLSearchParams(Object.entries(q).flatMap(([k, v]) => (v ? [[k, String(v)]] : [])));
  return request<{ source_level: string; mediums: Medium[] }>("GET", `${config(o, s, c)}/effective-mediums?${query}`);
};

export type SubjectCategory = "CORE" | "LANGUAGE" | "ELECTIVE" | "CO_CURRICULAR" | "VOCATIONAL" | "SKILL" | "OTHER";

export interface Subject {
  id: number;
  subject_code: string;
  name: string;
  category: SubjectCategory;
  description: string | null;
  department_id: number | null;
  status: MasterStatus;
  row_version: number;
}

export const listSubjects = (o: number, s: number) => request<{ items: Subject[] }>("GET", `${school(o, s)}/subjects`);
export const createSubject = (
  o: number,
  s: number,
  body: { subject_code: string; name: string; category: SubjectCategory; description: string | null; department_id: number | null },
) => request<Subject>("POST", `${school(o, s)}/subjects`, { body });
/** A department can be changed but not removed: the server reads an absent value as unchanged. */
export const updateSubject = (
  o: number,
  s: number,
  subjectId: number,
  body: { expected_row_version: number; name?: string; category?: SubjectCategory; description?: string; department_id?: number; status?: MasterStatus },
) => request<Subject>("PATCH", `${school(o, s)}/subjects/${subjectId}`, { body });

export type OfferingType = "MANDATORY" | "ELECTIVE";

export interface Offering {
  id: number;
  subject_id: number;
  subject_code_snapshot: string;
  subject_name_snapshot: string;
  level_id: number | null;
  class_id: number | null;
  stream_id: number | null;
  section_id: number | null;
  offering_type: OfferingType;
  display_order: number;
  status: "ACTIVE" | "RETIRED";
  row_version: number;
}

export const listOfferings = (o: number, s: number, c: number) => request<{ items: Offering[] }>("GET", `${config(o, s, c)}/curriculum-offerings`);
export const createOffering = (
  o: number,
  s: number,
  c: number,
  body: Pick<Offering, "subject_id" | "level_id" | "class_id" | "stream_id" | "section_id" | "offering_type" | "display_order">,
) => request<Offering>("POST", `${config(o, s, c)}/curriculum-offerings`, { body });
export const updateOffering = (
  o: number,
  s: number,
  c: number,
  offeringId: number,
  body: { expected_row_version: number; offering_type: OfferingType; display_order: number },
) => request<Offering>("PATCH", `${config(o, s, c)}/curriculum-offerings/${offeringId}`, { body });
export const retireOffering = (o: number, s: number, c: number, offeringId: number, expected_row_version: number) =>
  request<Offering>("POST", `${config(o, s, c)}/curriculum-offerings/${offeringId}/retire`, { body: { expected_row_version } });

export type GroupKind = "MANDATORY_SET" | "ELECTIVE_GROUP";

export interface GroupMember {
  id: number;
  offering_id: number;
  display_order: number;
  status: "ACTIVE" | "RETIRED";
}

export interface SubjectGroup {
  id: number;
  group_code: string;
  name: string;
  group_kind: GroupKind;
  class_id: number | null;
  stream_id: number | null;
  min_select: number;
  max_select: number;
  display_order: number;
  status: "ACTIVE" | "RETIRED";
  row_version: number;
  /** Current members, in display order. */
  items: GroupMember[];
}

export const listGroups = (o: number, s: number, c: number) => request<{ items: SubjectGroup[] }>("GET", `${config(o, s, c)}/subject-groups`);
export const createGroup = (
  o: number,
  s: number,
  c: number,
  body: Pick<SubjectGroup, "group_code" | "name" | "group_kind" | "class_id" | "stream_id" | "min_select" | "max_select" | "display_order">,
) => request<SubjectGroup>("POST", `${config(o, s, c)}/subject-groups`, { body });
export const updateGroup = (
  o: number,
  s: number,
  c: number,
  groupId: number,
  body: { expected_row_version: number; name: string; min_select: number; max_select: number; display_order: number },
) => request<SubjectGroup>("PATCH", `${config(o, s, c)}/subject-groups/${groupId}`, { body });
export const retireGroup = (o: number, s: number, c: number, groupId: number, expected_row_version: number) =>
  request<SubjectGroup>("POST", `${config(o, s, c)}/subject-groups/${groupId}/retire`, { body: { expected_row_version } });
export const addGroupItem = (o: number, s: number, c: number, groupId: number, offering_id: number, display_order: number) =>
  request<{ id: number }>("POST", `${config(o, s, c)}/subject-groups/${groupId}/items`, { body: { offering_id, display_order } });
export const retireGroupItem = (o: number, s: number, c: number, groupId: number, itemId: number) =>
  request<{ id: number }>("POST", `${config(o, s, c)}/subject-groups/${groupId}/items/${itemId}/retire`);
