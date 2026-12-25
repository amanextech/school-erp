/**
 * Typed calls for the Trust endpoints (TRUST-001 to TRUST-007). Field names match
 * backend/app/api/schemas.py; tests/contract checks them against its OpenAPI.
 */

import { fetchAll, request, type ApiResult, type Page } from "./client";

export type { ApiFailure, ApiResult, FailureKind } from "./client";

export type OrganizationType = "TRUST" | "STANDALONE_SCHOOL";

export interface Organization {
  id: number;
  organization_type: OrganizationType;
  /** PENDING until a standalone school's onboarding has finished; never operational then. */
  onboarding_status: "PENDING" | "COMPLETE";
  legal_name: string;
  display_name: string;
  timezone: string;
  contact_email: string | null;
  contact_phone: string | null;
  contact_address: string | null;
  status: "ACTIVE" | "INACTIVE";
  created_at: string;
  updated_at: string;
  row_version: number;
}

export type ProfileChanges = Partial<
  Pick<
    Organization,
    | "legal_name"
    | "display_name"
    | "timezone"
    | "contact_email"
    | "contact_phone"
    | "contact_address"
  >
>;

export interface SuperAdmin {
  assignment_id: number;
  organization_id: number;
  membership_id: number;
  user_id: number;
  login_email: string | null;
  assignment_status: "ACTIVE" | "REVOKED";
  membership_status: MembershipStatus;
  account_status: "ACTIVE" | "INACTIVE";
  starts_at: string;
  ends_at: string | null;
  created_at: string;
  row_version: number;
}

export type ScopeType = "TENANT" | "SCHOOL";

export interface Invitation {
  id: number;
  organization_id: number;
  /** Null for a mobile invitation (school staff only). */
  invited_email: string | null;
  invited_mobile?: string | null;
  role_id: number;
  scope_type: ScopeType;
  status: "PENDING" | "ACCEPTED" | "REVOKED";
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export type MembershipStatus = "ACTIVE" | "SUSPENDED" | "REVOKED";

export interface Member {
  membership_id: number;
  organization_id: number;
  user_id: number;
  login_email: string | null;
  membership_status: MembershipStatus;
  account_status: "ACTIVE" | "INACTIVE";
  first_name?: string | null;
  last_name?: string | null;
  joined_at: string | null;
  revoked_at: string | null;
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface Permission {
  id: number;
  code: string;
  resource: string;
  action: string;
  description: string;
  school_applicable: boolean;
  module_code: string;
  scope_applicability: "SCHOOL_APPLICABLE" | "TRUST_ONLY";
  protected_governance: boolean;
  access_administration: boolean;
  sensitive_data: boolean;
  governed_approval: boolean;
  general_delegation: "ELIGIBLE" | "REQUIRES_ACCESS_ADMIN_MANAGE" | "PROHIBITED";
  acting_authority_eligible: boolean;
  /** Record scopes the server enforces for this permission. */
  resource_scopes?: ("CAMPUS" | "DEPARTMENT" | "ACADEMIC_YEAR")[];
  approval_delegation: "UNDER_APPROVAL_POLICY" | "NOT_APPLICABLE";
}

export interface Role {
  id: number;
  organization_id: number;
  role_code: string;
  display_name: string;
  description?: string | null;
  is_system_role: boolean;
  scope_type?: ScopeType;
  school_id?: number | null;
  status: "ACTIVE" | "INACTIVE";
  template_code: string | null;
  source_template_version?: number | null;
  source_role_id?: number | null;
  active_assignment_count?: number | null;
  permissions: string[];
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface RoleAssignment {
  id: number;
  organization_id: number;
  membership_id: number;
  role_id: number;
  scope_type: ScopeType;
  school_id: number | null;
  /** The protected governing Principal appointment (PO-17). */
  is_governing_principal?: boolean;
  starts_at: string;
  ends_at: string | null;
  status: "ACTIVE" | "REVOKED";
  /** From the server's authorization clock; lists only. */
  effective_state?: "ACTIVE" | "SCHEDULED" | "EXPIRED" | "REVOKED" | "UNVERIFIED_TIME" | null;
  created_at: string;
  updated_at: string;
  row_version: number;
}

type List<T> = { items: T[]; total: number };

const org = (id: number) => `/organizations/${id}`;

const items = async <T>(pending: Promise<ApiResult<List<T>>>): Promise<ApiResult<T[]>> => {
  const result = await pending;
  return result.ok ? { ok: true, data: result.data.items } : result;
};

// Trust records, registration, profile and lifecycle
export const listOrganizations = () => fetchAll<Organization>("/organizations");

export const getOrganization = (id: number) => request<Organization>("GET", org(id));

export const registerOrganization = (
  body: { legal_name: string; display_name: string; timezone: string },
  idempotencyKey: string,
) =>
  request<Organization>("POST", "/organizations", {
    body,
    headers: { "Idempotency-Key": idempotencyKey },
  });

export const updateOrganization = (
  id: number,
  expected_row_version: number,
  changes: ProfileChanges,
) => request<Organization>("PATCH", org(id), { body: { expected_row_version, ...changes } });

export const setOrganizationActive = (
  id: number,
  active: boolean,
  body: { expected_row_version: number; reason: string },
) => request<Organization>("POST", `${org(id)}/${active ? "activate" : "deactivate"}`, { body });

// Super Administrators
export const listSuperAdmins = (id: number) =>
  items(request<List<SuperAdmin>>("GET", `${org(id)}/super-admins`));

/**
 * Appoints by invitation: no account or membership exists until the person signs in with
 * this email address verified and accepts (see `listMyInvitations`).
 */
export const appointFirstSuperAdmin = (id: number, login_email: string) =>
  request<Invitation>("POST", `${org(id)}/super-admins/first`, { body: { login_email } });

export const listSuperAdminInvitations = (id: number) =>
  items(request<List<Invitation>>("GET", `${org(id)}/super-admins/invitations`));

export const inviteSuperAdmin = (id: number, body: { invited_email: string; expires_at: string }) =>
  request<Invitation>("POST", `${org(id)}/super-admins/invitations`, { body });

export const revokeSuperAdminInvitation = (id: number, invitationId: number) =>
  request<Invitation>("POST", `${org(id)}/super-admins/invitations/${invitationId}/revoke`);

export const revokeSuperAdmin = (id: number, assignmentId: number, expected_row_version: number) =>
  request<SuperAdmin>("POST", `${org(id)}/super-admins/${assignmentId}/revoke`, {
    body: { expected_row_version },
  });

// Staff memberships
export const listMembers = (id: number, schoolId?: number) =>
  fetchAll<Member>(`${org(id)}/members`, schoolId ? { school_id: String(schoolId) } : {});

export const getMember = (id: number, membershipId: number, schoolId?: number) =>
  request<Member>("GET", `${org(id)}/members/${membershipId}${schoolId ? `?school_id=${schoolId}` : ""}`);

export const listMemberInvitations = (id: number, schoolId?: number) =>
  items(
    request<List<Invitation>>(
      "GET",
      `${org(id)}/members/invitations${schoolId ? `?school_id=${schoolId}` : ""}`,
    ),
  );

export const inviteMember = (
  id: number,
  body: {
    invited_email?: string;
    /** School staff only: the server refuses a number for any other role. */
    invited_mobile?: string;
    role_id: number;
    scope_type: ScopeType;
    school_id: number | null;
    expires_at: string;
  },
) => request<Invitation>("POST", `${org(id)}/members/invitations`, { body });

/** Sends the notice for a pending invitation again; the server limits how often. */
export const resendInvitationNotice = (id: number, invitationId: number) =>
  request<Invitation>("POST", `${org(id)}/members/invitations/${invitationId}/notify`);

export const revokeMemberInvitation = (id: number, invitationId: number) =>
  request<Invitation>("POST", `${org(id)}/members/invitations/${invitationId}/revoke`);

export const revokeMember = (id: number, membershipId: number, expected_row_version: number) =>
  request<Member>("POST", `${org(id)}/members/${membershipId}/revoke`, {
    body: { expected_row_version },
  });

const changeMemberStatus = (action: "suspend" | "restore") =>
  (id: number, membershipId: number, expected_row_version: number) =>
    request<Member>("POST", `${org(id)}/members/${membershipId}/${action}`, { body: { expected_row_version } });

export const suspendMember = changeMemberStatus("suspend");
export const restoreMember = changeMemberStatus("restore");

export interface MembershipRemovalImpact {
  membership_id: number;
  school_id: number | null;
  role_assignments: number;
  personal_additions: number;
  delegations: number;
  teaching_assignments: number;
  blockers: string[];
}

/** Read-only: what a removal (from the Trust, or from one School) would end now. */
export const previewMemberRemoval = (id: number, membershipId: number, schoolId?: number) =>
  request<MembershipRemovalImpact>(
    "GET",
    `${org(id)}/members/${membershipId}/removal-impact${schoolId ? `?school_id=${schoolId}` : ""}`,
  );

export const listGoverningPrincipals = (id: number, schoolId: number) =>
  items(request<List<RoleAssignment>>("GET", `${org(id)}/schools/${schoolId}/governing-principals`));

/** Ends this person's roles and dependent access at one School only (RBAC-021). */
export const removeSchoolStaff = (id: number, schoolId: number, membershipId: number) =>
  request<List<RoleAssignment>>("POST", `${org(id)}/schools/${schoolId}/members/${membershipId}/remove`);

// Roles, permissions and assignments
export const listPermissions = (id: number, schoolId?: number) =>
  items(
    request<List<Permission>>(
      "GET",
      `${org(id)}/permissions${schoolId ? `?school_id=${schoolId}` : ""}`,
    ),
  );

export const listRoles = (id: number, schoolId?: number) =>
  fetchAll<Role>(`${org(id)}/roles`, schoolId ? { school_id: String(schoolId) } : {});

export const getRole = (id: number, roleId: number, schoolId?: number) =>
  request<Role>("GET", `${org(id)}/roles/${roleId}${schoolId ? `?school_id=${schoolId}` : ""}`);

export const createRole = (
  id: number,
  body: {
    role_code: string;
    display_name: string;
    description?: string | null;
    scope_type?: ScopeType;
    school_id?: number | null;
    permissions: string[];
  },
) => request<Role>("POST", `${org(id)}/roles`, { body });

export const updateRole = (
  id: number,
  roleId: number,
  body: {
    expected_row_version: number;
    display_name?: string;
    description?: string | null;
    status?: "ACTIVE" | "INACTIVE";
    permissions?: string[];
  },
) => request<Role>("PATCH", `${org(id)}/roles/${roleId}`, { body });

export const listRoleAssignments = (
  id: number,
  filter: { membershipId?: number; roleId?: number; schoolId?: number } = {},
) =>
  fetchAll<RoleAssignment>(`${org(id)}/role-assignments`, {
    ...(filter.membershipId ? { membership_id: String(filter.membershipId) } : {}),
    ...(filter.roleId ? { role_id: String(filter.roleId) } : {}),
    ...(filter.schoolId ? { school_id: String(filter.schoolId) } : {}),
  });

export const assignRole = (
  id: number,
  body: {
    membership_id: number;
    role_id: number;
    scope_type: ScopeType;
    school_id: number | null;
    starts_at?: string | null;
    ends_at: string | null;
  },
) => request<RoleAssignment>("POST", `${org(id)}/role-assignments`, { body });

export const revokeRoleAssignment = (
  id: number,
  assignmentId: number,
  expected_row_version: number,
) =>
  request<RoleAssignment>("POST", `${org(id)}/role-assignments/${assignmentId}/revoke`, {
    body: { expected_row_version },
  });

// --- Standalone-school onboarding (TRUST-014) ---------------------------------------
export interface SchoolDetails {
  school_code: string;
  legal_name: string;
  display_name: string;
  timezone: string;
  contact_email?: string | null;
  contact_phone?: string | null;
  contact_address?: string | null;
}

/**
 * One call creates (or resumes) the organization and its single school. Retrying with
 * the same Idempotency-Key resumes after a failure; a new key for the same school is a
 * conflict, so a key must be kept for as long as the same details are being sent.
 */
export const onboardStandaloneSchool = (body: SchoolDetails, idempotencyKey: string) =>
  request<{ organization: Organization; school: School }>("POST", "/organizations/standalone-school", {
    body,
    headers: { "Idempotency-Key": idempotencyKey },
  });

// --- Schools (minimum needed by the Trust Foundation) -------------------------------
export interface School {
  id: number;
  organization_id: number;
  school_code: string;
  legal_name: string;
  display_name: string;
  /** The School's own zone, or null when it inherits the organization's. */
  timezone?: string | null;
  /** What the server actually resolves for this School. */
  effective_timezone?: string | null;
  timezone_inherited?: boolean | null;
  contact_email: string | null;
  contact_phone: string | null;
  contact_address: string | null;
  status: "ACTIVE" | "INACTIVE";
  created_at: string;
  updated_at: string;
  row_version: number;
}

export const pageSchools = (id: number, limit: number, offset: number) =>
  request<Page<School>>("GET", `${org(id)}/schools?limit=${limit}&offset=${offset}`);

export const getSchool = (id: number, schoolId: number) =>
  request<School>("GET", `${org(id)}/schools/${schoolId}`);

export const createSchool = (
  id: number,
  body: { school_code: string; legal_name: string; display_name: string },
) => request<School>("POST", `${org(id)}/schools`, { body });

export type SchoolProfileChanges = Partial<
  Pick<School, "legal_name" | "display_name" | "contact_email" | "contact_phone" | "contact_address">
>;

export const updateSchool = (
  id: number,
  schoolId: number,
  expected_row_version: number,
  changes: SchoolProfileChanges,
) =>
  request<School>("PATCH", `${org(id)}/schools/${schoolId}`, {
    body: { expected_row_version, ...changes },
  });

export interface Campus {
  id: number;
  organization_id: number;
  campus_code: string | null;
  name: string;
  address_json: Record<string, unknown> | null;
  status: "ACTIVE" | "INACTIVE";
  created_at: string;
  updated_at: string;
  row_version: number;
}

export const listSchoolCampuses = (id: number, schoolId: number, limit = 25, offset = 0) =>
  request<Page<Campus>>(
    "GET",
    `${org(id)}/schools/${schoolId}/campuses?limit=${limit}&offset=${offset}`,
  );

export const getSchoolCampus = (id: number, schoolId: number, campusId: number) =>
  request<Campus>("GET", `${org(id)}/schools/${schoolId}/campuses/${campusId}`);

// --- Support access (TRUST-012) -------------------------------------------------------
export interface SupportGrant {
  id: number;
  organization_id: number;
  scope_type: ScopeType;
  school_id: number | null;
  operator_id: number;
  authorized_by_membership_id: number;
  reason: string;
  actions: string[];
  status: "ACTIVE" | "REVOKED" | "EXPIRED" | "SCHEDULED";
  starts_at: string;
  expires_at: string;
  revoked_at: string | null;
  revoked_by_membership_id: number | null;
  renews_grant_id: number | null;
  correlation_id: string;
  created_at: string;
  row_version: number;
}

export const listSupportGrants = (id: number) =>
  request<{ items: SupportGrant[]; total: number }>("GET", `${org(id)}/support-grants`);

export const authorizeSupportGrant = (
  id: number,
  body: {
    operator_user_id: number;
    reason: string;
    actions: string[];
    scope_type: ScopeType;
    school_id: number | null;
    expires_at: string;
  },
  idempotencyKey: string,
) =>
  request<SupportGrant>("POST", `${org(id)}/support-grants`, {
    body,
    headers: { "Idempotency-Key": idempotencyKey },
  });

export const revokeSupportGrant = (id: number, grantId: number) =>
  request<SupportGrant>("POST", `${org(id)}/support-grants/${grantId}/revoke`);

// --- Approvals (TRUST-013) --------------------------------------------------------------
export type ApprovalStatus = "PENDING" | "APPROVED" | "REJECTED" | "CANCELLED" | "EXPIRED";

export interface ApprovalType {
  request_type: string;
  description: string;
  target_kinds: string[];
  actions: string[];
  scopes: ScopeType[];
  create_permission: string;
  approve_permission: string;
  default_validity_seconds: number;
  max_validity_seconds: number;
}

export interface ApprovalRequest {
  id: number;
  organization_id: number;
  scope_type: ScopeType;
  school_id: number | null;
  request_type: string;
  target_kind: string;
  target_id: number | null;
  requested_action: string;
  payload_json: Record<string, unknown> | null;
  reason: string;
  required_permission: string;
  requested_by_user_id: number;
  status: ApprovalStatus;
  expires_at: string | null;
  decided_at: string | null;
  decided_by_user_id: number | null;
  decision_remarks: string | null;
  executed_at: string | null;
  executed_by_user_id: number | null;
  correlation_id: string;
  created_at: string;
  updated_at: string;
  row_version: number;
  /**
   * Hints for the screen, filled by the list and detail reads only; a mutation response carries null,
   * so re-read before offering another action. The server checks every action again.
   */
  may_decide?: boolean | null;
  /** The capacity plan this request governs, on the detail read only. */
  capacity_plan?: {
    id: number;
    status: string;
    row_version: number;
    may_approve: boolean;
    may_reject: boolean;
  } | null;
}

export interface ApprovalDecision {
  id: number;
  actor_user_id: number;
  decision: string;
  remarks: string | null;
  created_at: string;
}

export const listApprovalTypes = (id: number) =>
  request<{ items: ApprovalType[]; total: number }>("GET", `${org(id)}/approvals/types`);

export const pageApprovals = (
  id: number,
  query: { status?: ApprovalStatus | ""; schoolId?: number; limit: number; offset: number },
) => {
  const params = new URLSearchParams({ limit: String(query.limit), offset: String(query.offset) });
  if (query.status) params.set("status", query.status);
  if (query.schoolId) params.set("school_id", String(query.schoolId));
  return request<Page<ApprovalRequest>>("GET", `${org(id)}/approvals?${params}`);
};

export const getApproval = (id: number, requestId: number, schoolId?: number) =>
  request<{ request: ApprovalRequest; history: ApprovalDecision[] }>(
    "GET",
    `${org(id)}/approvals/${requestId}${schoolId ? `?school_id=${schoolId}` : ""}`,
  );

export const decideApproval = (
  id: number,
  requestId: number,
  decision: "approve" | "reject" | "cancel",
  remarks: string | null,
) =>
  request<ApprovalRequest>("POST", `${org(id)}/approvals/${requestId}/${decision}`, {
    body: { remarks },
  });

export const createApproval = (
  id: number,
  body: {
    request_type: string;
    target_kind: string;
    target_id: number | null;
    requested_action: string;
    reason: string;
    scope_type: ScopeType;
    school_id: number | null;
  },
  idempotencyKey: string,
) =>
  request<ApprovalRequest>("POST", `${org(id)}/approvals`, {
    body,
    headers: { "Idempotency-Key": idempotencyKey },
  });

/** SCH-004: deactivate or reactivate a School; the reason is required and recorded by the server. */
export const transitionSchool = (
  id: number,
  schoolId: number,
  body: { target_status: "ACTIVE" | "INACTIVE"; reason: string; expected_row_version: number },
) => request<School>("POST", `${org(id)}/schools/${schoolId}/lifecycle`, { body });

export interface WorkingDay {
  target_date: string;
  timezone: string;
  is_working_day: boolean;
  resolution_source: string;
  from_historical_record: boolean;
  operating_windows: {
    campus_id?: number | null;
    shift_code: string;
    name: string;
    start_time_local: string;
    end_time_local: string;
  }[];
}

/** SCH-019: the server's read-only working-day answer for a School-local date. */
export const getWorkingDay = (id: number, schoolId: number, targetDate: string, campusId?: number | null) =>
  request<WorkingDay>(
    "GET",
    `${org(id)}/schools/${schoolId}/working-day-resolution?target_date=${encodeURIComponent(targetDate)}${campusId ? `&campus_id=${campusId}` : ""}`,
  );
