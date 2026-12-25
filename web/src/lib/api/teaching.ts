/**
 * Teaching assignments, teacher views, record exceptions and contact settings
 * (RBAC-014-R2 S1–S6). Field names follow the backend response models.
 */

import { request } from "./client";

const school = (o: number, s: number) => `/organizations/${o}/schools/${s}`;

function query(path: string, params: Record<string, string | number | boolean | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "" && value !== false) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `${path}?${text}` : path;
}

export type Responsibility = "CLASS_TEACHER" | "SUBJECT_TEACHER";

export interface TeachingAssignment {
  id: number;
  school_id: number;
  membership_id: number | null;
  teacher_name: string;
  staff_active: boolean;
  academic_year_id: number;
  responsibility: Responsibility;
  class_id: number;
  section_id: number | null;
  subject_id: number | null;
  starts_on: string;
  ends_on: string;
  status: "ACTIVE" | "ENDED" | "CANCELLED";
  state: "SCHEDULED" | "CURRENT" | "EXPIRED" | "ENDED" | "CANCELLED";
  reason: string;
  end_code: "ADMINISTRATIVE" | "LEFT_SCHOOL" | "BACK_ENTRY" | null;
  end_reason: string | null;
  row_version: number;
}

export interface TeachingStaff {
  membership_id: number;
  teacher_name: string | null;
}

export interface TeachingAssignmentIn {
  membership_id: number;
  academic_year_id: number;
  responsibility: Responsibility;
  class_id: number;
  section_id: number | null;
  subject_id: number | null;
  starts_on: string | null;
  ends_on: string | null;
  teacher_name?: string | null;
  reason: string;
}

export interface TeachingHistoryIn extends Omit<TeachingAssignmentIn, "membership_id" | "starts_on" | "ends_on"> {
  membership_id: number | null;
  starts_on: string;
  ends_on: string;
}

type Closing = { expected_row_version: number; reason: string };

export const listTeachingAssignments = (
  o: number,
  s: number,
  filter: { academicYearId?: number; membershipId?: number; includeClosed?: boolean; limit?: number; offset?: number } = {},
) =>
  request<{ items: TeachingAssignment[]; total: number }>(
    "GET",
    query(`${school(o, s)}/teaching-assignments`, {
      academic_year_id: filter.academicYearId,
      membership_id: filter.membershipId,
      include_closed: filter.includeClosed,
      limit: filter.limit,
      offset: filter.offset,
    }),
  );

export const listTeachingStaff = (o: number, s: number) =>
  request<{ items: TeachingStaff[]; total: number }>("GET", `${school(o, s)}/teaching-staff`);

export const createTeachingAssignment = (o: number, s: number, body: TeachingAssignmentIn) =>
  request<TeachingAssignment>("POST", `${school(o, s)}/teaching-assignments`, { body });

export const recordTeachingHistory = (o: number, s: number, body: TeachingHistoryIn) =>
  request<TeachingAssignment>("POST", `${school(o, s)}/teaching-assignments/history`, { body });

export const endTeachingAssignment = (o: number, s: number, id: number, body: Closing) =>
  request<TeachingAssignment>("POST", `${school(o, s)}/teaching-assignments/${id}/end`, { body });

export const cancelTeachingAssignment = (o: number, s: number, id: number, body: Closing) =>
  request<TeachingAssignment>("POST", `${school(o, s)}/teaching-assignments/${id}/cancel`, { body });

export const getWorkContact = (o: number, s: number, membershipId: number) =>
  request<{ membership_id: number; work_email: string | null; work_phone: string | null }>(
    "GET",
    `${school(o, s)}/teaching-staff/${membershipId}/work-contact`,
  );

export const setWorkContact = (
  o: number,
  s: number,
  membershipId: number,
  body: { work_email: string | null; work_phone: string | null },
) =>
  request<{ membership_id: number; work_email: string | null; work_phone: string | null }>(
    "PUT",
    `${school(o, s)}/teaching-staff/${membershipId}/work-contact`,
    { body },
  );

// --- Record exceptions ------------------------------------------------------------------------

export interface RecordAccess {
  id: number;
  school_id: number;
  membership_id: number;
  effect: "ALLOW" | "DENY";
  target_kind: "CLASS" | "SECTION" | "STUDENT";
  academic_year_id: number | null;
  class_id: number | null;
  section_id: number | null;
  student_id: number | null;
  starts_on: string;
  ends_on: string | null;
  state: string;
  reason: string;
  revoke_reason: string | null;
  row_version: number;
}

export interface RecordAccessIn {
  membership_id: number;
  effect: "ALLOW" | "DENY";
  target_kind: "CLASS" | "SECTION" | "STUDENT";
  academic_year_id: number | null;
  class_id: number | null;
  section_id: number | null;
  student_id: number | null;
  starts_on: string | null;
  ends_on: string | null;
  reason: string;
}

export const listRecordAccess = (
  o: number,
  s: number,
  filter: { membershipId?: number; includeRevoked?: boolean } = {},
) =>
  request<{ items: RecordAccess[] }>(
    "GET",
    query(`${school(o, s)}/record-access`, {
      membership_id: filter.membershipId,
      include_revoked: filter.includeRevoked,
    }),
  );

export const grantRecordAccess = (o: number, s: number, body: RecordAccessIn) =>
  request<RecordAccess>("POST", `${school(o, s)}/record-access`, { body });

export const revokeRecordAccess = (o: number, s: number, id: number, body: Closing) =>
  request<RecordAccess>("POST", `${school(o, s)}/record-access/${id}/revoke`, { body });

// --- Contact settings -------------------------------------------------------------------------

export interface TeacherAccessSetting {
  school_id: number;
  guardian_contacts_enabled: boolean;
  reviewed_at: string | null;
  reviewed_by_user_id: number | null;
  row_version: number;
}

export const getTeacherAccessSetting = (o: number, s: number) =>
  request<TeacherAccessSetting>("GET", `${school(o, s)}/teacher-access-setting`);

export const updateTeacherAccessSetting = (
  o: number,
  s: number,
  body: { guardian_contacts_enabled: boolean; restrictions_reviewed: boolean; expected_row_version: number },
) => request<TeacherAccessSetting>("PUT", `${school(o, s)}/teacher-access-setting`, { body });

export const setGuardianContactRestriction = (
  o: number,
  s: number,
  studentId: number,
  relationshipId: number,
  body: { expected_row_version: number; contact_restriction: "NONE" | "WITHHOLD"; reason: string | null },
) =>
  request<unknown>(
    "PUT",
    `${school(o, s)}/students/${studentId}/guardians/${relationshipId}/contact-restriction`,
    { body },
  );

// --- Teacher views ----------------------------------------------------------------------------

export interface TeacherRef {
  teacher_name: string;
  responsibility: Responsibility;
  section_id: number | null;
  subject_id: number | null;
  subject_name: string | null;
  left_school: boolean | null;
  work_email: string | null;
  work_phone: string | null;
  starts_on: string;
  ends_on: string;
}

export interface MyClass {
  academic_year_id: number;
  class_id: number;
  class_name: string | null;
  section_id: number | null;
  section_name: string | null;
  my_responsibilities: string[];
  teachers: TeacherRef[];
}

export interface ClassStudentPage {
  total: number;
  items: { student_id: number; full_name: string | null; academic_year_id: number; class_id: number; section_id: number | null }[];
}

export interface TeacherStudent {
  student_id: number;
  full_name: string;
  preferred_name: string | null;
  date_of_birth: string | null;
  gender: string | null;
  admission_no: string | null;
  academic_year_id: number;
  class_id: number;
  class_name: string | null;
  section_id: number | null;
  section_name: string | null;
  subjects: { subject_id: number; name: string | null }[];
  teachers: TeacherRef[];
}

export interface TeacherGuardian {
  name: string;
  relationship_type: string;
  mobile_number: string | null;
  email: string | null;
  contact_status: "AVAILABLE" | "RESTRICTED" | "NOT_ENABLED" | "NOT_PERMITTED";
}

export interface HistoryYear {
  academic_year_id: number;
  year_code: string;
  name: string;
  status: string;
  starts_on: string;
  ends_on: string;
}

export interface HistoryStudent {
  student_id: number;
  full_name: string | null;
  academic_year_id: number;
  placements: {
    class_id: number;
    class_name: string | null;
    section_id: number | null;
    section_name: string | null;
    from_date: string;
    to_date: string | null;
  }[];
  subjects: { subject_id: number; name: string | null }[];
  teachers: TeacherRef[];
}

export const listMyClasses = (o: number, s: number) =>
  request<{ items: MyClass[] }>("GET", `${school(o, s)}/my-classes`);

export const listMyStudents = (
  o: number,
  s: number,
  filter: { classId?: number; sectionId?: number; limit?: number; offset?: number } = {},
) =>
  request<ClassStudentPage>(
    "GET",
    query(`${school(o, s)}/my-students`, {
      class_id: filter.classId,
      section_id: filter.sectionId,
      limit: filter.limit,
      offset: filter.offset,
    }),
  );

export const getMyStudent = (o: number, s: number, studentId: number) =>
  request<TeacherStudent>("GET", `${school(o, s)}/my-students/${studentId}`);

export const listMyStudentGuardians = (o: number, s: number, studentId: number) =>
  request<{ items: TeacherGuardian[] }>("GET", `${school(o, s)}/my-students/${studentId}/guardians`);

export const listHistoryYears = (o: number, s: number) =>
  request<{ items: HistoryYear[] }>("GET", `${school(o, s)}/academic-history/years`);

export const listHistoryStudents = (o: number, s: number, yearId: number, limit = 50, offset = 0) =>
  request<ClassStudentPage>(
    "GET",
    query(`${school(o, s)}/academic-history/years/${yearId}/students`, { limit, offset }),
  );

export const getHistoryStudent = (o: number, s: number, yearId: number, studentId: number) =>
  request<HistoryStudent>("GET", `${school(o, s)}/academic-history/years/${yearId}/students/${studentId}`);

export const listHistoryTeachers = (o: number, s: number, yearId: number) =>
  request<{ items: (TeacherRef & { class_id: number })[] }>(
    "GET",
    `${school(o, s)}/academic-history/years/${yearId}/teachers`,
  );
