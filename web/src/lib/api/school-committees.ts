/**
 * School committees, institutional people, appointments and their supporting documents (SCH-028).
 * Mirrors docs/FOUNDATION-API-REFERENCE.md ("School committees and appointments").
 * An appointment is a record of an office held. It creates no sign-in account, role, membership or
 * permission. Lifecycle rules, overlap checks and document security stay on the server.
 */

import { request } from "./client";
import type { DocumentEvidenceLink } from "./school-documents";

const base = (o: number, s: number) => `/organizations/${o}/schools/${s}`;
const qs = (params: Record<string, string | undefined>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) search.set(key, value);
  const text = search.toString();
  return text ? `?${text}` : "";
};

/** The committee types the server accepts; it checks the value again. */
export const COMMITTEE_TYPES = [
  "SMC",
  "PTA",
  "ACADEMIC_COMMITTEE",
  "DISCIPLINARY_COMMITTEE",
  "FINANCE_COMMITTEE",
  "GOVERNING_BODY",
  "BOARD_OF_TRUSTEES",
  "MANAGING_COMMITTEE",
  "ADVISORY_BODY",
  "CUSTOM",
] as const;

export const COMMITTEE_STATUSES = ["ACTIVE", "INACTIVE", "RETIRED"] as const;

export interface Committee {
  id: number;
  organization_id: number;
  scope_type: string;
  school_id: number | null;
  body_code: string;
  name: string;
  body_type: string;
  description: string | null;
  status: string;
  row_version: number;
}

export interface CommitteePerson {
  id: number;
  organization_id: number;
  person_type: "INSTITUTIONAL_MEMBER" | "EXTERNAL_PERSON";
  full_name: string;
  /** Contact details and notes come back only for people who may manage committees. */
  contact_email: string | null;
  contact_phone: string | null;
  notes: string | null;
  membership_id: number | null;
  status: string;
  row_version: number;
}

export interface CommitteeAppointment {
  id: number;
  organization_id: number;
  body_id: number;
  person_id: number;
  designation: string;
  is_office_bearer: boolean;
  appointed_on: string;
  effective_from: string;
  effective_to: string | null;
  tenure_label: string | null;
  supporting_doc_ref: string | null;
  end_reason: string | null;
  status: string;
  row_version: number;
}

export const listCommittees = (o: number, s: number, status?: string) =>
  request<{ items: Committee[] }>("GET", `${base(o, s)}/committees${qs({ status })}`);

export const createCommittee = (
  o: number,
  s: number,
  body: { body_code: string; name: string; body_type: string; description?: string | null },
) => request<Committee>("POST", `${base(o, s)}/committees`, { body });

export const updateCommittee = (
  o: number,
  s: number,
  id: number,
  body: { expected_row_version: number; name?: string | null; description?: string | null; status?: string | null },
) => request<Committee>("PATCH", `${base(o, s)}/committees/${id}`, { body });

export const listCommitteePeople = (o: number, s: number) =>
  request<{ items: CommitteePerson[] }>("GET", `${base(o, s)}/committee-people`);

export const createCommitteePerson = (
  o: number,
  s: number,
  body: {
    person_type: string;
    full_name: string;
    membership_id?: number | null;
    contact_email?: string | null;
    contact_phone?: string | null;
    notes?: string | null;
  },
) => request<CommitteePerson>("POST", `${base(o, s)}/committee-people`, { body });

export const listCommitteeAppointments = (o: number, s: number, bodyId: number, status?: string) =>
  request<{ items: CommitteeAppointment[] }>("GET", `${base(o, s)}/committees/${bodyId}/appointments${qs({ status })}`);

export const createCommitteeAppointment = (
  o: number,
  s: number,
  bodyId: number,
  body: {
    person_id: number;
    designation: string;
    appointed_on: string;
    effective_from: string;
    effective_to?: string | null;
    is_office_bearer?: boolean;
    tenure_label?: string | null;
  },
) => request<CommitteeAppointment>("POST", `${base(o, s)}/committees/${bodyId}/appointments`, { body });

export const endCommitteeAppointment = (
  o: number,
  s: number,
  bodyId: number,
  appointmentId: number,
  body: { expected_row_version: number; effective_to: string; end_reason: string },
) => request<CommitteeAppointment>("POST", `${base(o, s)}/committees/${bodyId}/appointments/${appointmentId}/end`, { body });

export const listAppointmentDocuments = (o: number, s: number, bodyId: number, appointmentId: number) =>
  request<{ items: DocumentEvidenceLink[] }>("GET", `${base(o, s)}/committees/${bodyId}/appointments/${appointmentId}/documents`);

export const attachAppointmentDocument = (
  o: number,
  s: number,
  bodyId: number,
  appointmentId: number,
  body: { document_id: number; document_version_id?: number | null; link_role?: string },
) => request<DocumentEvidenceLink>("POST", `${base(o, s)}/committees/${bodyId}/appointments/${appointmentId}/documents`, { body });
