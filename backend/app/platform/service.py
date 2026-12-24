"""Platform actions available to the application, each checked against the database.

None of them reads tenant records. Creating and suspending organizations is in
``app.organizations.service``; managing operators is administrative tooling only
(``app.platform.admin``), because no application identity can write those tables.

The platform has no ordinary way to deactivate a customer's account. The only one is
the emergency suspension in ``app.platform.emergency``.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import platform_event, tenant_event
from app.authn.outbox import enqueue_invitation
from app.authz.access import lock_organization
from app.authz.context import PlatformContext, ScopeType
from app.authn.models import UserInvitation
from app.authn.tokens import generate_token
from app.authz.models import Role, RoleAssignment, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, NotFound
from app.organizations.models import ACTIVE
from app.platform.models import OWNER, PlatformOperator, PlatformRoleAssignment
from app.validation import email_value


def _platform_only(context: object) -> None:
    if type(context) is not PlatformContext:
        raise AccessDenied("A platform context is required.")


def operator_identity_pending(session: Session, user_id: int) -> bool:
    """True while an operator has no verified email on the account: no platform authority.

    OWNER-ACTIVATION-001 / FOUNDATION-CLOSURE-002 acceptance: every platform operator,
    whatever the authentication method (password, mobile OTP, external identity
    provider, or none), must have verified the account's email through this platform's
    own contact verification before holding platform authority.

    An external identity provider's ``email_verified`` claim does **not** satisfy this.
    No identity-provider contract for trusting such a claim has been approved, so the
    rule fails closed: the claim is never read here and never written to the account.
    A future approved contract must set ``email_verified_at`` through its own explicit,
    audited path; it must not be inferred from the provider, issuer or email domain.
    A missing account is treated as pending.
    """
    account = session.get(UserAccount, user_id, populate_existing=True)
    return account is None or account.verified_email is None


def require_platform_role(session: Session, context: object, *roles: str) -> int:
    """The operator's id, if they currently hold one of ``roles``.

    Also requires a completed identity activation (see ``operator_identity_pending``).
    """
    _platform_only(context)
    held = session.scalar(
        select(PlatformOperator.id)
        .join(PlatformRoleAssignment, PlatformRoleAssignment.operator_id == PlatformOperator.id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .where(
            PlatformOperator.user_id == context.actor_user_id,
            PlatformOperator.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            PlatformRoleAssignment.role_code.in_(roles),
            PlatformRoleAssignment.status == ACTIVE,
        )
        .limit(1)
    )
    if held is None:
        raise AccessDenied(f"Platform authority is required: {sorted(roles)}.")
    if operator_identity_pending(session, context.actor_user_id):
        raise AccessDenied(
            "Platform activation is incomplete: verify the login email first.",
            reason="PLATFORM_ACTIVATION_PENDING",
        )
    return held


def require_platform_owner(session: Session, context: object) -> None:
    require_platform_role(session, context, OWNER)


FIRST_ADMIN_INVITATION_DAYS = 30


@authority_operation
@guarded("platform.organization.appoint_administrator")
def appoint_first_administrator(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int,
    login_email: str,
    valid_for: timedelta = timedelta(days=FIRST_ADMIN_INVITATION_DAYS),
) -> UserInvitation:
    """Invite the person who will be an organization's first administrator, once.

    An appointment creates **no account and no membership**. It records a pending
    invitation for the email address; the person accepts it after signing in as the
    account that holds that address as a *verified* contact (registering first or later,
    or already having an account). Only then does the membership and administrator role
    attach, to that one global account. An address that has merely been typed confers
    nothing (RISK-003).

    Refused if the organization has ever had an administrator, so this is not a way back
    into a running tenant. While no administrator exists, appointing again replaces the
    earlier pending invitation (so a mistyped address cannot lock the organization).
    """
    _platform_only(context)
    login_email = email_value(login_email).lower()
    with service_transaction(session):
        organization = lock_organization(session, organization_id, exclusive=True)
        require_platform_owner(session, context)
        if organization is None:
            raise NotFound("Organization not found.")
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        role = session.scalar(
            select(Role).where(Role.organization_id == organization_id, Role.is_system_role)
        )
        if role is None:
            raise Conflict("The organization has no administrator role.")
        if session.scalar(
            select(RoleAssignment.id)
            .where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.role_id == role.id,
            )
            .limit(1)
        ):
            raise Conflict("The organization has already had an administrator.")
        if session.scalar(
            select(PlatformOperator.id)
            .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
            .where(func.lower(UserAccount.login_email) == login_email)
            .limit(1)
        ):
            raise Conflict("Platform operator accounts cannot be appointed to an organization.")
        now = session.scalar(select(UTC_NOW))
        superseded = session.scalars(
            select(UserInvitation)
            .where(
                UserInvitation.organization_id == organization_id,
                UserInvitation.role_id == role.id,
                UserInvitation.status == "PENDING",
            )
            .with_for_update()
        ).all()
        for earlier in superseded:
            earlier.status = "REVOKED"
            earlier.revoked_at = now
            earlier.revoked_by_user_id = context.actor_user_id
            tenant_event(
                session,
                context,
                "invitation.revoked",
                earlier,
                organization_id=organization_id,
                changes={"status": "REVOKED", "reason": "SUPERSEDED_BY_NEW_APPOINTMENT"},
            )
        _plaintext, digest = generate_token()  # never shown: acceptance is by verified email
        invitation = UserInvitation(
            organization_id=organization_id,
            invited_email=login_email,
            role_id=role.id,
            scope_type=ScopeType.TENANT.value,
            school_id=None,
            invited_by_membership_id=None,
            invited_by_user_id=context.actor_user_id,
            token_hash=digest,
            expires_at=now + valid_for,
            status="PENDING",
        )
        session.add(invitation)
        session.flush()
        enqueue_invitation(session, invitation)
        action = "organization.first_administrator_invited"
        tenant_event(
            session,
            context,
            action,
            invitation,
            organization_id=organization_id,
            changes={"role_id": role.id, "scope_type": ScopeType.TENANT.value},
        )
        platform_event(
            session,
            context,
            action,
            organization,
            organization_id=organization_id,
            changes={"invitation_id": invitation.id},
        )
    return invitation
