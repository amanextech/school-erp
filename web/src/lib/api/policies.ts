/**
 * Typed institutional policies, School settings, and approval policy rules (SCH-014, SCH-020).
 * Mirrors backend/app/api/policies.py and backend/app/api/policy_schemas.py.
 *
 * Configuration, resolution preview, and operational enforcement are distinct capabilities:
 * - Approval policy rules: Capacity Approval (CAPACITY_PLAN / APPROVE) is the active operational
 *   consumer, with planned_capacity thresholds and time-bound approval delegation (lib/api/rbac.ts).
 *   Multi-step workflows are not supported.
 * - Institutional policies & School settings: stored and resolved via preview APIs; no operational
 *   module automatically enforces them unless explicitly integrated.
 */

import { request } from "./client";

const base = (orgId: number) => `/organizations/${orgId}`;

const qs = (params: Record<string, string | number | undefined | null>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const text = search.toString();
  return text ? `?${text}` : "";
};

export type PolicyScopeType = "TENANT" | "SCHOOL";

export interface PolicyDefinition {
  id: number;
  policy_code: string;
  name: string;
  category: string;
  value_type: "BOOLEAN" | "INTEGER" | "ENUM" | "STRING" | "JSON_SCHEMA" | string;
  allowed_scopes: string;
  default_overridable: boolean;
  is_system_mandatory: boolean;
  default_value_json: Record<string, unknown>;
  validation_spec_json: Record<string, unknown> | null;
  description: string;
  status: string;
}

export interface PolicyVersion {
  id: number;
  organization_id: number;
  scope_type: string;
  school_id: number | null;
  policy_definition_id: number;
  version_number: number;
  value_json: Record<string, unknown>;
  is_mandatory: boolean;
  allow_school_override: boolean;
  legal_jurisdiction: string | null;
  legal_applicability: string | null;
  legal_source_ref: string | null;
  legal_verification_status: string | null;
  change_reason: string;
  status: string;
  effective_from: string;
  effective_to: string | null;
  activated_at: string | null;
  retired_at: string | null;
  row_version: number;
}

export interface EffectivePolicy {
  policy_code: string;
  as_of: string;
  school_id: number | null;
  precedence_tier: string;
  value_json: Record<string, unknown>;
  policy_version_id: number | null;
  is_overridable: boolean;
}

export interface SchoolSetting {
  id: number;
  organization_id: number;
  scope_type: string;
  school_id: number | null;
  setting_key: string;
  value_json: Record<string, unknown>;
  allow_school_override: boolean;
  effective_from: string;
  effective_to: string | null;
  status: string;
  change_reason: string;
  row_version: number;
}

export interface EffectiveSettings {
  as_of: string;
  school_id: number | null;
  settings: Record<string, Record<string, unknown>>;
}

export type ThresholdOperator = "GT" | "GTE" | "LT" | "LTE" | "BETWEEN";

export interface ApprovalThreshold {
  metric: "planned_capacity";
  operator: ThresholdOperator;
  value: number;
  upper_value?: number;
}

export const THRESHOLD_OPERATOR_LABELS: Record<ThresholdOperator, string> = {
  GT: "Greater than (>)",
  GTE: "Greater than or equal (>=)",
  LT: "Less than (<)",
  LTE: "Less than or equal (<=)",
  BETWEEN: "Between (inclusive)",
};

export function formatThreshold(threshold: Record<string, unknown> | null | undefined): string {
  if (!threshold || !threshold.metric || !threshold.operator) return "Any (fallback)";
  const metric = threshold.metric === "planned_capacity" ? "planned seats" : String(threshold.metric);
  const op = String(threshold.operator);
  const val = String(threshold.value ?? "");
  if (op === "BETWEEN") return `${metric} ${val} to ${String(threshold.upper_value ?? "")}`;
  const sym = op === "GT" ? ">" : op === "GTE" ? ">=" : op === "LT" ? "<" : op === "LTE" ? "<=" : op;
  return `${metric} ${sym} ${val}`;
}

export interface ApprovalPolicyRule {
  id: number;
  organization_id: number;
  scope_type: string;
  school_id: number | null;
  rule_code: string;
  target_kind: string;
  action_code: string;
  create_permission: string;
  approve_permission: string;
  required_steps: number;
  allow_delegation: boolean;
  threshold_json: Record<string, unknown> | null;
  validity_hours: number;
  effective_from: string;
  effective_to: string | null;
  status: string;
  change_reason: string;
  is_mandatory: boolean;
  row_version: number;
}

export interface ApprovalRuleCandidate {
  tier: string;
  rule: ApprovalPolicyRule;
}

export interface ApprovalRuleResolution {
  as_of: string;
  governing_tier: string | null;
  governing_rule: ApprovalPolicyRule | null;
  considered: ApprovalRuleCandidate[];
  evaluated_metrics?: Record<string, number> | null;
}

export interface SettingSpecMeta {
  key: string;
  label: string;
  description: string;
  valueType: "STRING_LIST" | "INTEGER" | "TIME_HHMM" | "BOOLEAN" | "STRING";
  allowedValues?: readonly string[];
  min?: number;
  max?: number;
  maxLength?: number;
  defaultValue: unknown;
}

/** Mirrors SETTING_SPECS in backend/app/policies/definitions.py. */
export const SCHOOL_SETTING_SPECS: readonly SettingSpecMeta[] = [
  {
    key: "working_days",
    label: "Working Days",
    description: "Days of the week on which the School normally operates.",
    valueType: "STRING_LIST",
    allowedValues: ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
    defaultValue: ["MON", "TUE", "WED", "THU", "FRI", "SAT"],
  },
  {
    key: "default_section_capacity",
    label: "Default Section Capacity",
    description: "Default planned student capacity per section (1–500).",
    valueType: "INTEGER",
    min: 1,
    max: 500,
    defaultValue: 40,
  },
  {
    key: "day_start_time",
    label: "Day Start Time",
    description: "Default School day start time in 24-hour HH:MM format (IST).",
    valueType: "TIME_HHMM",
    defaultValue: "08:00",
  },
  {
    key: "day_end_time",
    label: "Day End Time",
    description: "Default School day end time in 24-hour HH:MM format (IST).",
    valueType: "TIME_HHMM",
    defaultValue: "14:30",
  },
  {
    key: "allow_mid_year_section_transfer",
    label: "Allow Mid-Year Section Transfer",
    description: "Whether mid-year section transfers are permitted under School policy.",
    valueType: "BOOLEAN",
    defaultValue: true,
  },
  {
    key: "default_grading_scale_label",
    label: "Default Grading Scale Label",
    description: "Label identifying the default grading scale (up to 40 characters).",
    valueType: "STRING",
    maxLength: 40,
    defaultValue: "PERCENTAGE",
  },
];

export const SETTING_SPEC_BY_KEY = new Map(SCHOOL_SETTING_SPECS.map((s) => [s.key, s]));

export const LEGAL_VERIFICATION_STATUSES = [
  "UNVERIFIED",
  "PENDING_LEGAL_REVIEW",
  "VERIFIED",
] as const;

export const PRECEDENCE_TIER_LABELS: Record<string, string> = {
  SYSTEM_MANDATORY: "System mandatory safeguard",
  MANDATORY_LEGAL: "Mandatory verified legal rule",
  TRUST_MANDATORY: "Mandatory Trust rule",
  SCHOOL_OVERRIDE: "School override",
  TRUST_DEFAULT: "Trust default",
  SYSTEM_DEFAULT: "System default",
  SCHOOL_RULE: "Applicable School rule",
  // Approval policy rules (SCH-014)
  MANDATORY_TRUST: "Mandatory Trust rule",
  SCHOOL: "School rule",
  TRUST: "Trust rule",
};

export function formatPrecedenceTier(tier: string | null | undefined): string {
  if (!tier) return "None in effect";
  return PRECEDENCE_TIER_LABELS[tier] ?? tier.replaceAll("_", " ");
}

/** Capacity approval: the one workflow approval rules govern today, and the only one that can be delegated. */
export const isCapacityApproval = (targetKind: string, actionCode: string) =>
  targetKind.trim().toUpperCase() === "CAPACITY_PLAN" && actionCode.trim().toUpperCase() === "APPROVE";

const PERMISSION_LABELS: Record<string, string> = {
  "academic.manage": "Academic setup managers",
  "academic_capacity.approve": "Seat capacity approvers",
};

/** Who a rule's permission refers to, in words. Unknown ones are shown readably rather than guessed. */
export const formatApprovalPermission = (code: string) =>
  PERMISSION_LABELS[code] ?? `People with ${code.replaceAll("_", " ").replaceAll(".", ": ")} access`;

export function formatTypedValue(payload: Record<string, unknown> | null | undefined): string {
  if (!payload || !("value" in payload)) return "—";
  const value = payload.value;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.join(", ");
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

// --- Policy definitions & versions (SCH-020) --------------------------------

export const listPolicyDefinitions = (orgId: number, category?: string) =>
  request<{ items: PolicyDefinition[] }>("GET", `${base(orgId)}/policy-definitions${qs({ category })}`);

export const listPolicies = (
  orgId: number,
  filters: { policyCode?: string; scopeType?: string; schoolId?: number; status?: string } = {},
) =>
  request<{ items: PolicyVersion[] }>(
    "GET",
    `${base(orgId)}/policies${qs({
      policy_code: filters.policyCode,
      scope_type: filters.scopeType,
      school_id: filters.schoolId,
      status: filters.status,
    })}`,
  );

export const createPolicyVersion = (
  orgId: number,
  body: {
    policy_code: string;
    scope_type: PolicyScopeType;
    school_id: number | null;
    value_json: { value: unknown };
    is_mandatory?: boolean;
    allow_school_override?: boolean;
    legal_jurisdiction?: string | null;
    legal_applicability?: string | null;
    legal_source_ref?: string | null;
    legal_verification_status?: string | null;
    change_reason: string;
    effective_from: string;
    effective_to?: string | null;
  },
) => request<PolicyVersion>("POST", `${base(orgId)}/policies`, { body });

export const updatePolicyVersion = (
  orgId: number,
  versionId: number,
  body: {
    expected_row_version: number;
    value_json?: { value: unknown } | null;
    is_mandatory?: boolean | null;
    allow_school_override?: boolean | null;
    legal_jurisdiction?: string | null;
    legal_applicability?: string | null;
    legal_source_ref?: string | null;
    legal_verification_status?: string | null;
    change_reason?: string | null;
    effective_from?: string | null;
    effective_to?: string | null;
    clear_effective_to?: boolean;
  },
) => request<PolicyVersion>("PATCH", `${base(orgId)}/policies/${versionId}`, { body });

export const activatePolicyVersion = (
  orgId: number,
  versionId: number,
  body: { expected_row_version: number },
) => request<PolicyVersion>("POST", `${base(orgId)}/policies/${versionId}/activate`, { body });

export const retirePolicyVersion = (
  orgId: number,
  versionId: number,
  body: { expected_row_version: number; reason?: string | null },
) => request<PolicyVersion>("POST", `${base(orgId)}/policies/${versionId}/retire`, { body });

export const resolvePolicy = (
  orgId: number,
  params: { policyCode: string; schoolId?: number | null; asOf?: string },
) =>
  request<EffectivePolicy>(
    "GET",
    `${base(orgId)}/policies/resolve${qs({
      policy_code: params.policyCode,
      school_id: params.schoolId,
      as_of: params.asOf,
    })}`,
  );

// --- School settings (shared operational settings) --------------------------

export const listSchoolSettings = (
  orgId: number,
  filters: { settingKey?: string; scopeType?: string; schoolId?: number; status?: string } = {},
) =>
  request<{ items: SchoolSetting[] }>(
    "GET",
    `${base(orgId)}/school-settings${qs({
      setting_key: filters.settingKey,
      scope_type: filters.scopeType,
      school_id: filters.schoolId,
      status: filters.status,
    })}`,
  );

export const upsertSchoolSetting = (
  orgId: number,
  body: {
    setting_key: string;
    scope_type: PolicyScopeType;
    school_id: number | null;
    value_json: { value: unknown };
    allow_school_override?: boolean;
    effective_from: string;
    effective_to?: string | null;
    change_reason: string;
    setting_id?: number | null;
    expected_row_version?: number | null;
  },
) => request<SchoolSetting>("POST", `${base(orgId)}/school-settings`, { body });

export const retireSchoolSetting = (
  orgId: number,
  settingId: number,
  body: { expected_row_version: number; change_reason: string },
) => request<SchoolSetting>("POST", `${base(orgId)}/school-settings/${settingId}/retire`, { body });

export const resolveSchoolSettings = (
  orgId: number,
  params: { schoolId?: number | null; asOf?: string } = {},
) =>
  request<EffectiveSettings>(
    "GET",
    `${base(orgId)}/school-settings/resolve${qs({
      school_id: params.schoolId,
      as_of: params.asOf,
    })}`,
  );

// --- Approval policy rules (SCH-014) ----------------------------------------

export const listApprovalPolicyRules = (
  orgId: number,
  filters: { scopeType?: string; schoolId?: number; status?: string } = {},
) =>
  request<{ items: ApprovalPolicyRule[] }>(
    "GET",
    `${base(orgId)}/approval-policy-rules${qs({
      scope_type: filters.scopeType,
      school_id: filters.schoolId,
      status: filters.status,
    })}`,
  );

export const createApprovalPolicyRule = (
  orgId: number,
  body: {
    scope_type: PolicyScopeType;
    school_id: number | null;
    rule_code: string;
    target_kind: string;
    action_code: string;
    create_permission: string;
    approve_permission: string;
    required_steps?: number;
    allow_delegation?: boolean;
    threshold_json?: Record<string, unknown> | null;
    validity_hours?: number;
    effective_from: string;
    effective_to?: string | null;
    change_reason: string;
    is_mandatory?: boolean;
  },
) => request<ApprovalPolicyRule>("POST", `${base(orgId)}/approval-policy-rules`, { body });

export const resolveApprovalPolicyRule = (
  orgId: number,
  params: {
    ruleCode: string;
    targetKind: string;
    actionCode: string;
    schoolId?: number | null;
    asOf?: string;
    plannedCapacity?: number;
  },
) =>
  request<ApprovalRuleResolution>(
    "GET",
    `${base(orgId)}/approval-policy-rules/resolve${qs({
      rule_code: params.ruleCode,
      target_kind: params.targetKind,
      action_code: params.actionCode,
      school_id: params.schoolId,
      as_of: params.asOf,
      planned_capacity: params.plannedCapacity,
    })}`,
  );

export const activateApprovalPolicyRule = (
  orgId: number,
  ruleId: number,
  body: { expected_row_version: number },
) =>
  request<ApprovalPolicyRule>("POST", `${base(orgId)}/approval-policy-rules/${ruleId}/activate`, {
    body,
  });

export const retireApprovalPolicyRule = (
  orgId: number,
  ruleId: number,
  body: { expected_row_version: number; change_reason: string },
) =>
  request<ApprovalPolicyRule>("POST", `${base(orgId)}/approval-policy-rules/${ruleId}/retire`, {
    body,
  });
