"""Provider-independent identity binding, session, and invitation services.

No public HTTP login endpoints, OIDC token verification or
email delivery are implemented here (deferred to M1B-B+).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.audit.denials import guarded
from app.audit.events import platform_event, security_change, tenant_event
from app.authn.contracts import (
    VerifiedEmailIdentity,
    VerifiedIdentity,
    VerifiedMobileIdentity,
    VerifiedPasswordIdentity,
)
from app.authn.models import AuthSession, ExternalIdentity, PasswordCredential, UserInvitation
from app.authn.config import mobile_otp_enabled
from app.authn.otp import attempt_challenge_verification
from app.authn.outbox import enqueue_invitation, recent_invitation_notices
from app.authn.phones import normalize_mobile_number
from app.authn.policy import SessionPolicy
from app.authn.tokens import generate_token, hash_token
from app.authz.clock import current_marks
from app.authz.access import Access, durable_access, lock_organization, not_suspended, resolve
from app.authz.context import AuthContext, PlatformContext, ScopeType, SupportContext
from app.authz.models import (
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.authz.permissions import SCHOOL_APPLICABLE, SUPER_ADMIN_ROLE_CODE
from app.authz.service import holds_administrator_role
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound, ServiceError
from app.organizations.models import ACTIVE, Organization, School
from app.platform.models import (
    PlatformOperator,
    PlatformRoleAssignment,
    SupportAccessGrant,
)
from app.validation import email_value, instant_value, text_value

logger = logging.getLogger(__name__)

REVOKED = "REVOKED"
PENDING = "PENDING"
ACCEPTED = "ACCEPTED"


def _db_now(session: Session) -> datetime:
    return session.scalar(select(UTC_NOW))


def _is_platform_operator(session: Session, user_id: int) -> bool:
    return (
        session.scalar(
            select(PlatformOperator.id).where(PlatformOperator.user_id == user_id).limit(1)
        )
        is not None
    )


def _require_eligible_user(session: Session, user_id: int) -> UserAccount:
    user = session.scalar(
        select(UserAccount)
        .where(
            UserAccount.id == user_id,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise AccessDenied("User account is inactive, suspended, or missing.")
    return user


# --- External Identity Binding ---


@authority_operation
def bind_external_identity(
    session: Session,
    *,
    user_id: int,
    issuer: str,
    subject: str,
) -> ExternalIdentity:
    """Bind an external (issuer, subject) to an existing ``user_account``."""
    issuer = text_value(issuer, "issuer", 255)
    subject = text_value(subject, "subject", 255)
    with service_transaction(session):
        _require_eligible_user(session, user_id)
        is_operator = _is_platform_operator(session, user_id)
        has_membership = (
            session.scalar(
                select(OrganizationMembership.id)
                .where(OrganizationMembership.user_id == user_id)
                .limit(1)
            )
            is not None
        )
        if is_operator and has_membership:
            raise Conflict("Platform operator accounts cannot hold tenant memberships.")

        existing = session.scalar(
            select(ExternalIdentity).where(
                ExternalIdentity.issuer == issuer, ExternalIdentity.subject == subject
            )
        )
        if existing is not None:
            raise Conflict("External identity is already bound.")

        now = _db_now(session)
        binding = ExternalIdentity(
            user_id=user_id,
            issuer=issuer,
            subject=subject,
            status=ACTIVE,
            linked_at=now,
        )
        session.add(binding)
        session.flush()
        platform_event(
            session,
            None,
            "external_identity.bound",
            binding,
            changes={"user_id": user_id, "issuer": issuer},
        )
    return binding


def lookup_external_identity(
    session: Session, *, issuer: str, subject: str
) -> ExternalIdentity | None:
    """Return an ``ACTIVE`` identity binding for an eligible user, or ``None``."""
    issuer = text_value(issuer, "issuer", 255)
    subject = text_value(subject, "subject", 255)
    return session.scalar(
        select(ExternalIdentity)
        .join(UserAccount, UserAccount.id == ExternalIdentity.user_id)
        .where(
            ExternalIdentity.issuer == issuer,
            ExternalIdentity.subject == subject,
            ExternalIdentity.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
    )


@authority_operation
def revoke_external_identity(
    session: Session, *, identity_id: int, reason: str
) -> ExternalIdentity:
    """Revoke an external identity binding."""
    reason = text_value(reason, "reason", 240)
    with service_transaction(session):
        binding = session.get(ExternalIdentity, identity_id, with_for_update=True)
        if binding is None:
            raise NotFound("External identity not found.")
        if binding.status == REVOKED:
            raise Conflict("External identity is already revoked.")
        now = _db_now(session)
        binding.status = REVOKED
        binding.revoked_at = now
        binding.revocation_reason = reason
        platform_event(
            session,
            None,
            "external_identity.revoked",
            binding,
            changes={"user_id": binding.user_id, "reason": reason},
        )
    return binding


# --- Verified Identity Resolution & Authentication Sessions ---


def resolve_verified_identity(
    session: Session, identity: VerifiedIdentity
) -> tuple[UserAccount, ExternalIdentity]:
    """Resolve a trusted ``VerifiedIdentity`` strictly by ``(issuer, subject)``.

    Never resolves by email alone, never infers memberships or roles, and enforces
    platform-vs-tenant account separation.
    """
    if not isinstance(identity, VerifiedIdentity):
        raise AccessDenied("A verified identity from a trusted adapter is required.")

    row = session.execute(
        select(UserAccount, ExternalIdentity)
        .join(ExternalIdentity, ExternalIdentity.user_id == UserAccount.id)
        .where(
            ExternalIdentity.issuer == identity.issuer,
            ExternalIdentity.subject == identity.subject,
            ExternalIdentity.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
    ).one_or_none()
    if row is None:
        raise AccessDenied("External identity is unbound, revoked, or unavailable.")

    user, binding = row
    is_operator = _is_platform_operator(session, user.id)
    has_membership = (
        session.scalar(
            select(OrganizationMembership.id)
            .where(OrganizationMembership.user_id == user.id)
            .limit(1)
        )
        is not None
    )
    if is_operator and has_membership:
        raise AccessDenied("Platform operator accounts cannot hold tenant memberships.")
    return user, binding


@authority_operation
def issue_session_for_verified_identity(
    session: Session,
    identity: VerifiedIdentity,
    *,
    policy: SessionPolicy | None = None,
) -> tuple[AuthSession, str]:
    """Issue a server-side session after trusted provider identity verification."""
    policy = policy or SessionPolicy()
    plaintext, digest = generate_token()
    with service_transaction(session):
        user, binding = resolve_verified_identity(session, identity)
        now = _db_now(session)
        auth_session = AuthSession(
            user_id=user.id,
            external_identity_id=binding.id,
            token_hash=digest,
            status=ACTIVE,
            issued_at=now,
            last_activity_at=now,
            expires_at=now + policy.absolute_timeout,
            auth_method="EXTERNAL_IDP",
        )
        session.add(auth_session)
        session.flush()
        platform_event(
            session,
            None,
            "auth_session.issued",
            auth_session,
            changes={"user_id": user.id, "external_identity_id": binding.id},
        )
    return auth_session, plaintext


@authority_operation
def issue_session_for_password_identity(
    session: Session,
    identity: VerifiedPasswordIdentity,
    *,
    policy: SessionPolicy | None = None,
) -> tuple[AuthSession, str]:
    """Issue a server-side session after trusted native username/password verification."""
    if not isinstance(identity, VerifiedPasswordIdentity):
        raise AccessDenied("A verified password identity from a trusted verifier is required.")
    policy = policy or SessionPolicy()
    plaintext, digest = generate_token()
    with service_transaction(session):
        user = _require_eligible_user(session, identity.user_id)
        if identity.proof_marker is not None and identity.proof_marker != session.scalar(
            select(PasswordCredential.password_hash).where(PasswordCredential.user_id == user.id)
        ):
            raise AccessDenied("The password changed during sign-in.")
        is_operator = _is_platform_operator(session, user.id)
        has_membership = (
            session.scalar(
                select(OrganizationMembership.id)
                .where(OrganizationMembership.user_id == user.id)
                .limit(1)
            )
            is not None
        )
        if is_operator and has_membership:
            raise AccessDenied("Platform operator accounts cannot hold tenant memberships.")
        now = _db_now(session)
        auth_session = AuthSession(
            user_id=user.id,
            external_identity_id=None,
            token_hash=digest,
            status=ACTIVE,
            issued_at=now,
            last_activity_at=now,
            expires_at=now + policy.absolute_timeout,
            auth_method="PASSWORD",
        )
        session.add(auth_session)
        session.flush()
        platform_event(
            session,
            None,
            "auth_session.issued",
            auth_session,
            changes={"user_id": user.id, "auth_method": "password"},
        )
    return auth_session, plaintext


@authority_operation
def issue_session_for_mobile_identity(
    session: Session,
    identity: VerifiedMobileIdentity,
    *,
    policy: SessionPolicy | None = None,
) -> tuple[AuthSession, str]:
    """Issue a server-side session after trusted mobile OTP verification."""
    if not isinstance(identity, VerifiedMobileIdentity):
        raise AccessDenied("A verified mobile identity from a trusted verifier is required.")
    policy = policy or SessionPolicy()
    plaintext, digest = generate_token()
    with service_transaction(session):
        user = _require_eligible_user(session, identity.user_id)
        if user.mobile_verified_at is None or user.verified_mobile is None:
            raise AccessDenied("Mobile number is not verified.")
        if identity.proof_marker not in (None, user.verified_mobile):
            raise AccessDenied("The mobile number changed during sign-in.")
        is_operator = _is_platform_operator(session, user.id)
        has_membership = (
            session.scalar(
                select(OrganizationMembership.id)
                .where(OrganizationMembership.user_id == user.id)
                .limit(1)
            )
            is not None
        )
        if is_operator and has_membership:
            raise AccessDenied("Platform operator accounts cannot hold tenant memberships.")
        now = _db_now(session)
        auth_session = AuthSession(
            user_id=user.id,
            external_identity_id=None,
            token_hash=digest,
            status=ACTIVE,
            issued_at=now,
            last_activity_at=now,
            expires_at=now + policy.absolute_timeout,
            auth_method="MOBILE_OTP",
        )
        session.add(auth_session)
        session.flush()
        platform_event(
            session,
            None,
            "auth_session.issued",
            auth_session,
            changes={"user_id": user.id, "auth_method": "mobile_otp"},
        )
    return auth_session, plaintext


@authority_operation
def issue_session_for_email_identity(
    session: Session,
    identity: VerifiedEmailIdentity,
    *,
    policy: SessionPolicy | None = None,
) -> tuple[AuthSession, str]:
    """Issue a server-side session after trusted email OTP verification."""
    if not isinstance(identity, VerifiedEmailIdentity):
        raise AccessDenied("A verified email identity from a trusted verifier is required.")
    policy = policy or SessionPolicy()
    plaintext, digest = generate_token()
    with service_transaction(session):
        user = _require_eligible_user(session, identity.user_id)
        if user.email_verified_at is None or user.verified_email is None:
            raise AccessDenied("Email address is not verified.")
        if identity.proof_marker not in (None, user.verified_email):
            raise AccessDenied("The email address changed during sign-in.")
        is_operator = _is_platform_operator(session, user.id)
        has_membership = (
            session.scalar(
                select(OrganizationMembership.id)
                .where(OrganizationMembership.user_id == user.id)
                .limit(1)
            )
            is not None
        )
        if is_operator and has_membership:
            raise AccessDenied("Platform operator accounts cannot hold tenant memberships.")
        now = _db_now(session)
        auth_session = AuthSession(
            user_id=user.id,
            external_identity_id=None,
            token_hash=digest,
            status=ACTIVE,
            issued_at=now,
            last_activity_at=now,
            expires_at=now + policy.absolute_timeout,
            auth_method="EMAIL_OTP",
        )
        session.add(auth_session)
        session.flush()
        platform_event(
            session,
            None,
            "auth_session.issued",
            auth_session,
            changes={"user_id": user.id, "auth_method": "email_otp"},
        )
    return auth_session, plaintext


@authority_operation
def lookup_valid_session(
    session: Session,
    token: str,
    *,
    policy: SessionPolicy | None = None,
    touch: bool = True,
) -> AuthSession | None:
    """Validate a presented session token against DB state, expiry, and suspension."""
    if not isinstance(token, str) or not token:
        return None
    policy = policy or SessionPolicy()
    digest = hash_token(token)
    with service_transaction(session):
        now = _db_now(session)
        found = session.scalar(
            select(AuthSession)
            .join(UserAccount, UserAccount.id == AuthSession.user_id)
            .outerjoin(
                ExternalIdentity,
                ExternalIdentity.id == AuthSession.external_identity_id,
            )
            .where(
                AuthSession.token_hash == digest,
                AuthSession.status == ACTIVE,
                AuthSession.expires_at > now,
                UserAccount.account_status == ACTIVE,
                not_suspended(UserAccount.id),
                or_(
                    AuthSession.external_identity_id.is_(None),
                    ExternalIdentity.status == ACTIVE,
                ),
            )
        )
        if found is None:
            return None
        if policy.idle_timeout is not None and found.last_activity_at + policy.idle_timeout <= now:
            return None
    # REL-001: validation above is a pure read. Recording activity is a separate, short
    # transaction, so concurrent requests on one session cannot fail each other's
    # validation (MariaDB 1020 under REPEATABLE READ + innodb_snapshot_isolation, when the
    # update follows a snapshot read of a row another request has just touched).
    if touch and (now - found.last_activity_at) >= policy.touch_interval:
        _touch_session(session, found, now)
    return found


def _touch_session(session: Session, found: AuthSession, now: datetime) -> None:
    """Record activity once per touch interval; a concurrent touch already recorded it.

    The guarded update only moves ``last_activity_at`` forward on a still-ACTIVE session,
    so it never revives a revoked one. When another request touches or revokes the same
    row at the same moment, that request's write stands and this one is skipped — no
    retry, and the already-validated request is not failed for it.
    """
    try:
        with service_transaction(session):
            session.execute(
                update(AuthSession)
                .where(
                    AuthSession.id == found.id,
                    AuthSession.status == ACTIVE,
                    AuthSession.last_activity_at < now,
                )
                .values(last_activity_at=now)
            )
    except ConcurrentUpdate:
        logger.info("session activity touch skipped: concurrent update session_id=%s", found.id)
        return
    # RISK-012: the row is already saved. A plain assignment would autobegin a new transaction
    # on the request's session, and the route's own service_transaction would then refuse it.
    set_committed_value(found, "last_activity_at", now)


@authority_operation
def revoke_session(
    session: Session,
    *,
    session_id: int | None = None,
    token: str | None = None,
    reason: str = "LOGOUT",
) -> AuthSession:
    """Revoke a single authentication session."""
    if (session_id is None) == (token is None):
        raise InvalidInput("Provide exactly one of session_id or token.")
    reason = text_value(reason, "reason", 240)
    with service_transaction(session):
        query = select(AuthSession).with_for_update()
        if session_id is not None:
            query = query.where(AuthSession.id == session_id)
        else:
            query = query.where(AuthSession.token_hash == hash_token(token or ""))
        found = session.scalar(query)
        if found is None:
            raise NotFound("Session not found.")
        if found.status == REVOKED:
            raise Conflict("Session is already revoked.")
        now = _db_now(session)
        found.status = REVOKED
        found.revoked_at = now
        found.revocation_reason = reason
        from app.authz.workspaces import revoke_session_workspace_contexts

        revoke_session_workspace_contexts(session, session_id=found.id)
        platform_event(
            session,
            None,
            "auth_session.revoked",
            found,
            changes={"user_id": found.user_id, "reason": reason},
        )
    return found


@authority_operation
def revoke_all_user_sessions(
    session: Session, *, user_id: int, reason: str = "REVOKED_ALL"
) -> int:
    """Revoke every active session belonging to ``user_id``."""
    reason = text_value(reason, "reason", 240)
    with service_transaction(session):
        now = _db_now(session)
        active = list(
            session.scalars(
                select(AuthSession)
                .where(AuthSession.user_id == user_id, AuthSession.status == ACTIVE)
                .with_for_update()
            )
        )
        from app.authz.workspaces import revoke_session_workspace_contexts

        for item in active:
            item.status = REVOKED
            item.revoked_at = now
            item.revocation_reason = reason
            revoke_session_workspace_contexts(session, session_id=item.id)
        if active:
            platform_event(
                session,
                None,
                "auth_session.revoked_all",
                active[0],
                changes={"user_id": user_id, "count": len(active), "reason": reason},
            )
    return len(active)


# --- User Invitations ---


def _check_staff_invitation_recipient(
    session: Session, organization_id: int, account_match, invitation_match,
    now: datetime, school_id: int | None,
) -> None:
    """Run under the organization lock used by issuance and acceptance."""
    existing_member = session.scalar(
        select(OrganizationMembership.id)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status != REVOKED,
            account_match,
        )
        .limit(1)
    )
    pending = session.scalar(
        select(UserInvitation.id)
        .where(
            UserInvitation.organization_id == organization_id,
            UserInvitation.status == PENDING,
            UserInvitation.expires_at > now,
            invitation_match,
        )
        .limit(1)
    )
    if school_id is not None and (existing_member is not None or pending is not None):
        raise Conflict(
            "An invitation cannot be created for this address. Use Role Assignments for staff "
            "already listed at your school, or ask a Trust administrator to review the request."
        )
    if existing_member is not None:
        raise Conflict("An active or suspended membership already exists for this email.")
    if pending is not None:
        raise Conflict("A pending invitation already exists for this email.")


def invitation_contact(email: object, mobile: object) -> tuple[str | None, str | None]:
    """``(email, None)`` or ``(None, mobile)``; exactly one must be given."""
    if (email is None) == (mobile is None):
        raise InvalidInput("Give either invited_email or invited_mobile.")
    if email is not None:
        return email_value(email).lower(), None
    return None, normalize_mobile_number(mobile)


@authority_operation
@guarded("invitation.create", errors=(ServiceError,))
def create_invitation(
    session: Session,
    context: AuthContext,
    *,
    invited_email: str | None = None,
    invited_mobile: str | None = None,
    role_id: int,
    scope_type: ScopeType,
    school_id: int | None = None,
    expires_at: datetime,
    ordinary_staff: bool = False,
) -> tuple[UserInvitation, str]:
    """Create a single-use, tenant-scoped invitation without sending email."""
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can create invitations.")
    if not isinstance(scope_type, ScopeType):
        raise InvalidInput("scope_type must be TENANT or SCHOOL.")
    if (scope_type is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL scope requires school_id; TENANT scope takes none.")

    normalized_email, normalized_mobile = invitation_contact(invited_email, invited_mobile)
    if normalized_mobile is not None:
        # A number proves less than an address (it can be reassigned), so it is offered
        # only for ordinary school staff, and only where mobile codes are allowed at all.
        if not mobile_otp_enabled():
            raise Conflict("Mobile invitations are not available.")
        if not ordinary_staff or scope_type is not ScopeType.SCHOOL:
            raise Conflict("Mobile invitations are only for school staff roles.")
        account_match = UserAccount.verified_mobile == normalized_mobile
        invitation_match = UserInvitation.invited_mobile == normalized_mobile
    else:
        account_match = func.lower(UserAccount.login_email) == normalized_email
        invitation_match = func.lower(UserInvitation.invited_email) == normalized_email
    expires_utc = instant_value(expires_at, "expires_at")
    plaintext, digest = generate_token()

    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Organization is unavailable.")
        access = durable_access(session, context)
        _require_invitation_authority(access, school_id)

        now = _db_now(session)
        if expires_utc <= now:
            raise InvalidInput("expires_at must be in the future.")

        # Platform operator identities must never be invited into tenant memberships.
        if session.scalar(
            select(PlatformOperator.id)
            .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
            .where(account_match)
            .limit(1)
        ):
            raise Conflict("Platform operator accounts cannot be invited to an organization.")

        role = session.scalar(
            select(Role).where(
                Role.organization_id == context.organization_id,
                Role.id == role_id,
                Role.status == ACTIVE,
            )
        )
        if role is None:
            raise NotFound("Role not found.")
        if ordinary_staff and role.is_system_role:
            raise Conflict("Choose an eligible staff role for this invitation.")
        if role.is_system_role and scope_type is not ScopeType.TENANT:
            raise AccessDenied("System administrator role requires TENANT scope.")

        role_perms = set(
            session.scalars(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.organization_id == context.organization_id,
                    RolePermission.role_id == role_id,
                    RolePermission.grant_status == ACTIVE,
                )
            )
        )
        if school_id is not None and role_perms - SCHOOL_APPLICABLE:
            raise Conflict("The role is not school-applicable.")
        for code in role_perms:
            access.require(code, school_id)

        if school_id is not None:
            school = session.scalar(
                select(School).where(
                    School.organization_id == context.organization_id,
                    School.id == school_id,
                    School.status == ACTIVE,
                )
            )
            if school is None:
                raise NotFound("School not found.")

        inviter_membership = session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == context.organization_id,
                OrganizationMembership.user_id == context.actor_user_id,
                OrganizationMembership.membership_status == ACTIVE,
            )
        )
        if inviter_membership is None:
            raise AccessDenied("Inviter has no active membership.")

        if ordinary_staff:
            _check_staff_invitation_recipient(
                session, context.organization_id, account_match, invitation_match, now, school_id
            )

        invitation = UserInvitation(
            organization_id=context.organization_id,
            invited_email=normalized_email,
            invited_mobile=normalized_mobile,
            role_id=role_id,
            scope_type=scope_type.value,
            school_id=school_id,
            invited_by_membership_id=inviter_membership.id,
            token_hash=digest,
            expires_at=expires_utc,
            status=PENDING,
        )
        session.add(invitation)
        session.flush()
        enqueue_invitation(session, invitation)
        tenant_event(
            session,
            context,
            "invitation.created",
            invitation,
            changes={"role_id": role_id, "scope_type": scope_type.value, "school_id": school_id},
        )
        security_change(
            session,
            context,
            context.organization_id,
            "INVITATION",
            "invitation.created",
            reason="INVITED",
            school_id=school_id,
        )
    return invitation, plaintext


INVITATION_NOTICE_COOLDOWN = timedelta(minutes=5)
INVITATION_NOTICE_LIMIT = 5


@authority_operation
@guarded("invitation.notify", errors=(ServiceError,))
def resend_invitation_notice(
    session: Session, context: AuthContext, *, invitation_id: int
) -> UserInvitation:
    """AUTH-033: announce a pending invitation again, within limits."""
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can resend invitations.")
    with service_transaction(session):
        lock_organization(session, context.organization_id, exclusive=True)
        invitation = session.scalar(
            select(UserInvitation)
            .where(
                UserInvitation.organization_id == context.organization_id,
                UserInvitation.id == invitation_id,
            )
            .with_for_update()
        )
        access = durable_access(session, context)
        _require_invitation_authority(access, invitation.school_id if invitation else None)
        if invitation is None:
            raise NotFound("Invitation not found.")
        now = _db_now(session)
        if invitation.status != PENDING or invitation.expires_at <= now:
            raise Conflict("Only a pending invitation can be sent again.")
        role = session.get(Role, invitation.role_id)
        if role.is_system_role and not holds_administrator_role(
            session, context.organization_id, context.actor_user_id
        ):
            raise AccessDenied("Only a Trust Super Administrator can send this again.")
        total, recent = recent_invitation_notices(
            session, invitation.id, now - INVITATION_NOTICE_COOLDOWN
        )
        if recent or total >= INVITATION_NOTICE_LIMIT:
            raise Conflict("This invitation was sent recently. Try again later.")
        enqueue_invitation(session, invitation, total)
        tenant_event(session, context, "invitation.resent", invitation)
    return invitation


@authority_operation
@guarded("invitation.revoke", errors=(ServiceError,))
def revoke_invitation(
    session: Session, context: AuthContext, *, invitation_id: int
) -> UserInvitation:
    """Revoke a pending organization invitation."""
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can revoke invitations.")
    with service_transaction(session):
        lock_organization(session, context.organization_id, exclusive=True)
        access = resolve(session, context)
        access.require("membership.manage")

        invitation = session.scalar(
            select(UserInvitation)
            .where(
                UserInvitation.organization_id == context.organization_id,
                UserInvitation.id == invitation_id,
            )
            .with_for_update()
        )
        if invitation is None:
            raise NotFound("Invitation not found.")
        if invitation.status != PENDING:
            raise Conflict("Only pending invitations can be revoked.")
        now = _db_now(session)
        invitation.status = REVOKED
        invitation.revoked_at = now
        invitation.revoked_by_user_id = context.actor_user_id
        tenant_event(
            session,
            context,
            "invitation.revoked",
            invitation,
            changes={"status": REVOKED},
        )
        security_change(
            session,
            context,
            context.organization_id,
            "INVITATION",
            "invitation.revoked",
            reason="REVOKED",
            school_id=invitation.school_id,
        )
    return invitation


@authority_operation
def accept_invitation(
    session: Session, *, token: str, accepting_user_id: int
) -> tuple[UserInvitation, OrganizationMembership, RoleAssignment]:
    """Accept a single-use invitation for a verified, eligible ``user_account``."""
    return _accept_invitation(
        session, UserInvitation.token_hash == hash_token(token), accepting_user_id
    )


def _consume_invitation_code(
    session: Session,
    *,
    invitation_id: int,
    accepting_user_id: int,
    auth_session: AuthSession | None,
    mobile_code: str | None,
    consume: bool = True,
) -> str | None:
    """For a mobile invitation, the number proven now by a code sent to it, else ``None``.

    Committed on its own so that a wrong code is counted even though acceptance is refused.
    """
    if not mobile_code or auth_session is None or not mobile_otp_enabled():
        return None
    with service_transaction(session):
        number = session.scalar(
            select(UserInvitation.invited_mobile)
            .join(UserAccount, UserAccount.verified_mobile == UserInvitation.invited_mobile)
            .where(UserInvitation.id == invitation_id, UserAccount.id == accepting_user_id)
        )
        if number is None:
            return None
        matched, _ = attempt_challenge_verification(
            session, mobile_number=number, otp_code=mobile_code.strip(), purpose="INVITATION",
            user_id=accepting_user_id, session_id=auth_session.id, consume=consume,
        )
    return number if matched else None


@authority_operation
def accept_invitation_by_id(
    session: Session,
    *,
    invitation_id: int,
    accepting_user_id: int,
    auth_session: AuthSession | None = None,
    mobile_code: str | None = None,
) -> tuple[UserInvitation, OrganizationMembership, RoleAssignment]:
    """Accept an invitation addressed to the caller's own verified email.

    No secret is needed because the proof is the verified email address itself: the
    invitation must be pending, unexpired and addressed to exactly the verified address of
    the signed-in account. Anyone else, including an account that merely *entered* the
    address, is refused with the same uniform error as an invalid token.
    """
    proven = _consume_invitation_code(
        session, invitation_id=invitation_id, accepting_user_id=accepting_user_id,
        auth_session=auth_session, mobile_code=mobile_code,
    )
    return _accept_invitation(
        session, UserInvitation.id == invitation_id, accepting_user_id,
        addressed_id=invitation_id, proven_mobile=proven,
    )


def list_invitations_for_user(session: Session, user_id: int) -> list[dict]:
    """Invitations addressed to the account's *verified* email, newest first.

    An account with no verified email sees none. Only the owner of the verified address can
    see that an organization invited it; nothing else about the organization is returned.
    """
    user = session.scalar(select(UserAccount).where(UserAccount.id == user_id))
    if user is None:
        return []
    mine = []
    if user.email_verified_at is not None and user.login_email is not None:
        mine.append(func.lower(UserInvitation.invited_email) == user.login_email.lower())
    if user.verified_mobile is not None and mobile_otp_enabled():
        mine.append(UserInvitation.invited_mobile == user.verified_mobile)
    if not mine:
        return []
    now = _db_now(session)
    out = []
    for invitation, organization, role in session.execute(
        _invitations_with_context()
        .where(or_(*mine))
        .order_by(UserInvitation.id.desc())
        .limit(50)
    ).all():
        view = _invitation_view(invitation, organization, role, now)
        if invitation.invited_mobile is not None:
            # Holding the number on file proves nothing today. Until a code sent to it is
            # entered, say only that something is waiting; show nothing that names anyone.
            if view["state"] != "AVAILABLE":
                continue
            view = {
                "id": invitation.id,
                "expires_at": invitation.expires_at,
                "state": view["state"],
                "requires_mobile_code": True,
            }
        out.append(view)
    return out


def _invitations_with_context():
    return (
        select(UserInvitation, Organization, Role)
        .join(Organization, Organization.id == UserInvitation.organization_id)
        .join(
            Role,
            (Role.organization_id == UserInvitation.organization_id)
            & (Role.id == UserInvitation.role_id),
        )
    )


def _invitation_view(invitation, organization, role, now) -> dict:
    if invitation.status == PENDING and invitation.expires_at <= now:
        state = "EXPIRED"
    elif invitation.status == PENDING and organization.status != ACTIVE:
        state = "ORGANIZATION_INACTIVE"
    elif invitation.status == PENDING:
        state = "AVAILABLE"
    else:
        state = invitation.status  # ACCEPTED or REVOKED
    return {
        "id": invitation.id,
        "organization_id": organization.id,
        "organization_name": organization.display_name,
        "role_name": role.display_name,
        "is_super_admin": role.is_system_role,
        "scope_type": invitation.scope_type,
        "school_id": invitation.school_id,
        "expires_at": invitation.expires_at,
        "state": state,
        "requires_mobile_code": invitation.invited_mobile is not None,
    }


@authority_operation
def reveal_mobile_invitation(
    session: Session,
    *,
    invitation_id: int,
    accepting_user_id: int,
    auth_session: AuthSession,
    mobile_code: str,
) -> dict:
    """What a mobile invitation is for, once a fresh code proves the invited number.

    The code is not used up: accepting still needs it, in the same session.
    """
    proven = _consume_invitation_code(
        session, invitation_id=invitation_id, accepting_user_id=accepting_user_id,
        auth_session=auth_session, mobile_code=mobile_code, consume=False,
    )
    view = None
    if proven is not None:
        with service_transaction(session):
            now = _db_now(session)
            row = session.execute(
                _invitations_with_context().where(
                    UserInvitation.id == invitation_id,
                    UserInvitation.invited_mobile == proven,
                    UserInvitation.status == PENDING,
                    UserInvitation.expires_at > now,
                )
            ).one_or_none()
            if row is not None:
                view = _invitation_view(*row, now)
    if view is None:
        raise AccessDenied("Invitation is invalid or unavailable.")
    return view


def _require_invitation_authority(access: Access, school_id: int | None) -> None:
    """Invitations create lasting assignments and require lasting authority."""
    if not access.allows("membership.manage"):
        if school_id is None:
            access.require("membership.manage")
        else:
            access.require("membership.invite_school", school_id)
    access.require("role.assign", school_id)


def _revalidate_invitation_issuer(session: Session, invitation: UserInvitation, role: Role) -> None:
    school_id = invitation.school_id
    if invitation.invited_by_membership_id is None:
        # Platform onboarding issues the first protected Trust invitation directly.
        if (
            invitation.invited_by_user_id is not None
            and invitation.scope_type == ScopeType.TENANT.value
            and school_id is None
            and role.is_system_role
            and role.role_code == SUPER_ADMIN_ROLE_CODE
        ):
            return
        raise AccessDenied("Invitation is invalid or unavailable.")

    issuer = session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == invitation.organization_id,
            OrganizationMembership.id == invitation.invited_by_membership_id,
            OrganizationMembership.membership_status == ACTIVE,
        )
    )
    if issuer is None:
        raise AccessDenied("Invitation is invalid or unavailable.")
    context = AuthContext(
        actor_user_id=issuer.user_id,
        organization_id=invitation.organization_id,
        scope=ScopeType.TENANT,
    )
    access = durable_access(session, context)
    _require_invitation_authority(access, school_id)

    grants = session.execute(
        select(Permission.code, RolePermission.grant_status, RolePermission.updated_at)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(
            RolePermission.organization_id == invitation.organization_id,
            RolePermission.role_id == role.id,
        )
    ).all()
    if any(status == ACTIVE and changed > invitation.created_at for _, status, changed in grants):
        raise Conflict("The invited role has changed. Ask for a new invitation.")
    codes = {code for code, status, _ in grants if status == ACTIVE}
    if school_id is not None and (role.is_system_role or codes - SCHOOL_APPLICABLE):
        raise Conflict("The invited role is no longer eligible at school scope.")
    for code in codes:
        access.require(code, school_id)


def _accept_invitation(
    session: Session, selector, accepting_user_id: int, *, addressed_id: int | None = None,
    proven_mobile: str | None = None,
) -> tuple[UserInvitation, OrganizationMembership, RoleAssignment]:
    with service_transaction(session):
        if addressed_id is not None:
            # Before locking anything, so another person's invitation id reveals nothing.
            owner = session.scalar(select(UserAccount).where(UserAccount.id == accepting_user_id))
            addressed = session.scalar(
                select(UserInvitation).where(UserInvitation.id == addressed_id)
            )
            if addressed is None or owner is None:
                mine = False
            elif addressed.invited_mobile is not None:
                mine = proven_mobile == addressed.invited_mobile == owner.verified_mobile
            else:
                mine = (
                    owner.email_verified_at is not None
                    and owner.login_email is not None
                    and addressed.invited_email.lower() == owner.login_email.lower()
                )
            if not mine:
                raise AccessDenied("Invitation is invalid or unavailable.")
        found = session.execute(
            select(UserInvitation.organization_id, UserInvitation.invited_mobile).where(selector)
        ).one_or_none()
        # A token alone says nothing about a mobile invitation, not even the Trust's state.
        if found is None or (found[1] is not None and found[1] != proven_mobile):
            raise AccessDenied("Invitation is invalid or unavailable.")
        org_id = found[0]

        org = lock_organization(session, org_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise Conflict("Organization is not active.")
        invitation = session.scalar(select(UserInvitation).where(selector).with_for_update())
        if invitation is None:
            raise AccessDenied("Invitation is invalid or unavailable.")
        now = _db_now(session)
        if invitation.status != PENDING or invitation.expires_at <= now:
            raise AccessDenied("Invitation is invalid or unavailable.")

        user = _require_eligible_user(session, accepting_user_id)
        if invitation.invited_mobile is not None:
            # A token alone never accepts a mobile invitation: the number must be proven now.
            if proven_mobile != invitation.invited_mobile or user.verified_mobile != proven_mobile:
                raise AccessDenied("Invitation is invalid or unavailable.")
        else:
            if user.email_verified_at is None or user.login_email is None:
                raise AccessDenied("A verified email address is required to accept an invitation.")
            if user.login_email.lower() != invitation.invited_email.lower():
                raise AccessDenied("Invitation is invalid or unavailable.")
        if _is_platform_operator(session, accepting_user_id):
            raise AccessDenied("Platform operator accounts cannot join tenant organizations.")

        role = session.scalar(
            select(Role).where(
                Role.organization_id == invitation.organization_id,
                Role.id == invitation.role_id,
                Role.status == ACTIVE,
            )
        )
        if role is None:
            raise Conflict("Invited role is no longer active.")
        if invitation.school_id is not None:
            school = session.scalar(
                select(School).where(
                    School.organization_id == invitation.organization_id,
                    School.id == invitation.school_id,
                    School.status == ACTIVE,
                )
            )
            if school is None:
                raise Conflict("Invited school is no longer active.")
        _revalidate_invitation_issuer(session, invitation, role)

        membership = session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == invitation.organization_id,
                OrganizationMembership.user_id == accepting_user_id,
                OrganizationMembership.membership_status != REVOKED,
            )
        )
        if membership is not None:
            if membership.membership_status != ACTIVE:
                raise Conflict("Membership is suspended and cannot accept invitations.")
        else:
            membership = OrganizationMembership(
                organization_id=invitation.organization_id,
                user_id=accepting_user_id,
                membership_status=ACTIVE,
                joined_at=now,
                created_by_user_id=accepting_user_id,
            )
            session.add(membership)
            session.flush()

        assignment = RoleAssignment(
            organization_id=invitation.organization_id,
            membership_id=membership.id,
            role_id=invitation.role_id,
            scope_type=invitation.scope_type,
            school_id=invitation.school_id,
            starts_at=current_marks(session).started_through,
            status=ACTIVE,
            created_by_user_id=accepting_user_id,
        )
        session.add(assignment)
        session.flush()

        invitation.status = ACCEPTED
        invitation.accepted_at = now
        invitation.accepted_by_user_id = accepting_user_id

        actor_ctx = AuthContext(
            actor_user_id=accepting_user_id,
            organization_id=invitation.organization_id,
            scope=ScopeType(invitation.scope_type),
            school_ids=frozenset({invitation.school_id}) if invitation.school_id else frozenset(),
        )
        tenant_event(
            session,
            actor_ctx,
            "invitation.accepted",
            invitation,
            changes={"membership_id": membership.id, "role_assignment_id": assignment.id},
        )
        security_change(
            session,
            actor_ctx,
            invitation.organization_id,
            "INVITATION",
            "invitation.accepted",
            reason="ACCEPTED",
            school_id=invitation.school_id,
        )
    return invitation, membership, assignment


# --- Authorization Context Selection (Session -> M1A Context) ---


def _require_valid_session_obj(session: Session, auth_session: AuthSession) -> None:
    if not isinstance(auth_session, AuthSession):
        raise AccessDenied("A validated AuthSession is required.")
    now = _db_now(session)
    if auth_session.status != ACTIVE or auth_session.expires_at <= now:
        raise AccessDenied("Authentication session is inactive or expired.")
    _require_eligible_user(session, auth_session.user_id)


def select_tenant_context(
    session: Session,
    auth_session: AuthSession,
    *,
    organization_id: int,
    scope: ScopeType = ScopeType.TENANT,
    school_ids: frozenset[int] = frozenset(),
    correlation_id: str | None = None,
) -> AuthContext:
    """Build an ``AuthContext`` only if the authenticated user holds an active membership."""
    _require_valid_session_obj(session, auth_session)
    if _is_platform_operator(session, auth_session.user_id):
        raise AccessDenied("Platform operators must use an explicit support grant.")

    has_membership = session.scalar(
        select(OrganizationMembership.id)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == auth_session.user_id,
            OrganizationMembership.membership_status == ACTIVE,
            Organization.status == ACTIVE,
        )
        .limit(1)
    )
    if has_membership is None:
        raise AccessDenied("User is not an active member of this organization.")

    kwargs: dict = {
        "actor_user_id": auth_session.user_id,
        "organization_id": organization_id,
        "scope": scope,
        "school_ids": school_ids,
    }
    if correlation_id is not None:
        kwargs["correlation_id"] = correlation_id
    ctx = AuthContext(**kwargs)
    # Verify the user holds at least one active permission in the requested scope.
    access = resolve(session, ctx)
    if not access.tenant and not access.schools:
        raise AccessDenied("No active permissions held in the requested scope.")
    return ctx


def select_platform_context(
    session: Session,
    auth_session: AuthSession,
    *,
    correlation_id: str | None = None,
) -> PlatformContext:
    """Build a ``PlatformContext`` only for an active ``PlatformOperator``."""
    _require_valid_session_obj(session, auth_session)
    has_role = session.scalar(
        select(PlatformRoleAssignment.id)
        .join(PlatformOperator, PlatformOperator.id == PlatformRoleAssignment.operator_id)
        .where(
            PlatformOperator.user_id == auth_session.user_id,
            PlatformOperator.status == ACTIVE,
            PlatformRoleAssignment.status == ACTIVE,
        )
        .limit(1)
    )
    if has_role is None:
        raise AccessDenied("Active platform operator role is required.")
    kwargs: dict = {"actor_user_id": auth_session.user_id}
    if correlation_id is not None:
        kwargs["correlation_id"] = correlation_id
    return PlatformContext(**kwargs)


def select_support_context(
    session: Session,
    auth_session: AuthSession,
    *,
    organization_id: int,
    grant_id: int,
    correlation_id: str | None = None,
) -> SupportContext:
    """Build a ``SupportContext`` only for an active, customer-authorized support grant."""
    _require_valid_session_obj(session, auth_session)
    now = _db_now(session)
    valid_grant = session.scalar(
        select(SupportAccessGrant.id)
        .join(Organization, Organization.id == SupportAccessGrant.organization_id)
        .join(PlatformOperator, PlatformOperator.id == SupportAccessGrant.operator_id)
        .where(
            SupportAccessGrant.id == grant_id,
            SupportAccessGrant.organization_id == organization_id,
            SupportAccessGrant.status == ACTIVE,
            SupportAccessGrant.starts_at <= now,
            SupportAccessGrant.expires_at > now,
            Organization.status == ACTIVE,
            PlatformOperator.user_id == auth_session.user_id,
            PlatformOperator.status == ACTIVE,
        )
        .limit(1)
    )
    if valid_grant is None:
        raise AccessDenied("Support access grant is invalid, expired, or unauthorized.")
    kwargs: dict = {
        "actor_user_id": auth_session.user_id,
        "organization_id": organization_id,
        "grant_id": grant_id,
    }
    if correlation_id is not None:
        kwargs["correlation_id"] = correlation_id
    return SupportContext(**kwargs)
