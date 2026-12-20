"""Pydantic request and response schemas for policies, settings, and approval rules."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PolicyDefinitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    policy_code: str
    name: str
    category: str
    value_type: str
    allowed_scopes: str
    default_overridable: bool
    is_system_mandatory: bool
    default_value_json: dict[str, Any]
    validation_spec_json: dict[str, Any] | None
    description: str
    status: str


class PolicyDefinitionListOut(BaseModel):
    items: list[PolicyDefinitionOut]


class PolicyVersionCreateIn(BaseModel):
    policy_code: str = Field(min_length=1, max_length=64)
    scope_type: str = Field(min_length=1, max_length=24)
    school_id: int | None = None
    value_json: dict[str, Any]
    is_mandatory: bool = False
    allow_school_override: bool = True
    legal_jurisdiction: str | None = Field(default=None, max_length=80)
    legal_applicability: str | None = Field(default=None, max_length=160)
    legal_source_ref: str | None = Field(default=None, max_length=240)
    legal_verification_status: str | None = Field(default=None, max_length=24)
    change_reason: str = Field(min_length=1, max_length=500)
    effective_from: date
    effective_to: date | None = None


class PolicyVersionUpdateIn(BaseModel):
    expected_row_version: int = Field(ge=1)
    value_json: dict[str, Any] | None = None
    is_mandatory: bool | None = None
    allow_school_override: bool | None = None
    legal_jurisdiction: str | None = Field(default=None, max_length=80)
    legal_applicability: str | None = Field(default=None, max_length=160)
    legal_source_ref: str | None = Field(default=None, max_length=240)
    legal_verification_status: str | None = Field(default=None, max_length=24)
    change_reason: str | None = Field(default=None, min_length=1, max_length=500)
    effective_from: date | None = None
    effective_to: date | None = None
    clear_effective_to: bool = False


class PolicyVersionActionIn(BaseModel):
    expected_row_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)


class PolicyVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None
    policy_definition_id: int
    version_number: int
    value_json: dict[str, Any]
    is_mandatory: bool
    allow_school_override: bool
    legal_jurisdiction: str | None
    legal_applicability: str | None
    legal_source_ref: str | None
    legal_verification_status: str | None
    change_reason: str
    status: str
    effective_from: date
    effective_to: date | None
    activated_at: datetime | None
    retired_at: datetime | None
    row_version: int


class PolicyVersionListOut(BaseModel):
    items: list[PolicyVersionOut]


class EffectivePolicyOut(BaseModel):
    policy_code: str
    as_of: date
    school_id: int | None
    precedence_tier: str
    value_json: dict[str, Any]
    policy_version_id: int | None
    is_overridable: bool


class SchoolSettingUpsertIn(BaseModel):
    setting_key: str = Field(min_length=1, max_length=64)
    scope_type: str = Field(min_length=1, max_length=24)
    school_id: int | None = None
    value_json: dict[str, Any]
    allow_school_override: bool = True
    effective_from: date
    effective_to: date | None = None
    change_reason: str = Field(min_length=1, max_length=500)
    setting_id: int | None = None
    expected_row_version: int | None = Field(default=None, ge=1)


class SchoolSettingRetireIn(BaseModel):
    expected_row_version: int = Field(ge=1)
    change_reason: str = Field(min_length=1, max_length=500)


class SchoolSettingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None
    setting_key: str
    value_json: dict[str, Any]
    allow_school_override: bool
    effective_from: date
    effective_to: date | None
    status: str
    change_reason: str
    row_version: int


class SchoolSettingListOut(BaseModel):
    items: list[SchoolSettingOut]


class EffectiveSettingsOut(BaseModel):
    as_of: date
    school_id: int | None
    settings: dict[str, dict[str, Any]]


class ApprovalPolicyRuleCreateIn(BaseModel):
    scope_type: str = Field(min_length=1, max_length=24)
    school_id: int | None = None
    rule_code: str = Field(min_length=1, max_length=64)
    target_kind: str = Field(min_length=1, max_length=64)
    action_code: str = Field(min_length=1, max_length=64)
    create_permission: str = Field(min_length=1, max_length=64)
    approve_permission: str = Field(min_length=1, max_length=64)
    required_steps: int = Field(default=1, ge=1, le=3)
    allow_delegation: bool = False
    threshold_json: dict[str, Any] | None = None
    validity_hours: int = Field(default=72, ge=1, le=720)
    effective_from: date
    effective_to: date | None = None
    change_reason: str = Field(min_length=1, max_length=500)
    # Trust (TENANT) rules only: takes precedence over every School rule for the request type.
    is_mandatory: bool = False


class ApprovalPolicyRuleActionIn(BaseModel):
    expected_row_version: int = Field(ge=1)
    change_reason: str | None = Field(default=None, max_length=500)


class ApprovalPolicyRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    scope_type: str
    school_id: int | None
    rule_code: str
    target_kind: str
    action_code: str
    create_permission: str
    approve_permission: str
    required_steps: int
    allow_delegation: bool
    threshold_json: dict[str, Any] | None
    validity_hours: int
    effective_from: date
    effective_to: date | None
    status: str
    change_reason: str
    is_mandatory: bool = False
    row_version: int


class ApprovalPolicyRuleListOut(BaseModel):
    items: list[ApprovalPolicyRuleOut]


class ApprovalRuleCandidateOut(BaseModel):
    tier: str
    rule: ApprovalPolicyRuleOut


class ApprovalRuleResolutionOut(BaseModel):
    """Which rule governs a request type on a date, and the rules it displaces (strongest first)."""

    as_of: date
    governing_tier: str | None = None
    governing_rule: ApprovalPolicyRuleOut | None = None
    considered: list[ApprovalRuleCandidateOut]
    evaluated_metrics: dict[str, int] | None = None
