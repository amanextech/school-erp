"""Keyed-HMAC mobile OTP generation, issuance, cooldown, and single-use verification (AUTH-007)."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authn.config import mobile_otp_enabled
from app.authn.contracts import EmailDeliveryAdapter, SmsDeliveryAdapter
from app.authn.models import EmailOtpChallenge, MobileOtpChallenge
from app.db.columns import UTC_NOW
from app.errors import AccessDenied, InvalidInput, ServiceError

OTP_LENGTH = 6
OTP_TTL = timedelta(minutes=5)
OTP_RESEND_COOLDOWN = timedelta(seconds=60)
OTP_MAX_ATTEMPTS = 5

# A code is good only for the purpose it was issued for (the purpose is part of its HMAC).
SESSION_BOUND_PURPOSES = frozenset({"REAUTH", "PASSWORD_CHANGE", "INVITATION"})
CHALLENGE_PURPOSES = frozenset({"REGISTRATION", "LOGIN"}) | SESSION_BOUND_PURPOSES


def _check_purpose(purpose: str, user_id: int | None, session_id: int | None) -> None:
    if purpose not in CHALLENGE_PURPOSES:
        raise InvalidInput("Invalid OTP purpose.")
    if (purpose in SESSION_BOUND_PURPOSES) != (session_id is not None):
        raise InvalidInput("Invalid OTP purpose binding.")
    if session_id is not None and user_id is None:
        raise InvalidInput("Invalid OTP purpose binding.")

# Process-local fallback key when SCHOOL_ERP_OTP_SECRET is not configured.
_EPHEMERAL_OTP_SECRET = secrets.token_bytes(32)


class SmsDeliveryError(ServiceError):
    """Raised when an external SMS provider rejects, times out, or fails delivery."""

    default_reason = "SMS_DELIVERY_FAILED"


class EmailDeliveryError(ServiceError):
    """Raised when an external email provider rejects, times out, or fails delivery."""

    default_reason = "EMAIL_DELIVERY_FAILED"


class OtpCooldownError(ServiceError):
    """Raised when an OTP resend is requested before the cooldown period elapses."""

    default_reason = "OTP_COOLDOWN"

    def __init__(self, message: str, *, retry_after_seconds: int) -> None:
        super().__init__(message, reason="OTP_COOLDOWN")
        self.retry_after_seconds = max(1, retry_after_seconds)


def _otp_secret_key() -> bytes:
    configured = os.environ.get("SCHOOL_ERP_OTP_SECRET", "").strip()
    if configured:
        return hashlib.sha256(configured.encode("utf-8")).digest()
    return _EPHEMERAL_OTP_SECRET


def generate_otp_code() -> str:
    """Generate a cryptographically random 6-digit numeric OTP."""
    return f"{secrets.randbelow(10**OTP_LENGTH):0{OTP_LENGTH}d}"


def compute_otp_hmac(
    *,
    purpose: str,
    mobile_number: str,
    salt: str,
    otp_code: str,
) -> bytes:
    """Bind an OTP to its purpose, E.164 mobile number, and per-challenge salt via HMAC-SHA256."""
    msg = f"{purpose}:{mobile_number}:{salt}:{otp_code}".encode("utf-8")
    return hmac.new(_otp_secret_key(), msg, hashlib.sha256).digest()


def verify_otp_hmac(
    *,
    purpose: str,
    mobile_number: str,
    salt: str,
    otp_code: str,
    expected_hmac: bytes,
) -> bool:
    """Verify a presented numeric OTP against the stored HMAC-SHA256 in constant time."""
    if (
        not isinstance(otp_code, str)
        or len(otp_code) != OTP_LENGTH
        or not otp_code.isascii()
        or not otp_code.isdigit()
    ):
        return False
    candidate = compute_otp_hmac(
        purpose=purpose,
        mobile_number=mobile_number,
        salt=salt,
        otp_code=otp_code,
    )
    return hmac.compare_digest(candidate, expected_hmac)


def create_and_deliver_challenge(
    session: Session,
    *,
    purpose: str,
    mobile_number: str,
    sms_adapter: SmsDeliveryAdapter,
    user_id: int | None = None,
    registration_intent_id: int | None = None,
    ttl: timedelta = OTP_TTL,
    cooldown: timedelta = OTP_RESEND_COOLDOWN,
    max_attempts: int = OTP_MAX_ATTEMPTS,
) -> MobileOtpChallenge:
    """Enforce cooldown, supersede prior PENDING challenges, store HMAC, and send via adapter.

    Must be called inside an active ``service_transaction(session)``. If delivery fails,
    raises ``SmsDeliveryError`` so the transaction rolls back cleanly.
    """
    if purpose not in ("REGISTRATION", "LOGIN"):
        raise InvalidInput("Invalid OTP purpose.")
    if not isinstance(sms_adapter, SmsDeliveryAdapter):
        raise SmsDeliveryError("SMS delivery provider is not configured.")

    now: datetime = session.scalar(select(UTC_NOW))

    pending = list(
        session.scalars(
            select(MobileOtpChallenge)
            .where(
                MobileOtpChallenge.purpose == purpose,
                MobileOtpChallenge.mobile_number == mobile_number,
                MobileOtpChallenge.status == "PENDING",
            )
            .order_by(MobileOtpChallenge.id.desc())
            .with_for_update()
        )
    )
    for existing in pending:
        if existing.expires_at > now and existing.resend_available_at > now:
            remaining = int((existing.resend_available_at - now).total_seconds()) + 1
            raise OtpCooldownError(
                "Please wait before requesting another verification code.",
                retry_after_seconds=remaining,
            )
        existing.status = "EXPIRED" if existing.expires_at <= now else "SUPERSEDED"

    otp_code = generate_otp_code()
    salt = secrets.token_hex(16)
    digest = compute_otp_hmac(
        purpose=purpose,
        mobile_number=mobile_number,
        salt=salt,
        otp_code=otp_code,
    )
    expires_at = now + ttl
    resend_available_at = now + cooldown

    challenge = MobileOtpChallenge(
        purpose=purpose,
        mobile_number=mobile_number,
        user_id=user_id,
        registration_intent_id=registration_intent_id,
        otp_salt=salt,
        otp_hmac=digest,
        status="PENDING",
        attempts_used=0,
        max_attempts=max_attempts,
        expires_at=expires_at,
        resend_available_at=resend_available_at,
    )
    session.add(challenge)
    session.flush()

    try:
        delivery = sms_adapter.send_otp(
            mobile_number=mobile_number,
            otp_code=otp_code,
            purpose=purpose,
            expires_in_seconds=int(ttl.total_seconds()),
        )
    except Exception as exc:
        raise SmsDeliveryError(
            "Unable to deliver verification code at this time."
        ) from exc

    if delivery.status != "SENT":
        raise SmsDeliveryError(
            "Unable to deliver verification code at this time.",
            reason=delivery.status,
        )

    platform_event(
        session,
        None,
        "mobile_otp.issued",
        challenge,
        changes={
            "purpose": purpose,
            "provider": sms_adapter.provider_name,
        },
    )
    return challenge


def cleanup_expired_challenges(
    session: Session,
    model: type,
    *,
    now: datetime,
    retention: timedelta = timedelta(days=1),
    batch_size: int = 100,
) -> int:
    """Bounded transition of expired PENDING challenges to EXPIRED."""
    stale_ids = list(
        session.scalars(
            select(model.id)
            .where(model.expires_at <= now, model.status == "PENDING")
            .order_by(model.id.asc())
            .limit(batch_size)
        )
    )
    if not stale_ids:
        return 0
    result = session.execute(
        update(model).where(model.id.in_(stale_ids)).values(status="EXPIRED")
    )
    return int(result.rowcount or 0)


def begin_mobile_challenge(
    session: Session,
    *,
    purpose: str,
    mobile_number: str,
    user_id: int | None = None,
    registration_intent_id: int | None = None,
    session_id: int | None = None,
    ttl: timedelta = OTP_TTL,
    cooldown: timedelta = OTP_RESEND_COOLDOWN,
    max_attempts: int = OTP_MAX_ATTEMPTS,
) -> tuple[MobileOtpChallenge, str]:
    """Enforce cooldown, supersede prior PENDING challenges, and persist DELIVERY_PENDING."""
    _check_purpose(purpose, user_id, session_id)
    now: datetime = session.scalar(select(UTC_NOW))
    pending = list(
        session.scalars(
            select(MobileOtpChallenge)
            .where(
                MobileOtpChallenge.purpose == purpose,
                MobileOtpChallenge.mobile_number == mobile_number,
                MobileOtpChallenge.status == "PENDING",
            )
            .order_by(MobileOtpChallenge.id.desc())
            .with_for_update()
        )
    )
    for existing in pending:
        if existing.expires_at > now and existing.resend_available_at > now:
            remaining = int((existing.resend_available_at - now).total_seconds()) + 1
            raise OtpCooldownError(
                "Please wait before requesting another verification code.",
                retry_after_seconds=remaining,
            )
        existing.status = "EXPIRED" if existing.expires_at <= now else "SUPERSEDED"

    otp_code = generate_otp_code()
    salt = secrets.token_hex(16)
    digest = compute_otp_hmac(
        purpose=purpose,
        mobile_number=mobile_number,
        salt=salt,
        otp_code=otp_code,
    )
    challenge = MobileOtpChallenge(
        purpose=purpose,
        mobile_number=mobile_number,
        user_id=user_id,
        registration_intent_id=registration_intent_id,
        session_id=session_id,
        otp_salt=salt,
        otp_hmac=digest,
        status="PENDING",
        attempts_used=0,
        max_attempts=max_attempts,
        expires_at=now + ttl,
        resend_available_at=now + cooldown,
    )
    session.add(challenge)
    session.flush()
    cleanup_expired_challenges(session, MobileOtpChallenge, now=now)
    return challenge, otp_code


def begin_email_challenge(
    session: Session,
    *,
    purpose: str,
    email: str,
    user_id: int | None = None,
    registration_intent_id: int | None = None,
    session_id: int | None = None,
    ttl: timedelta = OTP_TTL,
    cooldown: timedelta = OTP_RESEND_COOLDOWN,
    max_attempts: int = OTP_MAX_ATTEMPTS,
) -> tuple[EmailOtpChallenge, str]:
    """Enforce cooldown, supersede prior PENDING email challenges, and persist DELIVERY_PENDING."""
    _check_purpose(purpose, user_id, session_id)
    now: datetime = session.scalar(select(UTC_NOW))
    pending = list(
        session.scalars(
            select(EmailOtpChallenge)
            .where(
                EmailOtpChallenge.purpose == purpose,
                EmailOtpChallenge.email == email,
                EmailOtpChallenge.status == "PENDING",
            )
            .order_by(EmailOtpChallenge.id.desc())
            .with_for_update()
        )
    )
    for existing in pending:
        if existing.expires_at > now and existing.resend_available_at > now:
            remaining = int((existing.resend_available_at - now).total_seconds()) + 1
            raise OtpCooldownError(
                "Please wait before requesting another verification code.",
                retry_after_seconds=remaining,
            )
        existing.status = "EXPIRED" if existing.expires_at <= now else "SUPERSEDED"

    otp_code = generate_otp_code()
    salt = secrets.token_hex(16)
    digest = compute_channel_otp_hmac(
        channel="EMAIL",
        purpose=purpose,
        target=email,
        salt=salt,
        otp_code=otp_code,
    )
    challenge = EmailOtpChallenge(
        purpose=purpose,
        email=email,
        user_id=user_id,
        registration_intent_id=registration_intent_id,
        session_id=session_id,
        otp_salt=salt,
        otp_hmac=digest,
        status="PENDING",
        attempts_used=0,
        max_attempts=max_attempts,
        expires_at=now + ttl,
        resend_available_at=now + cooldown,
    )
    session.add(challenge)
    session.flush()
    cleanup_expired_challenges(session, EmailOtpChallenge, now=now)
    return challenge, otp_code


def attempt_challenge_verification(
    session: Session,
    *,
    purpose: str,
    mobile_number: str,
    otp_code: str,
    registration_intent_id: int | None = None,
    user_id: int | None = None,
    session_id: int | None = None,
    consume: bool = True,
) -> tuple[bool, MobileOtpChallenge | None]:
    """Lock the latest PENDING challenge, verify HMAC, and either consume or increment attempts.

    ``consume=False`` leaves a matching code usable once more, for a step that only shows
    what the code is about to be spent on. Wrong codes still count against the limit.

    Must be called inside an active ``service_transaction(session)`` that ALWAYS commits
    so failed attempt counters and LOCKED/EXPIRED transitions are persisted.
    Returns ``(True, challenge)`` on match or ``(False, challenge_or_none)`` on failure.
    """
    if not mobile_otp_enabled():
        return False, None
    now: datetime = session.scalar(select(UTC_NOW))
    query = select(MobileOtpChallenge).where(
        MobileOtpChallenge.purpose == purpose,
        MobileOtpChallenge.mobile_number == mobile_number,
        MobileOtpChallenge.status == "PENDING",
    )
    if registration_intent_id is not None:
        query = query.where(MobileOtpChallenge.registration_intent_id == registration_intent_id)
    if purpose in SESSION_BOUND_PURPOSES:
        # Fail closed: without both, a session-bound code cannot be looked up at all.
        if user_id is None or session_id is None:
            return False, None
        query = query.where(
            MobileOtpChallenge.user_id == user_id, MobileOtpChallenge.session_id == session_id
        )

    challenge = session.scalar(
        query.order_by(MobileOtpChallenge.id.desc()).limit(1).with_for_update()
    )
    if challenge is None:
        return False, None

    if challenge.expires_at <= now:
        challenge.status = "EXPIRED"
        return False, challenge

    if challenge.attempts_used >= challenge.max_attempts:
        challenge.status = "LOCKED"
        return False, challenge

    if not verify_otp_hmac(
        purpose=purpose,
        mobile_number=mobile_number,
        salt=challenge.otp_salt,
        otp_code=otp_code,
        expected_hmac=challenge.otp_hmac,
    ):
        challenge.attempts_used += 1
        if challenge.attempts_used >= challenge.max_attempts:
            challenge.status = "LOCKED"
        return False, challenge

    if consume:
        challenge.status = "CONSUMED"
        challenge.consumed_at = now
    return True, challenge


def compute_channel_otp_hmac(
    *,
    channel: str,
    purpose: str,
    target: str,
    salt: str,
    otp_code: str,
) -> bytes:
    """Bind an OTP to its channel (``EMAIL``/``MOBILE``), purpose, target, and salt."""
    msg = f"{channel}:{purpose}:{target}:{salt}:{otp_code}".encode("utf-8")
    return hmac.new(_otp_secret_key(), msg, hashlib.sha256).digest()


def verify_channel_otp_hmac(
    *,
    channel: str,
    purpose: str,
    target: str,
    salt: str,
    otp_code: str,
    expected_hmac: bytes,
) -> bool:
    """Verify a presented numeric OTP for a specific channel in constant time."""
    if (
        not isinstance(otp_code, str)
        or len(otp_code) != OTP_LENGTH
        or not otp_code.isascii()
        or not otp_code.isdigit()
    ):
        return False
    candidate = compute_channel_otp_hmac(
        channel=channel,
        purpose=purpose,
        target=target,
        salt=salt,
        otp_code=otp_code,
    )
    return hmac.compare_digest(candidate, expected_hmac)


def create_and_deliver_email_challenge(
    session: Session,
    *,
    purpose: str,
    email: str,
    email_adapter: EmailDeliveryAdapter,
    user_id: int | None = None,
    registration_intent_id: int | None = None,
    ttl: timedelta = OTP_TTL,
    cooldown: timedelta = OTP_RESEND_COOLDOWN,
    max_attempts: int = OTP_MAX_ATTEMPTS,
) -> EmailOtpChallenge:
    """Enforce cooldown, supersede prior PENDING email challenges, store HMAC, and send."""
    if purpose not in ("REGISTRATION", "LOGIN"):
        raise InvalidInput("Invalid OTP purpose.")
    if not isinstance(email_adapter, EmailDeliveryAdapter):
        raise EmailDeliveryError("Email delivery provider is not configured.")

    now: datetime = session.scalar(select(UTC_NOW))

    pending = list(
        session.scalars(
            select(EmailOtpChallenge)
            .where(
                EmailOtpChallenge.purpose == purpose,
                EmailOtpChallenge.email == email,
                EmailOtpChallenge.status == "PENDING",
            )
            .order_by(EmailOtpChallenge.id.desc())
            .with_for_update()
        )
    )
    for existing in pending:
        if existing.expires_at > now and existing.resend_available_at > now:
            remaining = int((existing.resend_available_at - now).total_seconds()) + 1
            raise OtpCooldownError(
                "Please wait before requesting another verification code.",
                retry_after_seconds=remaining,
            )
        existing.status = "EXPIRED" if existing.expires_at <= now else "SUPERSEDED"

    otp_code = generate_otp_code()
    salt = secrets.token_hex(16)
    digest = compute_channel_otp_hmac(
        channel="EMAIL",
        purpose=purpose,
        target=email,
        salt=salt,
        otp_code=otp_code,
    )
    expires_at = now + ttl
    resend_available_at = now + cooldown

    challenge = EmailOtpChallenge(
        purpose=purpose,
        email=email,
        user_id=user_id,
        registration_intent_id=registration_intent_id,
        otp_salt=salt,
        otp_hmac=digest,
        status="PENDING",
        attempts_used=0,
        max_attempts=max_attempts,
        expires_at=expires_at,
        resend_available_at=resend_available_at,
    )
    session.add(challenge)
    session.flush()

    try:
        delivery = email_adapter.send_otp(
            email=email,
            otp_code=otp_code,
            purpose=purpose,
            expires_in_seconds=int(ttl.total_seconds()),
        )
    except Exception as exc:
        raise EmailDeliveryError(
            "Unable to deliver verification code at this time."
        ) from exc

    if delivery.status != "SENT":
        raise EmailDeliveryError(
            "Unable to deliver verification code at this time.",
            reason=delivery.status,
        )

    platform_event(
        session,
        None,
        "email_otp.issued",
        challenge,
        changes={
            "purpose": purpose,
            "provider": email_adapter.provider_name,
        },
    )
    return challenge


def attempt_email_challenge_verification(
    session: Session,
    *,
    purpose: str,
    email: str,
    otp_code: str,
    registration_intent_id: int | None = None,
    user_id: int | None = None,
    session_id: int | None = None,
) -> tuple[bool, EmailOtpChallenge | None]:
    """Lock the latest PENDING email challenge, verify HMAC, and consume or increment attempts."""
    now: datetime = session.scalar(select(UTC_NOW))
    query = select(EmailOtpChallenge).where(
        EmailOtpChallenge.purpose == purpose,
        EmailOtpChallenge.email == email,
        EmailOtpChallenge.status == "PENDING",
    )
    if registration_intent_id is not None:
        query = query.where(EmailOtpChallenge.registration_intent_id == registration_intent_id)
    if purpose in SESSION_BOUND_PURPOSES:
        # Fail closed: without both, a session-bound code cannot be looked up at all.
        if user_id is None or session_id is None:
            return False, None
        query = query.where(
            EmailOtpChallenge.user_id == user_id, EmailOtpChallenge.session_id == session_id
        )

    challenge = session.scalar(
        query.order_by(EmailOtpChallenge.id.desc()).limit(1).with_for_update()
    )
    if challenge is None:
        return False, None

    if challenge.expires_at <= now:
        challenge.status = "EXPIRED"
        return False, challenge

    if challenge.attempts_used >= challenge.max_attempts:
        challenge.status = "LOCKED"
        return False, challenge

    if not verify_channel_otp_hmac(
        channel="EMAIL",
        purpose=purpose,
        target=email,
        salt=challenge.otp_salt,
        otp_code=otp_code,
        expected_hmac=challenge.otp_hmac,
    ):
        challenge.attempts_used += 1
        if challenge.attempts_used >= challenge.max_attempts:
            challenge.status = "LOCKED"
        return False, challenge

    challenge.status = "CONSUMED"
    challenge.consumed_at = now
    return True, challenge
