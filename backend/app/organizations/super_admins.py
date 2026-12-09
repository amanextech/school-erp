"""Trust Super Administrator management services (TRUST-005).

Reuses the existing TENANT_SUPER_ADMIN system role, RoleAssignment,
OrganizationMembership, UserInvitation, and platform first-admin foundations.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import record_refusal
from app.authn import service as authn_service
from app.authn.models import UserInvitation
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, Role, RoleAssignment, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations._guards import require_active_tenant_user
from app.organizations.models import ACTIVE
from app.platform import service as platform_service
from app.validation import email_value, instant_value


def _require_active_tenant_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    action_code: str,
    correlation_id: str | None = None,
) -> AuthContext:
    return require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code=action_code,
        platform_message="Platform operators cannot manage tenant Super Administrators.",
        correlation_id=correlation_id,
    )


def _super_admin_role(session: Session, organization_id: int) -> Role:
    role = session.scalar(
        select(Role).where(
            Role.organization_id == organization_id,
            Role.is_system_role,
        )
    )
    if role is None:
        raise NotFound("Super Administrator role not found.")
    return role


def _super_admin_row(
    assignment: RoleAssignment,
    membership: OrganizationMembership,
    user: UserAccount,
) -> dict[str, Any]:
    return {
        "assignment_id": assignment.id,
        "organization_id": assignment.organization_id,
        "membership_id": membership.id,
        "user_id": user.id,
        "login_email": user.login_email,
        "assignment_status": assignment.status,
        "membership_status": membership.membership_status,
        "account_status": user.account_status,
        "starts_at": assignment.starts_at,
        "ends_at": assignment.ends_at,
        "created_at": assignment.created_at,
        "row_version": assignment.row_version,
    }


def list_super_admins_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    """List Trust Super Administrator assignments for an authorized tenant user."""
    ctx = _require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="super_admin.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        if not (access.allows("role.view") and access.allows("membership.view")):
            allowed = False
        else:
            allowed = True
            rows = session.execute(
                select(RoleAssignment, OrganizationMembership, UserAccount)
                .join(
                    Role,
                    and_(
                        Role.organization_id == RoleAssignment.organization_id,
                        Role.id == RoleAssignment.role_id,
                    ),
                )
                .join(
                    OrganizationMembership,
                    and_(
                        OrganizationMembership.organization_id == RoleAssignment.organization_id,
                        OrganizationMembership.id == RoleAssignment.membership_id,
                    ),
                )
                .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
                .where(
                    RoleAssignment.organization_id == organization_id,
                    Role.is_system_role,
                )
                .order_by(RoleAssignment.id)
            ).all()
    if not allowed:
        record_refusal(session, ctx, "super_admin.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    return [_super_admin_row(assignment, membership, user) for assignment, membership, user in rows]


@authority_operation
def appoint_first_super_admin_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    login_email: str,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Appoint a Trust's first Super Administrator (PLATFORM_OWNER only, one-time)."""
    ctx_kwargs: dict[str, Any] = {"actor_user_id": actor_user_id}
    if correlation_id:
        ctx_kwargs["correlation_id"] = correlation_id
    membership = platform_service.appoint_first_administrator(
        session,
        PlatformContext(**ctx_kwargs),
        organization_id=organization_id,
        login_email=login_email,
    )
    with session.begin():
        row = session.execute(
            select(RoleAssignment, OrganizationMembership, UserAccount)
            .join(
                Role,
                and_(
                    Role.organization_id == RoleAssignment.organization_id,
                    Role.id == RoleAssignment.role_id,
                ),
            )
            .join(
                OrganizationMembership,
                and_(
                    OrganizationMembership.organization_id == RoleAssignment.organization_id,
                    OrganizationMembership.id == RoleAssignment.membership_id,
                ),
            )
            .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
            .where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.membership_id == membership.id,
                Role.is_system_role,
            )
            .order_by(RoleAssignment.id.desc())
            .limit(1)
        ).one()
    return _super_admin_row(*row)


@authority_operation
def invite_super_admin_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    invited_email: str,
    expires_at: datetime,
    correlation_id: str | None = None,
) -> tuple[UserInvitation, str]:
    """Invite an additional Trust Super Administrator via the M1B invitation foundation."""
    normalized_email = email_value(invited_email).lower()
    instant_value(expires_at, "expires_at")
    ctx = _require_active_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="super_admin.invite",
        correlation_id=correlation_id,
    )
    with session.begin():
        role = _super_admin_role(session, organization_id)
        is_super_admin = authz_service.holds_administrator_role(
            session, organization_id, actor_user_id
        )
        now = session.scalar(select(UTC_NOW))
        existing_admin = (
            session.scalar(
                select(RoleAssignment.id)
                .join(
                    OrganizationMembership,
                    and_(
                        OrganizationMembership.organization_id == RoleAssignment.organization_id,
                        OrganizationMembership.id == RoleAssignment.membership_id,
                    ),
                )
                .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
                .where(
                    RoleAssignment.organization_id == organization_id,
                    RoleAssignment.role_id == role.id,
                    RoleAssignment.status == ACTIVE,
                    or_(RoleAssignment.ends_at.is_(None), RoleAssignment.ends_at > now),
                    OrganizationMembership.membership_status == ACTIVE,
                    func.lower(UserAccount.login_email) == normalized_email,
                )
                .limit(1)
            )
            is not None
        )
        pending_invite = (
            session.scalar(
                select(UserInvitation.id)
                .where(
                    UserInvitation.organization_id == organization_id,
                    UserInvitation.role_id == role.id,
                    UserInvitation.status == authn_service.PENDING,
                    UserInvitation.expires_at > now,
                    func.lower(UserInvitation.invited_email) == normalized_email,
                )
                .limit(1)
            )
            is not None
        )
    if not is_super_admin:
        record_refusal(session, ctx, "super_admin.invite", "ADMINISTRATOR_ROLE")
        raise AccessDenied("Only an active Trust Super Administrator can invite another.")
    if existing_admin:
        raise Conflict("User is already an active Super Administrator for this organization.")
    if pending_invite:
        raise Conflict("A pending Super Administrator invitation already exists for this email.")

    return authn_service.create_invitation(
        session,
        ctx,
        invited_email=normalized_email,
        role_id=role.id,
        scope_type=ScopeType.TENANT,
        school_id=None,
        expires_at=expires_at,
    )


def list_super_admin_invitations_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    correlation_id: str | None = None,
) -> list[UserInvitation]:
    """List Super Administrator invitations for an authorized tenant user."""
    ctx = _require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="super_admin.invitation.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = access.allows("role.view") and access.allows("membership.view")
        if allowed:
            role = _super_admin_role(session, organization_id)
            invitations = list(
                session.scalars(
                    select(UserInvitation)
                    .where(
                        UserInvitation.organization_id == organization_id,
                        UserInvitation.role_id == role.id,
                    )
                    .order_by(UserInvitation.id)
                )
            )
    if not allowed:
        record_refusal(session, ctx, "super_admin.invitation.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    return invitations


@authority_operation
def revoke_super_admin_invitation_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    invitation_id: int,
    correlation_id: str | None = None,
) -> UserInvitation:
    """Revoke a pending Super Administrator invitation."""
    ctx = _require_active_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="super_admin.invitation.revoke",
        correlation_id=correlation_id,
    )
    with session.begin():
        role = _super_admin_role(session, organization_id)
        is_super_admin = authz_service.holds_administrator_role(
            session, organization_id, actor_user_id
        )
        invitation = session.scalar(
            select(UserInvitation).where(
                UserInvitation.organization_id == organization_id,
                UserInvitation.id == invitation_id,
                UserInvitation.role_id == role.id,
            )
        )
    if not is_super_admin:
        record_refusal(session, ctx, "super_admin.invitation.revoke", "ADMINISTRATOR_ROLE")
        raise AccessDenied("Only an active Trust Super Administrator can revoke invitations.")
    if invitation is None:
        raise NotFound("Super Administrator invitation not found.")
    return authn_service.revoke_invitation(session, ctx, invitation_id=invitation_id)


@authority_operation
def revoke_super_admin_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    assignment_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Revoke a Trust Super Administrator assignment, protecting the last active admin."""
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    ctx = _require_active_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="super_admin.revoke",
        correlation_id=correlation_id,
    )
    with session.begin():
        role = _super_admin_role(session, organization_id)
        target = session.scalar(
            select(RoleAssignment).where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.id == assignment_id,
                RoleAssignment.role_id == role.id,
            )
        )
    if target is None:
        raise NotFound("Super Administrator assignment not found.")
    revoked = authz_service.revoke_assignment(
        session,
        ctx,
        assignment_id=assignment_id,
        expected_row_version=expected_row_version,
    )
    with session.begin():
        row = session.execute(
            select(RoleAssignment, OrganizationMembership, UserAccount)
            .join(
                OrganizationMembership,
                and_(
                    OrganizationMembership.organization_id == RoleAssignment.organization_id,
                    OrganizationMembership.id == RoleAssignment.membership_id,
                ),
            )
            .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
            .where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.id == revoked.id,
            )
        ).one()
    return _super_admin_row(*row)
