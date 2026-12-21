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


def _ctx(session: Session, auth_session: AuthSession, org_id: int, action_code: str):
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        org_id,
        action_code=action_code,
        platform_message="Platform operators cannot administer tenant permission overrides.",
        correlation_id=str(uuid.uuid4()),
    )


@router.get("/{organization_id}/members/{membership_id}/permission-overrides")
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


@router.patch("/{organization_id}/members/{membership_id}/permission-overrides/{override_id}")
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


@router.post("/{organization_id}/members/{membership_id}/permission-overrides/{override_id}/revoke")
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


@router.get("/{organization_id}/members/{membership_id}/effective-access")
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


@router.get("/{organization_id}/sod-rules")
def list_sod_rules_endpoint(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "sod_rule.list")
    with session.begin():
        items = override_service.list_sod_rules(session, ctx)
    return {"items": items, "total": len(items)}


@router.post("/{organization_id}/sod-rules", status_code=status.HTTP_201_CREATED)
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


@router.post("/{organization_id}/sod-rules/{rule_id}/retire")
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
