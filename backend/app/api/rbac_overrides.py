"""HTTP API for individual permission overrides (ALLOW/DENY), effective-access explainability,
and configurable Separation-of-Duties rules (RBAC-012..015, 021..024).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
)
from app.authn.models import AuthSession
from app.authz import overrides as override_service
from app.db.session import get_authority_session, get_session
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations",
    tags=["rbac-overrides"],
    dependencies=[
        Depends(require_authenticated_session),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


class PermissionOverrideCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_code: str = Field(min_length=3, max_length=120)
    effect: Literal["ALLOW", "DENY"]
    scope_type: Literal["TENANT", "SCHOOL", "CAMPUS", "DEPARTMENT", "ACADEMIC_YEAR"]
    school_id: int | None = Field(default=None, ge=1)
    resource_id: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=500)
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class PermissionOverrideUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str | None = Field(default=None, min_length=1, max_length=500)
    ends_at: datetime | None = None


class PermissionOverrideRevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class SodRuleCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_code: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=500)
    permission_a_code: str = Field(min_length=3, max_length=120)
    permission_b_code: str = Field(min_length=3, max_length=120)
    severity: Literal["ADVISORY", "MANDATORY"] = "ADVISORY"


class SodRuleRetireIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class SodWarningOut(BaseModel):
    rule_code: str
    display_name: str
    severity: Literal["ADVISORY", "MANDATORY"]
    permission_a_code: str
    permission_b_code: str


class PermissionOverrideOut(BaseModel):
    id: int
    organization_id: int
    membership_id: int
    permission_code: str
    effect: Literal["ALLOW", "DENY"]
    scope_type: Literal["TENANT", "SCHOOL", "CAMPUS", "DEPARTMENT", "ACADEMIC_YEAR"]
    school_id: int | None
    resource_id: int | None
    status: str
    effective_state: Literal["ACTIVE", "SCHEDULED", "EXPIRED", "REVOKED", "UNVERIFIED_TIME"]
    starts_at: datetime
    ends_at: datetime | None
    # None where a School viewer may not see a Trust-level reason.
    reason: str | None
    granted_by_user_id: int
    granted_by_source_assignment_id: int | None
    revoked_at: datetime | None
    revoked_by_user_id: int | None
    revocation_reason: str | None
    created_at: datetime
    updated_at: datetime
    row_version: int


class PermissionOverrideMutationOut(PermissionOverrideOut):
    advisory_sod_warnings: list[SodWarningOut] = Field(default_factory=list)


class PermissionOverrideListOut(BaseModel):
    items: list[PermissionOverrideOut]
    total: int


class EffectiveRoleSourceOut(BaseModel):
    assignment_id: int
    scope_type: str
    school_id: int | None
    ends_at: datetime | None


class EffectiveOverrideSourceOut(BaseModel):
    override_id: int
    scope_type: str
    school_id: int | None
    resource_id: int | None
    ends_at: datetime | None
    # None where a School viewer may not see a Trust-level reason.
    reason: str | None


class EffectiveDelegationSourceOut(BaseModel):
    delegation_id: int
    delegation_kind: str
    scope_type: str
    school_id: int | None
    resource_id: int | None
    ends_at: datetime | None


class OperationalEntitlementOut(BaseModel):
    module_code: str
    state: str
    availability: Literal["AVAILABLE", "HISTORICAL_READ_ONLY", "BLOCKED", "DEPENDS_ON_SCHOOL"]
    expiry_exempt: bool
    requires_partner_school: bool


class EffectiveAccessOut(BaseModel):
    membership_id: int
    permission_code: str
    school_id: int | None
    scope_type: str
    resource_id: int | None
    decision: Literal["ALLOW", "DENY"]
    allowed: bool
    role_sources: list[EffectiveRoleSourceOut]
    allow_overrides: list[EffectiveOverrideSourceOut]
    deny_overrides: list[EffectiveOverrideSourceOut]
    delegations: list[EffectiveDelegationSourceOut]
    blocked_reasons: list[str]
    independent_allowed: bool
    record_restricted: bool
    entitlement: OperationalEntitlementOut


class EffectiveAccessItemOut(EffectiveAccessOut):
    authority_level: Literal["TRUST", "SCHOOL", "NONE"]
    school_ids: list[int]


class ResourceAuthorityOut(BaseModel):
    permission_code: str
    effect: Literal["ALLOW", "DENY"]
    scope_type: str
    school_id: int
    resource_id: int


class ApprovalDelegationSummaryOut(BaseModel):
    delegation_id: int
    permission_code: str
    scope_type: str
    school_id: int | None
    approval_policy_rule_id: int | None
    effective_state: str
    ineffective_reason: str | None


class ConditionalAuthorityOut(BaseModel):
    pathway: Literal["CAMPUS_ADMINISTRATOR"]
    campus_id: int
    permission_code: str
    condition: str


class EffectiveAccessInventoryOut(BaseModel):
    membership_id: int
    school_id: int | None
    items: list[EffectiveAccessItemOut]
    total: int
    resource_authority: list[ResourceAuthorityOut]
    approval_delegations: list[ApprovalDelegationSummaryOut]
    conditional_authority: list[ConditionalAuthorityOut]


class SodRuleOut(BaseModel):
    id: int
    organization_id: int
    rule_code: str
    display_name: str
    description: str
    permission_a_code: str
    permission_b_code: str
    severity: Literal["ADVISORY", "MANDATORY"]
    status: str
    row_version: int


class SodRuleListOut(BaseModel):
    items: list[SodRuleOut]
    total: int


def _ctx(session: Session, auth_session: AuthSession, org_id: int, action_code: str):
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        org_id,
        action_code=action_code,
        platform_message="Platform operators cannot administer tenant permission overrides.",
        correlation_id=str(uuid.uuid4()),
    )


@router.get(
    "/{organization_id}/members/{membership_id}/permission-overrides",
    response_model=PermissionOverrideListOut,
)
def list_overrides_endpoint(
    organization_id: int,
    membership_id: int,
    school_id: int | None = Query(default=None, ge=1),
    include_revoked: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "permission_override.list")
    with session.begin():
        items = override_service.list_permission_overrides(
            session, ctx, membership_id=membership_id, school_id=school_id, include_revoked=include_revoked
        )
    return {"items": items, "total": len(items)}


@router.post(
    "/{organization_id}/members/{membership_id}/permission-overrides",
    status_code=status.HTTP_201_CREATED,
    response_model=PermissionOverrideMutationOut,
)
def grant_override_endpoint(
    organization_id: int,
    membership_id: int,
    payload: PermissionOverrideCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "permission_override.grant")
    return override_service.grant_permission_override(
        authority_session,
        ctx,
        membership_id=membership_id,
        permission_code=payload.permission_code,
        effect=payload.effect,
        scope_type=payload.scope_type,
        school_id=payload.school_id,
        resource_id=payload.resource_id,
        reason=payload.reason,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
    )


@router.patch(
    "/{organization_id}/members/{membership_id}/permission-overrides/{override_id}",
    response_model=PermissionOverrideOut,
)
def update_override_endpoint(
    organization_id: int,
    membership_id: int,
    override_id: int,
    payload: PermissionOverrideUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "permission_override.update")
    return override_service.update_permission_override(
        authority_session,
        ctx,
        membership_id=membership_id,
        override_id=override_id,
        expected_row_version=payload.expected_row_version,
        reason=payload.reason,
        ends_at=payload.ends_at,
    )


@router.post(
    "/{organization_id}/members/{membership_id}/permission-overrides/{override_id}/revoke",
    response_model=PermissionOverrideMutationOut,
)
def revoke_override_endpoint(
    organization_id: int,
    membership_id: int,
    override_id: int,
    payload: PermissionOverrideRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "permission_override.revoke")
    return override_service.revoke_permission_override(
        authority_session,
        ctx,
        membership_id=membership_id,
        override_id=override_id,
        expected_row_version=payload.expected_row_version,
        reason=payload.reason,
    )


@router.get(
    "/{organization_id}/members/{membership_id}/effective-access",
    response_model=EffectiveAccessOut,
)
def explain_effective_access_endpoint(
    organization_id: int,
    membership_id: int,
    permission: str = Query(min_length=3, max_length=120),
    school_id: int | None = Query(default=None, ge=1),
    scope_type: str | None = Query(default=None),
    resource_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "effective_access.explain")
    with session.begin():
        return override_service.explain_effective_access(
            session,
            ctx,
            membership_id=membership_id,
            permission_code=permission,
            school_id=school_id,
            scope_type=scope_type,
            resource_id=resource_id,
        )


@router.get(
    "/{organization_id}/members/{membership_id}/effective-access-inventory",
    response_model=EffectiveAccessInventoryOut,
)
def effective_access_inventory_endpoint(
    organization_id: int,
    membership_id: int,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "effective_access.inventory")
    with session.begin():
        return override_service.effective_access_inventory(
            session, ctx, membership_id=membership_id, school_id=school_id
        )


@router.get("/{organization_id}/sod-rules", response_model=SodRuleListOut)
def list_sod_rules_endpoint(
    organization_id: int,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "sod_rule.list")
    with session.begin():
        items = override_service.list_sod_rules(session, ctx, school_id=school_id)
    return {"items": items, "total": len(items)}


@router.post(
    "/{organization_id}/sod-rules",
    status_code=status.HTTP_201_CREATED,
    response_model=SodRuleOut,
)
def create_sod_rule_endpoint(
    organization_id: int,
    payload: SodRuleCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "sod_rule.create")
    return override_service.create_sod_rule(
        authority_session,
        ctx,
        rule_code=payload.rule_code,
        display_name=payload.display_name,
        description=payload.description,
        permission_a_code=payload.permission_a_code,
        permission_b_code=payload.permission_b_code,
        severity=payload.severity,
    )


@router.post("/{organization_id}/sod-rules/{rule_id}/retire", response_model=SodRuleOut)
def retire_sod_rule_endpoint(
    organization_id: int,
    rule_id: int,
    payload: SodRuleRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "sod_rule.retire")
    return override_service.retire_sod_rule(
        authority_session,
        ctx,
        rule_id=rule_id,
        expected_row_version=payload.expected_row_version,
    )
