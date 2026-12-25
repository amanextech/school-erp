"""Trust / Organization read-only REST endpoints (TRUST-001)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.schemas import (
    ApprovalDecisionIn,
    ApprovalDecisionOut,
    ApprovalRequestCreateIn,
    ApprovalRequestDetailOut,
    ApprovalRequestListOut,
    ApprovalRequestOut,
    ApprovalTypeListOut,
    ApprovalTypeOut,
    FirstSuperAdminIn,
    GoverningPrincipalAppointIn,
    CampusAdministratorGrantIn,
    CampusAdministratorListOut,
    CampusAdministratorOut,
    CampusAdministratorRevokeIn,
    CampusCreateIn,
    CampusListOut,
    CampusOut,
    CampusUpdateIn,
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
    RoleCopyIn,
    RoleCustomCopyIn,
    MembershipRemovalImpactOut,
    RoleCreateIn,
    RoleImpactPreviewIn,
    RoleImpactPreviewOut,
    RoleListOut,
    RoleOut,
    RoleTemplateCopyIn,
    RoleTemplateListOut,
    RoleTemplateOut,
    RoleUpdateIn,
    SchoolCampusAssignmentCancelIn,
    SchoolCampusAssignmentCreateIn,
    SchoolCampusAssignmentEndIn,
    SchoolCampusAssignmentListOut,
    SchoolCampusAssignmentOut,
    SchoolCampusCreateIn,
    SchoolCreateIn,
    SchoolLifecycleIn,
    SchoolListOut,
    SchoolOut,
    SchoolUpdateIn,
    StandaloneSchoolCreateIn,
    StandaloneSchoolOut,
    SuperAdminInvitationListOut,
    SuperAdminInvitationOut,
    SuperAdminInviteIn,
    SuperAdminListOut,
    SuperAdminOut,
    SuperAdminRevokeIn,
    SupportGrantCreateIn,
    SupportGrantListOut,
    SupportGrantOut,
)
from app.approvals import service as approval_service
from app.approvals import policy as approval_policy
from app.approvals.models import APPROVED, REJECTED
from app.authn.models import AuthSession
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.db.session import get_authority_session, get_session
from app.organizations import campuses as campus_service
from app.organizations import members as member_service
from app.organizations._guards import require_active_tenant_user
from app.organizations import onboarding as onboarding_service
from app.organizations import roles as role_service
from app.organizations import schools as school_service
from app.organizations import service as org_service
from app.organizations import super_admins as super_admin_service
from app.organizations.repository import (
    get_organization_for_user,
    list_authorized_organizations,
)
from app.errors import InvalidInput
from app.platform import support as support_service

router = APIRouter(
    prefix="/organizations",
    tags=["organizations"],
    dependencies=[
        Depends(require_session_token),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


def _school_out(session: Session, school) -> SchoolOut:
    from sqlalchemy import select
    from app.organizations.models import Organization

    org_tz = session.scalar(
        select(Organization.timezone).where(Organization.id == school.organization_id)
    )
    out = SchoolOut.model_validate(school)
    out.effective_timezone = school.timezone or org_tz
    out.timezone_inherited = school.timezone is None
    return out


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
        organization_type=payload.organization_type,
        idempotency_key=idempotency_key,
    )
    return OrganizationOut.model_validate(created)


@router.post(
    "/standalone-school",
    response_model=StandaloneSchoolOut,
    status_code=status.HTTP_201_CREATED,
)
def onboard_standalone_school_endpoint(
    payload: StandaloneSchoolCreateIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
    session: Session = Depends(get_session),
) -> StandaloneSchoolOut:
    """Idempotent, resumable onboarding. Requires ``Idempotency-Key``; repeat the same
    request with the same key after any failure to resume it."""
    platform_ctx = PlatformContext(actor_user_id=auth_session.user_id)
    org, school = onboarding_service.onboard_standalone_school(
        authority_session,
        session,
        platform_ctx,
        idempotency_key=idempotency_key,
        legal_name=payload.legal_name,
        display_name=payload.display_name,
        timezone=payload.timezone,
        school_code=payload.school_code,
        contact_email=payload.contact_email,
        contact_phone=payload.contact_phone,
        contact_address=payload.contact_address,
    )
    return StandaloneSchoolOut(
        organization=OrganizationOut.model_validate(org),
        school=SchoolOut.model_validate(school),
    )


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
    authority_session: Session = Depends(get_authority_session),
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
    response_model=SuperAdminInvitationOut,
    status_code=status.HTTP_201_CREATED,
)
def appoint_first_super_admin(
    organization_id: int,
    payload: FirstSuperAdminIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminInvitationOut:
    invitation = super_admin_service.appoint_first_super_admin_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        login_email=payload.login_email,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationOut.model_validate(invitation)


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
    school_id: int | None = Query(default=None, ge=1),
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
        school_id=school_id,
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
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SuperAdminInvitationListOut:
    items = member_service.list_member_invitations_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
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
        invited_mobile=payload.invited_mobile,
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


@router.post(
    "/{organization_id}/members/invitations/{invitation_id}/notify",
    response_model=SuperAdminInvitationOut,
)
def resend_member_invitation(
    organization_id: int,
    invitation_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuperAdminInvitationOut:
    invitation = member_service.resend_member_invitation_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        invitation_id=invitation_id,
        correlation_id=str(uuid.uuid4()),
    )
    return SuperAdminInvitationOut.model_validate(invitation)


@router.get("/{organization_id}/members/{membership_id}", response_model=MemberOut)
def get_member(
    organization_id: int,
    membership_id: int,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MemberOut:
    item = member_service.get_member_for_user(
        session,
        auth_session.user_id,
        organization_id,
        membership_id,
        school_id=school_id,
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


@router.post("/{organization_id}/members/{membership_id}/suspend", response_model=MemberOut)
def suspend_member(
    organization_id: int,
    membership_id: int,
    payload: MemberRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> MemberOut:
    changed = member_service.set_member_suspension_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        membership_id=membership_id,
        suspend=True,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return MemberOut(**changed)


@router.post("/{organization_id}/members/{membership_id}/restore", response_model=MemberOut)
def restore_member(
    organization_id: int,
    membership_id: int,
    payload: MemberRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> MemberOut:
    changed = member_service.set_member_suspension_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        membership_id=membership_id,
        suspend=False,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return MemberOut(**changed)


@router.get(
    "/{organization_id}/members/{membership_id}/removal-impact",
    response_model=MembershipRemovalImpactOut,
)
def preview_member_removal(
    organization_id: int,
    membership_id: int,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MembershipRemovalImpactOut:
    item = member_service.preview_member_removal_for_user(
        session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        membership_id=membership_id,
        school_id=school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return MembershipRemovalImpactOut(**item)


@router.get("/{organization_id}/permissions", response_model=PermissionListOut)
def list_permissions(
    organization_id: int,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PermissionListOut:
    items = role_service.list_permissions_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return PermissionListOut(
        items=[PermissionOut(**item) for item in items],
        total=len(items),
    )


@router.get("/{organization_id}/roles", response_model=RoleListOut)
def list_roles(
    organization_id: int,
    school_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleListOut:
    items, total = role_service.list_roles_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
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
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleOut:
    item = role_service.get_role_for_user(
        session,
        auth_session.user_id,
        organization_id,
        role_id,
        school_id=school_id,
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
        description=payload.description,
        permissions=payload.permissions,
        scope_type=ScopeType(payload.scope_type),
        school_id=payload.school_id,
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
        description=payload.description,
        status=payload.status,
        permissions=payload.permissions,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleOut(**item)


@router.get("/{organization_id}/role-templates", response_model=RoleTemplateListOut)
def list_role_templates_endpoint(
    organization_id: int,
    scope_type: str | None = Query(default=None),
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleTemplateListOut:
    items = role_service.list_role_templates_for_user(
        session,
        auth_session.user_id,
        organization_id,
        scope_type=scope_type,
        school_id=school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleTemplateListOut(
        items=[RoleTemplateOut(**item) for item in items],
        total=len(items),
    )


@router.get(
    "/{organization_id}/role-templates/{template_code}",
    response_model=RoleTemplateOut,
)
def get_role_template_endpoint(
    organization_id: int,
    template_code: str,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleTemplateOut:
    item = role_service.get_role_template_for_user(
        session,
        auth_session.user_id,
        organization_id,
        template_code,
        school_id=school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleTemplateOut(**item)


@router.post(
    "/{organization_id}/role-templates/{template_code}/copy",
    response_model=RoleOut,
    status_code=status.HTTP_201_CREATED,
)
def copy_role_from_template_endpoint(
    organization_id: int,
    template_code: str,
    payload: RoleTemplateCopyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleOut:
    item = role_service.copy_role_from_template_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        template_code=template_code,
        role_code=payload.role_code,
        display_name=payload.display_name,
        description=payload.description,
        scope_type=ScopeType(payload.scope_type),
        school_id=payload.school_id,
        permissions=payload.permissions,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleOut(**item)


@router.post(
    "/{organization_id}/roles/{role_id}/copy",
    response_model=RoleOut,
    status_code=status.HTTP_201_CREATED,
)
def copy_existing_role_endpoint(
    organization_id: int,
    role_id: int,
    payload: RoleCustomCopyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleOut:
    item = role_service.copy_existing_role_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        source_role_id=role_id,
        permissions=payload.permissions,
        role_code=payload.role_code,
        display_name=payload.display_name,
        description=payload.description,
        scope_type=ScopeType(payload.scope_type),
        school_id=payload.school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleOut(**item)


@router.post(
    "/{organization_id}/roles/{role_id}/impact-preview",
    response_model=RoleImpactPreviewOut,
)
def preview_role_change_impact_endpoint(
    organization_id: int,
    role_id: int,
    payload: RoleImpactPreviewIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleImpactPreviewOut:
    item = role_service.preview_role_change_impact_for_user(
        session,
        auth_session.user_id,
        organization_id,
        role_id,
        permissions=payload.permissions,
        status=payload.status,
        school_id=payload.school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleImpactPreviewOut(**item)


@router.get("/{organization_id}/role-assignments", response_model=RoleAssignmentListOut)
def list_role_assignments(
    organization_id: int,
    membership_id: int | None = Query(default=None, ge=1),
    role_id: int | None = Query(default=None, ge=1),
    school_id: int | None = Query(default=None, ge=1),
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
        school_id=school_id,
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


@router.get("/{organization_id}/schools", response_model=SchoolListOut)
def list_schools_endpoint(
    organization_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolListOut:
    items, total = school_service.list_schools_for_user(
        session,
        auth_session.user_id,
        organization_id,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return SchoolListOut(
        items=[_school_out(session, item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{organization_id}/schools",
    response_model=SchoolOut,
    status_code=status.HTTP_201_CREATED,
)
def create_school_endpoint(
    organization_id: int,
    payload: SchoolCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolOut:
    created = school_service.create_school_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_code=payload.school_code,
        legal_name=payload.legal_name,
        display_name=payload.display_name,
        correlation_id=str(uuid.uuid4()),
    )
    return _school_out(session, created)


@router.get("/{organization_id}/schools/{school_id}", response_model=SchoolOut)
def get_school_endpoint(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolOut:
    found = school_service.get_school_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return _school_out(session, found)


@router.patch("/{organization_id}/schools/{school_id}", response_model=SchoolOut)
def update_school_endpoint(
    organization_id: int,
    school_id: int,
    payload: SchoolUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolOut:
    updated = school_service.update_school_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        expected_row_version=payload.expected_row_version,
        school_code=payload.school_code,
        legal_name=payload.legal_name,
        display_name=payload.display_name,
        timezone=payload.timezone,
        status=payload.status,
        contact_email=payload.contact_email,
        contact_phone=payload.contact_phone,
        contact_address=payload.contact_address,
        fields_set=set(payload.model_fields_set),
        correlation_id=str(uuid.uuid4()),
    )
    return _school_out(session, updated)


@router.post("/{organization_id}/schools/{school_id}/lifecycle", response_model=SchoolOut)
def transition_school_lifecycle_endpoint(
    organization_id: int,
    school_id: int,
    payload: SchoolLifecycleIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolOut:
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="school.administer",
        platform_message="Platform operators use a support grant, not school lifecycle administration.",
        correlation_id=str(uuid.uuid4()),
    )
    updated = org_service.transition_school_lifecycle(
        session,
        ctx,
        school_id,
        target_status=payload.target_status,
        reason=payload.reason,
        expected_row_version=payload.expected_row_version,
    )
    return _school_out(session, updated)


@router.post(
    "/{organization_id}/schools/{school_id}/members/{membership_id}/remove",
    response_model=RoleAssignmentListOut,
)
def remove_school_staff_endpoint(
    organization_id: int,
    school_id: int,
    membership_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleAssignmentListOut:
    removed = member_service.remove_school_staff_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        membership_id=membership_id,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleAssignmentListOut(
        items=[RoleAssignmentOut.model_validate(item) for item in removed],
        total=len(removed),
        limit=len(removed) or 20,
        offset=0,
    )


@router.get(
    "/{organization_id}/schools/{school_id}/governing-principals",
    response_model=RoleAssignmentListOut,
)
def list_governing_principals_endpoint(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RoleAssignmentListOut:
    items = role_service.list_governing_principals_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleAssignmentListOut(
        items=[RoleAssignmentOut.model_validate(item) for item in items],
        total=len(items),
        limit=len(items) or 20,
        offset=0,
    )


@router.post(
    "/{organization_id}/schools/{school_id}/governing-principals",
    response_model=RoleAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def appoint_governing_principal_endpoint(
    organization_id: int,
    school_id: int,
    payload: GoverningPrincipalAppointIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleAssignmentOut:
    assigned = role_service.appoint_governing_principal_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        membership_id=payload.membership_id,
        role_id=payload.role_id,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleAssignmentOut.model_validate(assigned)


@router.post(
    "/{organization_id}/schools/{school_id}/governing-principals/{assignment_id}/revoke",
    response_model=RoleAssignmentOut,
)
def revoke_governing_principal_endpoint(
    organization_id: int,
    school_id: int,
    assignment_id: int,
    payload: RoleAssignmentRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RoleAssignmentOut:
    revoked = role_service.revoke_governing_principal_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        assignment_id=assignment_id,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return RoleAssignmentOut.model_validate(revoked)


@router.post(
    "/{organization_id}/schools/{school_id}/campuses",
    response_model=CampusOut,
    status_code=status.HTTP_201_CREATED,
)
def create_school_campus_endpoint(
    organization_id: int,
    school_id: int,
    payload: SchoolCampusCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusOut:
    created = campus_service.create_campus_for_user(
        session,
        auth_session.user_id,
        organization_id,
        name=payload.name,
        campus_code=payload.campus_code,
        address=payload.address,
        school_id=school_id,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusOut.model_validate(created)


@router.get("/{organization_id}/schools/{school_id}/campuses", response_model=CampusListOut)
def list_school_campuses_endpoint(
    organization_id: int,
    school_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusListOut:
    items, total = school_service.list_school_campuses_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusListOut(
        items=[CampusOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{organization_id}/schools/{school_id}/campuses/{campus_id}", response_model=CampusOut)
def get_school_campus_endpoint(
    organization_id: int,
    school_id: int,
    campus_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusOut:
    found = school_service.get_school_campus_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        campus_id,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusOut.model_validate(found)


@router.get("/{organization_id}/campuses", response_model=CampusListOut)
def list_campuses_endpoint(
    organization_id: int,
    status_filter: Literal["ACTIVE", "INACTIVE"] | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusListOut:
    items, total = campus_service.list_campuses_for_user(
        session,
        auth_session.user_id,
        organization_id,
        status=status_filter,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusListOut(
        items=[CampusOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{organization_id}/campuses",
    response_model=CampusOut,
    status_code=status.HTTP_201_CREATED,
)
def create_campus_endpoint(
    organization_id: int,
    payload: CampusCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusOut:
    created = campus_service.create_campus_for_user(
        session,
        auth_session.user_id,
        organization_id,
        name=payload.name,
        campus_code=payload.campus_code,
        address=payload.address,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusOut.model_validate(created)


@router.get("/{organization_id}/campuses/{campus_id}", response_model=CampusOut)
def get_campus_endpoint(
    organization_id: int,
    campus_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusOut:
    found = campus_service.get_campus_for_user(
        session,
        auth_session.user_id,
        organization_id,
        campus_id,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusOut.model_validate(found)


@router.patch("/{organization_id}/campuses/{campus_id}", response_model=CampusOut)
def update_campus_endpoint(
    organization_id: int,
    campus_id: int,
    payload: CampusUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusOut:
    updated = campus_service.update_campus_for_user(
        session,
        auth_session.user_id,
        organization_id,
        campus_id,
        expected_row_version=payload.expected_row_version,
        campus_code=payload.campus_code,
        name=payload.name,
        address=payload.address,
        status=payload.status,
        fields_set=set(payload.model_fields_set),
        correlation_id=str(uuid.uuid4()),
    )
    return CampusOut.model_validate(updated)


@router.get(
    "/{organization_id}/campuses/{campus_id}/administrators",
    response_model=CampusAdministratorListOut,
)
def list_campus_administrators_endpoint(
    organization_id: int,
    campus_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusAdministratorListOut:
    items = campus_service.list_campus_administrators_for_user(
        session,
        auth_session.user_id,
        organization_id,
        campus_id,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusAdministratorListOut(
        items=[CampusAdministratorOut.model_validate(item) for item in items],
        total=len(items),
    )


@router.post(
    "/{organization_id}/campuses/{campus_id}/administrators",
    response_model=CampusAdministratorOut,
    status_code=status.HTTP_201_CREATED,
)
def grant_campus_administrator_endpoint(
    organization_id: int,
    campus_id: int,
    payload: CampusAdministratorGrantIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> CampusAdministratorOut:
    granted = campus_service.grant_campus_administrator_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        campus_id=campus_id,
        membership_id=payload.membership_id,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusAdministratorOut.model_validate(granted)


@router.post(
    "/{organization_id}/campuses/{campus_id}/administrators/{admin_id}/revoke",
    response_model=CampusAdministratorOut,
)
def revoke_campus_administrator_endpoint(
    organization_id: int,
    campus_id: int,
    admin_id: int,
    payload: CampusAdministratorRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> CampusAdministratorOut:
    revoked = campus_service.revoke_campus_administrator_for_user(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        campus_id=campus_id,
        admin_id=admin_id,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return CampusAdministratorOut.model_validate(revoked)


@router.get(
    "/{organization_id}/campus-assignments",
    response_model=SchoolCampusAssignmentListOut,
)
def list_campus_assignments_endpoint(
    organization_id: int,
    school_id: int | None = Query(default=None, ge=1),
    campus_id: int | None = Query(default=None, ge=1),
    status_filter: Literal["ACTIVE", "CANCELLED"] | None = Query(default=None, alias="status"),
    timeframe: Literal["CURRENT", "FUTURE", "HISTORICAL", "ALL"] | None = Query(default=None),
    as_of: date | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolCampusAssignmentListOut:
    items, total = campus_service.list_assignments_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
        campus_id=campus_id,
        status=status_filter,
        timeframe=timeframe,
        as_of=as_of,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return SchoolCampusAssignmentListOut(
        items=[SchoolCampusAssignmentOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{organization_id}/campus-assignments/{assignment_id}",
    response_model=SchoolCampusAssignmentOut,
)
def get_campus_assignment_endpoint(
    organization_id: int,
    assignment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolCampusAssignmentOut:
    found = campus_service.get_assignment_for_user(
        session,
        auth_session.user_id,
        organization_id,
        assignment_id,
        correlation_id=str(uuid.uuid4()),
    )
    return SchoolCampusAssignmentOut.model_validate(found)


@router.get(
    "/{organization_id}/schools/{school_id}/campus-assignments",
    response_model=SchoolCampusAssignmentListOut,
)
def list_school_campus_assignments_endpoint(
    organization_id: int,
    school_id: int,
    campus_id: int | None = Query(default=None, ge=1),
    status_filter: Literal["ACTIVE", "CANCELLED"] | None = Query(default=None, alias="status"),
    timeframe: Literal["CURRENT", "FUTURE", "HISTORICAL", "ALL"] | None = Query(default=None),
    as_of: date | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolCampusAssignmentListOut:
    items, total = campus_service.list_assignments_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
        campus_id=campus_id,
        status=status_filter,
        timeframe=timeframe,
        as_of=as_of,
        limit=limit,
        offset=offset,
        correlation_id=str(uuid.uuid4()),
    )
    return SchoolCampusAssignmentListOut(
        items=[SchoolCampusAssignmentOut.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{organization_id}/schools/{school_id}/campus-assignments",
    response_model=SchoolCampusAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_school_campus_assignment_endpoint(
    organization_id: int,
    school_id: int,
    payload: SchoolCampusAssignmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolCampusAssignmentOut:
    created = campus_service.assign_campus_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
        campus_id=payload.campus_id,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        correlation_id=str(uuid.uuid4()),
    )
    return SchoolCampusAssignmentOut.model_validate(created)


@router.post(
    "/{organization_id}/schools/{school_id}/campus-assignments/{assignment_id}/end",
    response_model=SchoolCampusAssignmentOut,
)
def end_school_campus_assignment_endpoint(
    organization_id: int,
    school_id: int,
    assignment_id: int,
    payload: SchoolCampusAssignmentEndIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolCampusAssignmentOut:
    ended = campus_service.end_assignment_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
        assignment_id=assignment_id,
        ends_on=payload.ends_on,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return SchoolCampusAssignmentOut.model_validate(ended)


@router.post(
    "/{organization_id}/schools/{school_id}/campus-assignments/{assignment_id}/cancel",
    response_model=SchoolCampusAssignmentOut,
)
def cancel_school_campus_assignment_endpoint(
    organization_id: int,
    school_id: int,
    assignment_id: int,
    payload: SchoolCampusAssignmentCancelIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolCampusAssignmentOut:
    cancelled = campus_service.cancel_assignment_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id=school_id,
        assignment_id=assignment_id,
        expected_row_version=payload.expected_row_version,
        correlation_id=str(uuid.uuid4()),
    )
    return SchoolCampusAssignmentOut.model_validate(cancelled)


def _support_out(grant, actions: frozenset[str] | list[str]) -> SupportGrantOut:
    return SupportGrantOut(
        id=grant.id,
        organization_id=grant.organization_id,
        scope_type=grant.scope_type,
        school_id=grant.school_id,
        operator_id=grant.operator_id,
        authorized_by_membership_id=grant.authorized_by_membership_id,
        reason=grant.reason,
        actions=sorted(actions),
        status=grant.status,
        starts_at=grant.starts_at,
        expires_at=grant.expires_at,
        revoked_at=grant.revoked_at,
        revoked_by_membership_id=grant.revoked_by_membership_id,
        renews_grant_id=grant.renews_grant_id,
        correlation_id=grant.correlation_id,
        created_at=grant.created_at,
        row_version=grant.row_version,
    )


@router.get("/{organization_id}/support-grants", response_model=SupportGrantListOut)
def list_support_grants_endpoint(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SupportGrantListOut:
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="support_grant.list",
        platform_message="Platform operators do not manage tenant support grants.",
        correlation_id=str(uuid.uuid4()),
    )
    rows = support_service.list_support_grants(session, ctx)
    items = [_support_out(grant, actions) for grant, actions in rows]
    return SupportGrantListOut(items=items, total=len(items))


@router.post(
    "/{organization_id}/support-grants",
    response_model=SupportGrantOut,
    status_code=status.HTTP_201_CREATED,
)
def create_support_grant_endpoint(
    organization_id: int,
    payload: SupportGrantCreateIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SupportGrantOut:
    if not idempotency_key or not idempotency_key.strip():
        raise InvalidInput("The Idempotency-Key header is required to create a support grant.")
    corr_id = str(
        uuid.uuid5(
            uuid.NAMESPACE_OID,
            f"support_grant:{organization_id}:{auth_session.user_id}:{idempotency_key.strip()}",
        )
    )
    ctx = require_active_tenant_user(
        authority_session,
        auth_session.user_id,
        organization_id,
        action_code="support_grant.authorize",
        platform_message="Platform operators do not authorize tenant support grants.",
        correlation_id=corr_id,
    )
    grant = support_service.authorize_support(
        authority_session,
        ctx,
        operator_user_id=payload.operator_user_id,
        reason=payload.reason,
        actions=payload.actions,
        scope=ScopeType(payload.scope_type),
        school_id=payload.school_id,
        starts_at=payload.starts_at,
        expires_at=payload.expires_at,
        renews_grant_id=payload.renews_grant_id,
        correlation_id=corr_id,
    )
    return _support_out(
        grant, support_service.grant_actions(authority_session, organization_id, grant.id)
    )


@router.post(
    "/{organization_id}/support-grants/{grant_id}/revoke",
    response_model=SupportGrantOut,
)
def revoke_support_grant_endpoint(
    organization_id: int,
    grant_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SupportGrantOut:
    ctx = require_active_tenant_user(
        authority_session,
        auth_session.user_id,
        organization_id,
        action_code="support_grant.revoke",
        platform_message="Platform operators do not revoke tenant support grants.",
        correlation_id=str(uuid.uuid4()),
    )
    grant = support_service.revoke_support(authority_session, ctx, grant_id=grant_id)
    return _support_out(
        grant, support_service.grant_actions(authority_session, organization_id, grant.id)
    )


def _approval_out(item) -> ApprovalRequestOut:
    """Serialize a request; a lapsed PENDING request is reported as EXPIRED."""
    out = ApprovalRequestOut.model_validate(item)
    out.status = getattr(item, "effective_status", item.status)
    return out


@router.get("/{organization_id}/approvals/types", response_model=ApprovalTypeListOut)
def list_approval_types_endpoint(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalTypeListOut:
    """The server-registered approval types; clients cannot define their own authority."""
    require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="approval.types",
        platform_message="Platform operators do not use tenant approvals.",
    )
    items = [
        ApprovalTypeOut(
            request_type=p.request_type,
            description=p.description,
            target_kinds=sorted(p.target_kinds),
            actions=sorted(p.actions),
            scopes=sorted(scope.value for scope in p.scopes),
            create_permission=p.create_permission,
            approve_permission=p.approve_permission,
            default_validity_seconds=int(p.default_validity.total_seconds()),
            max_validity_seconds=int(p.max_validity.total_seconds()),
        )
        for p in approval_policy.registered_policies()
    ]
    return ApprovalTypeListOut(items=items, total=len(items))


@router.get("/{organization_id}/approvals", response_model=ApprovalRequestListOut)
def list_approvals_endpoint(
    organization_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    school_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalRequestListOut:
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="approval.list",
        platform_message="Platform operators do not use tenant approvals.",
        correlation_id=str(uuid.uuid4()),
    )
    items, total = approval_service.list_approval_requests(
        session,
        ctx,
        status=status_filter,
        school_id=school_id,
        limit=limit,
        offset=offset,
    )
    return ApprovalRequestListOut(
        items=[_approval_out(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{organization_id}/approvals",
    response_model=ApprovalRequestOut,
    status_code=status.HTTP_201_CREATED,
)
def create_approval_endpoint(
    organization_id: int,
    payload: ApprovalRequestCreateIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalRequestOut:
    corr_id = (
        str(
            uuid.uuid5(
                uuid.NAMESPACE_OID,
                f"approval:{organization_id}:{auth_session.user_id}:{idempotency_key}",
            )
        )
        if idempotency_key
        else str(uuid.uuid4())
    )
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="approval.create",
        platform_message="Platform operators do not use tenant approvals.",
        correlation_id=corr_id,
    )
    created = approval_service.create_approval_request(
        session,
        ctx,
        request_type=payload.request_type,
        target_kind=payload.target_kind,
        target_id=payload.target_id,
        requested_action=payload.requested_action,
        reason=payload.reason,
        scope=ScopeType(payload.scope_type),
        school_id=payload.school_id,
        payload=payload.payload,
        expires_at=payload.expires_at,
        correlation_id=corr_id,
    )
    return _approval_out(created)


@router.get("/{organization_id}/approvals/{request_id}", response_model=ApprovalRequestDetailOut)
def get_approval_endpoint(
    organization_id: int,
    request_id: int,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalRequestDetailOut:
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="approval.get",
        platform_message="Platform operators do not use tenant approvals.",
        correlation_id=str(uuid.uuid4()),
    )
    req, history = approval_service.get_approval_request(
        session, ctx, request_id=request_id, school_id=school_id,
    )
    return ApprovalRequestDetailOut(
        request=_approval_out(req),
        history=[ApprovalDecisionOut.model_validate(item) for item in history],
    )


@router.post(
    "/{organization_id}/approvals/{request_id}/approve",
    response_model=ApprovalRequestOut,
)
def approve_request_endpoint(
    organization_id: int,
    request_id: int,
    payload: ApprovalDecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalRequestOut:
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="approval.approve",
        platform_message="Platform operators do not use tenant approvals.",
        correlation_id=str(uuid.uuid4()),
    )
    decided = approval_service.decide_approval_request(
        session, ctx, request_id=request_id, decision=APPROVED, remarks=payload.remarks
    )
    return _approval_out(decided)


@router.post(
    "/{organization_id}/approvals/{request_id}/reject",
    response_model=ApprovalRequestOut,
)
def reject_request_endpoint(
    organization_id: int,
    request_id: int,
    payload: ApprovalDecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalRequestOut:
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="approval.reject",
        platform_message="Platform operators do not use tenant approvals.",
        correlation_id=str(uuid.uuid4()),
    )
    decided = approval_service.decide_approval_request(
        session, ctx, request_id=request_id, decision=REJECTED, remarks=payload.remarks
    )
    return _approval_out(decided)


@router.post(
    "/{organization_id}/approvals/{request_id}/cancel",
    response_model=ApprovalRequestOut,
)
def cancel_request_endpoint(
    organization_id: int,
    request_id: int,
    payload: ApprovalDecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalRequestOut:
    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="approval.cancel",
        platform_message="Platform operators do not use tenant approvals.",
        correlation_id=str(uuid.uuid4()),
    )
    cancelled = approval_service.cancel_approval_request(
        session, ctx, request_id=request_id, remarks=payload.remarks
    )
    return _approval_out(cancelled)
