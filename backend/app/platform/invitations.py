"""Platform Operator invitation and onboarding service (PLAT-026)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import platform_event
from app.authn.contracts import EmailDeliveryAdapter
from app.authn.otp import EmailDeliveryError
from app.authn.tokens import generate_token, hash_token
from app.authz.context import PlatformContext
from app.authz.models import OrganizationMembership, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE
from app.platform.admin import _lock_platform
from app.platform.models import (
    OWNER,
    PLATFORM_ROLES,
    PlatformOperator,
    PlatformOperatorInvitation,
    PlatformOperatorInvitationRole,
    PlatformRoleAssignment,
)
from app.platform.registry import mask_email
from app.platform.service import require_platform_role
from app.validation import email_value, text_value

OPERATOR_INVITATION_HOURS = 48
MAX_DELIVERY_ATTEMPTS = 5
DISPATCH_STALE_SECONDS = 60
OPERATOR_INVITATION_STATUSES = frozenset({"PENDING", "ACCEPTED", "EXPIRED", "REVOKED"})


@dataclass(frozen=True, slots=True)
class OperatorInvitationEntry:
    invitation: PlatformOperatorInvitation
    roles: list[str]
    derived_status: str
    issuer: UserAccount | None


@dataclass(frozen=True, slots=True)
class OperatorInvitationPage:
    items: list[OperatorInvitationEntry]
    total: int
    status_counts: dict[str, int]


def _validate_roles(roles: Iterable[str]) -> list[str]:
    if isinstance(roles, str):
        raise InvalidInput("roles must be a non-empty list of valid platform role codes.")
    cleaned = sorted(frozenset(roles))
    if not cleaned or set(cleaned) - PLATFORM_ROLES:
        raise InvalidInput(f"roles must be chosen from {sorted(PLATFORM_ROLES)}.")
    return cleaned


def _derived_status(inv: PlatformOperatorInvitation, now: datetime) -> str:
    if inv.status == "ACCEPTED":
        return "ACCEPTED"
    if inv.status == "REVOKED":
        return "REVOKED"
    if inv.expires_at <= now:
        return "EXPIRED"
    return "PENDING"


def _is_effective_owner(session: Session, user_id: int) -> bool:
    return (
        session.scalar(
            select(PlatformOperator.id)
            .join(PlatformRoleAssignment, PlatformRoleAssignment.operator_id == PlatformOperator.id)
            .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
            .where(
                PlatformOperator.user_id == user_id,
                PlatformOperator.status == ACTIVE,
                UserAccount.account_status == ACTIVE,
                UserAccount.verified_email.is_not(None),
                PlatformRoleAssignment.role_code == OWNER,
                PlatformRoleAssignment.status == ACTIVE,
            )
            .limit(1)
        )
        is not None
    )


def _sanitize_delivery_error(raw: str | None) -> str:
    if not raw:
        return "Delivery provider error."
    cleaned = " ".join(str(raw).split())[:180]
    return cleaned or "Delivery provider error."


def _attempt_delivery(
    email_adapter: EmailDeliveryAdapter,
    *,
    email: str,
    token: str,
    expires_in_seconds: int,
) -> tuple[str, str | None]:
    """Dispatch outside the DB transaction; never exposes tokens in error messages."""
    try:
        result = email_adapter.send_operator_invitation(
            email=email,
            invitation_token=token,
            expires_in_seconds=expires_in_seconds,
        )
    except Exception:
        return "FAILED", "Email delivery provider failed."
    if result.status != "SENT":
        return "FAILED", _sanitize_delivery_error(f"Provider status: {result.status}")
    return "DISPATCHED", None


def _record_delivery_outcome(
    session: Session,
    context: PlatformContext,
    invitation_id: int,
    *,
    expected_token_hash: bytes,
    delivery_status: str,
    delivery_error: str | None,
) -> PlatformOperatorInvitation:
    with service_transaction(session):
        inv = session.scalar(
            select(PlatformOperatorInvitation)
            .where(PlatformOperatorInvitation.id == invitation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if inv is None:
            raise NotFound("Operator invitation not found.")
        if (
            inv.status != "PENDING"
            or inv.token_hash != expected_token_hash
            or inv.delivery_status != "DISPATCHING"
        ):
            return inv
        inv.delivery_status = delivery_status
        inv.last_delivery_error = delivery_error
        platform_event(
            session,
            context,
            "platform.operator_invitation_dispatched"
            if delivery_status == "DISPATCHED"
            else "platform.operator_invitation_delivery_failed",
            inv,
            changes={
                "delivery_status": delivery_status,
                "delivery_attempts": inv.delivery_attempts,
            },
        )
        return inv


def _roles_for(session: Session, invitation_ids: list[int]) -> dict[int, list[str]]:
    if not invitation_ids:
        return {}
    out: dict[int, list[str]] = {}
    for inv_id, role_code in session.execute(
        select(PlatformOperatorInvitationRole.invitation_id, PlatformOperatorInvitationRole.role_code)
        .where(PlatformOperatorInvitationRole.invitation_id.in_(invitation_ids))
        .order_by(PlatformOperatorInvitationRole.role_code)
    ):
        out.setdefault(inv_id, []).append(role_code)
    return out


@authority_operation
@guarded("platform.operator_invitation.issue")
def issue_operator_invitation(
    session: Session,
    context: PlatformContext,
    *,
    email: str,
    roles: Iterable[str],
    email_adapter: EmailDeliveryAdapter | None = None,
) -> tuple[PlatformOperatorInvitation, list[str]]:
    """Issue a 48-hour single-use Platform Operator invitation (PLAT-026)."""
    clean_email = email_value(email).lower()
    clean_roles = _validate_roles(roles)

    with service_transaction(session):
        _lock_platform(session)
        require_platform_role(session, context, OWNER)
        if email_adapter is None:
            raise EmailDeliveryError(
                "Email delivery provider is not configured.",
                reason="DELIVERY_UNAVAILABLE",
            )

        if session.scalar(
            select(PlatformOperator.id)
            .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
            .where(
                (func.lower(UserAccount.login_email) == clean_email)
                | (func.lower(UserAccount.verified_email) == clean_email)
            )
            .limit(1)
        ):
            raise Conflict("An operator with this email already exists.")

        if session.scalar(
            select(OrganizationMembership.id)
            .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
            .where(
                (func.lower(UserAccount.verified_email) == clean_email)
                | (func.lower(UserAccount.login_email) == clean_email)
            )
            .limit(1)
        ):
            raise Conflict("Accounts with institutional memberships cannot be invited as Platform Operators.")

        now = session.scalar(select(UTC_NOW))
        existing = session.scalar(
            select(PlatformOperatorInvitation)
            .where(
                PlatformOperatorInvitation.invited_email == clean_email,
                PlatformOperatorInvitation.status == "PENDING",
            )
            .with_for_update()
        )
        if existing is not None:
            if existing.expires_at > now:
                raise Conflict("A pending platform operator invitation already exists for this email.")
            existing.status = "REVOKED"
            existing.revoked_at = now
            existing.revoked_by_user_id = context.actor_user_id
            existing.revocation_reason = "EXPIRED_SUPERSEDED"
            session.flush()

        plaintext, token_hash = generate_token()
        expires_at = now + timedelta(hours=OPERATOR_INVITATION_HOURS)
        invitation = PlatformOperatorInvitation(
            invited_email=clean_email,
            status="PENDING",
            token_hash=token_hash,
            invited_by_user_id=context.actor_user_id,
            expires_at=expires_at,
            delivery_status="DISPATCHING",
            delivery_attempts=1,
            last_delivery_attempt_at=now,
            last_delivery_error=None,
        )
        session.add(invitation)
        session.flush()
        session.add_all(
            PlatformOperatorInvitationRole(invitation_id=invitation.id, role_code=role_code)
            for role_code in clean_roles
        )
        platform_event(
            session,
            context,
            "platform.operator_invitation_issued",
            invitation,
            changes={"roles": clean_roles, "expires_at": expires_at},
        )
        invitation_id = invitation.id
    delivery_status, delivery_error = _attempt_delivery(
        email_adapter,
        email=clean_email,
        token=plaintext,
        expires_in_seconds=OPERATOR_INVITATION_HOURS * 3600,
    )
    invitation = _record_delivery_outcome(
        session,
        context,
        invitation_id,
        expected_token_hash=token_hash,
        delivery_status=delivery_status,
        delivery_error=delivery_error,
    )
    return invitation, clean_roles


@guarded("platform.operator_invitation.list")
def list_operator_invitations(
    session: Session,
    context: object,
    *,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> OperatorInvitationPage:
    require_platform_role(session, context, OWNER)
    if not 0 < limit <= 100 or offset < 0:
        raise InvalidInput("limit must be 1 to 100 and offset not negative.")
    clean_status = status.upper() if status else None
    if clean_status is not None and clean_status not in OPERATOR_INVITATION_STATUSES:
        raise InvalidInput(f"status must be one of {sorted(OPERATOR_INVITATION_STATUSES)}.")

    now = session.scalar(select(UTC_NOW))
    derived_col = case(
        (PlatformOperatorInvitation.status == "ACCEPTED", "ACCEPTED"),
        (PlatformOperatorInvitation.status == "REVOKED", "REVOKED"),
        (PlatformOperatorInvitation.expires_at <= now, "EXPIRED"),
        else_="PENDING",
    )
    counts = {name: 0 for name in sorted(OPERATOR_INVITATION_STATUSES)}
    for st, cnt in session.execute(
        select(derived_col, func.count()).group_by(derived_col)
    ).all():
        if st in counts:
            counts[st] = int(cnt)

    query = (
        select(PlatformOperatorInvitation, UserAccount, derived_col.label("derived_status"))
        .outerjoin(UserAccount, UserAccount.id == PlatformOperatorInvitation.invited_by_user_id)
        .order_by(PlatformOperatorInvitation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if clean_status is not None:
        query = query.where(derived_col == clean_status)
    page_rows = session.execute(query).all()
    total = counts[clean_status] if clean_status is not None else sum(counts.values())
    roles_map = _roles_for(session, [inv.id for inv, _, _ in page_rows])
    return OperatorInvitationPage(
        items=[
            OperatorInvitationEntry(
                invitation=inv,
                roles=roles_map.get(inv.id, []),
                derived_status=derived,
                issuer=issuer,
            )
            for inv, issuer, derived in page_rows
        ],
        total=total,
        status_counts=counts,
    )


@guarded("platform.operator_invitation.get")
def get_operator_invitation(
    session: Session, context: object, invitation_id: int
) -> OperatorInvitationEntry:
    require_platform_role(session, context, OWNER)
    row = session.execute(
        select(PlatformOperatorInvitation, UserAccount)
        .outerjoin(UserAccount, UserAccount.id == PlatformOperatorInvitation.invited_by_user_id)
        .where(PlatformOperatorInvitation.id == invitation_id)
    ).first()
    if row is None:
        raise NotFound("Operator invitation not found.")
    inv, issuer = row
    now = session.scalar(select(UTC_NOW))
    roles = _roles_for(session, [inv.id]).get(inv.id, [])
    return OperatorInvitationEntry(
        invitation=inv,
        roles=roles,
        derived_status=_derived_status(inv, now),
        issuer=issuer,
    )


@authority_operation
@guarded("platform.operator_invitation.resend")
def resend_operator_invitation(
    session: Session,
    context: PlatformContext,
    *,
    invitation_id: int,
    email_adapter: EmailDeliveryAdapter | None = None,
) -> tuple[PlatformOperatorInvitation, list[str]]:
    """Atomically revoke a pending invitation and issue a new 48-hour replacement."""
    with service_transaction(session):
        _lock_platform(session)
        require_platform_role(session, context, OWNER)
        if email_adapter is None:
            raise EmailDeliveryError(
                "Email delivery provider is not configured.",
                reason="DELIVERY_UNAVAILABLE",
            )
        inv = session.scalar(
            select(PlatformOperatorInvitation)
            .where(PlatformOperatorInvitation.id == invitation_id)
            .with_for_update()
        )
        if inv is None:
            raise NotFound("Operator invitation not found.")
        if inv.status != "PENDING":
            raise Conflict("Only pending invitations can be resent.")

        roles = _roles_for(session, [inv.id]).get(inv.id, [])
        now = session.scalar(select(UTC_NOW))
        inv.status = "REVOKED"
        inv.revoked_at = now
        inv.revoked_by_user_id = context.actor_user_id
        inv.revocation_reason = "RESENT"
        session.flush()

        plaintext, token_hash = generate_token()
        expires_at = now + timedelta(hours=OPERATOR_INVITATION_HOURS)
        replacement = PlatformOperatorInvitation(
            invited_email=inv.invited_email,
            status="PENDING",
            token_hash=token_hash,
            invited_by_user_id=context.actor_user_id,
            expires_at=expires_at,
            delivery_status="DISPATCHING",
            delivery_attempts=1,
            last_delivery_attempt_at=now,
            last_delivery_error=None,
        )
        session.add(replacement)
        session.flush()
        inv.replaced_by_invitation_id = replacement.id
        session.add_all(
            PlatformOperatorInvitationRole(invitation_id=replacement.id, role_code=rc)
            for rc in roles
        )
        platform_event(
            session,
            context,
            "platform.operator_invitation_resent",
            replacement,
            changes={"replaced_invitation_id": inv.id, "roles": roles, "expires_at": expires_at},
        )
        recipient_email = inv.invited_email
        replacement_id = replacement.id
    delivery_status, delivery_error = _attempt_delivery(
        email_adapter,
        email=recipient_email,
        token=plaintext,
        expires_in_seconds=OPERATOR_INVITATION_HOURS * 3600,
    )
    replacement = _record_delivery_outcome(
        session,
        context,
        replacement_id,
        expected_token_hash=token_hash,
        delivery_status=delivery_status,
        delivery_error=delivery_error,
    )
    return replacement, roles


@authority_operation
@guarded("platform.operator_invitation.retry_delivery")
def retry_operator_invitation_delivery(
    session: Session,
    context: PlatformContext,
    *,
    invitation_id: int,
    email_adapter: EmailDeliveryAdapter | None = None,
) -> PlatformOperatorInvitation:
    """Retry delivery for a PENDING, unexpired invitation by atomically rotating its token digest."""
    with service_transaction(session):
        _lock_platform(session)
        require_platform_role(session, context, OWNER)
        if email_adapter is None:
            raise EmailDeliveryError(
                "Email delivery provider is not configured.",
                reason="DELIVERY_UNAVAILABLE",
            )
        inv = session.scalar(
            select(PlatformOperatorInvitation)
            .where(PlatformOperatorInvitation.id == invitation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if inv is None:
            raise NotFound("Operator invitation not found.")
        now = session.scalar(select(UTC_NOW))
        if inv.status != "PENDING" or inv.expires_at <= now:
            raise Conflict("Only active pending invitations can retry delivery.")
        if inv.delivery_status == "DISPATCHED":
            raise Conflict("Invitation delivery has already been accepted by the provider.")
        if (
            inv.delivery_status == "DISPATCHING"
            and inv.last_delivery_attempt_at is not None
            and (now - inv.last_delivery_attempt_at).total_seconds() < DISPATCH_STALE_SECONDS
        ):
            raise Conflict("Invitation delivery is already in progress.")
        if inv.delivery_attempts >= MAX_DELIVERY_ATTEMPTS:
            raise Conflict("Maximum delivery retry attempts reached; resend a replacement invitation.")

        plaintext, new_hash = generate_token()
        inv.token_hash = new_hash
        inv.delivery_status = "DISPATCHING"
        inv.delivery_attempts += 1
        inv.last_delivery_attempt_at = now
        inv.last_delivery_error = None
        remaining_seconds = max(60, int((inv.expires_at - now).total_seconds()))
        recipient_email = inv.invited_email
        platform_event(
            session,
            context,
            "platform.operator_invitation_delivery_retried",
            inv,
            changes={"delivery_attempts": inv.delivery_attempts},
        )

    delivery_status, delivery_error = _attempt_delivery(
        email_adapter,
        email=recipient_email,
        token=plaintext,
        expires_in_seconds=remaining_seconds,
    )
    return _record_delivery_outcome(
        session,
        context,
        invitation_id,
        expected_token_hash=new_hash,
        delivery_status=delivery_status,
        delivery_error=delivery_error,
    )


@authority_operation
@guarded("platform.operator_invitation.revoke")
def revoke_operator_invitation(
    session: Session,
    context: PlatformContext,
    *,
    invitation_id: int,
    reason: str,
) -> PlatformOperatorInvitation:
    clean_reason = text_value(reason, "reason", 240)
    with service_transaction(session):
        _lock_platform(session)
        require_platform_role(session, context, OWNER)
        inv = session.scalar(
            select(PlatformOperatorInvitation)
            .where(PlatformOperatorInvitation.id == invitation_id)
            .with_for_update()
        )
        if inv is None:
            raise NotFound("Operator invitation not found.")
        if inv.status == "ACCEPTED":
            raise Conflict("Accepted invitations cannot be revoked.")
        if inv.status == "REVOKED":
            raise Conflict("Invitation is already revoked.")
        now = session.scalar(select(UTC_NOW))
        inv.status = "REVOKED"
        inv.revoked_at = now
        inv.revoked_by_user_id = context.actor_user_id
        inv.revocation_reason = clean_reason
        platform_event(
            session,
            context,
            "platform.operator_invitation_revoked",
            inv,
            changes={"reason": clean_reason},
        )
    return inv


@authority_operation
@guarded("platform.operator_invitation.accept")
def accept_operator_invitation(
    session: Session,
    *,
    token: str,
    accepting_user_id: int,
) -> tuple[PlatformOperatorInvitation, PlatformOperator, list[str]]:
    """Atomically accept a Platform Operator invitation for a verified, eligible user."""
    if not isinstance(token, str) or not token.strip():
        raise InvalidInput("Invitation token is required.")
    digest = hash_token(token.strip())

    with service_transaction(session):
        _lock_platform(session)
        inv = session.scalar(
            select(PlatformOperatorInvitation)
            .where(PlatformOperatorInvitation.token_hash == digest)
            .with_for_update()
        )
        if inv is None:
            raise NotFound("Operator invitation not found.")
        if inv.status == "REVOKED":
            raise Conflict("This invitation has been revoked.")
        if inv.status == "ACCEPTED":
            raise Conflict("This invitation has already been accepted.")
        now = session.scalar(select(UTC_NOW))
        if inv.expires_at <= now:
            raise Conflict("This invitation has expired.")

        if not _is_effective_owner(session, inv.invited_by_user_id):
            raise Conflict(
                "The issuing Platform Owner is no longer eligible to authorize this invitation."
            )

        account = session.scalar(
            select(UserAccount)
            .where(UserAccount.id == accepting_user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if account is None or account.account_status != ACTIVE:
            raise AccessDenied("An active user account is required.")
        if account.verified_email is None:
            raise AccessDenied(
                "Verify your login email before accepting a Platform Operator invitation.",
                reason="EMAIL_VERIFICATION_REQUIRED",
            )
        if account.verified_email.lower() != inv.invited_email.lower():
            raise AccessDenied("This invitation is addressed to a different email address.")
        if session.scalar(
            select(OrganizationMembership.id)
            .where(OrganizationMembership.user_id == account.id)
            .limit(1)
        ):
            raise Conflict("Tenant members cannot become Platform Operators.")
        if session.scalar(
            select(PlatformOperator.id).where(PlatformOperator.user_id == account.id).limit(1)
        ):
            raise Conflict("This account is already a Platform Operator.")

        roles = _validate_roles(_roles_for(session, [inv.id]).get(inv.id, []))
        operator = PlatformOperator(user_id=account.id, status=ACTIVE)
        session.add(operator)
        session.flush()
        session.add_all(
            PlatformRoleAssignment(operator_id=operator.id, role_code=rc, status=ACTIVE)
            for rc in roles
        )
        inv.status = "ACCEPTED"
        inv.accepted_at = now
        inv.accepted_by_user_id = account.id
        platform_event(
            session,
            PlatformContext(actor_user_id=account.id),
            "platform.operator_invitation_accepted",
            inv,
            changes={"operator_id": operator.id, "roles": roles},
        )
    return inv, operator, roles


def invitation_summary(entry: OperatorInvitationEntry) -> dict:
    inv = entry.invitation
    return {
        "id": inv.id,
        "recipient_masked": mask_email(inv.invited_email),
        "roles": entry.roles,
        "status": entry.derived_status,
        "created_at": inv.created_at,
        "expires_at": inv.expires_at,
        "accepted_at": inv.accepted_at,
        "revoked_at": inv.revoked_at,
        "revocation_reason": inv.revocation_reason,
        "replaced_by_invitation_id": inv.replaced_by_invitation_id,
        "delivery_status": inv.delivery_status,
        "delivery_attempts": inv.delivery_attempts,
        "last_delivery_attempt_at": inv.last_delivery_attempt_at,
        "last_delivery_error": inv.last_delivery_error,
        "issuer": {
            "user_id": inv.invited_by_user_id,
            "username": entry.issuer.username if entry.issuer else None,
            "first_name": entry.issuer.first_name if entry.issuer else None,
            "last_name": entry.issuer.last_name if entry.issuer else None,
        },
    }
