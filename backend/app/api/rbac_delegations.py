"""HTTP API for unified permission delegations, acting authority, delegated approval authority,
and authorization audit history (RBAC-016..020, RBAC-026, SCH-014).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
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
from app.authz import delegations as delegation_service
from app.db.session import get_authority_session, get_session
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations",
    tags=["rbac-delegations"],
    dependencies=[
        Depends(require_authenticated_session),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


class DelegationCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_membership_id: int = Field(ge=1)
    permission_code: str = Field(min_length=3, max_length=120)
    scope_type: Literal["TENANT", "SCHOOL", "CAMPUS", "DEPARTMENT", "ACADEMIC_YEAR"]
    school_id: int | None = Field(default=None, ge=1)
    resource_id: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=500)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_continuing: bool = False


class ActingAuthorityCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acting_for_membership_id: int = Field(ge=1)
    recipient_membership_id: int = Field(ge=1)
    permission_code: str = Field(min_length=3, max_length=120)
    scope_type: Literal["SCHOOL", "CAMPUS", "DEPARTMENT", "ACADEMIC_YEAR"] = "SCHOOL"
    resource_id: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=500)
    starts_at: datetime | None = None
    ends_at: datetime


class ApprovalDelegationCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_policy_rule_id: int = Field(ge=1)
    recipient_membership_id: int = Field(ge=1)
    permission_code: str = Field(min_length=3, max_length=120)
    scope_type: Literal["TENANT", "SCHOOL"]
    school_id: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=500)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_continuing: bool = False


class DelegationRevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class DelegationSodWarningOut(BaseModel):
    rule_code: str
    display_name: str
    severity: Literal["ADVISORY", "MANDATORY"]
    permission_a_code: str
    permission_b_code: str


class DelegationOut(BaseModel):
    id: int
    organization_id: int
    delegation_kind: Literal["GENERAL_PERMISSION", "ACTING_AUTHORITY", "APPROVAL_AUTHORITY"]
    grantor_membership_id: int
    recipient_membership_id: int
    permission_code: str
    scope_type: Literal["TENANT", "SCHOOL", "CAMPUS", "DEPARTMENT", "ACADEMIC_YEAR"]
    school_id: int | None
    resource_id: int | None
    acting_for_membership_id: int | None
    approval_policy_rule_id: int | None
    approval_target_kind: str | None
    approval_action_code: str | None
    is_continuing: bool
    source_assignment_id: int | None
    starts_at: datetime
    ends_at: datetime | None
    reason: str
    status: str
    effective_state: Literal[
        "ACTIVE", "SCHEDULED", "EXPIRED", "REVOKED", "UNVERIFIED_TIME", "INEFFECTIVE"
    ]
    ineffective_reason: str | None = None
    granted_by_user_id: int
    revoked_at: datetime | None
    revoked_by_user_id: int | None
    revocation_reason: str | None
    row_version: int
    created_at: datetime
    updated_at: datetime
    #: Whether the caller may revoke this row; set by list reads only.
    can_revoke: bool | None = None


class DelegationMutationOut(DelegationOut):
    advisory_sod_warnings: list[DelegationSodWarningOut] = Field(default_factory=list)


class DelegationListOut(BaseModel):
    items: list[DelegationOut]
    total: int


class AuthorizationAuditEventOut(BaseModel):
    id: int
    occurred_at: datetime
    actor_user_id: int | None
    action_code: str
    outcome: str
    school_id: int | None
    subject_type: str
    subject_id: int | None
    changes_json: dict[str, Any] | None


class AuthorizationAuditListOut(BaseModel):
    items: list[AuthorizationAuditEventOut]
    total: int


def _ctx(session: Session, auth_session: AuthSession, org_id: int, action_code: str):
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        org_id,
        action_code=action_code,
        platform_message="Platform operators cannot administer tenant delegations.",
        correlation_id=str(uuid.uuid4()),
    )


@router.get("/{organization_id}/delegations", response_model=DelegationListOut)
def list_delegations_endpoint(
    organization_id: int,
    recipient_membership_id: int | None = Query(default=None, ge=1),
    school_id: int | None = Query(default=None, ge=1),
    include_revoked: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "permission_delegation.list")
    with session.begin():
        items = delegation_service.list_delegations(
            session,
            ctx,
            delegation_kind=delegation_service.GENERAL_PERMISSION,
            recipient_membership_id=recipient_membership_id,
            school_id=school_id,
            include_revoked=include_revoked,
        )
    return {"items": items, "total": len(items)}


@router.post(
    "/{organization_id}/delegations",
    status_code=status.HTTP_201_CREATED,
    response_model=DelegationMutationOut,
)
def grant_delegation_endpoint(
    organization_id: int,
    payload: DelegationCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "permission_delegation.grant")
    return delegation_service.grant_delegation(
        authority_session,
        ctx,
        recipient_membership_id=payload.recipient_membership_id,
        permission_code=payload.permission_code,
        scope_type=payload.scope_type,
        school_id=payload.school_id,
        resource_id=payload.resource_id,
        reason=payload.reason,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        is_continuing=payload.is_continuing,
        delegation_kind=delegation_service.GENERAL_PERMISSION,
    )


@router.post(
    "/{organization_id}/delegations/{delegation_id}/revoke",
    response_model=DelegationOut,
)
def revoke_delegation_endpoint(
    organization_id: int,
    delegation_id: int,
    payload: DelegationRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "permission_delegation.revoke")
    return delegation_service.revoke_delegation(
        authority_session,
        ctx,
        delegation_id=delegation_id,
        expected_row_version=payload.expected_row_version,
        reason=payload.reason,
        delegation_kind=delegation_service.GENERAL_PERMISSION,
    )


@router.get(
    "/{organization_id}/schools/{school_id}/acting-authority",
    response_model=DelegationListOut,
)
def list_acting_authority_endpoint(
    organization_id: int,
    school_id: int,
    include_revoked: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "acting_authority.list")
    with session.begin():
        items = delegation_service.list_delegations(
            session,
            ctx,
            delegation_kind=delegation_service.ACTING_AUTHORITY,
            school_id=school_id,
            include_revoked=include_revoked,
        )
    return {"items": items, "total": len(items)}


@router.post(
    "/{organization_id}/schools/{school_id}/acting-authority",
    status_code=status.HTTP_201_CREATED,
    response_model=DelegationMutationOut,
)
def grant_acting_authority_endpoint(
    organization_id: int,
    school_id: int,
    payload: ActingAuthorityCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "acting_authority.grant")
    return delegation_service.grant_delegation(
        authority_session,
        ctx,
        recipient_membership_id=payload.recipient_membership_id,
        permission_code=payload.permission_code,
        scope_type=payload.scope_type,
        school_id=school_id,
        resource_id=payload.resource_id,
        reason=payload.reason,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        is_continuing=False,
        delegation_kind=delegation_service.ACTING_AUTHORITY,
        acting_for_membership_id=payload.acting_for_membership_id,
    )


@router.post(
    "/{organization_id}/schools/{school_id}/acting-authority/{delegation_id}/revoke",
    response_model=DelegationOut,
)
def revoke_acting_authority_endpoint(
    organization_id: int,
    school_id: int,
    delegation_id: int,
    payload: DelegationRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "acting_authority.revoke")
    return delegation_service.revoke_delegation(
        authority_session,
        ctx,
        delegation_id=delegation_id,
        expected_row_version=payload.expected_row_version,
        reason=payload.reason,
        delegation_kind=delegation_service.ACTING_AUTHORITY,
        school_id=school_id,
    )


@router.get("/{organization_id}/approval-delegations", response_model=DelegationListOut)
def list_approval_delegations_endpoint(
    organization_id: int,
    recipient_membership_id: int | None = Query(default=None, ge=1),
    school_id: int | None = Query(default=None, ge=1),
    include_revoked: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "approval_delegation.list")
    with session.begin():
        items = delegation_service.list_delegations(
            session,
            ctx,
            delegation_kind=delegation_service.APPROVAL_AUTHORITY,
            recipient_membership_id=recipient_membership_id,
            school_id=school_id,
            include_revoked=include_revoked,
        )
    return {"items": items, "total": len(items)}


@router.post(
    "/{organization_id}/approval-delegations",
    status_code=status.HTTP_201_CREATED,
    response_model=DelegationMutationOut,
)
def grant_approval_delegation_endpoint(
    organization_id: int,
    payload: ApprovalDelegationCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "approval_delegation.grant")
    return delegation_service.grant_delegation(
        authority_session,
        ctx,
        recipient_membership_id=payload.recipient_membership_id,
        permission_code=payload.permission_code,
        scope_type=payload.scope_type,
        school_id=payload.school_id,
        reason=payload.reason,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        is_continuing=payload.is_continuing,
        delegation_kind=delegation_service.APPROVAL_AUTHORITY,
        approval_policy_rule_id=payload.approval_policy_rule_id,
    )


@router.post(
    "/{organization_id}/approval-delegations/{delegation_id}/revoke",
    response_model=DelegationOut,
)
def revoke_approval_delegation_endpoint(
    organization_id: int,
    delegation_id: int,
    payload: DelegationRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    ctx = _ctx(authority_session, auth_session, organization_id, "approval_delegation.revoke")
    return delegation_service.revoke_delegation(
        authority_session,
        ctx,
        delegation_id=delegation_id,
        expected_row_version=payload.expected_row_version,
        reason=payload.reason,
        delegation_kind=delegation_service.APPROVAL_AUTHORITY,
    )


@router.get("/{organization_id}/authorization-audit", response_model=AuthorizationAuditListOut)
def list_authorization_audit_endpoint(
    organization_id: int,
    school_id: int | None = Query(default=None, ge=1),
    subject_type: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    subject_id: int | None = Query(default=None, ge=1),
    membership_id: int | None = Query(default=None, ge=1),
    role_id: int | None = Query(default=None, ge=1),
    actor_user_id: int | None = Query(default=None, ge=1),
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _ctx(session, auth_session, organization_id, "authorization_audit.list")
    with session.begin():
        items, total = delegation_service.search_authorization_audit(
            session,
            ctx,
            school_id=school_id,
            subject_type=subject_type,
            subject_id=subject_id,
            membership_id=membership_id,
            role_id=role_id,
            actor_user_id=actor_user_id,
            from_date=from_date,
            to_date=to_date,
            limit=limit,
            offset=offset,
        )
    return {"items": items, "total": total}
