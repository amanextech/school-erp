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
  activation_state: "ACTIVE" | "PENDING_CREDENTIALS" | "PENDING_EMAIL" | "NO_ROLES" | "INACTIVE" | string;
  created_at: string;
}

export interface OperatorDirectory {
  items: PlatformOperator[];
  total: number;
  limit?: number;
  offset?: number;
  active: number;
  pending: number;
  inactive: number;
  no_roles?: number;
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
  state: "SCHEDULED" | "ACTIVE" | "EXPIRED" | "REVOKED" | "INEFFECTIVE" | string;
  actions: string[];
}

export interface PlatformSupportGrants {
  items: PlatformSupportGrant[];
  total?: number;
  limit?: number;
  offset?: number;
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

export const listPlatformOperators = (filters: { limit?: number; offset?: number } = {}) =>
  request<OperatorDirectory>("GET", `/platform/operators${query(filters)}`);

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

export const listPlatformSupportGrants = (
  filters: { state?: string; limit?: number; offset?: number } = {},
) => request<PlatformSupportGrants>("GET", `/platform/support-grants${query(filters)}`);

// --- PLAT-024: First-administrator invitation history ---------------------------------

export interface AdminInvitation {
  id: number;
  organization_id: number;
  purpose: string;
  recipient_masked: string;
  status: "PENDING" | "ACCEPTED" | "REVOKED" | "EXPIRED" | string;
  created_at: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  issuer_user_id: number | null;
  issuer_username: string | null;
  issuer_first_name: string | null;
  issuer_last_name: string | null;
}

export const listOrganizationAdminInvitations = (
  organizationId: number,
  filters: { status?: string; limit?: number; offset?: number } = {},
) =>
  request<RegistryPage<AdminInvitation>>(
    "GET",
    `/platform/organizations/${organizationId}/administrator-invitations${query({
      limit: PAGE_SIZE,
      ...filters,
    })}`,
  );

// --- PLAT-026: Platform Operator invitations ------------------------------------------

export interface OperatorInvitation {
  id: number;
  recipient_masked: string;
  roles: string[];
  status: "PENDING" | "ACCEPTED" | "REVOKED" | "EXPIRED" | string;
  created_at: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  revocation_reason: string | null;
  superseded_by_invitation_id: number | null;
  delivery_status?: "DISPATCHING" | "DISPATCHED" | "FAILED" | string | null;
  delivery_attempts?: number;
  last_delivery_attempt_at?: string | null;
  last_delivery_error?: string | null;
  accepted_user_id: number | null;
  issuer_user_id: number;
  issuer_username: string | null;
  issuer_first_name: string | null;
  issuer_last_name: string | null;
}

export const listOperatorInvitations = (
  filters: { status?: string; limit?: number; offset?: number } = {},
) =>
  request<RegistryPage<OperatorInvitation>>(
    "GET",
    `/platform/operator-invitations${query({ limit: PAGE_SIZE, ...filters })}`,
  );

export const getOperatorInvitation = (id: number) =>
  request<OperatorInvitation>("GET", `/platform/operator-invitations/${id}`);

export const issueOperatorInvitation = (body: { email: string; roles: string[] }) =>
  request<OperatorInvitation>("POST", "/platform/operator-invitations", { body });

export const resendOperatorInvitation = (id: number) =>
  request<OperatorInvitation>("POST", `/platform/operator-invitations/${id}/resend`);

export const retryOperatorInvitationDelivery = (id: number) =>
  request<OperatorInvitation>("POST", `/platform/operator-invitations/${id}/retry-delivery`);

export const revokeOperatorInvitation = (id: number, body: { reason: string }) =>
  request<OperatorInvitation>("POST", `/platform/operator-invitations/${id}/revoke`, { body });

export const acceptOperatorInvitation = (body: { token: string }) =>
  request<{ operator_id: number; user_id: number; roles: string[]; invitation_id: number }>(
    "POST",
    "/platform/operator-invitations/accept",
    { body },
  );

// --- PLAT-027 & PLAT-028: Operator lifecycle & roles ----------------------------------

export interface PlatformRoleCatalogueEntry {
  role_code: string;
  label: string;
  description: string;
}

export interface OperatorRoleAssignment {
  id: number;
  role_code: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface OperatorRolesDetail {
  user_id: number;
  active_roles: string[];
  assignments: OperatorRoleAssignment[];
}

export const activatePlatformOperator = (userId: number, body: { reason: string }) =>
  request<{ user_id: number; operator_status: string }>(
    "POST",
    `/platform/operators/${userId}/activate`,
    { body },
  );

export const suspendPlatformOperator = (userId: number, body: { reason: string }) =>
  request<{ user_id: number; operator_status: string }>(
    "POST",
    `/platform/operators/${userId}/suspend`,
    { body },
  );

export const listPlatformRoles = () =>
  request<{ items: PlatformRoleCatalogueEntry[] }>("GET", "/platform/roles");

export const getOperatorRoles = (userId: number) =>
  request<OperatorRolesDetail>("GET", `/platform/operators/${userId}/roles`);

export const grantOperatorRole = (
  userId: number,
  body: { role_code: string; reason: string },
) => request<OperatorRolesDetail>("POST", `/platform/operators/${userId}/roles/grant`, { body });

export const revokeOperatorRole = (
  userId: number,
  body: { role_code: string; reason: string },
) => request<OperatorRolesDetail>("POST", `/platform/operators/${userId}/roles/revoke`, { body });

// --- PLAT-030: Privileged operator recovery & sole-admin recovery cases ---------------

export interface OperatorRecoveryStatus {
  user_id: number;
  operator_status: string;
  account_status: string;
  has_verified_email: boolean;
  has_verified_mobile: boolean;
  has_password_credential: boolean;
  active_roles: string[];
  active_session_count: number;
  self_service_recovery_eligible: boolean;
  authority_verified: boolean;
}

export interface RecoveryCase {
  id: number;
  organization_id: number;
  emergency_suspension_id: number;
  membership_id: number;
  case_reference: string;
  justification: string;
  outcome: string;
  status: "REQUESTED" | "APPROVED" | "REJECTED" | string;
  identity_status: string;
  requested_by_operator_id: number;
  decided_by_operator_id: number | null;
  decided_at: string | null;
  decision_reason: string | null;
  executed_by_operator_id?: number | null;
  executed_at?: string | null;
  execution_expires_at?: string | null;
  replacement_invitation_id?: number | null;
  created_at: string;
}

export const getOperatorRecoveryStatus = (userId: number) =>
  request<OperatorRecoveryStatus>("GET", `/platform/operators/${userId}/recovery-status`);

export const resetOperatorRecoverySessions = (userId: number, body: { reason: string }) =>
  request<{ user_id: number; revoked_sessions: number; self_service_recovery_eligible: boolean }>(
    "POST",
    `/platform/operators/${userId}/recovery-reset`,
    { body },
  );

export const listRecoveryCases = (
  filters: { organization_id?: number; status?: string; limit?: number; offset?: number } = {},
) =>
  request<{ items: RecoveryCase[]; total: number; limit: number; offset: number }>(
    "GET",
    `/platform/recovery-cases${query({ limit: PAGE_SIZE, ...filters })}`,
  );

export const createRecoveryCase = (body: {
  organization_id: number;
  suspension_id: number;
  case_reference: string;
  justification: string;
  outcome?: string;
}) => request<RecoveryCase>("POST", "/platform/recovery-cases", { body });

export const decideRecoveryCase = (
  caseId: number,
  body: { decision: "APPROVED" | "REJECTED"; reason: string },
) => request<RecoveryCase>("POST", `/platform/recovery-cases/${caseId}/decisions`, { body });

export const executeRecoveryCase = (
  caseId: number,
  body: { identity_evidence_reference: string; reason: string; replacement_email?: string },
) => request<RecoveryCase>("POST", `/platform/recovery-cases/${caseId}/execute`, { body });

// --- PLAT-032: Platform security events -----------------------------------------------

export interface SecurityFeedEvent {
  event_id: string;
  source: string;
  raw_id: number;
  category: string;
  event_type: string;
  occurred_at: string;
  outcome: string;
  actor_type: string;
  actor_id: number | null;
  subject_kind: string | null;
  subject_id: number | null;
  organization_id: number | null;
  reason_code: string | null;
  correlation_id: string;
  summary: string;
}

export const listPlatformSecurityEvents = (
  filters: {
    category?: string;
    event_type?: string;
    outcome?: string;
    organization_id?: number;
    from?: string;
    to?: string;
    limit?: number;
    offset?: number;
  } = {},
) =>
  request<{ items: SecurityFeedEvent[]; total: number; limit: number; offset: number }>(
    "GET",
    `/platform/security-events${query({ limit: PAGE_SIZE, ...filters })}`,
  );

// --- PLAT-034: Emergency suspension & review ------------------------------------------

export interface SuspensionReview {
  id: number;
  emergency_suspension_id: number;
  reviewer_operator_id: number;
  outcome: "CONTINUE" | "RELEASE" | string;
  reason: string;
  correlation_id: string;
  reviewed_at: string;
}

export interface EmergencySuspension {
  id: number;
  organization_id: number;
  user_id: number;
  incident_reference: string;
  reason: string;
  confidential: boolean;
  status: "ACTIVE" | "RELEASED" | string;
  suspended_by_operator_id: number;
  created_at: string;
  review_due_at: string | null;
  review_state: string;
  released_at: string | null;
  released_by_operator_id: number | null;
  review_note: string | null;
  release_review_id: number | null;
}

export interface EmergencySuspensionDetail extends EmergencySuspension {
  reviews: SuspensionReview[];
}

export interface OverdueSuspension {
  suspension_id: number;
  organization_id: number;
  incident_reference: string;
  review_due_at: string;
}

export const listEmergencySuspensions = (
  filters: { organization_id?: number; status?: string; limit?: number; offset?: number } = {},
) =>
  request<{ items: EmergencySuspension[]; total: number; limit: number; offset: number }>(
    "GET",
    `/platform/emergency-suspensions${query({ limit: PAGE_SIZE, ...filters })}`,
  );

export const listOverdueEmergencySuspensions = (
  filters: { limit?: number; offset?: number } = {},
) =>
  request<{ items: OverdueSuspension[]; total: number; limit: number; offset: number }>(
    "GET",
    `/platform/emergency-suspensions/overdue${query(filters)}`,
  );

export const getEmergencySuspension = (id: number) =>
  request<EmergencySuspensionDetail>("GET", `/platform/emergency-suspensions/${id}`);

export const createEmergencySuspension = (body: {
  organization_id: number;
  user_id: number;
  incident_reference: string;
  reason: string;
  confidential?: boolean;
}) => request<EmergencySuspensionDetail>("POST", "/platform/emergency-suspensions", { body });

export const reviewEmergencySuspension = (
  id: number,
  body: { outcome: "CONTINUE" | "RELEASE"; reason: string },
) => request<SuspensionReview>("POST", `/platform/emergency-suspensions/${id}/reviews`, { body });

// --- PLAT-035: Platform approvals overview --------------------------------------------

export interface ApprovalOverviewItem {
  id: number;
  organization_id: number;
  organization_name: string;
  scope_type: string;
  school_id: number | null;
  category: string;
  requested_action: string;
  status: string;
  submitted_at: string;
  expires_at: string | null;
  completed_at: string | null;
  pending_seconds: number | null;
  correlation_id: string;
}

export const listPlatformApprovals = (
  filters: {
    organization_id?: number;
    category?: string;
    status?: string;
    from?: string;
    to?: string;
    limit?: number;
    offset?: number;
  } = {},
) =>
  request<RegistryPage<ApprovalOverviewItem>>(
    "GET",
    `/platform/approvals${query({ limit: PAGE_SIZE, ...filters })}`,
  );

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

// --- PLATFORM_PRIVACY: Platform-account privacy requests (16.1) ---------------------------

export interface PlatformPrivacyRequest {
  id: number;
  request_type: string;
  status: string;
  summary: string;
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface PlatformPrivacyRequestDetail extends PlatformPrivacyRequest {
  events: { id: number; event_type: string; created_at: string; note: string | null }[];
  requester: { user_id: number; username: string | null; first_name: string | null; last_name: string | null };
}

export const listPlatformPrivacyRequests = (
  filters: { status?: string; limit?: number; offset?: number } = {},
) =>
  request<{ items: PlatformPrivacyRequest[]; total: number; limit: number; offset: number }>(
    "GET",
    `/platform/privacy-requests${query(filters)}`,
  );

export const getPlatformPrivacyRequest = (requestId: number) =>
  request<PlatformPrivacyRequestDetail>("GET", `/platform/privacy-requests/${requestId}`);

export const transitionPlatformPrivacyRequest = (
  requestId: number,
  body: { to_status: string; note: string; expected_row_version: number },
) =>
  request<PlatformPrivacyRequest>("POST", `/platform/privacy-requests/${requestId}/transition`, {
    body,
  });

// --- AUTH-028: authentication alerts and maintenance runs -----------------------------

export interface SecurityAlert {
  alert: string;
  count: number;
  threshold: number;
  window_minutes: number;
  user_id: number | null;
  first_at: string;
  last_at: string;
}

export interface MaintenanceRun {
  ran_at: string;
  outcome: string;
  detail: string;
}

export const listSecurityAlerts = () =>
  request<{ items: SecurityAlert[] }>("GET", "/platform/security-alerts");

export const listMaintenanceRuns = (limit = 20) =>
  request<{ items: MaintenanceRun[] }>("GET", `/platform/authentication-maintenance?limit=${limit}`);
