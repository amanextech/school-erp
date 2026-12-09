"""Trust / Organization read-only REST endpoints (TRUST-001)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.schemas import (
    FirstSuperAdminIn,
    MemberInviteIn,
    MemberListOut,
    MemberOut,
    MemberRevokeIn,
    OrganizationCreateIn,
    OrganizationLifecycleIn,
    OrganizationListOut,
    OrganizationOut,
    OrganizationUpdateIn,
    PermissionListOut,
    PermissionOut,
    RoleAssignmentCreateIn,
    RoleAssignmentListOut,
    RoleAssignmentOut,
    RoleAssignmentRevokeIn,
    RoleCreateIn,
    RoleListOut,
    RoleOut,
    RoleUpdateIn,
    SuperAdminInvitationListOut,
    SuperAdminInvitationOut,
    SuperAdminInviteIn,
    SuperAdminListOut,
    SuperAdminOut,
    SuperAdminRevokeIn,
)
from app.authn.models import AuthSession
from app.authz.context import PlatformContext, ScopeType
from app.db.session import get_authority_session, get_session
from app.organizations import members as member_service
from app.organizations import roles as role_service
from app.organizations import service as org_service
from app.organizations import super_admins as super_admin_service
from app.organizations.repository import (
    get_organization_for_user,
    list_authorized_organizations,
)

router = APIRouter(
    prefix="/organizations",
    tags=["organizations"],
    dependencies=[Depends(require_session_token), Depends(require_csrf)],
)


@router.post("", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
def register_organization(
    payload: OrganizationCreateIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OrganizationOut:
    platform_ctx = PlatformContext(actor_user_id=auth_session.user_id)
    created = org_service.create_organization(
        authority_session,
        platform_ctx,
        legal_name=payload.legal_name,
        display_name=payload.display_name,
        timezone=payload.timezone,
        idempotency_key=idempotency_key,
    )
    return OrganizationOut.model_validate(created)


@router.get("", response_model=OrganizationListOut)
def list_organizations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OrganizationListOut:
    items, total = list_authorized_organizations(
        session, auth_session.user_id, limit=limit, offset=offset
    )
    return OrganizationListOut(
        items=[OrganizationOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{organization_id}", response_model=OrganizationOut)
def read_organization(
    organization_id: int,
    x_support_grant_id: int | None = Header(default=None, alias="X-Support-Grant-Id"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OrganizationOut:
    correlation_id = str(uuid.uuid4())
    org = get_organization_for_user(
        session,
        auth_session.user_id,
        organization_id,
        support_grant_id=x_support_grant_id,
        correlation_id=correlation_id,
    )
    return OrganizationOut.model_validate(org)


@router.patch("/{organization_id}", response_model=OrganizationOut)
def update_organization_profile(
    organization_id: int,
    payload: OrganizationUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OrganizationOut:
    fields = payload.model_fields_set
    kwargs: dict = {"expected_row_version": payload.expected_row_version}
    for name in (
        "legal_name",
        "display_name",
        "timezone",
        "contact_email",
        "contact_phone",
        "contact_address",
    ):
        if name in fields:
            kwargs[name] = getattr(payload, name)
    updated = org_service.update_organization_for_user(
        session,
        auth_session.user_id,
        organization_id,
        correlation_id=str(uuid.uuid4()),
        **kwargs,
    )
    return OrganizationOut.model_validate(updated)


@router.post("/{organization_id}/deactivate", response_model=OrganizationOut)
def deactivate_organization_endpoint(
    organization_id: int,
    payload: OrganizationLifecycleIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OrganizationOut:
    platform_ctx = PlatformContext(
        actor_user_id=auth_session.user_id,
        correlation_id=str(uuid.uuid4()),
    )
    updated = org_service.deactivate_organization(
        authority_session,
        platform_ctx,
        organization_id,
        expected_row_version=payload.expected_row_version,
        reason=payload.reason,
    )
    return OrganizationOut.model_validate(updated)


@router.post("/{organization_id}/activate", response_model=OrganizationOut)
def activate_organization_endpoint(
    organization_id: int,
    payload: OrganizationLifecycleIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OrganizationOut:
    platform_ctx = PlatformContext(
        actor_user_id=auth_session.user_id,
        correlation_id=str(uuid.uuid4()),
    )
    updated = org_service.activate_organization(
        authority_session,
        platform_ctx,
        organization_id,
        expected_row_version=payload.expected_row_version,
        reason=payload.reason,
    )
    return OrganizationOut.model_validate(updated)


@router.get("/{organization_id}/super-admins", response_model=SuperAdminListOut)
def list_super_admins(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SuperAdminListOut:
    items = super_admin_service.list_super_admins_for_user(
        session,
        auth_session.user_id,
        organization_id,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminListOut(
        items=[SuperAdminOut(**item) for item in items],
        total=len(items),
    )


@router.post(
    "/{organization_id}/super-admins/first",
    response_model=SuperAdminOut,
    status_code=status.HTTP_201_CREATED,
)
def appoint_first_super_admin(
    organization_id: int,
    payload: FirstSuperAdminIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminOut:
    row = super_admin_service.appoint_first_super_admin_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        login_email=payload.login_email,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminOut(**row)


@router.get(
    "/{organization_id}/super-admins/invitations",
    response_model=SuperAdminInvitationListOut,
)
def list_super_admin_invitations(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SuperAdminInvitationListOut:
    items = super_admin_service.list_super_admin_invitations_for_user(
        session,
        auth_session.user_id,
        organization_id,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationListOut(
        items=[SuperAdminInvitationOut.model_validate(item) for item in items],
        total=len(items),
    )


@router.post(
    "/{organization_id}/super-admins/invitations",
    response_model=SuperAdminInvitationOut,
    status_code=status.HTTP_201_CREATED,
)
def invite_super_admin(
    organization_id: int,
    payload: SuperAdminInviteIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminInvitationOut:
    invitation, _ = super_admin_service.invite_super_admin_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        invited_email=payload.invited_email,
        expires_at=payload.expires_at,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationOut.model_validate(invitation)


@router.post(
    "/{organization_id}/super-admins/invitations/{invitation_id}/revoke",
    response_model=SuperAdminInvitationOut,
)
def revoke_super_admin_invitation(
    organization_id: int,
    invitation_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminInvitationOut:
    revoked = super_admin_service.revoke_super_admin_invitation_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        invitation_id=invitation_id,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationOut.model_validate(revoked)


@router.post(
    "/{organization_id}/super-admins/{assignment_id}/revoke",
    response_model=SuperAdminOut,
)
def revoke_super_admin(
    organization_id: int,
    assignment_id: int,
    payload: SuperAdminRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminOut:
    row = super_admin_service.revoke_super_admin_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        assignment_id=assignment_id,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminOut(**row)


@router.get("/{organization_id}/members", response_model=MemberListOut)
def list_members(
    organization_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MemberListOut:
    items, total = member_service.list_members_for_user(
        session,
        auth_session.user_id,
        organization_id,
        status=status_filter,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return MemberListOut(
        items=[MemberOut(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{organization_id}/members/invitations",
    response_model=SuperAdminInvitationListOut,
)
def list_member_invitations(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SuperAdminInvitationListOut:
    items = member_service.list_member_invitations_for_user(
        session,
        auth_session.user_id,
        organization_id,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationListOut(
        items=[SuperAdminInvitationOut.model_validate(item) for item in items],
        total=len(items),
    )


@router.post(
    "/{organization_id}/members/invitations",
    response_model=SuperAdminInvitationOut,
    status_code=status.HTTP_201_CREATED,
)
def invite_member(
    organization_id: int,
    payload: MemberInviteIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminInvitationOut:
    invitation, _ = member_service.invite_member_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        invited_email=payload.invited_email,
        role_id=payload.role_id,
        scope_type=ScopeType(payload.scope_type),
        school_id=payload.school_id,
        expires_at=payload.expires_at,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationOut.model_validate(invitation)


@router.post(
    "/{organization_id}/members/invitations/{invitation_id}/revoke",
    response_model=SuperAdminInvitationOut,
)
def revoke_member_invitation(
    organization_id: int,
    invitation_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminInvitationOut:
    revoked = member_service.revoke_member_invitation_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        invitation_id=invitation_id,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationOut.model_validate(revoked)


@router.get("/{organization_id}/members/{membership_id}", response_model=MemberOut)
def get_member(
    organization_id: int,
    membership_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MemberOut:
    item = member_service.get_member_for_user(
        session,
        auth_session.user_id,
        organization_id,
        membership_id,
        correlation_id=str(uuid.uuid4()),
    )
    return MemberOut(**item)


@router.post("/{organization_id}/members/{membership_id}/revoke", response_model=MemberOut)
def revoke_member(
    organization_id: int,
    membership_id: int,
    payload: MemberRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> MemberOut:
    revoked = member_service.revoke_member_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        membership_id=membership_id,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return MemberOut(**revoked)


@router.get("/{organization_id}/permissions", response_model=PermissionListOut)
def list_permissions(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PermissionListOut:
    items = role_service.list_permissions_for_user(
        session,
        auth_session.user_id,
        organization_id,
        correlation_id=str(uuid.uuid4()),
    )
    return PermissionListOut(
        items=[PermissionOut(**item) for item in items],
        total=len(items),
    )


@router.get("/{organization_id}/roles", response_model=RoleListOut)
def list_roles(
    organization_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleListOut:
    items, total = role_service.list_roles_for_user(
        session,
        auth_session.user_id,
        organization_id,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleListOut(
        items=[RoleOut(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{organization_id}/roles/{role_id}", response_model=RoleOut)
def get_role(
    organization_id: int,
    role_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleOut:
    item = role_service.get_role_for_user(
        session,
        auth_session.user_id,
        organization_id,
        role_id,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleOut(**item)


@router.post(
    "/{organization_id}/roles",
    response_model=RoleOut,
    status_code=status.HTTP_201_CREATED,
)
def create_role(
    organization_id: int,
    payload: RoleCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleOut:
    item = role_service.create_role_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        role_code=payload.role_code,
        display_name=payload.display_name,
        permissions=payload.permissions,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleOut(**item)


@router.patch("/{organization_id}/roles/{role_id}", response_model=RoleOut)
def update_role(
    organization_id: int,
    role_id: int,
    payload: RoleUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleOut:
    item = role_service.update_role_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        role_id=role_id,
        expected_row_version=payload.expected_row_version,
        display_name=payload.display_name,
        status=payload.status,
        permissions=payload.permissions,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleOut(**item)


@router.get("/{organization_id}/role-assignments", response_model=RoleAssignmentListOut)
def list_role_assignments(
    organization_id: int,
    membership_id: int | None = Query(default=None, ge=1),
    role_id: int | None = Query(default=None, ge=1),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleAssignmentListOut:
    items, total = role_service.list_role_assignments_for_user(
        session,
        auth_session.user_id,
        organization_id,
        membership_id=membership_id,
        role_id=role_id,
        status=status_filter,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleAssignmentListOut(
        items=[RoleAssignmentOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{organization_id}/role-assignments",
    response_model=RoleAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def assign_role(
    organization_id: int,
    payload: RoleAssignmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleAssignmentOut:
    assigned = role_service.assign_role_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        membership_id=payload.membership_id,
        role_id=payload.role_id,
        scope=ScopeType(payload.scope_type),
        school_id=payload.school_id,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleAssignmentOut.model_validate(assigned)


@router.post(
    "/{organization_id}/role-assignments/{assignment_id}/revoke",
    response_model=RoleAssignmentOut,
)
def revoke_role_assignment(
    organization_id: int,
    assignment_id: int,
    payload: RoleAssignmentRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleAssignmentOut:
    revoked = role_service.revoke_role_assignment_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        assignment_id=assignment_id,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleAssignmentOut.model_validate(revoked)
