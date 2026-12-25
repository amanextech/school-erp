/**
 * Typed API clients for all 29 RBAC operations introduced in migrations 0044–0047
 * (RBAC-FE-001). Field names match the explicit Pydantic response models verified
 * against `web/tests/contract/openapi.json` (608 operations).
 *
 * Reuses the shared `request` helper so HttpOnly session cookies, CSRF headers,
 * memory-only `X-Workspace-Context`, and error normalization apply consistently.
 */

import { request, type ApiResult } from "./client";
import type { Role, ScopeType } from "./organizations";

export type ExtendedScopeType =
  | "TENANT"
  | "SCHOOL"
  | "CAMPUS"
  | "DEPARTMENT"
  | "ACADEMIC_YEAR";

export type ModuleEntitlementState =
  | "MANDATORY"
  | "ACTIVE"
  | "SCHEDULED"
  | "EXPIRED"
  | "RESTRICTED"
  | "REVOKED"
  | "NEVER_ENTITLED"
  | "TIME_UNVERIFIED";

export type DelegationKind =
  | "GENERAL_PERMISSION"
  | "ACTING_AUTHORITY"
  | "APPROVAL_AUTHORITY";

export type DelegationEffectiveState =
  | "ACTIVE"
  | "SCHEDULED"
  | "EXPIRED"
  | "REVOKED"
  | "UNVERIFIED_TIME"
  | "INEFFECTIVE";

export interface SodWarning {
  rule_code: string;
  display_name: string;
  severity: "ADVISORY" | "MANDATORY";
  permission_a_code: string;
  permission_b_code: string;
}

// --- Role Templates, Role Copy & Impact Preview (5 operations) ----------------

export interface RoleTemplate {
  template_code: string;
  display_name: string;
  description: string;
  scope_type: string;
  version: number;
  status: string;
  is_product_template: boolean;
  permissions: string[];
}

export interface RoleTemplateList {
  items: RoleTemplate[];
  total: number;
}

export interface RoleTemplateCopyIn {
  role_code: string;
  display_name: string;
  description?: string | null;
  scope_type?: ScopeType;
  school_id?: number | null;
  permissions?: string[] | null;
}

export interface RoleCopyIn {
  role_code: string;
  display_name: string;
  description?: string | null;
  scope_type?: ScopeType;
  school_id?: number | null;
  /** Omitted: the source role's permissions unchanged. */
  permissions?: string[] | null;
}

export interface RoleImpactPreviewIn {
  permissions?: string[] | null;
  status?: string | null;
  school_id?: number | null;
}

export interface RoleImpactPreview {
  role_id: number;
  role_code: string;
  current_row_version: number;
  current_status: string;
  proposed_status: string;
  current_permissions: string[];
  added_permissions: string[];
  removed_permissions: string[];
  affected_assignment_count: number;
  effective_assignment_count: number;
  scheduled_assignment_count: number;
  inactive_assignment_count: number;
  lapsed_assignment_count: number;
  affected_school_ids: number[];
  has_tenant_assignments: boolean;
  has_governing_principal_assignment: boolean;
  prohibited_or_protected_issues: string[];
  can_apply: boolean;
}

const org = (id: number) => `/organizations/${id}`;

function withQuery(path: string, params: Record<string, string | number | boolean | undefined | null>) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  const s = qs.toString();
  return s ? `${path}?${s}` : path;
}

export const listRoleTemplates = (
  organizationId: number,
  filter: { scopeType?: string; schoolId?: number } = {},
) =>
  request<RoleTemplateList>(
    "GET",
    withQuery(`${org(organizationId)}/role-templates`, {
      scope_type: filter.scopeType,
      school_id: filter.schoolId,
    }),
  );

export const getRoleTemplate = (
  organizationId: number,
  templateCode: string,
  schoolId?: number,
) =>
  request<RoleTemplate>(
    "GET",
    withQuery(`${org(organizationId)}/role-templates/${encodeURIComponent(templateCode)}`, {
      school_id: schoolId,
    }),
  );

export const copyRoleFromTemplate = (
  organizationId: number,
  templateCode: string,
  body: RoleTemplateCopyIn,
) =>
  request<Role>(
    "POST",
    `${org(organizationId)}/role-templates/${encodeURIComponent(templateCode)}/copy`,
    { body },
  );

export const copyExistingRole = (
  organizationId: number,
  roleId: number,
  body: RoleCopyIn,
) => request<Role>("POST", `${org(organizationId)}/roles/${roleId}/copy`, { body });

export const previewRoleImpact = (
  organizationId: number,
  roleId: number,
  body: RoleImpactPreviewIn,
) =>
  request<RoleImpactPreview>("POST", `${org(organizationId)}/roles/${roleId}/impact-preview`, {
    body,
    readOnly: true,
  });

// --- Permission Overrides & Effective Access (5 operations) ------------------

export interface PermissionOverride {
  id: number;
  organization_id: number;
  membership_id: number;
  permission_code: string;
  effect: "ALLOW" | "DENY";
  scope_type: ExtendedScopeType;
  school_id: number | null;
  resource_id: number | null;
  status: string;
  effective_state: "ACTIVE" | "SCHEDULED" | "EXPIRED" | "REVOKED" | "UNVERIFIED_TIME";
  starts_at: string;
  ends_at: string | null;
  /** null where a School viewer may not see a Trust-level reason. */
  reason: string | null;
  granted_by_user_id: number;
  granted_by_source_assignment_id: number | null;
  revoked_at: string | null;
  revoked_by_user_id: number | null;
  revocation_reason: string | null;
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface PermissionOverrideMutation extends PermissionOverride {
  advisory_sod_warnings: SodWarning[];
}

export interface PermissionOverrideList {
  items: PermissionOverride[];
  total: number;
}

export interface PermissionOverrideCreateIn {
  permission_code: string;
  effect: "ALLOW" | "DENY";
  scope_type: ExtendedScopeType;
  school_id?: number | null;
  resource_id?: number | null;
  reason: string;
  starts_at?: string | null;
  ends_at?: string | null;
}

export interface PermissionOverrideUpdateIn {
  expected_row_version: number;
  reason?: string | null;
  ends_at?: string | null;
}

export interface PermissionOverrideRevokeIn {
  expected_row_version: number;
  reason: string;
}

export interface EffectiveAccess {
  membership_id: number;
  permission_code: string;
  school_id: number | null;
  scope_type: string;
  resource_id: number | null;
  decision: "ALLOW" | "DENY";
  allowed: boolean;
  role_sources: {
    assignment_id: number;
    scope_type: string;
    school_id: number | null;
    ends_at: string | null;
  }[];
  allow_overrides: {
    override_id: number;
    scope_type: string;
    school_id: number | null;
    resource_id: number | null;
    ends_at: string | null;
    reason: string | null;
  }[];
  deny_overrides: {
    override_id: number;
    scope_type: string;
    school_id: number | null;
    resource_id: number | null;
    ends_at: string | null;
    reason: string | null;
  }[];
  delegations: {
    delegation_id: number;
    delegation_kind: string;
    scope_type: string;
    school_id: number | null;
    resource_id: number | null;
    ends_at: string | null;
  }[];
  blocked_reasons: string[];
  independent_allowed: boolean;
  /** A record restriction limits which students this person reaches with this permission. */
  record_restricted: boolean;
  /** Institutional module entitlement, reported apart from the person's own permission. */
  entitlement: {
    module_code: string;
    state: string;
    availability: "AVAILABLE" | "HISTORICAL_READ_ONLY" | "BLOCKED" | "DEPENDS_ON_SCHOOL";
    expiry_exempt: boolean;
    requires_partner_school: boolean;
  };
}

export const listPermissionOverrides = (
  organizationId: number,
  membershipId: number,
  filter: { schoolId?: number; includeRevoked?: boolean } = {},
) =>
  request<PermissionOverrideList>(
    "GET",
    withQuery(`${org(organizationId)}/members/${membershipId}/permission-overrides`, {
      school_id: filter.schoolId,
      include_revoked: filter.includeRevoked,
    }),
  );

export const grantPermissionOverride = (
  organizationId: number,
  membershipId: number,
  body: PermissionOverrideCreateIn,
) =>
  request<PermissionOverrideMutation>(
    "POST",
    `${org(organizationId)}/members/${membershipId}/permission-overrides`,
    { body },
  );

export const updatePermissionOverride = (
  organizationId: number,
  membershipId: number,
  overrideId: number,
  body: PermissionOverrideUpdateIn,
) =>
  request<PermissionOverride>(
    "PATCH",
    `${org(organizationId)}/members/${membershipId}/permission-overrides/${overrideId}`,
    { body },
  );

export const revokePermissionOverride = (
  organizationId: number,
  membershipId: number,
  overrideId: number,
  body: PermissionOverrideRevokeIn,
) =>
  request<PermissionOverrideMutation>(
    "POST",
    `${org(organizationId)}/members/${membershipId}/permission-overrides/${overrideId}/revoke`,
    { body },
  );

export const explainEffectiveAccess = (
  organizationId: number,
  membershipId: number,
  params: {
    permission: string;
    schoolId?: number;
    scopeType?: string;
    resourceId?: number;
  },
) =>
  request<EffectiveAccess>(
    "GET",
    withQuery(`${org(organizationId)}/members/${membershipId}/effective-access`, {
      permission: params.permission,
      school_id: params.schoolId,
      scope_type: params.scopeType,
      resource_id: params.resourceId,
    }),
  );

export interface EffectiveAccessInventory {
  membership_id: number;
  school_id: number | null;
  items: (EffectiveAccess & { authority_level: "TRUST" | "SCHOOL" | "NONE"; school_ids: number[] })[];
  total: number;
  resource_authority: {
    permission_code: string;
    effect: "ALLOW" | "DENY";
    scope_type: string;
    school_id: number;
    resource_id: number;
  }[];
  approval_delegations: {
    delegation_id: number;
    permission_code: string;
    scope_type: string;
    school_id: number | null;
    approval_policy_rule_id: number | null;
    effective_state: string;
    ineffective_reason: string | null;
  }[];
  conditional_authority: {
    pathway: "CAMPUS_ADMINISTRATOR";
    campus_id: number;
    permission_code: string;
    condition: string;
  }[];
}

export const effectiveAccessInventory = (organizationId: number, membershipId: number, schoolId?: number) =>
  request<EffectiveAccessInventory>(
    "GET",
    withQuery(`${org(organizationId)}/members/${membershipId}/effective-access-inventory`, { school_id: schoolId }),
  );

// --- Separation-of-Duties Rules (3 operations) -------------------------------

export interface SodRule {
  id: number;
  organization_id: number;
  rule_code: string;
  display_name: string;
  description: string;
  permission_a_code: string;
  permission_b_code: string;
  severity: "ADVISORY" | "MANDATORY";
  status: string;
  row_version: number;
}

export interface SodRuleList {
  items: SodRule[];
  total: number;
}

export interface SodRuleCreateIn {
  rule_code: string;
  display_name: string;
  description: string;
  permission_a_code: string;
  permission_b_code: string;
  severity: "ADVISORY" | "MANDATORY";
}

export const listSodRules = (organizationId: number, schoolId?: number) =>
  request<SodRuleList>("GET", withQuery(`${org(organizationId)}/sod-rules`, { school_id: schoolId }));

export const createSodRule = (organizationId: number, body: SodRuleCreateIn) =>
  request<SodRule>("POST", `${org(organizationId)}/sod-rules`, { body });

export const retireSodRule = (
  organizationId: number,
  ruleId: number,
  expected_row_version: number,
) =>
  request<SodRule>("POST", `${org(organizationId)}/sod-rules/${ruleId}/retire`, {
    body: { expected_row_version },
  });

// --- Delegations, Acting Authority & Approval Delegations (9 operations) -----

export interface Delegation {
  id: number;
  organization_id: number;
  delegation_kind: DelegationKind;
  grantor_membership_id: number;
  recipient_membership_id: number;
  permission_code: string;
  scope_type: ExtendedScopeType;
  school_id: number | null;
  resource_id: number | null;
  acting_for_membership_id: number | null;
  approval_policy_rule_id: number | null;
  approval_target_kind: string | null;
  approval_action_code: string | null;
  is_continuing: boolean;
  source_assignment_id: number | null;
  starts_at: string;
  ends_at: string | null;
  reason: string;
  status: string;
  effective_state: DelegationEffectiveState;
  /** Set when effective_state is INEFFECTIVE: the condition, never another person's details. */
  ineffective_reason: string | null;
  granted_by_user_id: number;
  revoked_at: string | null;
  revoked_by_user_id: number | null;
  revocation_reason: string | null;
  row_version: number;
  created_at: string;
  updated_at: string;
  /** The server's answer to whether this person may revoke it; lists only. */
  can_revoke?: boolean | null;
}

export interface DelegationMutation extends Delegation {
  advisory_sod_warnings: SodWarning[];
}

export interface DelegationList {
  items: Delegation[];
  total: number;
}

export interface DelegationRevokeIn {
  expected_row_version: number;
  reason: string;
}

export interface DelegationCreateIn {
  recipient_membership_id: number;
  permission_code: string;
  scope_type: ExtendedScopeType;
  school_id?: number | null;
  resource_id?: number | null;
  reason: string;
  starts_at?: string | null;
  ends_at?: string | null;
  is_continuing?: boolean;
}

export interface ActingAuthorityCreateIn {
  acting_for_membership_id: number;
  recipient_membership_id: number;
  permission_code: string;
  scope_type?: Exclude<ExtendedScopeType, "TENANT">;
  resource_id?: number | null;
  reason: string;
  starts_at?: string | null;
  ends_at: string;
}

export interface ApprovalDelegationCreateIn {
  approval_policy_rule_id: number;
  recipient_membership_id: number;
  permission_code: string;
  scope_type: ScopeType;
  school_id?: number | null;
  reason: string;
  starts_at?: string | null;
  ends_at?: string | null;
  is_continuing?: boolean;
}

export const listDelegations = (
  organizationId: number,
  filter: { recipientMembershipId?: number; schoolId?: number; includeRevoked?: boolean } = {},
) =>
  request<DelegationList>(
    "GET",
    withQuery(`${org(organizationId)}/delegations`, {
      recipient_membership_id: filter.recipientMembershipId,
      school_id: filter.schoolId,
      include_revoked: filter.includeRevoked,
    }),
  );

export const grantDelegation = (organizationId: number, body: DelegationCreateIn) =>
  request<DelegationMutation>("POST", `${org(organizationId)}/delegations`, { body });

export const revokeDelegation = (
  organizationId: number,
  delegationId: number,
  body: DelegationRevokeIn,
) =>
  request<Delegation>("POST", `${org(organizationId)}/delegations/${delegationId}/revoke`, {
    body,
  });

export const listActingAuthority = (
  organizationId: number,
  schoolId: number,
  filter: { includeRevoked?: boolean } = {},
) =>
  request<DelegationList>(
    "GET",
    withQuery(`${org(organizationId)}/schools/${schoolId}/acting-authority`, {
      include_revoked: filter.includeRevoked,
    }),
  );

export const grantActingAuthority = (
  organizationId: number,
  schoolId: number,
  body: ActingAuthorityCreateIn,
) =>
  request<DelegationMutation>(
    "POST",
    `${org(organizationId)}/schools/${schoolId}/acting-authority`,
    { body },
  );

export const revokeActingAuthority = (
  organizationId: number,
  schoolId: number,
  delegationId: number,
  body: DelegationRevokeIn,
) =>
  request<Delegation>(
    "POST",
    `${org(organizationId)}/schools/${schoolId}/acting-authority/${delegationId}/revoke`,
    { body },
  );

export const listApprovalDelegations = (
  organizationId: number,
  filter: { recipientMembershipId?: number; schoolId?: number; includeRevoked?: boolean } = {},
) =>
  request<DelegationList>(
    "GET",
    withQuery(`${org(organizationId)}/approval-delegations`, {
      recipient_membership_id: filter.recipientMembershipId,
      school_id: filter.schoolId,
      include_revoked: filter.includeRevoked,
    }),
  );

export const grantApprovalDelegation = (
  organizationId: number,
  body: ApprovalDelegationCreateIn,
) =>
  request<DelegationMutation>("POST", `${org(organizationId)}/approval-delegations`, { body });

export const revokeApprovalDelegation = (
  organizationId: number,
  delegationId: number,
  body: DelegationRevokeIn,
) =>
  request<Delegation>(
    "POST",
    `${org(organizationId)}/approval-delegations/${delegationId}/revoke`,
    { body },
  );

// --- Authorization Audit (1 operation) ---------------------------------------

export interface AuthorizationAuditEvent {
  id: number;
  occurred_at: string;
  actor_user_id: number | null;
  action_code: string;
  outcome: string;
  school_id: number | null;
  subject_type: string;
  subject_id: number | null;
  changes_json: Record<string, unknown> | null;
}

export interface AuthorizationAuditList {
  items: AuthorizationAuditEvent[];
  total: number;
}

export const listAuthorizationAudit = (
  organizationId: number,
  filter: {
    schoolId?: number;
    subjectType?: string;
    roleId?: number;
    membershipId?: number;
    actorUserId?: number;
    /** Calendar dates at the institution, `YYYY-MM-DD`. */
    fromDate?: string;
    toDate?: string;
    limit?: number;
    offset?: number;
  } = {},
) =>
  request<AuthorizationAuditList>(
    "GET",
    withQuery(`${org(organizationId)}/authorization-audit`, {
      school_id: filter.schoolId,
      subject_type: filter.subjectType,
      role_id: filter.roleId,
      membership_id: filter.membershipId,
      actor_user_id: filter.actorUserId,
      from_date: filter.fromDate,
      to_date: filter.toDate,
      limit: filter.limit,
      offset: filter.offset,
    }),
  );

// --- Module Entitlements: Institutional & Platform (6 operations) ------------

export interface ModuleCatalogueItem {
  module_code: string;
  display_name: string;
  description: string;
  is_mandatory: boolean;
  commercial_package_code: string | null;
}

export interface ModuleCatalogueList {
  items: ModuleCatalogueItem[];
  total: number;
}

export interface ModuleEntitlement {
  id: number;
  organization_id: number;
  module_code: string;
  scope_type: ScopeType;
  school_id: number | null;
  status: "ACTIVE" | "REVOKED" | "RESTRICTED";
  starts_at: string;
  ends_at: string | null;
  reason: string;
  granted_by_operator_id: number;
  revoked_at: string | null;
  revoked_by_operator_id: number | null;
  revocation_reason: string | null;
  created_at: string;
  updated_at: string;
  row_version: number;
}

export interface ModuleEntitlementList {
  items: ModuleEntitlement[];
  total: number;
}

export interface InstitutionModuleStatus {
  module_code: string;
  display_name: string;
  is_mandatory: boolean;
  commercial_package_code: string | null;
  state: ModuleEntitlementState;
  read_allowed: boolean;
  write_allowed: boolean;
  read_only: boolean;
}

export interface InstitutionModuleStatusList {
  items: InstitutionModuleStatus[];
  total: number;
}

export const getInstitutionModuleEntitlements = (
  organizationId: number,
  schoolId?: number,
): Promise<ApiResult<InstitutionModuleStatusList>> =>
  request<InstitutionModuleStatusList>(
    "GET",
    withQuery(`${org(organizationId)}/module-entitlements`, { school_id: schoolId }),
  );

export const listPlatformModules = () =>
  request<ModuleCatalogueList>("GET", "/platform/modules");

export const listPlatformEntitlements = (
  organizationId: number,
  filter: { moduleCode?: string; schoolId?: number } = {},
) =>
  request<ModuleEntitlementList>(
    "GET",
    withQuery(`/platform/organizations/${organizationId}/entitlements`, {
      module_code: filter.moduleCode,
      school_id: filter.schoolId,
    }),
  );

export const grantPlatformEntitlement = (
  organizationId: number,
  body: {
    module_code: string;
    scope_type: ScopeType;
    school_id?: number | null;
    starts_at?: string | null;
    ends_at?: string | null;
    reason: string;
  },
) =>
  request<ModuleEntitlement>(
    "POST",
    `/platform/organizations/${organizationId}/entitlements`,
    { body },
  );

export const amendPlatformEntitlement = (
  organizationId: number,
  entitlementId: number,
  body: {
    expected_row_version: number;
    ends_at?: string | null;
    clear_ends_at?: boolean;
    reason: string;
  },
) =>
  request<ModuleEntitlement>(
    "PATCH",
    `/platform/organizations/${organizationId}/entitlements/${entitlementId}`,
    { body },
  );

export const revokePlatformEntitlement = (
  organizationId: number,
  entitlementId: number,
  body: {
    expected_row_version: number;
    target_status?: "REVOKED" | "RESTRICTED";
    reason: string;
  },
) =>
  request<ModuleEntitlement>(
    "POST",
    `/platform/organizations/${organizationId}/entitlements/${entitlementId}/revoke`,
    { body },
  );
