"""Trust staff membership administration services (TRUST-006).

Reuses OrganizationMembership, UserAccount, UserInvitation, RoleAssignment,
and existing authz/authn transaction and auditing foundations.
"""

from __future__ import annotations

from app.authn.service import resend_invitation_notice

from datetime import datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.audit.denials import record_refusal
from app.authn import service as authn_service
from app.authn.models import UserInvitation
from app.authz import service as authz_service
from app.authz.access import current_school_memberships, resolve
from app.authz.clock import current_marks
from app.authz.context import ScopeType
from app.authz.models import (
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.authz.permissions import SCHOOL_APPLICABLE
from app.db.transaction import authority_operation
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations._guards import require_active_tenant_user
from app.organizations.models import ACTIVE
from app.validation import email_value, instant_value

MEMBERSHIP_STATUSES = frozenset({"ACTIVE", "SUSPENDED", "REVOKED"})


def _member_row(membership: OrganizationMembership, user: UserAccount) -> dict[str, Any]:
    return {
        "membership_id": membership.id,
        "organization_id": membership.organization_id,
        "user_id": user.id,
        "login_email": user.login_email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "membership_status": membership.membership_status,
        "account_status": user.account_status,
        "joined_at": membership.joined_at,
        "revoked_at": membership.revoked_at,
        "created_at": membership.created_at,
        "updated_at": membership.updated_at,
        "row_version": membership.row_version,
    }


def _require_tenant_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    action_code: str,
    correlation_id: str | None = None,
):
    return require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code=action_code,
        platform_message="Platform operators cannot manage tenant staff memberships.",
        correlation_id=correlation_id,
    )


def list_members_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    status: str | None = None,
    school_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """List Trust staff memberships (or school-assigned staff when school_id is set)."""
    if status is not None and status not in MEMBERSHIP_STATUSES:
        raise InvalidInput("status must be ACTIVE, SUSPENDED, or REVOKED.")
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="member.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = (
            access.allows("membership.view", school_id)
            if school_id is not None
            else access.allows("membership.view")
        )
        if allowed:
            query = (
                select(OrganizationMembership, UserAccount)
                .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
                .where(OrganizationMembership.organization_id == organization_id)
            )
            if school_id is not None:
                query = query.where(
                    OrganizationMembership.id.in_(current_school_memberships(current_marks(session), organization_id, school_id)),
                    OrganizationMembership.membership_status == ACTIVE,
                )
            if status is not None:
                query = query.where(OrganizationMembership.membership_status == status)
            rows = list(session.execute(query.order_by(OrganizationMembership.id)).all())
    if not allowed:
        record_refusal(session, ctx, "member.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    total = len(rows)
    page = rows[offset : offset + limit]
    return [_member_row(membership, user) for membership, user in page], total


def get_member_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    membership_id: int,
    *,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Retrieve a staff membership within the viewer's requested scope."""
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="member.get",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = access.allows("membership.view", school_id)
        row = None
        if allowed:
            query = (
                select(OrganizationMembership, UserAccount)
                .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.id == membership_id,
                )
            )
            if school_id is not None:
                query = query.where(
                    OrganizationMembership.id.in_(current_school_memberships(current_marks(session), organization_id, school_id)),
                    OrganizationMembership.membership_status == ACTIVE,
                )
            row = session.execute(query).one_or_none()
    if not allowed:
        record_refusal(session, ctx, "member.get", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if row is None:
        raise NotFound("Membership not found.")
    return _member_row(*row)


def list_member_invitations_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> list[UserInvitation]:
    """List non-Super-Admin staff invitations (school-filtered when school_id is set)."""
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="member.invitation.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = (
            access.allows("membership.view", school_id)
            if school_id is not None
            else access.allows("membership.view")
        )
        if allowed:
            query = (
                select(UserInvitation)
                .join(
                    Role,
                    and_(
                        Role.organization_id == UserInvitation.organization_id,
                        Role.id == UserInvitation.role_id,
                    ),
                )
                .where(
                    UserInvitation.organization_id == organization_id,
                    ~Role.is_system_role,
                )
            )
            if school_id is not None:
                query = query.where(
                    UserInvitation.scope_type == ScopeType.SCHOOL.value,
                    UserInvitation.school_id == school_id,
                )
            invitations = list(session.scalars(query.order_by(UserInvitation.id)))
    if not allowed:
        record_refusal(session, ctx, "member.invitation.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    return invitations


@authority_operation
def invite_member_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    invited_email: str | None = None,
    invited_mobile: str | None = None,
    role_id: int,
    scope_type: ScopeType,
    school_id: int | None,
    expires_at: datetime,
    correlation_id: str | None = None,
) -> tuple[UserInvitation, str]:
    """Invite a Trust staff member with an explicit non-Super-Admin role."""
    normalized_email, normalized_mobile = authn_service.invitation_contact(
        invited_email, invited_mobile
    )
    instant_value(expires_at, "expires_at")
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="member.invite",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        if scope_type is ScopeType.SCHOOL:
            allowed = (
                school_id is not None
                and (access.allows("membership.manage") or access.allows("membership.invite_school", school_id))
                and access.allows("role.assign", school_id)
            )
        else:
            allowed = access.allows("membership.manage") and access.allows("role.assign", None)
        role = session.scalar(
            select(Role).where(
                Role.organization_id == organization_id,
                Role.id == role_id,
            )
        )
        role_codes = (
            set(
                session.scalars(
                    select(Permission.code)
                    .join(RolePermission, RolePermission.permission_id == Permission.id)
                    .where(
                        RolePermission.organization_id == organization_id,
                        RolePermission.role_id == role_id,
                        RolePermission.grant_status == ACTIVE,
                    )
                )
            )
            if role is not None
            else set()
        )
    if not allowed:
        record_refusal(session, ctx, "member.invite", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if role is None:
        raise NotFound("Role not found.")
    if role.is_system_role:
        raise Conflict("Super Administrator invitations must use the super-admins endpoint.")
    if role.scope_type == ScopeType.SCHOOL.value and (
        scope_type is not ScopeType.SCHOOL or school_id != role.school_id
    ):
        raise Conflict("A school-owned role can only be invited for its owning school.")
    if scope_type is ScopeType.SCHOOL and (role_codes - SCHOOL_APPLICABLE):
        raise Conflict("This role has organization-wide permissions and cannot be assigned at school scope.")
    return authn_service.create_invitation(
        session,
        ctx,
        invited_email=normalized_email,
        invited_mobile=normalized_mobile,
        role_id=role_id,
        scope_type=scope_type,
        school_id=school_id,
        expires_at=expires_at,
        ordinary_staff=True,
    )


@authority_operation
def remove_school_staff_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    school_id: int,
    membership_id: int,
    correlation_id: str | None = None,
) -> list[RoleAssignment]:
    """Revoke a member's active role assignments at one school without touching other schools."""
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="school_staff.remove",
        correlation_id=correlation_id,
    )
    return authz_service.remove_school_staff(
        session,
        ctx,
        school_id=school_id,
        membership_id=membership_id,
    )


@authority_operation
def resend_member_invitation_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    invitation_id: int,
    correlation_id: str | None = None,
) -> UserInvitation:
    """AUTH-033: announce a pending invitation again, under the issuer's authority rules."""
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="member.invitation.notify",
        correlation_id=correlation_id,
    )
    return resend_invitation_notice(session, ctx, invitation_id=invitation_id)


def revoke_member_invitation_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    invitation_id: int,
    correlation_id: str | None = None,
) -> UserInvitation:
    """Revoke a pending non-Super-Admin staff invitation."""
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="member.invitation.revoke",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        row = session.execute(
            select(UserInvitation, Role.is_system_role)
            .join(
                Role,
                and_(
                    Role.organization_id == UserInvitation.organization_id,
                    Role.id == UserInvitation.role_id,
                ),
            )
            .where(
                UserInvitation.organization_id == organization_id,
                UserInvitation.id == invitation_id,
            )
        ).one_or_none()
        if row is not None:
            inv_obj = row[0]
            if inv_obj.scope_type == ScopeType.SCHOOL.value and inv_obj.school_id is not None:
                allowed = access.allows("membership.manage", inv_obj.school_id) or access.allows(
                    "membership.invite_school", inv_obj.school_id
                )
            else:
                allowed = access.allows("membership.manage")
        else:
            allowed = access.allows("membership.manage") or bool(
                access.school_filter("membership.invite_school")
            )
    if not allowed:
        record_refusal(session, ctx, "member.invitation.revoke", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if row is None:
        raise NotFound("Invitation not found.")
    if row[1]:
        raise Conflict("Super Administrator invitations must use the super-admins endpoint.")
    return authn_service.revoke_invitation(session, ctx, invitation_id=invitation_id)


@authority_operation
def revoke_member_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    membership_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Revoke a Trust staff membership without deleting the global UserAccount."""
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="member.revoke",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = access.allows("membership.manage")
        target = session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.id == membership_id,
            )
        )
        holds_super_admin = (
            session.scalar(
                select(RoleAssignment.id)
                .join(
                    Role,
                    and_(
                        Role.organization_id == RoleAssignment.organization_id,
                        Role.id == RoleAssignment.role_id,
                    ),
                )
                .where(
                    RoleAssignment.organization_id == organization_id,
                    RoleAssignment.membership_id == membership_id,
                    RoleAssignment.status == ACTIVE,
                    Role.is_system_role,
                )
                .limit(1)
            )
            is not None
        )
    if not allowed:
        record_refusal(session, ctx, "member.revoke", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if target is None:
        raise NotFound("Membership not found.")
    if holds_super_admin:
        raise Conflict(
            "Super Administrator memberships must have their Super Administrator role revoked first."
        )

    revoked = authz_service.set_membership_status(
        session,
        ctx,
        membership_id=membership_id,
        status="REVOKED",
        expected_row_version=expected_row_version,
    )
    with session.begin():
        user = session.get(UserAccount, revoked.user_id)
    return _member_row(revoked, user)


@authority_operation
def set_member_suspension_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    membership_id: int,
    suspend: bool,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Suspend or restore a member through the existing status service and its safeguards."""
    action = "member.suspend" if suspend else "member.restore"
    ctx = _require_tenant_user(
        session, actor_user_id, organization_id, action_code=action, correlation_id=correlation_id
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = access.allows("membership.manage")
        target = session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.id == membership_id,
            )
        )
        holds_super_admin = (
            session.scalar(
                select(RoleAssignment.id)
                .join(
                    Role,
                    and_(
                        Role.organization_id == RoleAssignment.organization_id,
                        Role.id == RoleAssignment.role_id,
                    ),
                )
                .where(
                    RoleAssignment.organization_id == organization_id,
                    RoleAssignment.membership_id == membership_id,
                    RoleAssignment.status == ACTIVE,
                    Role.is_system_role,
                )
                .limit(1)
            )
            is not None
        )
    if not allowed:
        record_refusal(session, ctx, action, "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if target is None:
        raise NotFound("Membership not found.")
    if target.user_id == actor_user_id:
        raise Conflict("You cannot suspend or restore your own membership.")
    if holds_super_admin:
        raise Conflict(
            "Super Administrator memberships must have their Super Administrator role revoked first."
        )
    wanted_now = "ACTIVE" if suspend else "SUSPENDED"
    if target.membership_status != wanted_now:
        raise Conflict(
            "Only an active member can be suspended." if suspend
            else "Only a suspended member can be restored."
        )
    changed = authz_service.set_membership_status(
        session,
        ctx,
        membership_id=membership_id,
        status="SUSPENDED" if suspend else "ACTIVE",
        expected_row_version=expected_row_version,
    )
    with session.begin():
        user = session.get(UserAccount, changed.user_id)
    return _member_row(changed, user)


def preview_member_removal_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    membership_id: int,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="member.removal_impact",
        correlation_id=correlation_id,
    )
    with session.begin():
        return authz_service.preview_membership_removal(
            session, ctx, membership_id=membership_id, school_id=school_id
        )
