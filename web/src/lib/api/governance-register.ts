/**
 * Trust governance register (TRUST-016): governing bodies, members and appointments.
 * Mirrors docs/FOUNDATION-API-REFERENCE.md ("Governing bodies, members and appointments").
 * Representatives are appointments flagged `is_authorized_representative`; there is no
 * separate representative record. Validation and lifecycle rules stay on the server.
 */

import { request } from "./client";

const base = (organizationId: number) => `/organizations/${organizationId}/governance-register`;
const qs = (params: Record<string, string | number | boolean | null | undefined>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "" && value !== false) search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
};

export interface Body {
  id: number;
  organization_id: number;
  body_code: string;
  name: string;
  body_type: string;
  description: string | null;
  established_on: string | null;
  status: string;
  row_version: number;
}

export interface GovMember {
  id: number;
  organization_id: number;
  person_type: string;
  full_name: string;
  contact_email: string | null;
  contact_phone: string | null;
  occupation: string | null;
  correspondence_address: string | null;
  notes: string | null;
  membership_id: number | null;
  status: string;
  row_version: number;
}

export interface Appointment {
  id: number;
  organization_id: number;
  body_id: number;
  person_id: number;
  designation: string;
  is_office_bearer: boolean;
  is_authorized_representative: boolean;
  representation_purpose: string | null;
  appointed_on: string;
  effective_from: string;
  effective_to: string | null;
  planned_effective_to: string | null;
  tenure_label: string | null;
  appointment_reference: string | null;
  notes: string | null;
  status: string;
  tenure_state: string;
  cessation_kind: string | null;
  end_reason: string | null;
  row_version: number;
}

export interface RegisterBody {
  body: Body;
  appointments: Appointment[];
}

export interface Register {
  today: string;
  as_of: string;
  bodies: RegisterBody[];
}

export interface GovOptions {
  body_types: string[];
  suggested_designations: string[];
  cessation_kinds: string[];
  tenure_states: string[];
}

export type AppointmentFilters = {
  body_id?: number;
  person_id?: number;
  state?: string;
  as_of?: string;
  representatives_only?: boolean;
  office_bearers_only?: boolean;
};

export const getGovOptions = (o: number) => request<GovOptions>("GET", `${base(o)}/options`);

export const getRegister = (o: number, asOf?: string) =>
  request<Register>("GET", `${base(o)}/overview${qs({ as_of: asOf })}`);

export const listBodies = (o: number, status?: string) =>
  request<{ items: Body[] }>("GET", `${base(o)}/bodies${qs({ status })}`);

export const createBody = (
  o: number,
  body: { body_code: string; name: string; body_type: string; description?: string | null; established_on?: string | null },
) => request<Body>("POST", `${base(o)}/bodies`, { body });


export const updateBody = (
  o: number,
  id: number,
  body: { expected_row_version: number; name?: string; body_type?: string; description?: string | null; established_on?: string | null },
) => request<Body>("PATCH", `${base(o)}/bodies/${id}`, { body });

export const retireBody = (o: number, id: number, expected_row_version: number) =>
  request<Body>("POST", `${base(o)}/bodies/${id}/retire`, { body: { expected_row_version } });

export const listGovMembers = (o: number, status?: string) =>
  request<{ items: GovMember[] }>("GET", `${base(o)}/members${qs({ status })}`);

export const createGovMember = (
  o: number,
  body: {
    full_name: string;
    contact_email?: string | null;
    contact_phone?: string | null;
    occupation?: string | null;
    correspondence_address?: string | null;
    notes?: string | null;
    membership_id?: number | null;
  },
) => request<GovMember>("POST", `${base(o)}/members`, { body });


export const updateGovMember = (
  o: number,
  id: number,
  body: {
    expected_row_version: number;
    full_name?: string;
    contact_email?: string | null;
    contact_phone?: string | null;
    occupation?: string | null;
    correspondence_address?: string | null;
    notes?: string | null;
    status?: string;
  },
) => request<GovMember>("PATCH", `${base(o)}/members/${id}`, { body });

export const listAppointments = (o: number, filters: AppointmentFilters = {}) =>
  request<{ as_of: string | null; items: Appointment[] }>("GET", `${base(o)}/appointments${qs(filters)}`);

export const createAppointment = (
  o: number,
  body: {
    body_id: number;
    person_id: number;
    designation: string;
    effective_from: string;
    effective_to?: string | null;
    appointed_on?: string | null;
    is_office_bearer?: boolean;
    is_authorized_representative?: boolean;
    representation_purpose?: string | null;
    appointment_reference?: string | null;
    tenure_label?: string | null;
    notes?: string | null;
  },
) => request<Appointment>("POST", `${base(o)}/appointments`, { body });


export const updateAppointment = (
  o: number,
  id: number,
  body: {
    expected_row_version: number;
    appointment_reference?: string | null;
    notes?: string | null;
    tenure_label?: string | null;
    is_office_bearer?: boolean | null;
    representation_purpose?: string | null;
    effective_to?: string | null;
    change_reason?: string | null;
  },
) => request<Appointment>("PATCH", `${base(o)}/appointments/${id}`, { body });

export const endAppointment = (
  o: number,
  id: number,
  body: { expected_row_version: number; cessation_kind: string; cessation_date: string; reason?: string | null },
) => request<Appointment>("POST", `${base(o)}/appointments/${id}/end`, { body });

export const cancelAppointment = (
  o: number,
  id: number,
  body: { expected_row_version: number; reason: string },
) => request<Appointment>("POST", `${base(o)}/appointments/${id}/cancel`, { body });
