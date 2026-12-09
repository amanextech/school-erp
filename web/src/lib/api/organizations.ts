/**
 * Typed calls for the Trust endpoints (TRUST-001 to TRUST-007). Field names match
 * backend/app/api/schemas.py; tests/contract checks them against its OpenAPI.
 */

import { fetchAll, request, type ApiResult } from "./client";

export type { ApiFailure, ApiResult, FailureKind } from "./client";

export interface Organization {
  id: number;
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
  invited_email: string;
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
}

export interface Role {
  id: number;
  organization_id: number;
  role_code: string;
  display_name: string;
  is_system_role: boolean;
  status: "ACTIVE" | "INACTIVE";
  template_code: string | null;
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
  starts_at: string;
  ends_at: string | null;
  status: "ACTIVE" | "REVOKED";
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

export const appointFirstSuperAdmin = (id: number, login_email: string) =>
  request<SuperAdmin>("POST", `${org(id)}/super-admins/first`, { body: { login_email } });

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
export const listMembers = (id: number) => fetchAll<Member>(`${org(id)}/members`);

export const getMember = (id: number, membershipId: number) =>
  request<Member>("GET", `${org(id)}/members/${membershipId}`);

export const listMemberInvitations = (id: number) =>
  items(request<List<Invitation>>("GET", `${org(id)}/members/invitations`));

export const inviteMember = (
  id: number,
  body: {
    invited_email: string;
    role_id: number;
    scope_type: ScopeType;
    school_id: number | null;
    expires_at: string;
  },
) => request<Invitation>("POST", `${org(id)}/members/invitations`, { body });

export const revokeMemberInvitation = (id: number, invitationId: number) =>
  request<Invitation>("POST", `${org(id)}/members/invitations/${invitationId}/revoke`);

export const revokeMember = (id: number, membershipId: number, expected_row_version: number) =>
  request<Member>("POST", `${org(id)}/members/${membershipId}/revoke`, {
    body: { expected_row_version },
  });

// Roles, permissions and assignments
export const listPermissions = (id: number) =>
  items(request<List<Permission>>("GET", `${org(id)}/permissions`));

export const listRoles = (id: number) => fetchAll<Role>(`${org(id)}/roles`);

export const getRole = (id: number, roleId: number) =>
  request<Role>("GET", `${org(id)}/roles/${roleId}`);

export const createRole = (
  id: number,
  body: { role_code: string; display_name: string; permissions: string[] },
) => request<Role>("POST", `${org(id)}/roles`, { body });

export const updateRole = (
  id: number,
  roleId: number,
  body: {
    expected_row_version: number;
    display_name?: string;
    status?: "ACTIVE" | "INACTIVE";
    permissions?: string[];
  },
) => request<Role>("PATCH", `${org(id)}/roles/${roleId}`, { body });

export const listRoleAssignments = (id: number, filter: { membershipId?: number } = {}) =>
  fetchAll<RoleAssignment>(
    `${org(id)}/role-assignments`,
    filter.membershipId ? { membership_id: String(filter.membershipId) } : {},
  );

export const assignRole = (
  id: number,
  body: {
    membership_id: number;
    role_id: number;
    scope_type: ScopeType;
    school_id: number | null;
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
