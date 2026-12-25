/**
 * Student Foundation clients for STU-001, 002, 003, 007, 024 and 027. They mirror the published
 * OpenAPI document (`tests/contract/openapi.json`). Every route is School-scoped: a student is only
 * reached through the School that holds a record of them, and who may see or change what is decided
 * by the server. This module holds no permission logic.
 */

import { request, type ApiResult } from "./client";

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

// --- identity (STU-001, STU-024) --------------------------------------------------------------

export interface Identity {
  version_number: number;
  full_name: string;
  given_name: string | null;
  family_name: string | null;
  preferred_name: string | null;
  date_of_birth: string | null;
  change_kind: string;
  correction_reason: string | null;
  valid_from: string;
  superseded_at: string | null;
}

export interface PersonalDetail {
  gender: string | null;
  contact_phone: string | null;
  contact_email: string | null;
  address_json: Record<string, unknown> | null;
  row_version: number;
}

export interface Student {
  id: number;
  organization_id: number;
  status: string;
  record_status: string;
  origin_school_id: number;
  row_version: number;
  identity: Identity;
  personal: PersonalDetail | null;
}

export interface StudentCreate {
  full_name: string;
  given_name?: string | null;
  family_name?: string | null;
  preferred_name?: string | null;
  date_of_birth?: string | null;
  duplicate_acknowledgement_reason?: string | null;
}

export const createStudent = (o: number, s: number, body: StudentCreate) =>
  request<Student>("POST", students(o, s), { body });

export const getStudent = (o: number, s: number, studentId: number) =>
  request<Student>("GET", `${students(o, s)}/${studentId}`);

// --- search (STU-007) -------------------------------------------------------------------------

export interface EnrollmentBrief {
  enrollment_id: number;
  academic_year_id: number;
  status: string;
  class_id: number | null;
  stream_id: number | null;
  section_id: number | null;
  campus_id: number | null;
}

export interface StudentHit {
  student_id: number;
  full_name: string;
  student_status: string;
  record_status: string;
  admission_no: string | null;
  gr_no: string | null;
  enrollment: EnrollmentBrief | null;
}

export interface StudentSearchPage {
  total: number;
  limit: number;
  offset: number;
  items: StudentHit[];
}

export type StudentSort = "name" | "admission_no" | "gr_no" | "student_id";

export interface StudentFilters {
  q?: string;
  admission_no?: string;
  gr_no?: string;
  record_status?: "ACTIVE" | "ENDED" | "";
  academic_year_id?: number | "";
  class_id?: number | "";
  section_id?: number | "";
  stream_id?: number | "";
  campus_id?: number | "";
  sort?: StudentSort;
}

export const searchStudents = (
  o: number,
  s: number,
  filters: StudentFilters,
  limit: number,
  offset: number,
): Promise<ApiResult<StudentSearchPage>> =>
  request<StudentSearchPage>(
    "GET",
    `${students(o, s)}/search${qs({
      q: filters.q?.trim(),
      admission_no: filters.admission_no?.trim(),
      gr_no: filters.gr_no?.trim(),
      record_status: filters.record_status,
      academic_year_id: filters.academic_year_id,
      class_id: filters.class_id,
      section_id: filters.section_id,
      stream_id: filters.stream_id,
      campus_id: filters.campus_id,
      sort: filters.sort ?? "name",
      limit,
      offset,
    })}`,
  );

// --- personal and sensitive details (STU-002) --------------------------------------------------

export interface PersonalDetailChange {
  expected_row_version?: number | null;
  gender?: string | null;
  contact_phone?: string | null;
  contact_email?: string | null;
  address?: Record<string, unknown> | null;
}

export const updatePersonalDetails = (o: number, s: number, studentId: number, body: PersonalDetailChange) =>
  request<PersonalDetail>("PATCH", `${students(o, s)}/${studentId}/personal-details`, { body });

export interface SensitiveDetail {
  blood_group: string | null;
  special_needs_note: string | null;
  row_version: number;
}

export const getSensitiveDetails = (o: number, s: number, studentId: number) =>
  request<SensitiveDetail | null>("GET", `${students(o, s)}/${studentId}/sensitive-details`, { nullable: true });

export const updateSensitiveDetails = (
  o: number,
  s: number,
  studentId: number,
  body: { expected_row_version?: number | null; blood_group?: string | null; special_needs_note?: string | null },
) => request<SensitiveDetail>("PATCH", `${students(o, s)}/${studentId}/sensitive-details`, { body });

// --- identity corrections and history (STU-024) ------------------------------------------------

export const listIdentityVersions = (o: number, s: number, studentId: number) =>
  request<{ items: Identity[] }>("GET", `${students(o, s)}/${studentId}/identity-versions`);

export interface IdentityCorrection {
  expected_version_number: number;
  reason: string;
  full_name?: string | null;
  given_name?: string | null;
  family_name?: string | null;
  preferred_name?: string | null;
  date_of_birth?: string | null;
}

export const correctIdentity = (o: number, s: number, studentId: number, body: IdentityCorrection) =>
  request<Identity>("POST", `${students(o, s)}/${studentId}/identity-corrections`, { body });

// --- duplicate detection and review (STU-024) ---------------------------------------------------

export interface DuplicateCandidate {
  student_id: number;
  basis: string;
  similarity_permille: number;
  name: string;
  masked: boolean;
  birth_year: number | null;
  date_of_birth: string | null;
}

export const checkDuplicates = (o: number, s: number, body: { full_name: string; date_of_birth?: string | null }) =>
  request<{ candidates: DuplicateCandidate[] }>("POST", `${school(o, s)}/student-duplicate-checks`, { body });

export type DuplicateOutcome = "NOT_DUPLICATE" | "CONFIRMED_DUPLICATE" | "WITHDRAWN";

export interface DuplicateCase {
  id: number;
  status: string;
  match_basis: string;
  similarity_permille: number;
  students: DuplicateCandidate[];
  decided_by_user_id: number | null;
  decided_at: string | null;
  decision_reason: string | null;
  row_version: number;
}

export interface DuplicateCasePage {
  items: DuplicateCase[];
  total: number;
}

export const scanForDuplicates = (o: number, s: number, studentId: number) =>
  request<DuplicateCasePage>("POST", `${students(o, s)}/${studentId}/duplicate-scan`);

export const listDuplicateCases = (o: number, s: number, status: string, limit: number, offset: number) =>
  request<DuplicateCasePage>("GET", `${school(o, s)}/student-duplicate-cases${qs({ status, limit, offset })}`);

export const decideDuplicateCase = (
  o: number,
  s: number,
  caseId: number,
  body: { expected_row_version: number; outcome: DuplicateOutcome; reason: string },
) => request<DuplicateCase>("POST", `${school(o, s)}/student-duplicate-cases/${caseId}/decision`, { body });

// --- documents (STU-002) -------------------------------------------------------------------------

export const DOCUMENT_CATEGORIES = [
  ["BIRTH_CERTIFICATE", "Birth certificate"],
  ["PREVIOUS_SCHOOL_RECORD", "Previous school record"],
  ["MEDICAL_RECORD", "Medical record"],
  ["PHOTOGRAPH", "Photograph"],
  ["OTHER", "Other"],
] as const;

export type DocumentVerification = "INSTITUTION_PROVIDED" | "INTERNALLY_REVIEWED" | "EXTERNALLY_VERIFIED";

export interface StudentDocument {
  id: number;
  student_id: number;
  category: string;
  title: string;
  status: string;
  current_version_number: number;
  verification_status: DocumentVerification;
  verified_at: string | null;
  row_version: number;
}

export interface DocumentVersion {
  id: number;
  version_number: number;
  display_filename: string;
  media_type: string;
  file_size_bytes: number;
  scan_status: string;
  change_reason: string;
  created_at: string;
}

export interface DocumentDetail {
  document: StudentDocument;
  versions: DocumentVersion[];
}

export type DownloadedFile = { blob: Blob; filename: string };

export const listDocuments = (o: number, s: number, studentId: number) =>
  request<{ items: StudentDocument[] }>("GET", `${students(o, s)}/${studentId}/documents`);

export const getDocument = (o: number, s: number, studentId: number, documentId: number) =>
  request<DocumentDetail>("GET", `${students(o, s)}/${studentId}/documents/${documentId}`);

export function uploadDocument(
  o: number,
  s: number,
  studentId: number,
  input: { category: string; title: string; change_reason: string; file: File },
): Promise<ApiResult<DocumentDetail>> {
  const form = new FormData();
  form.set("category", input.category);
  form.set("title", input.title);
  form.set("change_reason", input.change_reason);
  form.set("file", input.file);
  return request<DocumentDetail>("POST", `${students(o, s)}/${studentId}/documents`, { body: form });
}

export function uploadDocumentVersion(
  o: number,
  s: number,
  studentId: number,
  documentId: number,
  input: { file: File; change_reason: string; expected_row_version: number },
): Promise<ApiResult<DocumentDetail>> {
  const form = new FormData();
  form.set("file", input.file);
  form.set("change_reason", input.change_reason);
  form.set("expected_row_version", String(input.expected_row_version));
  return request<DocumentDetail>("POST", `${students(o, s)}/${studentId}/documents/${documentId}/versions`, {
    body: form,
  });
}

export const downloadDocument = (o: number, s: number, studentId: number, documentId: number, versionId?: number) =>
  request<DownloadedFile>(
    "GET",
    `${students(o, s)}/${studentId}/documents/${documentId}/download${qs({ version_id: versionId })}`,
    { as: "blob" },
  );

export const verifyDocument = (
  o: number,
  s: number,
  studentId: number,
  documentId: number,
  body: { expected_row_version: number; verification_status: DocumentVerification },
) => request<StudentDocument>("POST", `${students(o, s)}/${studentId}/documents/${documentId}/verify`, { body });

export const retireDocument = (
  o: number,
  s: number,
  studentId: number,
  documentId: number,
  body: { expected_row_version: number },
) => request<StudentDocument>("POST", `${students(o, s)}/${studentId}/documents/${documentId}/retire`, { body });

// --- related persons, guardians and emergency contacts (STU-003, STU-027) ---------------------------

export interface PersonInput {
  full_name: string;
  mobile_number?: string | null;
  email?: string | null;
  alternate_number?: string | null;
  address?: Record<string, unknown> | null;
}

export interface RelatedPerson {
  id: number;
  full_name: string;
  status: string;
  mobile_number: string | null;
  email: string | null;
  alternate_number: string | null;
  address: Record<string, unknown> | null;
  origin_school_id: number;
  row_version: number;
}

export interface PersonSummary {
  id: number;
  full_name: string;
  status: string;
}

export const createRelatedPerson = (o: number, s: number, body: PersonInput) =>
  request<RelatedPerson>("POST", `${school(o, s)}/related-persons`, { body });

/** Names only: a search never returns a contact detail. */
export const searchRelatedPersons = (o: number, s: number, q: string, limit = 10, offset = 0) =>
  request<{ items: PersonSummary[] }>("GET", `${school(o, s)}/related-persons${qs({ q, limit, offset })}`);

export const getRelatedPerson = (o: number, s: number, personId: number) =>
  request<RelatedPerson>("GET", `${school(o, s)}/related-persons/${personId}`);

export const updateRelatedPerson = (
  o: number,
  s: number,
  personId: number,
  body: PersonInput & { expected_row_version: number; status?: "ACTIVE" | "INACTIVE" | null },
) => request<RelatedPerson>("PATCH", `${school(o, s)}/related-persons/${personId}`, { body });

export const RELATIONSHIP_TYPES = [
  ["MOTHER", "Mother"],
  ["FATHER", "Father"],
  ["LEGAL_GUARDIAN", "Legal guardian"],
  ["STEP_PARENT", "Step-parent"],
  ["GRANDPARENT", "Grandparent"],
  ["SIBLING", "Sibling"],
  ["RELATIVE", "Relative"],
  ["OTHER", "Other"],
] as const;

export type RelationshipType = (typeof RELATIONSHIP_TYPES)[number][0];
export type GuardianVerification = "UNVERIFIED" | "VERIFIED" | "REJECTED";

export interface Guardian {
  /** WITHHOLD keeps this contact from teachers and others without guardian management (RBAC-014). */
  contact_restriction?: "NONE" | "WITHHOLD";
  id: number;
  student_id: number;
  person: RelatedPerson;
  relationship_type: string;
  status: string;
  is_primary: boolean;
  started_on: string;
  ended_on: string | null;
  verification_status: string;
  verified_by_user_id: number | null;
  verified_at: string | null;
  evidence_document_id: number | null;
  is_current: boolean;
  row_version: number;
}

export const listGuardians = (o: number, s: number, studentId: number) =>
  request<{ items: Guardian[] }>("GET", `${students(o, s)}/${studentId}/guardians?include_history=true`);

export const addGuardian = (
  o: number,
  s: number,
  studentId: number,
  body: {
    person_id?: number | null;
    new_person?: PersonInput | null;
    relationship_type: RelationshipType;
    is_primary: boolean;
    started_on?: string | null;
  },
) => request<Guardian>("POST", `${students(o, s)}/${studentId}/guardians`, { body });

export const updateGuardian = (
  o: number,
  s: number,
  studentId: number,
  relationshipId: number,
  body: { expected_row_version: number; relationship_type?: RelationshipType; started_on?: string | null },
) => request<Guardian>("PATCH", `${students(o, s)}/${studentId}/guardians/${relationshipId}`, { body });

export const verifyGuardian = (
  o: number,
  s: number,
  studentId: number,
  relationshipId: number,
  body: { expected_row_version: number; outcome: GuardianVerification; evidence_document_id?: number | null },
) => request<Guardian>("POST", `${students(o, s)}/${studentId}/guardians/${relationshipId}/verify`, { body });

export const setPrimaryGuardian = (
  o: number,
  s: number,
  studentId: number,
  relationshipId: number,
  body: { expected_row_version: number; primary: boolean },
) => request<Guardian>("POST", `${students(o, s)}/${studentId}/guardians/${relationshipId}/primary`, { body });

export const endGuardian = (
  o: number,
  s: number,
  studentId: number,
  relationshipId: number,
  body: { expected_row_version: number; ended_on?: string | null },
) => request<Guardian>("POST", `${students(o, s)}/${studentId}/guardians/${relationshipId}/end`, { body });

export interface EmergencyContact {
  id: number;
  student_id: number;
  person: RelatedPerson;
  relationship_label: string;
  priority: number;
  is_authorized_pickup: boolean;
  status: string;
  started_on: string;
  ended_on: string | null;
  is_current: boolean;
  row_version: number;
}

export const listEmergencyContacts = (o: number, s: number, studentId: number) =>
  request<{ items: EmergencyContact[] }>("GET", `${students(o, s)}/${studentId}/emergency-contacts?include_history=true`);

export const addEmergencyContact = (
  o: number,
  s: number,
  studentId: number,
  body: {
    person_id?: number | null;
    new_person?: PersonInput | null;
    relationship_label: string;
    priority: number;
    is_authorized_pickup: boolean;
    started_on?: string | null;
  },
) => request<EmergencyContact>("POST", `${students(o, s)}/${studentId}/emergency-contacts`, { body });

export const updateEmergencyContact = (
  o: number,
  s: number,
  studentId: number,
  contactId: number,
  body: {
    expected_row_version: number;
    relationship_label?: string;
    priority?: number;
    is_authorized_pickup?: boolean;
  },
) => request<EmergencyContact>("PATCH", `${students(o, s)}/${studentId}/emergency-contacts/${contactId}`, { body });

export const endEmergencyContact = (
  o: number,
  s: number,
  studentId: number,
  contactId: number,
  body: { expected_row_version: number; ended_on?: string | null },
) => request<EmergencyContact>("POST", `${students(o, s)}/${studentId}/emergency-contacts/${contactId}/end`, { body });
