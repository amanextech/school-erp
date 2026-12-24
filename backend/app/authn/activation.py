"""AUTH-033: first-time account activation for an invited email address or mobile number.

For an address, proof is a link token or a purpose-bound code; for a number, a purpose-bound
code by SMS. Both go only to the invited contact. The invitee chooses the password; no
administrator sees or sets it. Activation creates the account and verifies the contact,
nothing more: the invitation is then accepted by the signed-in user through the existing
acceptance, which grants only the invited role. A contact that already belongs to an account
gets no activation, so this can never recover or take over an existing account, including
one whose number has since been reassigned. Mobile activation is unavailable wherever
mobile codes are switched off.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authn.config import mobile_otp_enabled
from app.authn.contracts import AccountActivationSender, SmsDeliveryAdapter
from app.authn.models import AccountActivation, PasswordCredential, UserInvitation
from app.authn.otp import (
    compute_channel_otp_hmac,
    generate_otp_code,
    verify_channel_otp_hmac,
)
from app.authn.passwords import hash_password, validate_password
from app.authn.phones import normalize_mobile_number
from app.authn.tokens import generate_token, hash_token
from app.authz.models import UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput
from app.legal import acceptance as legal_acceptance
from app.organizations.models import Organization
from app.platform.models import PlatformOperatorInvitation
from app.validation import email_value

ACTIVATION_TTL = timedelta(minutes=30)
ACTIVATION_CODE_TTL = timedelta(minutes=10)
ACTIVATION_COOLDOWN = timedelta(seconds=60)
MAX_ATTEMPTS = 5
_REFUSED = "Invalid or expired activation."


@dataclass(frozen=True, slots=True)
class PendingActivationDelivery:
    activation_id: int
    channel: str
    destination: str = field(repr=False)
    token: str = field(repr=False)
    otp_code: str = field(repr=False)


def _refuse() -> AccessDenied:
    return AccessDenied(_REFUSED, reason="INVALID_ACTIVATION")


def _contact(email: object, mobile_number: object) -> tuple[str, str]:
    """``(channel, normalized contact)``; exactly one of the two must be given."""
    if (email is None) == (mobile_number is None):
        raise InvalidInput("Give either an email address or a mobile number.")
    if email is not None:
        return "EMAIL", email_value(email).lower()
    if not mobile_otp_enabled():
        raise _refuse()
    return "SMS", normalize_mobile_number(mobile_number)


def _open_invitation(session: Session, channel: str, contact: str, now) -> dict[str, int] | None:
    matches = (
        func.lower(UserInvitation.invited_email) == contact
        if channel == "EMAIL"
        else UserInvitation.invited_mobile == contact
    )
    tenant = session.scalar(
        select(UserInvitation.id)
        .join(Organization, Organization.id == UserInvitation.organization_id)
        .where(
            matches,
            UserInvitation.status == "PENDING",
            UserInvitation.expires_at > now,
            Organization.status == "ACTIVE",
        )
        .order_by(UserInvitation.id.desc())
        .limit(1)
    )
    if tenant is not None:
        return {"invitation_id": tenant}
    if channel != "EMAIL":
        return None  # platform operators are only ever invited by email
    operator = session.scalar(
        select(PlatformOperatorInvitation.id)
        .where(
            func.lower(PlatformOperatorInvitation.invited_email) == contact,
            PlatformOperatorInvitation.status.not_in(("ACCEPTED", "REVOKED")),
            PlatformOperatorInvitation.expires_at > now,
        )
        .order_by(PlatformOperatorInvitation.id.desc())
        .limit(1)
    )
    return None if operator is None else {"operator_invitation_id": operator}


def _still_open(session: Session, row: AccountActivation, now) -> bool:
    model, key = (
        (UserInvitation, row.invitation_id)
        if row.invitation_id is not None
        else (PlatformOperatorInvitation, row.operator_invitation_id)
    )
    invitation = session.scalar(select(model).where(model.id == key).with_for_update())
    return (
        invitation is not None
        and invitation.status not in ("ACCEPTED", "REVOKED")
        and invitation.expires_at > now
    )


def _has_account(session: Session, channel: str, contact: str) -> bool:
    matches = (
        or_(UserAccount.verified_email == contact, func.lower(UserAccount.login_email) == contact)
        if channel == "EMAIL"
        else or_(UserAccount.verified_mobile == contact, UserAccount.mobile_number == contact)
    )
    return session.scalar(select(UserAccount.id).where(matches).limit(1)) is not None


@authority_operation
def start_activation(
    session: Session, *, email: str | None = None, mobile_number: str | None = None
) -> PendingActivationDelivery | None:
    """Prepare an activation for an open invitation. The caller answers identically either way."""
    channel, contact = _contact(email, mobile_number)
    held = AccountActivation.email if channel == "EMAIL" else AccountActivation.mobile
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        invitation = _open_invitation(session, channel, contact, now)
        if invitation is None or _has_account(session, channel, contact):
            return None
        pending = list(
            session.scalars(
                select(AccountActivation)
                .where(held == contact, AccountActivation.status == "PENDING")
                .with_for_update()
            )
        )
        if any(row.expires_at > now and row.cooldown_until > now for row in pending):
            return None
        for row in pending:
            row.status = "SUPERSEDED"
        token, digest = generate_token()
        code, salt = generate_otp_code(), secrets.token_hex(16)
        row = AccountActivation(
            email=contact if channel == "EMAIL" else None,
            mobile=contact if channel == "SMS" else None,
            token_hash=digest,  # never disclosed for a number: SMS activation uses the code
            otp_salt=salt,
            otp_hmac=compute_channel_otp_hmac(
                channel=channel, purpose="ACTIVATION", target=contact, salt=salt, otp_code=code
            ),
            status="PENDING",
            attempts_used=0,
            code_expires_at=now + ACTIVATION_CODE_TTL,
            expires_at=now + ACTIVATION_TTL,
            cooldown_until=now + ACTIVATION_COOLDOWN,
            **invitation,
        )
        session.add(row)
        session.flush()
        platform_event(session, None, "account_activation.issued", row, changes=invitation)
        return PendingActivationDelivery(row.id, channel, contact, token, code)


@authority_operation
def dispatch_activation(
    session: Session,
    *,
    pending: PendingActivationDelivery,
    email_adapter: object = None,
    sms_adapter: object = None,
) -> bool:
    outcome = "NOT_CONFIGURED"
    try:
        if pending.channel == "EMAIL" and isinstance(email_adapter, AccountActivationSender):
            outcome = email_adapter.send_activation(
                email=pending.destination,
                activation_token=pending.token,
                otp_code=pending.otp_code,
                expires_in_seconds=int(ACTIVATION_TTL.total_seconds()),
            ).status
        elif (
            pending.channel == "SMS"
            and mobile_otp_enabled()
            and isinstance(sms_adapter, SmsDeliveryAdapter)
        ):
            outcome = sms_adapter.send_otp(
                mobile_number=pending.destination,
                otp_code=pending.otp_code,
                purpose="ACTIVATION",
                expires_in_seconds=int(ACTIVATION_CODE_TTL.total_seconds()),
            ).status
    except Exception:  # noqa: BLE001
        outcome = "EXCEPTION"
    if outcome == "SENT":
        return True
    with service_transaction(session):
        row = session.get(AccountActivation, pending.activation_id, with_for_update=True)
        if row is not None and row.status == "PENDING":
            # A timeout may still arrive, so only the resend cooldown is released.
            row.status = "PENDING" if outcome == "TIMEOUT" else "EXPIRED"
            platform_event(
                session, None, "account_activation.delivery_failed", row,
                changes={"reason": outcome},
            )
    return False


@authority_operation
def complete_activation(
    session: Session,
    *,
    first_name: str,
    last_name: str,
    password: str,
    token: str | None = None,
    email: str | None = None,
    mobile_number: str | None = None,
    otp_code: str | None = None,
    legal_acceptances: object = None,
) -> UserAccount:
    """Consume one activation and create the account. Exactly one concurrent caller wins."""
    by_token = bool(token)
    by_code = bool((email or mobile_number) and otp_code)
    if by_token == by_code or (by_token and (email or mobile_number)):
        raise _refuse()
    channel, contact = ("EMAIL", None) if by_token else _contact(email, mobile_number)
    first, last = first_name.strip(), last_name.strip()
    if not first or not last:
        raise _refuse()

    account: UserAccount | None = None
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        query = select(AccountActivation).where(
            AccountActivation.token_hash == hash_token(token.strip())
            if by_token
            else (AccountActivation.email if channel == "EMAIL" else AccountActivation.mobile)
            == contact
        )
        row = session.scalar(
            query.order_by(AccountActivation.id.desc()).limit(1).with_for_update()
        )
        usable = row is not None and row.status == "PENDING" and row.expires_at > now
        if usable and by_token:
            usable = row.email is not None
        if usable and not by_token:
            usable = row.code_expires_at > now and verify_channel_otp_hmac(
                channel=channel, purpose="ACTIVATION", target=contact, salt=row.otp_salt,
                otp_code=otp_code.strip(), expected_hmac=row.otp_hmac,
            )
            if not usable:
                row.attempts_used += 1
                if row.attempts_used >= MAX_ATTEMPTS:
                    row.status = "LOCKED"
        if usable:
            kind, value = ("EMAIL", row.email) if row.email else ("SMS", row.mobile)
            usable = (
                (kind == "EMAIL" or mobile_otp_enabled())
                and _still_open(session, row, now)
                and not _has_account(session, kind, value)
            )
        if usable:
            validate_password(
                password, username=None, first_name=first, last_name=last,
                email=row.email, mobile_number=row.mobile,
            )
            pairs = legal_acceptance.check_for_registration(session, legal_acceptances)
            proven = (
                {"login_email": row.email, "email_verified_at": now}
                if row.email
                else {"mobile_number": row.mobile, "mobile_verified_at": now}
            )
            account = UserAccount(
                first_name=first, last_name=last, account_status="ACTIVE", **proven
            )
            session.add(account)
            session.flush()
            session.add(
                PasswordCredential(
                    user_id=account.id, password_hash=hash_password(password),
                    algorithm="argon2id", password_updated_at=now,
                )
            )
            row.status = "CONSUMED"
            row.consumed_at = now
            legal_acceptance.record(session, account.id, pairs, context="REGISTRATION")
            platform_event(
                session, None, "user_account.activated", account,
                changes={"invitation_id": row.invitation_id,
                         "operator_invitation_id": row.operator_invitation_id},
            )
        elif row is not None:
            platform_event(session, None, "account_activation.refused", row)
    if account is None:
        raise _refuse()
    return account
