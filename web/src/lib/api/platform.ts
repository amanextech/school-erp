/**
 * Platform Administration reads (GROUP-C-PLATFORM-OPERATIONS-001; backend app/api/platform.py).
 *
 * Platform registry metadata only: organizations, schools, overview metrics, the operator
 * directory, platform audit events and support grants as the platform sees them. No private
 * institutional record is returned by any of these. The server checks an active platform role
 * on every request; the screens only decide what to show.
 */

import { request } from "./client";

export type LifecycleStatus = "ACTIVE" | "INACTIVE";

export interface RegistryOrganization {
  id: number;
  legal_name: string;
  display_name: string;
  organization_type: "TRUST" | "STANDALONE_SCHOOL" | string;
  status: LifecycleStatus | string;
  onboarding_status: "PENDING" | "COMPLETE" | string;
  created_at: string;
  updated_at: string;
  row_version: number;
  school_count: number;
}

export interface RegistryOrganizationDetail extends RegistryOrganization {
  timezone: string;
  contact_email: string | null;
  contact_phone: string | null;
  contact_address: string | null;
  administrator_state: "NONE" | "INVITED" | "APPOINTED" | string;
  schools: { id: number; school_code: string; display_name: string; status: string }[];
}

export interface RegistryPage<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
  status_counts: Record<string, number>;
}

export interface RegistrySchool {
  id: number;
  school_code: string;
  legal_name: string;
  display_name: string;
  status: LifecycleStatus | string;
  organization_type: string;
  created_at: string;
  updated_at: string;
  row_version: number;
  organization: { id: number; display_name: string; organization_type: string; status: string };
}

export interface RegistrySchoolDetail extends RegistrySchool {
  contact_email: string | null;
  contact_phone: string | null;
  contact_address: string | null;
}

export interface PlatformMetrics {
  registered_trusts: number;
  standalone_school_organizations: number;
  registered_organizations: number;
  registered_schools: number;
  active_operators: number;
  pending_actions: number;
  pending_onboarding: number;
  pending_operator_activation: number;
  pending_actions_definition: string;
}

export interface PlatformOperator {
  user_id: number;
  first_name: string | null;
  last_name: string | null;
  username: string | null;
  operator_status: string;
  account_status: string;
  roles: string[];
  is_owner: boolean;
  activation_state: "ACTIVE" | "PENDING_CREDENTIALS" | "PENDING_EMAIL" | "INACTIVE" | string;
  created_at: string;
}

export interface OperatorDirectory {
  items: PlatformOperator[];
  total: number;
  active: number;
  pending: number;
  inactive: number;
}

export interface AuditActor {
  type: string;
  user_id: number | null;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
}

export interface AuditEvent {
  id: number;
  occurred_at: string;
  action_code: string;
  category: string;
  outcome: string;
  subject_kind: string;
  subject_id: number;
  organization_id: number | null;
  correlation_id: string;
  actor: AuditActor;
}

export interface AuditEventDetail extends AuditEvent {
  changes: Record<string, unknown> | null;
}

export interface AuditSummary {
  audit_events: number;
  security_events: number;
  operator_changes: number;
}

export interface PlatformSupportGrant {
  id: number;
  organization_id: number;
  organization_name: string;
  scope_type: string;
  school_id: number | null;
  operator_user_id: number;
  operator_username: string | null;
  operator_first_name: string | null;
  operator_last_name: string | null;
  reason: string;
  starts_at: string;
  expires_at: string;
  revoked_at: string | null;
  state: "SCHEDULED" | "ACTIVE" | "EXPIRED" | "REVOKED" | string;
  actions: string[];
}

export interface PlatformSupportGrants {
  items: PlatformSupportGrant[];
  counts: Record<string, number>;
  scope: "ALL" | "OWN" | string;
}

/** Query string from the set values only. */
function query(values: Record<string, string | number | null | undefined>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

export const PAGE_SIZE = 20;

export const listRegistryOrganizations = (filters: {
  search?: string;
  status?: string;
  offset?: number;
}) =>
  request<RegistryPage<RegistryOrganization> & { onboarding_pending: number }>(
    "GET",
    `/platform/organizations${query({ ...filters, limit: PAGE_SIZE })}`,
  );

export const getRegistryOrganization = (id: number) =>
  request<RegistryOrganizationDetail>("GET", `/platform/organizations/${id}`);

export const listRegistrySchools = (filters: {
  search?: string;
  status?: string;
  organization_id?: number;
  offset?: number;
}) =>
  request<RegistryPage<RegistrySchool>>(
    "GET",
    `/platform/schools${query({ ...filters, limit: PAGE_SIZE })}`,
  );

export const getRegistrySchool = (id: number) =>
  request<RegistrySchoolDetail>("GET", `/platform/schools/${id}`);

export const getPlatformMetrics = () => request<PlatformMetrics>("GET", "/platform/metrics");

export const listPlatformOperators = () => request<OperatorDirectory>("GET", "/platform/operators");

export const listAuditEvents = (filters: {
  category?: string;
  search?: string;
  from?: string;
  to?: string;
  limit?: number;
  offset?: number;
}) =>
  request<{ items: AuditEvent[]; total: number; limit: number; offset: number }>(
    "GET",
    `/platform/audit-events${query({ limit: PAGE_SIZE, ...filters })}`,
  );

export const getAuditEvent = (id: number) =>
  request<AuditEventDetail>("GET", `/platform/audit-events/${id}`);

export const getAuditSummary = () => request<AuditSummary>("GET", "/platform/audit-events/summary");

export const listPlatformSupportGrants = () =>
  request<PlatformSupportGrants>("GET", "/platform/support-grants");

/** The signed-in account's own first and last name (PATCH /auth/me/profile). */
export const updateOwnName = (body: { first_name: string; last_name: string }) =>
  request<{ first_name: string | null; last_name: string | null }>("PATCH", "/auth/me/profile", {
    body,
  });

export const AUDIT_CATEGORIES: [code: string, label: string][] = [
  ["AUTHENTICATION", "Authentication"],
  ["OPERATORS", "Operator Administration"],
  ["ORGANIZATIONS", "Organization Lifecycle"],
  ["LEGAL", "Legal Publications"],
  ["SUPPORT", "Support Access"],
  ["PRIVACY", "Privacy Requests"],
  ["ACCOUNT_SAFETY", "Account Safety"],
  ["OTHER", "Other"],
];

export const auditCategoryLabel = (code: string) =>
  AUDIT_CATEGORIES.find(([c]) => c === code)?.[1] ?? code;

/** "First Last" from stored profile names, or null (never a username or email). */
export function personName(first: string | null, last: string | null) {
  const name = [first, last].map((part) => part?.trim()).filter(Boolean).join(" ");
  return name || null;
}
