"""Reusable UserAccount and User-Chosen Username foundation services (AUTH-001, AUTH-002).

Supports email-optional accounts and globally unique, case-insensitive,
user-chosen usernames while keeping global identity strictly separate from
Trust, School, Campus, Student, and Platform authorization.
"""

from __future__ import annotations

import secrets

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit.denials import record_auth_security_event
from app.audit.events import platform_event
from app.audit.models import DENIED, SUCCESS
from app.authn.config import mobile_otp_enabled
from app.authn.contracts import (
    EmailDeliveryAdapter,
    SmsDeliveryAdapter,
    VerifiedEmailIdentity,
    VerifiedMobileIdentity,
    VerifiedPasswordIdentity,
    build_verified_email_identity,
    build_verified_mobile_identity,
    build_verified_password_identity,
)
from app.authn.account_security import (
    REAUTH_WINDOW,
    SecurityNotice,
    end_sessions,
    has_fresh_reauth as _has_fresh_reauth,
    queue_notices,
    reauth_evidence_at,
    reauth_expires_at,
    has_independent_credential,
    require_fresh_reauth,
    require_live_session,
    supersede_contact_challenges,
    supersede_recovery_tokens,
    verified_destinations,
)
from app.authn.emails import mask_email_address, normalize_email_address
from app.authn.models import (
    AuthSession,
    ContactLinkChallenge,
    ExternalIdentity,
    EmailOtpChallenge,
    EmailRegistrationIntent,
    MobileOtpChallenge,
    MobileRegistrationIntent,
    PasswordCredential,
    PasswordRecoveryToken,
    UserInvitation,
)
from app.authn.otp import (
    OTP_MAX_ATTEMPTS,
    OTP_RESEND_COOLDOWN,
    OTP_TTL,
    EmailDeliveryError,
    OtpCooldownError,
    SmsDeliveryError,
    attempt_challenge_verification,
    attempt_email_challenge_verification,
    begin_email_challenge,
    begin_mobile_challenge,
    cleanup_expired_challenges,
    compute_channel_otp_hmac,
    compute_otp_hmac,
    create_and_deliver_challenge,
    create_and_deliver_email_challenge,
    generate_otp_code,
    verify_channel_otp_hmac,
)
from app.authn.passwords import (
    MAX_PASSWORD_LENGTH,
    dummy_password_hash,
    hash_password,
    needs_rehash,
    validate_password,
    verify_password,
)
from app.authn.phones import mask_mobile_number, normalize_mobile_number
from app.authn.tokens import generate_token, hash_token
from app.authz.access import lock_organization, not_suspended
from app.authz.models import OrganizationMembership, UserAccount
from app.authz.service import keeping_an_administrator
from app.authz.workspaces import revoke_session_workspace_contexts
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import (
    CodedConflict,
    AccessDenied,
    ConcurrentUpdate,
    Conflict,
    InvalidInput,
    LastAdministrator,
    NotFound,
)
from app.legal import acceptance as legal_acceptance
from app.organizations.models import ACTIVE, INACTIVE
from app.platform.admin import _active_owners
from app.platform.models import EmergencySuspension, PlatformOperator
from app.validation import email_value, text_value

REVOKED = "REVOKED"

_USERNAME_RE = re.compile(r"^[a-z0-9._]{3,32}$")
RESERVED_USERNAMES = frozenset(
    {
        "admin",
        "administrator",
        "api",
        "auth",
        "erp",
        "help",
        "helpdesk",
        "login",
        "logout",
        "me",
        "null",
        "owner",
        "parent",
        "platform",
        "register",
        "root",
        "school",
        "security",
        "signin",
        "signup",
        "staff",
        "student",
        "superadmin",
        "support",
        "system",
        "trust",
        "undefined",
    }
)


def normalize_username(value: object) -> str:
    """Validate and normalize a user-chosen username (never auto-generated)."""
    if not isinstance(value, str):
        raise InvalidInput("username must be a string.")
    normalized = value.strip().lower()
    if len(normalized) < 3 or len(normalized) > 32:
        raise InvalidInput("username must be between 3 and 32 characters.")
    if not _USERNAME_RE.fullmatch(normalized):
        raise InvalidInput(
            "username may contain only letters a-z, digits 0-9, periods, and underscores."
        )
    if normalized[0] in "._" or normalized[-1] in "._":
        raise InvalidInput("username cannot start or end with a period or underscore.")
    if ".." in normalized:
        raise InvalidInput("username cannot contain consecutive periods.")
    if normalized in RESERVED_USERNAMES:
        raise InvalidInput("This username is reserved.")
    return normalized


def _validate_user_id(user_id: object) -> int:
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id < 1:
        raise InvalidInput("user_id must be a positive integer.")
    return user_id


@authority_operation
def create_user_account(
    session: Session,
    *,
    login_email: str | None = None,
    email_verified: bool = False,
    username: str | None = None,
) -> UserAccount:
    """Create a global ``UserAccount`` with optional email/username and zero privileges.

    Never generates a username and never creates Trust memberships, roles,
    school access, or platform roles.
    """
    if not isinstance(email_verified, bool):
        raise InvalidInput("email_verified must be a boolean.")
    normalized_email: str | None = None
    if login_email is not None:
        normalized_email = email_value(login_email).lower()
    elif email_verified:
        raise InvalidInput("email_verified cannot be True without login_email.")

    normalized_username: str | None = None
    if username is not None:
        normalized_username = normalize_username(username)

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        if email_verified and normalized_email is not None:
            existing = session.scalar(
                select(UserAccount.id)
                .where(
                    UserAccount.email_verified_at.is_not(None),
                    func.lower(UserAccount.login_email) == normalized_email,
                )
                .limit(1)
            )
            if existing is not None:
                raise Conflict("A verified account with this email already exists.")
        if normalized_username is not None:
            taken = session.scalar(
                select(UserAccount.id)
                .where(UserAccount.username == normalized_username)
                .limit(1)
            )
            if taken is not None:
                raise Conflict("Username is already taken.")

        account = UserAccount(
            login_email=normalized_email,
            username=normalized_username,
            email_verified_at=now if email_verified else None,
            account_status=ACTIVE,
        )
        session.add(account)
        session.flush()
        platform_event(
            session,
            None,
            "user_account.created",
            account,
            changes={
                "has_email": account.login_email is not None,
                "email_verified": email_verified,
                "has_username": account.username is not None,
            },
        )
    return account


@authority_operation
def register_username_password_account(
    session: Session,
    *,
    first_name: str,
    last_name: str,
    username: str,
    password: str,
    legal_acceptances: object = None,
) -> UserAccount:
    """Register a new global ``UserAccount`` + ``PasswordCredential`` atomically.

    Requires no email or mobile number and grants zero Trust, School, Campus,
    Student, or Platform privileges. ``legal_acceptances`` are validated (and, when
    enforced, required) and recorded with the account in one transaction.
    """
    clean_first = text_value(first_name, "first_name", 100)
    clean_last = text_value(last_name, "last_name", 100)
    normalized_username = normalize_username(username)
    validate_password(
        password,
        username=normalized_username,
        first_name=clean_first,
        last_name=clean_last,
    )
    pw_hash = hash_password(password)

    with service_transaction(session):
        legal_pairs = legal_acceptance.check_for_registration(session, legal_acceptances)
        taken = session.scalar(
            select(UserAccount.id)
            .where(UserAccount.username == normalized_username)
            .limit(1)
        )
        if taken is not None:
            raise Conflict("Username is already taken.")

        now = session.scalar(select(UTC_NOW))
        account = UserAccount(
            first_name=clean_first,
            last_name=clean_last,
            username=normalized_username,
            login_email=None,
            email_verified_at=None,
            account_status=ACTIVE,
        )
        session.add(account)
        session.flush()

        credential = PasswordCredential(
            user_id=account.id,
            password_hash=pw_hash,
            algorithm="argon2id",
            password_updated_at=now,
        )
        session.add(credential)
        session.flush()

        platform_event(
            session,
            None,
            "user_account.registered_username",
            account,
            changes={
                "has_username": True,
                "has_email": False,
                "credential_type": "password",
            },
        )
        legal_acceptance.record(session, account.id, legal_pairs, context="REGISTRATION")
    return account


@authority_operation
def assign_username(
    session: Session,
    *,
    user_id: int,
    username: str,
    expected_row_version: int,
) -> UserAccount:
    """Assign an initial, permanent, normalized username to an eligible account."""
    uid = _validate_user_id(user_id)
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    normalized = normalize_username(username)

    with service_transaction(session):
        account = session.scalar(
            select(UserAccount)
            .where(UserAccount.id == uid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if account is None:
            raise NotFound("User account not found.")
        if account.row_version != expected_row_version:
            raise ConcurrentUpdate("The record was changed by someone else.")
        if account.account_status != ACTIVE:
            raise Conflict("Inactive accounts cannot be assigned a username.")
        suspended = (
            session.scalar(
                select(EmergencySuspension.id)
                .where(
                    EmergencySuspension.user_id == uid,
                    EmergencySuspension.status == ACTIVE,
                )
                .limit(1)
            )
            is not None
        )
        if suspended:
            raise AccessDenied("Suspended accounts cannot be assigned a username.")
        if account.username is not None:
            raise Conflict("Username is already assigned and cannot be changed.")

        taken = session.scalar(
            select(UserAccount.id)
            .where(UserAccount.username == normalized)
            .limit(1)
        )
        if taken is not None:
            raise Conflict("Username is already taken.")

        account.username = normalized
        platform_event(
            session,
            None,
            "user_account.username_assigned",
            account,
            changes={"username_assigned": True},
        )
    return account


def lookup_account_by_username(session: Session, username: str) -> UserAccount | None:
    """Look up an eligible (ACTIVE, non-suspended) account by normalized username."""
    normalized = normalize_username(username)
    return session.scalar(
        select(UserAccount).where(
            UserAccount.username == normalized,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
    )


def check_username_availability(session: Session, username: object) -> dict[str, Any]:
    """Validate, normalize, and check read-only availability of a proposed username."""
    normalized = normalize_username(username)
    taken = (
        session.scalar(
            select(UserAccount.id)
            .where(UserAccount.username == normalized)
            .limit(1)
        )
        is not None
    )
    return {
        "username": normalized,
        "available": not taken,
        "reason": "UNAVAILABLE" if taken else None,
    }


def get_user_account(session: Session, user_id: int) -> UserAccount:
    """Retrieve a ``UserAccount`` by internal ID or raise ``NotFound``."""
    uid = _validate_user_id(user_id)
    account = session.get(UserAccount, uid)
    if account is None:
        raise NotFound("User account not found.")
    return account


def get_account_status_summary(session: Session, user_id: int) -> dict[str, Any]:
    """Read safe account lifecycle and eligibility status without exposing secrets."""
    account = get_user_account(session, user_id)
    is_suspended = (
        session.scalar(
            select(EmergencySuspension.id)
            .where(
                EmergencySuspension.user_id == account.id,
                EmergencySuspension.status == ACTIVE,
            )
            .limit(1)
        )
        is not None
    )
    is_operator = (
        session.scalar(
            select(PlatformOperator.id)
            .where(PlatformOperator.user_id == account.id)
            .limit(1)
        )
        is not None
    )
    return {
        "user_id": account.id,
        "account_status": account.account_status,
        "has_email": account.login_email is not None,
        "has_verified_email": account.email_verified_at is not None,
        "has_username": account.username is not None,
        "has_mobile": account.mobile_number is not None,
        "has_verified_mobile": account.mobile_verified_at is not None,
        "is_suspended": is_suspended,
        "is_eligible": account.account_status == ACTIVE and not is_suspended,
        "is_platform_operator": is_operator,
        "row_version": account.row_version,
    }


@authority_operation
def set_user_account_status(
    session: Session,
    *,
    user_id: int,
    status: str,
    expected_row_version: int,
    reason: str,
) -> UserAccount:
    """Transition ``UserAccount.account_status`` with concurrency and last-admin safeguards."""
    uid = _validate_user_id(user_id)
    if status not in (ACTIVE, INACTIVE):
        raise InvalidInput("status must be ACTIVE or INACTIVE.")
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    clean_reason = text_value(reason, "reason", 240)

    with service_transaction(session):
        account = session.scalar(
            select(UserAccount)
            .where(UserAccount.id == uid)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if account is None:
            raise NotFound("User account not found.")
        if account.row_version != expected_row_version:
            raise ConcurrentUpdate("The record was changed by someone else.")
        if account.account_status == status:
            raise Conflict(f"User account is already {status.lower()}.")

        previous_status = account.account_status
        org_ids = sorted(
            set(
                session.scalars(
                    select(OrganizationMembership.organization_id).where(
                        OrganizationMembership.user_id == uid,
                        OrganizationMembership.membership_status == ACTIVE,
                    )
                )
            )
        )
        for org_id in org_ids:
            lock_organization(session, org_id, exclusive=True)

        if status == INACTIVE:
            with keeping_an_administrator(session, org_ids):
                account.account_status = INACTIVE
                session.flush()
                is_op = (
                    session.scalar(
                        select(PlatformOperator.id)
                        .where(PlatformOperator.user_id == uid, PlatformOperator.status == ACTIVE)
                        .limit(1)
                    )
                    is not None
                )
                if is_op and not _active_owners(session):
                    raise LastAdministrator("The platform would be left without an owner.")
            now = session.scalar(select(UTC_NOW))
            active_sessions = list(
                session.scalars(
                    select(AuthSession)
                    .where(AuthSession.user_id == uid, AuthSession.status == ACTIVE)
                    .with_for_update()
                )
            )
            for item in active_sessions:
                item.status = REVOKED
                item.revoked_at = now
                item.revocation_reason = "ACCOUNT_DEACTIVATED"
        else:
            account.account_status = ACTIVE

        platform_event(
            session,
            None,
            "user_account.status_changed",
            account,
            changes={
                "account_status": {"from": previous_status, "to": status},
                "reason": clean_reason,
            },
        )
    return account


class _NativePasswordVerifier:
    """Trusted internal verifier authorized to seal ``VerifiedPasswordIdentity``."""

    @property
    def method(self) -> str:
        return "password"


_NATIVE_PASSWORD_VERIFIER = _NativePasswordVerifier()


PASSWORD_IDENTIFIER_TYPES = ("username", "email", "mobile")


def normalize_password_identifier(identifier_type: object, identifier: object) -> str:
    """Normalize a password sign-in identifier for its explicitly declared type.

    The caller states the type; nothing is inferred from the value, so an all-digit
    string is a username or a mobile number only as the person chose (AUTH-CLOSURE-001).
    Raises ``InvalidInput`` for an unknown type or a value invalid for that type.
    """
    if identifier_type == "username":
        return normalize_username(identifier)
    if identifier_type == "email":
        return normalize_email_address(identifier)
    if identifier_type == "mobile":
        return normalize_mobile_number(identifier)
    raise InvalidInput("identifier_type must be one of username, email or mobile.")


def _password_lookup_column(identifier_type: str):
    # Email and mobile match only the persisted *verified* representation, which is NULL
    # until the contact is verified: an unverified contact can never authenticate.
    return {
        "username": UserAccount.username,
        "email": UserAccount.verified_email,
        "mobile": UserAccount.verified_mobile,
    }[identifier_type]


def password_login_limiter_keys(identifier_type: str, normalized: str) -> str:
    """Rate-limit key for one typed identifier (usernames keep the legacy bare key)."""
    return normalized if identifier_type == "username" else f"{identifier_type}:{normalized}"


def password_login_account_keys(
    session: Session, *, identifier_type: str, normalized: str
) -> tuple[str, ...]:
    """Every password-identifier rate-limit key belonging to the account behind ``normalized``.

    Used to charge a failed attempt against all of the account's sign-in identifiers, so
    switching between username, email and mobile does not multiply the guessing budget.
    Returns only the typed key when no account matches.
    """
    typed = password_login_limiter_keys(identifier_type, normalized)
    with service_transaction(session):
        row = session.execute(
            select(UserAccount.username, UserAccount.verified_email, UserAccount.verified_mobile)
            .where(_password_lookup_column(identifier_type) == normalized)
        ).one_or_none()
    if row is None:
        return (typed,)
    keys = {typed}
    username, verified_email, verified_mobile = row
    if username:
        keys.add(password_login_limiter_keys("username", username))
    if verified_email:
        keys.add(password_login_limiter_keys("email", verified_email))
    if verified_mobile:
        keys.add(password_login_limiter_keys("mobile", verified_mobile))
    return tuple(sorted(keys))


@authority_operation
def authenticate_username_password(
    session: Session,
    *,
    username: str,
    password: str,
) -> VerifiedPasswordIdentity:
    """Verify username and Argon2id password (legacy entry point; see ``authenticate_password``)."""
    return authenticate_password(
        session, identifier_type="username", identifier=username, password=password
    )


@authority_operation
def authenticate_password(
    session: Session,
    *,
    identifier_type: str,
    identifier: str,
    password: str,
) -> VerifiedPasswordIdentity:
    """Verify a username, verified email or verified mobile plus Argon2id password.

    Never discloses account existence or state: performs a calibrated Argon2id
    verification even when the identifier is unknown, unverified, lacks a password
    credential, or belongs to an inactive/suspended account. Upgrades stale Argon2id
    hashes in place when ``needs_rehash`` returns True.
    """
    if not isinstance(password, str) or not password or len(password) > MAX_PASSWORD_LENGTH:
        verify_password(dummy_password_hash(), "invalid-password-timing-pad")
        raise AccessDenied("Invalid username or password.", reason="INVALID_CREDENTIALS")

    try:
        normalized = normalize_password_identifier(identifier_type, identifier)
    except InvalidInput:
        verify_password(dummy_password_hash(), password)
        raise AccessDenied("Invalid username or password.", reason="INVALID_CREDENTIALS") from None

    with service_transaction(session):
        row = session.execute(
            select(UserAccount, PasswordCredential)
            .outerjoin(PasswordCredential, PasswordCredential.user_id == UserAccount.id)
            .where(_password_lookup_column(identifier_type) == normalized)
        ).one_or_none()

        account: UserAccount | None = row[0] if row is not None else None
        credential: PasswordCredential | None = row[1] if row is not None else None

        is_suspended = False
        has_crossover = False
        if account is not None:
            is_suspended = (
                session.scalar(
                    select(EmergencySuspension.id)
                    .where(
                        EmergencySuspension.user_id == account.id,
                        EmergencySuspension.status == ACTIVE,
                    )
                    .limit(1)
                )
                is not None
            )
            is_operator = (
                session.scalar(
                    select(PlatformOperator.id)
                    .where(PlatformOperator.user_id == account.id)
                    .limit(1)
                )
                is not None
            )
            if is_operator:
                has_crossover = (
                    session.scalar(
                        select(OrganizationMembership.id)
                        .where(OrganizationMembership.user_id == account.id)
                        .limit(1)
                    )
                    is not None
                )
        now = session.scalar(select(UTC_NOW))

    target_hash = (
        credential.password_hash
        if credential is not None and credential.algorithm == "argon2id"
        else dummy_password_hash()
    )
    matched = verify_password(target_hash, password)

    eligible = (
        account is not None
        and credential is not None
        and credential.algorithm == "argon2id"
        and account.account_status == ACTIVE
        and not is_suspended
        and not has_crossover
    )
    if not matched or not eligible:
        raise AccessDenied("Invalid username or password.", reason="INVALID_CREDENTIALS")

    assert account is not None and credential is not None

    proof_marker = credential.password_hash
    if needs_rehash(credential.password_hash):
        expected_version = credential.row_version
        new_hash = hash_password(password)
        try:
            with service_transaction(session):
                locked = session.scalar(
                    select(PasswordCredential)
                    .where(PasswordCredential.id == credential.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if locked is not None and locked.row_version == expected_version:
                    locked.password_hash = new_hash
                    locked.algorithm = "argon2id"
                    locked.password_updated_at = now
                    proof_marker = new_hash
                    platform_event(
                        session,
                        None,
                        "password_credential.rehashed",
                        locked,
                        changes={"user_id": account.id, "algorithm": "argon2id"},
                    )
        except Exception:
            # Never fail a valid login or leave a corrupted credential on rehash error.
            pass

    return build_verified_password_identity(
        _NATIVE_PASSWORD_VERIFIER,
        user_id=account.id,
        auth_time=now,
        proof_marker=proof_marker,
    )


MOBILE_REGISTRATION_TTL = timedelta(minutes=15)


@authority_operation
def begin_mobile_registration(
    session: Session,
    *,
    first_name: str,
    last_name: str,
    mobile_number: str,
    legal_acceptances: object = None,
) -> dict[str, Any]:
    """Create an expiring pending mobile registration intent without creating a UserAccount.

    Legal notices are checked here, before the mobile number is stored, and kept on the
    intent until the account exists.

    Never creates an authenticated session, never grants permissions, and never
    discloses whether ``mobile_number`` is already verified on an existing account.
    """
    clean_first = text_value(first_name, "first_name", 100)
    clean_last = text_value(last_name, "last_name", 100)
    normalized_mobile = normalize_mobile_number(mobile_number)
    plaintext_token, token_digest = generate_token()

    with service_transaction(session):
        legal_pairs = legal_acceptance.check_for_registration(session, legal_acceptances)
        now = session.scalar(select(UTC_NOW))
        expires_at = now + MOBILE_REGISTRATION_TTL

        existing = session.scalar(
            select(UserAccount)
            .where(UserAccount.verified_mobile == normalized_mobile)
            .limit(1)
        )
        if existing is not None:
            platform_event(
                session,
                None,
                "mobile_registration.existing_mobile_suppressed",
                existing,
                changes={"has_mobile": True},
            )

        prior_intents = list(
            session.scalars(
                select(MobileRegistrationIntent)
                .where(
                    MobileRegistrationIntent.mobile_number == normalized_mobile,
                    MobileRegistrationIntent.status == "PENDING_OTP",
                )
                .with_for_update()
            )
        )
        for prior in prior_intents:
            prior.status = "CANCELLED"

        intent = MobileRegistrationIntent(
            intent_token_hash=token_digest,
            first_name=clean_first,
            last_name=clean_last,
            mobile_number=normalized_mobile,
            status="PENDING_OTP",
            expires_at=expires_at,
            legal_acceptance_json=legal_acceptance.for_intent(legal_pairs),
        )
        session.add(intent)
        session.flush()
        platform_event(
            session,
            None,
            "mobile_registration.intent_created",
            intent,
            changes={"has_mobile": True, "status": "PENDING_OTP"},
        )

    return {
        "registration_status": "PENDING_OTP",
        "next_step": "OTP_VERIFICATION_REQUIRED",
        "otp_available": False,
        "masked_mobile": mask_mobile_number(normalized_mobile),
        "expires_at": expires_at,
        "intent_token": plaintext_token,
    }


@authority_operation
def issue_mobile_registration_otp(
    session: Session,
    *,
    intent_token: str,
    sms_adapter: SmsDeliveryAdapter,
) -> tuple[dict[str, Any], PendingOtpDelivery | None]:
    """Issue or resend a registration OTP for a valid pending ``MobileRegistrationIntent``."""
    if not isinstance(sms_adapter, SmsDeliveryAdapter):
        raise SmsDeliveryError("SMS delivery provider is not configured.")
    if not isinstance(intent_token, str) or not intent_token.strip():
        raise InvalidInput("intent_token is required.")
    token_digest = hash_token(intent_token.strip())

    challenge_id: int | None = None
    otp_code: str | None = None
    masked_mobile: str | None = None
    expires_at = None
    resend_available_at = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        intent = session.scalar(
            select(MobileRegistrationIntent)
            .where(MobileRegistrationIntent.intent_token_hash == token_digest)
            .with_for_update()
        )
        if intent is None:
            return {
                "status": "OTP_SENT",
                "masked_mobile": None,
                "expires_at": now + OTP_TTL,
                "resend_available_at": now + OTP_RESEND_COOLDOWN,
            }, None
        if intent.status != "PENDING_OTP" or intent.expires_at <= now:
            raise AccessDenied(
                "Registration intent is invalid or expired.",
                reason="INVALID_REGISTRATION_INTENT",
            )
        # A contact already verified elsewhere takes the same path (challenge, cooldown,
        # response); its code is never delivered, so it cannot create a second account.
        deliverable = (
            session.scalar(
                select(UserAccount.id)
                .where(UserAccount.verified_mobile == intent.mobile_number)
                .limit(1)
            )
            is None
        )
        challenge, otp_code = begin_mobile_challenge(
            session,
            purpose="REGISTRATION",
            mobile_number=intent.mobile_number,
            registration_intent_id=intent.id,
        )
        challenge_id = challenge.id
        target_mobile = intent.mobile_number
        masked_mobile = mask_mobile_number(target_mobile)
        expires_at = challenge.expires_at
        resend_available_at = challenge.resend_available_at
        if deliverable:
            intent.otp_challenge_id = challenge.id

    assert challenge_id is not None and otp_code is not None
    # M-1: the provider is called after the response, so eligibility does not show in timing.
    pending = None
    if deliverable:
        pending = PendingOtpDelivery(
            channel="SMS",
            challenge_id=challenge_id,
            account_id=None,
            target=target_mobile,
            otp_code=otp_code,
            purpose="REGISTRATION",
        )

    return {
        "status": "OTP_SENT",
        "masked_mobile": masked_mobile,
        "expires_at": expires_at,
        "resend_available_at": resend_available_at,
    }, pending


@authority_operation
def complete_mobile_registration(
    session: Session,
    *,
    intent_token: str,
    otp_code: str,
) -> UserAccount:
    """Verify the registration OTP and atomically create the verified ``UserAccount``."""
    if not isinstance(intent_token, str) or not intent_token.strip():
        raise AccessDenied("Invalid or expired verification code.", reason="INVALID_OTP")
    if not isinstance(otp_code, str) or not otp_code.strip():
        raise AccessDenied("Invalid or expired verification code.", reason="INVALID_OTP")
    token_digest = hash_token(intent_token.strip())

    created_account: UserAccount | None = None
    failure_reason: str | None = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        intent = session.scalar(
            select(MobileRegistrationIntent)
            .where(MobileRegistrationIntent.intent_token_hash == token_digest)
            .with_for_update()
        )
        if intent is None or intent.status != "PENDING_OTP" or intent.expires_at <= now:
            if intent is not None and intent.status == "PENDING_OTP" and intent.expires_at <= now:
                intent.status = "EXPIRED"
            failure_reason = "INVALID_OTP"
        else:
            matched, _challenge = attempt_challenge_verification(
                session,
                purpose="REGISTRATION",
                mobile_number=intent.mobile_number,
                otp_code=otp_code.strip(),
                registration_intent_id=intent.id,
            )
            if not matched:
                failure_reason = "INVALID_OTP"
            else:
                existing = session.scalar(
                    select(UserAccount.id)
                    .where(UserAccount.verified_mobile == intent.mobile_number)
                    .limit(1)
                )
                if existing is not None:
                    intent.status = "CANCELLED"
                    failure_reason = "INVALID_OTP"
                else:
                    created_account = UserAccount(
                        first_name=intent.first_name,
                        last_name=intent.last_name,
                        mobile_number=intent.mobile_number,
                        mobile_verified_at=now,
                        login_email=None,
                        email_verified_at=None,
                        username=None,
                        account_status=ACTIVE,
                    )
                    session.add(created_account)
                    session.flush()
                    intent.status = "COMPLETED"
                    intent.completed_at = now
                    intent.completed_user_id = created_account.id
                    platform_event(
                        session,
                        None,
                        "user_account.registered_mobile",
                        created_account,
                        changes={"has_mobile": True, "mobile_verified": True},
                    )
                    legal_acceptance.record(
                        session,
                        created_account.id,
                        legal_acceptance.from_intent(intent.legal_acceptance_json),
                        context="REGISTRATION",
                    )

    if failure_reason is not None or created_account is None:
        raise AccessDenied(
            "Invalid or expired verification code.",
            reason=failure_reason or "INVALID_OTP",
        )
    return created_account


class _MobileOtpVerifier:
    """Trusted internal verifier authorized to seal ``VerifiedMobileIdentity``."""

    @property
    def method(self) -> str:
        return "mobile_otp"


_MOBILE_OTP_VERIFIER = _MobileOtpVerifier()


@dataclass(frozen=True, slots=True)
class PendingOtpDelivery:
    """A committed challenge whose code still has to be handed to a delivery provider."""

    channel: str  # "SMS" | "EMAIL"
    challenge_id: int
    account_id: int | None  # None while registering: there is no account yet
    target: str
    otp_code: str = field(repr=False)
    purpose: str = "LOGIN"


_LOGIN_OTP_REQUESTED = "OTP_REQUESTED"


def _burn_otp_work(purpose: str, target: str) -> None:
    """Spend the same CPU an eligible request spends on code generation and keyed hashing.

    Keeps unknown/ineligible requests from being trivially faster. It is not a timing
    guarantee: durable asynchronous delivery (production dependency) is what removes the
    provider round-trip from the request path; here delivery runs after the response.
    """
    code = generate_otp_code()
    compute_otp_hmac(purpose=purpose, mobile_number=target, salt="0" * 32, otp_code=code)


@authority_operation
def issue_mobile_login_otp(
    session: Session,
    *,
    mobile_number: str,
) -> tuple[dict[str, Any], PendingOtpDelivery | None]:
    """Create a login challenge for an eligible verified mobile account.

    Returns the privacy-neutral public response and, only for an eligible account that is
    not inside the resend cooldown, the pending delivery to run *after* the response.
    Unknown, suspended, inactive, crossover and cooldown cases are indistinguishable.
    """
    normalized_mobile = normalize_mobile_number(mobile_number)
    pending: PendingOtpDelivery | None = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        expires_at = now + OTP_TTL
        resend_available_at = now + OTP_RESEND_COOLDOWN
        account = session.scalar(
            select(UserAccount)
            .where(
                UserAccount.verified_mobile == normalized_mobile,
                UserAccount.account_status == ACTIVE,
                not_suspended(UserAccount.id),
            )
            .with_for_update()
        )
        eligible = account is not None and not _is_operator_with_membership(session, account.id)

        if eligible and account is not None:
            try:
                challenge, otp_code = begin_mobile_challenge(
                    session,
                    purpose="LOGIN",
                    mobile_number=normalized_mobile,
                    user_id=account.id,
                )
                expires_at = challenge.expires_at
                resend_available_at = challenge.resend_available_at
                pending = PendingOtpDelivery(
                    channel="SMS",
                    challenge_id=challenge.id,
                    account_id=account.id,
                    target=normalized_mobile,
                    otp_code=otp_code,
                )
            except OtpCooldownError:
                platform_event(
                    session,
                    None,
                    "mobile_otp.cooldown_suppressed",
                    account,
                    changes={"purpose": "LOGIN", "user_id": account.id},
                )
        else:
            _burn_otp_work("LOGIN", normalized_mobile)

    return (
        {
            "status": _LOGIN_OTP_REQUESTED,
            "masked_mobile": mask_mobile_number(normalized_mobile),
            "expires_at": expires_at,
            "resend_available_at": resend_available_at,
        },
        pending,
    )


def _is_operator_with_membership(session: Session, user_id: int) -> bool:
    """Platform operators may not also hold tenant memberships; such accounts cannot log in."""
    is_op = (
        session.scalar(
            select(PlatformOperator.id).where(PlatformOperator.user_id == user_id).limit(1)
        )
        is not None
    )
    if not is_op:
        return False
    return (
        session.scalar(
            select(OrganizationMembership.id)
            .where(OrganizationMembership.user_id == user_id)
            .limit(1)
        )
        is not None
    )


@authority_operation
def dispatch_login_otp_delivery(
    session: Session,
    *,
    pending: PendingOtpDelivery,
    sms_adapter: SmsDeliveryAdapter | None = None,
    email_adapter: EmailDeliveryAdapter | None = None,
) -> bool:
    """Hand a committed login OTP to the provider and record the real outcome internally.

    Never raises to the caller: the public response was already sent. A provider failure
    expires the challenge (so a code that was never delivered cannot be guessed) and writes
    a ``*_otp.delivery_failed`` audit event; a success writes ``*_otp.issued``.
    """
    prefix = "mobile_otp" if pending.channel == "SMS" else "email_otp"
    model = MobileOtpChallenge if pending.channel == "SMS" else EmailOtpChallenge
    # AUTH-022: a code superseded since it was queued (contact changed) is never sent.
    with service_transaction(session):
        status = session.scalar(select(model.status).where(model.id == pending.challenge_id))
    if status != "PENDING":
        return False

    delivered = False
    failure_reason = "EXCEPTION"
    provider = "unknown"
    try:
        if pending.channel == "SMS":
            assert isinstance(sms_adapter, SmsDeliveryAdapter)
            provider = sms_adapter.provider_name
            res = sms_adapter.send_otp(
                mobile_number=pending.target,
                otp_code=pending.otp_code,
                purpose=pending.purpose,
                expires_in_seconds=int(OTP_TTL.total_seconds()),
            )
        else:
            assert isinstance(email_adapter, EmailDeliveryAdapter)
            provider = email_adapter.provider_name
            res = email_adapter.send_otp(
                email=pending.target,
                otp_code=pending.otp_code,
                purpose=pending.purpose,
                expires_in_seconds=int(OTP_TTL.total_seconds()),
            )
        delivered = res.status == "SENT"
        failure_reason = res.status
    except Exception:
        delivered = False

    with service_transaction(session):
        ch = session.get(model, pending.challenge_id)
        if delivered and ch is not None:
            platform_event(
                session,
                None,
                f"{prefix}.issued",
                ch,
                changes={"purpose": pending.purpose, "provider": provider},
            )
        else:
            if ch is not None and ch.status == "PENDING":
                ch.status = "EXPIRED"
            subject = (
                ch if pending.account_id is None else session.get(UserAccount, pending.account_id)
            )
            if subject is not None:
                platform_event(
                    session,
                    None,
                    f"{prefix}.delivery_failed",
                    subject,
                    changes={"purpose": pending.purpose, "reason": failure_reason},
                )
    return delivered


@authority_operation
def authenticate_mobile_otp(
    session: Session,
    *,
    mobile_number: str,
    otp_code: str,
) -> VerifiedMobileIdentity:
    """Verify a login OTP for a verified, active, non-suspended account."""
    try:
        normalized_mobile = normalize_mobile_number(mobile_number)
    except InvalidInput:
        raise AccessDenied(
            "Invalid mobile number or verification code.",
            reason="INVALID_CREDENTIALS",
        ) from None

    if not isinstance(otp_code, str) or not otp_code.strip():
        raise AccessDenied(
            "Invalid mobile number or verification code.",
            reason="INVALID_CREDENTIALS",
        )

    verified_user_id: int | None = None
    verified_at = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        matched, challenge = attempt_challenge_verification(
            session,
            purpose="LOGIN",
            mobile_number=normalized_mobile,
            otp_code=otp_code.strip(),
        )
        if matched and challenge is not None and challenge.user_id is not None:
            account = session.scalar(
                select(UserAccount).where(
                    UserAccount.id == challenge.user_id,
                    UserAccount.verified_mobile == normalized_mobile,
                    UserAccount.account_status == ACTIVE,
                    not_suspended(UserAccount.id),
                )
            )
            if account is not None:
                is_op = (
                    session.scalar(
                        select(PlatformOperator.id)
                        .where(PlatformOperator.user_id == account.id)
                        .limit(1)
                    )
                    is not None
                )
                has_mem = (
                    is_op
                    and session.scalar(
                        select(OrganizationMembership.id)
                        .where(OrganizationMembership.user_id == account.id)
                        .limit(1)
                    )
                    is not None
                )
                if not has_mem:
                    verified_user_id = account.id
                    verified_at = now

    if verified_user_id is None or verified_at is None:
        raise AccessDenied(
            "Invalid mobile number or verification code.",
            reason="INVALID_CREDENTIALS",
        )

    return build_verified_mobile_identity(
        _MOBILE_OTP_VERIFIER,
        user_id=verified_user_id,
        auth_time=verified_at,
        proof_marker=normalized_mobile,
    )


EMAIL_REGISTRATION_TTL = timedelta(minutes=15)


@authority_operation
def begin_email_registration(
    session: Session,
    *,
    first_name: str,
    last_name: str,
    email: str,
    legal_acceptances: object = None,
) -> dict[str, Any]:
    """Create an expiring pending email registration intent without creating a UserAccount.

    Legal notices are checked here, before the email address is stored, and kept on the
    intent until the account exists.

    Never creates an authenticated session, never grants permissions, and never
    discloses whether ``email`` is already verified on an existing account.
    """
    clean_first = text_value(first_name, "first_name", 100)
    clean_last = text_value(last_name, "last_name", 100)
    normalized_email = normalize_email_address(email)
    plaintext_token, token_digest = generate_token()

    with service_transaction(session):
        legal_pairs = legal_acceptance.check_for_registration(session, legal_acceptances)
        now = session.scalar(select(UTC_NOW))
        expires_at = now + EMAIL_REGISTRATION_TTL

        existing = session.scalar(
            select(UserAccount)
            .where(UserAccount.verified_email == normalized_email)
            .limit(1)
        )
        if existing is not None:
            platform_event(
                session,
                None,
                "email_registration.existing_email_suppressed",
                existing,
                changes={"has_email": True},
            )

        prior_intents = list(
            session.scalars(
                select(EmailRegistrationIntent)
                .where(
                    EmailRegistrationIntent.email == normalized_email,
                    EmailRegistrationIntent.status == "PENDING_OTP",
                )
                .with_for_update()
            )
        )
        for prior in prior_intents:
            prior.status = "CANCELLED"

        intent = EmailRegistrationIntent(
            intent_token_hash=token_digest,
            first_name=clean_first,
            last_name=clean_last,
            email=normalized_email,
            status="PENDING_OTP",
            expires_at=expires_at,
            legal_acceptance_json=legal_acceptance.for_intent(legal_pairs),
        )
        session.add(intent)
        session.flush()
        platform_event(
            session,
            None,
            "email_registration.intent_created",
            intent,
            changes={"has_email": True, "status": "PENDING_OTP"},
        )

    return {
        "registration_status": "PENDING_OTP",
        "next_step": "OTP_VERIFICATION_REQUIRED",
        "otp_available": False,
        "masked_email": mask_email_address(normalized_email),
        "expires_at": expires_at,
        "intent_token": plaintext_token,
    }


@authority_operation
def issue_email_registration_otp(
    session: Session,
    *,
    intent_token: str,
    email_adapter: EmailDeliveryAdapter,
) -> tuple[dict[str, Any], PendingOtpDelivery | None]:
    """Issue or resend a registration OTP for a valid pending ``EmailRegistrationIntent``."""
    if not isinstance(email_adapter, EmailDeliveryAdapter):
        raise EmailDeliveryError("Email delivery provider is not configured.")
    if not isinstance(intent_token, str) or not intent_token.strip():
        raise InvalidInput("intent_token is required.")
    token_digest = hash_token(intent_token.strip())

    challenge_id: int | None = None
    otp_code: str | None = None
    masked_email: str | None = None
    expires_at = None
    resend_available_at = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        intent = session.scalar(
            select(EmailRegistrationIntent)
            .where(EmailRegistrationIntent.intent_token_hash == token_digest)
            .with_for_update()
        )
        if intent is None:
            return {
                "status": "OTP_SENT",
                "masked_email": None,
                "expires_at": now + OTP_TTL,
                "resend_available_at": now + OTP_RESEND_COOLDOWN,
            }, None
        if intent.status != "PENDING_OTP" or intent.expires_at <= now:
            raise AccessDenied(
                "Registration intent is invalid or expired.",
                reason="INVALID_REGISTRATION_INTENT",
            )
        # A contact already verified elsewhere takes the same path (challenge, cooldown,
        # response); its code is never delivered, so it cannot create a second account.
        deliverable = (
            session.scalar(
                select(UserAccount.id)
                .where(UserAccount.verified_email == intent.email)
                .limit(1)
            )
            is None
        )
        challenge, otp_code = begin_email_challenge(
            session,
            purpose="REGISTRATION",
            email=intent.email,
            registration_intent_id=intent.id,
        )
        challenge_id = challenge.id
        target_email = intent.email
        masked_email = mask_email_address(target_email)
        expires_at = challenge.expires_at
        resend_available_at = challenge.resend_available_at
        if deliverable:
            intent.otp_challenge_id = challenge.id

    assert challenge_id is not None and otp_code is not None
    # M-1: the provider is called after the response, so eligibility does not show in timing.
    pending = None
    if deliverable:
        pending = PendingOtpDelivery(
            channel="EMAIL",
            challenge_id=challenge_id,
            account_id=None,
            target=target_email,
            otp_code=otp_code,
            purpose="REGISTRATION",
        )

    return {
        "status": "OTP_SENT",
        "masked_email": masked_email,
        "expires_at": expires_at,
        "resend_available_at": resend_available_at,
    }, pending


@authority_operation
def complete_email_registration(
    session: Session,
    *,
    intent_token: str,
    otp_code: str,
) -> UserAccount:
    """Verify the registration OTP and atomically create the verified ``UserAccount``."""
    if not isinstance(intent_token, str) or not intent_token.strip():
        raise AccessDenied("Invalid or expired verification code.", reason="INVALID_OTP")
    if not isinstance(otp_code, str) or not otp_code.strip():
        raise AccessDenied("Invalid or expired verification code.", reason="INVALID_OTP")
    token_digest = hash_token(intent_token.strip())

    created_account: UserAccount | None = None
    failure_reason: str | None = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        intent = session.scalar(
            select(EmailRegistrationIntent)
            .where(EmailRegistrationIntent.intent_token_hash == token_digest)
            .with_for_update()
        )
        if intent is None or intent.status != "PENDING_OTP" or intent.expires_at <= now:
            if intent is not None and intent.status == "PENDING_OTP" and intent.expires_at <= now:
                intent.status = "EXPIRED"
            failure_reason = "INVALID_OTP"
        else:
            matched, _challenge = attempt_email_challenge_verification(
                session,
                purpose="REGISTRATION",
                email=intent.email,
                otp_code=otp_code.strip(),
                registration_intent_id=intent.id,
            )
            if not matched:
                failure_reason = "INVALID_OTP"
            else:
                existing = session.scalar(
                    select(UserAccount.id)
                    .where(UserAccount.verified_email == intent.email)
                    .limit(1)
                )
                if existing is not None:
                    intent.status = "CANCELLED"
                    failure_reason = "INVALID_OTP"
                else:
                    created_account = UserAccount(
                        first_name=intent.first_name,
                        last_name=intent.last_name,
                        login_email=intent.email,
                        email_verified_at=now,
                        mobile_number=None,
                        mobile_verified_at=None,
                        username=None,
                        account_status=ACTIVE,
                    )
                    session.add(created_account)
                    session.flush()
                    intent.status = "COMPLETED"
                    intent.completed_at = now
                    intent.completed_user_id = created_account.id
                    platform_event(
                        session,
                        None,
                        "user_account.registered_email",
                        created_account,
                        changes={"has_email": True, "email_verified": True},
                    )
                    legal_acceptance.record(
                        session,
                        created_account.id,
                        legal_acceptance.from_intent(intent.legal_acceptance_json),
                        context="REGISTRATION",
                    )

    if failure_reason is not None or created_account is None:
        raise AccessDenied(
            "Invalid or expired verification code.",
            reason=failure_reason or "INVALID_OTP",
        )
    return created_account


class _EmailOtpVerifier:
    """Trusted internal verifier authorized to seal ``VerifiedEmailIdentity``."""

    @property
    def method(self) -> str:
        return "email_otp"


_EMAIL_OTP_VERIFIER = _EmailOtpVerifier()


@authority_operation
def issue_email_login_otp(
    session: Session,
    *,
    email: str,
) -> tuple[dict[str, Any], PendingOtpDelivery | None]:
    """Email counterpart of :func:`issue_mobile_login_otp` with identical public behavior."""
    normalized_email = normalize_email_address(email)
    pending: PendingOtpDelivery | None = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        expires_at = now + OTP_TTL
        resend_available_at = now + OTP_RESEND_COOLDOWN
        account = session.scalar(
            select(UserAccount)
            .where(
                UserAccount.verified_email == normalized_email,
                UserAccount.account_status == ACTIVE,
                not_suspended(UserAccount.id),
            )
            .with_for_update()
        )
        eligible = account is not None and not _is_operator_with_membership(session, account.id)

        if eligible and account is not None:
            try:
                challenge, otp_code = begin_email_challenge(
                    session,
                    purpose="LOGIN",
                    email=normalized_email,
                    user_id=account.id,
                )
                expires_at = challenge.expires_at
                resend_available_at = challenge.resend_available_at
                pending = PendingOtpDelivery(
                    channel="EMAIL",
                    challenge_id=challenge.id,
                    account_id=account.id,
                    target=normalized_email,
                    otp_code=otp_code,
                )
            except OtpCooldownError:
                platform_event(
                    session,
                    None,
                    "email_otp.cooldown_suppressed",
                    account,
                    changes={"purpose": "LOGIN", "user_id": account.id},
                )
        else:
            _burn_otp_work("LOGIN", normalized_email)

    return (
        {
            "status": _LOGIN_OTP_REQUESTED,
            "masked_email": mask_email_address(normalized_email),
            "expires_at": expires_at,
            "resend_available_at": resend_available_at,
        },
        pending,
    )


@authority_operation
def authenticate_email_otp(
    session: Session,
    *,
    email: str,
    otp_code: str,
) -> VerifiedEmailIdentity:
    """Verify a login OTP for a verified, active, non-suspended email account."""
    try:
        normalized_email = normalize_email_address(email)
    except InvalidInput:
        raise AccessDenied(
            "Invalid email address or verification code.",
            reason="INVALID_CREDENTIALS",
        ) from None

    if not isinstance(otp_code, str) or not otp_code.strip():
        raise AccessDenied(
            "Invalid email address or verification code.",
            reason="INVALID_CREDENTIALS",
        )

    verified_user_id: int | None = None
    verified_at = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        matched, challenge = attempt_email_challenge_verification(
            session,
            purpose="LOGIN",
            email=normalized_email,
            otp_code=otp_code.strip(),
        )
        if matched and challenge is not None and challenge.user_id is not None:
            account = session.scalar(
                select(UserAccount).where(
                    UserAccount.id == challenge.user_id,
                    UserAccount.verified_email == normalized_email,
                    UserAccount.account_status == ACTIVE,
                    not_suspended(UserAccount.id),
                )
            )
            if account is not None:
                is_op = (
                    session.scalar(
                        select(PlatformOperator.id)
                        .where(PlatformOperator.user_id == account.id)
                        .limit(1)
                    )
                    is not None
                )
                has_mem = (
                    is_op
                    and session.scalar(
                        select(OrganizationMembership.id)
                        .where(OrganizationMembership.user_id == account.id)
                        .limit(1)
                    )
                    is not None
                )
                if not has_mem:
                    verified_user_id = account.id
                    verified_at = now

    if verified_user_id is None or verified_at is None:
        raise AccessDenied(
            "Invalid email address or verification code.",
            reason="INVALID_CREDENTIALS",
        )

    return build_verified_email_identity(
        _EMAIL_OTP_VERIFIER,
        user_id=verified_user_id,
        auth_time=verified_at,
        proof_marker=normalized_email,
    )


PASSWORD_RECOVERY_TTL = timedelta(minutes=30)
PASSWORD_RECOVERY_COOLDOWN = timedelta(seconds=60)
_GENERIC_RECOVERY_RESPONSE = {
    "status": "RECOVERY_REQUESTED",
    "message": "If an eligible account with a verified recovery channel exists, recovery instructions have been sent.",
}


@dataclass(frozen=True, slots=True)
class PendingRecoveryDelivery:
    """A committed recovery token awaiting hand-off to a delivery provider."""

    channel: str  # "EMAIL" | "SMS"
    recovery_id: int
    account_id: int
    target: str
    reset_token: str = field(repr=False)  # the link token, or the code for method CODE
    method: str = "LINK"


@authority_operation
def request_password_recovery(
    session: Session,
    *,
    identifier: str,
    channel: str | None = None,
    email_adapter: EmailDeliveryAdapter | None = None,
    sms_adapter: SmsDeliveryAdapter | None = None,
    method: str = "LINK",
) -> tuple[dict[str, str], PendingRecoveryDelivery | None]:
    """Prepare password recovery for an eligible account with a verified channel.

    Returns the generic public response and, for an eligible account outside the resend
    cooldown, the pending delivery to run after the response is sent.

    Never discloses account existence, never discloses verified channels, and never
    allows username-only self-service takeover without a verified email or mobile.
    """
    if not isinstance(identifier, str) or not identifier.strip():
        raise InvalidInput("identifier is required.")
    raw = identifier.strip()
    if channel not in (None, "EMAIL", "SMS"):
        raise InvalidInput("channel must be EMAIL or SMS.")
    requested = channel
    # Provider availability is decided from the request alone, never from the account.
    if requested == "EMAIL" and not isinstance(email_adapter, EmailDeliveryAdapter):
        raise EmailDeliveryError("Email delivery provider is not configured.")
    if requested == "SMS" and not isinstance(sms_adapter, SmsDeliveryAdapter):
        raise SmsDeliveryError("SMS delivery provider is not configured.")

    lookup_kind: str | None = None
    normalized_id: str | None = None

    if "@" in raw:
        if not isinstance(email_adapter, EmailDeliveryAdapter):
            raise EmailDeliveryError("Email delivery provider is not configured.")
        try:
            normalized_id = normalize_email_address(raw)
            lookup_kind = "EMAIL"
        except InvalidInput:
            lookup_kind = None
    else:
        try:
            normalized_id = normalize_mobile_number(raw)
            lookup_kind = "MOBILE"
        except InvalidInput:
            try:
                normalized_id = normalize_username(raw)
                lookup_kind = "USERNAME"
            except InvalidInput:
                lookup_kind = None

        if lookup_kind == "MOBILE" and not isinstance(sms_adapter, SmsDeliveryAdapter):
            raise SmsDeliveryError("SMS delivery provider is not configured.")
        if (
            lookup_kind == "USERNAME"
            and not isinstance(email_adapter, EmailDeliveryAdapter)
            and not isinstance(sms_adapter, SmsDeliveryAdapter)
        ):
            raise EmailDeliveryError("Recovery delivery provider is not configured.")

    if lookup_kind is None or normalized_id is None:
        return dict(_GENERIC_RECOVERY_RESPONSE), None

    rec_id: int | None = None
    account_id: int | None = None
    channel = None
    target_destination: str | None = None
    plaintext_token: str | None = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        if lookup_kind == "EMAIL":
            account = session.scalar(
                select(UserAccount)
                .where(UserAccount.verified_email == normalized_id)
                .with_for_update()
            )
        elif lookup_kind == "MOBILE":
            account = session.scalar(
                select(UserAccount)
                .where(UserAccount.verified_mobile == normalized_id)
                .with_for_update()
            )
        else:
            account = session.scalar(
                select(UserAccount)
                .where(UserAccount.username == normalized_id)
                .with_for_update()
            )

        if account is None or account.account_status != ACTIVE:
            return dict(_GENERIC_RECOVERY_RESPONSE), None

        is_suspended = (
            session.scalar(
                select(EmergencySuspension.id)
                .where(
                    EmergencySuspension.user_id == account.id,
                    EmergencySuspension.status == ACTIVE,
                )
                .limit(1)
            )
            is not None
        )
        if is_suspended:
            return dict(_GENERIC_RECOVERY_RESPONSE), None

        has_password = (
            session.scalar(
                select(PasswordCredential.id)
                .where(PasswordCredential.user_id == account.id)
                .limit(1)
            )
            is not None
        )
        if not has_password:
            return dict(_GENERIC_RECOVERY_RESPONSE), None

        # AUTH-BATCH-003-R1: the channel asked for is used or nothing is; there is no silent
        # substitution. With no choice made, a verified email is preferred.
        has_email = account.email_verified_at is not None and account.verified_email is not None
        has_mobile = account.mobile_verified_at is not None and account.verified_mobile is not None
        if requested != "SMS" and has_email:
            channel = "EMAIL"
            target_destination = account.verified_email
        elif requested != "EMAIL" and has_mobile and _mobile_continuity_proven(session, account):
            channel = "SMS"
            target_destination = account.verified_mobile

        if channel is None or target_destination is None:
            platform_event(
                session,
                None,
                "password_recovery.ineligible_suppressed",
                account,
                changes={"reason": "NO_VERIFIED_RECOVERY_CHANNEL"},
            )
            return dict(_GENERIC_RECOVERY_RESPONSE), None

        if channel == "EMAIL" and not isinstance(email_adapter, EmailDeliveryAdapter):
            return dict(_GENERIC_RECOVERY_RESPONSE), None
        if channel == "SMS" and not isinstance(sms_adapter, SmsDeliveryAdapter):
            return dict(_GENERIC_RECOVERY_RESPONSE), None

        pending = list(
            session.scalars(
                select(PasswordRecoveryToken)
                .where(
                    PasswordRecoveryToken.user_id == account.id,
                    PasswordRecoveryToken.status == "PENDING",
                )
                .with_for_update()
            )
        )
        for existing in pending:
            if existing.expires_at > now and existing.cooldown_until > now:
                return dict(_GENERIC_RECOVERY_RESPONSE), None
            existing.status = "EXPIRED" if existing.expires_at <= now else "SUPERSEDED"

        plaintext_token, token_digest = generate_token()
        code_fields: dict[str, Any] = {}
        ttl = PASSWORD_RECOVERY_TTL
        if method == "CODE":
            # The random token stays undisclosed until the code is proved.
            plaintext_token, salt = generate_otp_code(), secrets.token_hex(16)
            ttl = RECOVERY_CODE_TTL
            code_fields = {
                "method": "CODE",
                "otp_salt": salt,
                "otp_hmac": compute_channel_otp_hmac(
                    channel=channel, purpose="PASSWORD_RESET", target=target_destination,
                    salt=salt, otp_code=plaintext_token,
                ),
            }
        rec = PasswordRecoveryToken(
            **code_fields,
            user_id=account.id,
            channel=channel,
            token_hash=token_digest,
            status="PENDING",
            expires_at=now + ttl,
            cooldown_until=now + PASSWORD_RECOVERY_COOLDOWN,
        )
        session.add(rec)
        session.flush()
        cleanup_expired_challenges(session, PasswordRecoveryToken, now=now)
        rec_id = rec.id
        account_id = account.id

    assert rec_id is not None and plaintext_token is not None and channel is not None
    assert target_destination is not None and account_id is not None
    return dict(_GENERIC_RECOVERY_RESPONSE), PendingRecoveryDelivery(
        channel=channel,
        recovery_id=rec_id,
        account_id=account_id,
        target=target_destination,
        reset_token=plaintext_token,
        method=method,
    )


def _mobile_continuity_proven(session: Session, account: UserAccount) -> bool:
    """Whether the verified number still belongs to the person who owns this account.

    M-3 / RISK-AUTH-001: a number can be reassigned, and receiving a message proves only
    possession of it today. No reliable continuity signal exists, so this is always False
    and an existing account is never recovered by its number. There is deliberately no
    setting to change it; a real signal would be implemented here and reviewed.
    """
    return False


RECOVERY_CODE_TTL = OTP_TTL * 2
RECOVERY_CODE_ATTEMPTS = 5
_CODE_PROVED = 99  # attempts_used once a code was accepted: it cannot be presented again


@authority_operation
def verify_recovery_code(session: Session, *, identifier: str, otp_code: str) -> str:
    """AUTH-034: exchange a recovery code for a reset token. Grants no session."""
    refused = AccessDenied("Invalid or expired verification code.", reason="INVALID_OTP")
    raw = (identifier or "").strip()
    column = value = None
    for attempt, normalize in (
        (UserAccount.verified_email, normalize_email_address) if "@" in raw
        else (UserAccount.verified_mobile, normalize_mobile_number),
        (UserAccount.username, normalize_username),
    ):
        try:
            column, value = attempt, normalize(raw)
            break
        except InvalidInput:
            continue
    if value is None or not otp_code:
        raise refused

    token: str | None = None
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        account = session.scalar(
            select(UserAccount)
            .where(column == value, UserAccount.account_status == ACTIVE,
                   not_suspended(UserAccount.id))
            .with_for_update()
        )
        rec = None if account is None else session.scalar(
            select(PasswordRecoveryToken)
            .where(PasswordRecoveryToken.user_id == account.id,
                   PasswordRecoveryToken.status == "PENDING",
                   PasswordRecoveryToken.method == "CODE")
            .order_by(PasswordRecoveryToken.id.desc())
            .limit(1)
            .with_for_update()
        )
        if (
            rec is not None
            and rec.expires_at > now
            and rec.attempts_used < RECOVERY_CODE_ATTEMPTS
            and (rec.channel != "SMS" or mobile_otp_enabled())
        ):
            target = account.verified_email if rec.channel == "EMAIL" else account.verified_mobile
            if target and verify_channel_otp_hmac(
                channel=rec.channel, purpose="PASSWORD_RESET", target=target,
                salt=rec.otp_salt, otp_code=otp_code.strip(), expected_hmac=rec.otp_hmac,
            ):
                token, rec.token_hash = generate_token()
                rec.attempts_used = _CODE_PROVED
                rec.expires_at = now + RECOVERY_CODE_TTL
                platform_event(session, None, "password_recovery.code_verified", rec,
                               changes={"user_id": account.id, "channel": rec.channel})
            else:
                rec.attempts_used += 1
                if rec.attempts_used >= RECOVERY_CODE_ATTEMPTS:
                    rec.status = "SUPERSEDED"
    if token is None:
        raise refused
    return token


@authority_operation
def dispatch_password_recovery_delivery(
    session: Session,
    *,
    pending: PendingRecoveryDelivery,
    email_adapter: EmailDeliveryAdapter | None = None,
    sms_adapter: SmsDeliveryAdapter | None = None,
) -> bool:
    """Deliver a committed recovery token; record the real outcome only internally."""
    with service_transaction(session):
        status = session.scalar(
            select(PasswordRecoveryToken.status).where(
                PasswordRecoveryToken.id == pending.recovery_id
            )
        )
    if status != "PENDING":
        return False
    code = pending.method == "CODE"
    ttl_seconds = int((RECOVERY_CODE_TTL if code else PASSWORD_RECOVERY_TTL).total_seconds())
    delivered = False
    failure_reason = "EXCEPTION"
    try:
        if code:
            if pending.channel == "EMAIL":
                res = email_adapter.send_otp(
                    email=pending.target, otp_code=pending.reset_token,
                    purpose="PASSWORD_RESET", expires_in_seconds=ttl_seconds,
                )
            else:
                res = sms_adapter.send_otp(
                    mobile_number=pending.target, otp_code=pending.reset_token,
                    purpose="PASSWORD_RESET", expires_in_seconds=ttl_seconds,
                )
        elif pending.channel == "EMAIL":
            assert isinstance(email_adapter, EmailDeliveryAdapter)
            res = email_adapter.send_password_recovery(
                email=pending.target,
                reset_token=pending.reset_token,
                expires_in_seconds=ttl_seconds,
            )
        else:
            assert isinstance(sms_adapter, SmsDeliveryAdapter)
            res = sms_adapter.send_password_recovery(
                mobile_number=pending.target,
                reset_token=pending.reset_token,
                expires_in_seconds=ttl_seconds,
            )
        delivered = res.status == "SENT"
        failure_reason = res.status
    except Exception:
        delivered = False

    with service_transaction(session):
        rec_row = session.get(PasswordRecoveryToken, pending.recovery_id)
        if delivered and rec_row is not None:
            platform_event(
                session,
                None,
                "password_recovery.requested",
                rec_row,
                changes={"user_id": pending.account_id, "channel": pending.channel},
            )
        else:
            if rec_row is not None and rec_row.status == "PENDING":
                rec_row.status = "EXPIRED"
            acc = session.get(UserAccount, pending.account_id)
            if acc is not None:
                platform_event(
                    session,
                    None,
                    "password_recovery.delivery_failed",
                    acc,
                    changes={
                        "user_id": pending.account_id,
                        "channel": pending.channel,
                        "reason": failure_reason,
                    },
                )
    return delivered


@authority_operation
def reset_password_with_token(
    session: Session,
    *,
    token: str,
    new_password: str,
    notices: list[SecurityNotice] | None = None,
) -> None:
    """Verify a recovery token, enforce AUTH-010 password policy, update hash, and revoke sessions."""
    if not isinstance(token, str) or len(token.strip()) < 16:
        raise AccessDenied(
            "Invalid or expired password recovery token.",
            reason="INVALID_RECOVERY_TOKEN",
        )
    token_digest = hash_token(token.strip())

    expired_failure = False
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        rec = session.scalar(
            select(PasswordRecoveryToken)
            .where(PasswordRecoveryToken.token_hash == token_digest)
            .with_for_update()
        )
        if rec is None or rec.status != "PENDING" or (
            rec.channel == "SMS" and not mobile_otp_enabled()
        ):
            raise AccessDenied(
                "Invalid or expired password recovery token.",
                reason="INVALID_RECOVERY_TOKEN",
            )
        if rec.expires_at <= now:
            rec.status = "EXPIRED"
            expired_failure = True
        else:
            account = session.scalar(
                select(UserAccount)
                .where(UserAccount.id == rec.user_id)
                .with_for_update()
            )
            credential = session.scalar(
                select(PasswordCredential)
                .where(PasswordCredential.user_id == rec.user_id)
                .with_for_update()
            )
            is_suspended = (
                session.scalar(
                    select(EmergencySuspension.id)
                    .where(
                        EmergencySuspension.user_id == rec.user_id,
                        EmergencySuspension.status == ACTIVE,
                    )
                    .limit(1)
                )
                is not None
            )
            if (
                account is None
                or account.account_status != ACTIVE
                or is_suspended
                or credential is None
            ):
                raise AccessDenied(
                    "Invalid or expired password recovery token.",
                    reason="INVALID_RECOVERY_TOKEN",
                )

            validate_password(
                new_password,
                username=account.username,
                first_name=account.first_name,
                last_name=account.last_name,
                email=account.login_email,
                mobile_number=account.mobile_number,
            )
            new_hash = hash_password(new_password)
            credential.password_hash = new_hash
            credential.algorithm = "argon2id"
            credential.password_updated_at = now

            rec.status = "CONSUMED"
            rec.consumed_at = now

            supersede_recovery_tokens(session, user_id=account.id)
            revoked = end_sessions(session, user_id=account.id, reason="PASSWORD_RESET", now=now)

            platform_event(
                session,
                None,
                "password_credential.reset",
                credential,
                changes={
                    "user_id": account.id,
                    "sessions_revoked": revoked,
                },
            )
            queue_notices(
                session, account, "PASSWORD_RESET", verified_destinations(account), notices
            )

    if expired_failure:
        raise AccessDenied(
            "Invalid or expired password recovery token.",
            reason="INVALID_RECOVERY_TOKEN",
        )


# Says nothing about the other account, and is given only after control is proved.
CONTACT_CONFLICT = "This contact cannot be linked to your account."


@authority_operation
def initiate_contact_link(
    session: Session,
    *,
    auth_session: AuthSession,
    channel: str,
    target: str,
    replace: bool = False,
    email_adapter: EmailDeliveryAdapter | None = None,
    sms_adapter: SmsDeliveryAdapter | None = None,
) -> dict[str, Any]:
    """Send a verification OTP to link a new verified email or mobile to ``auth_session.user_id``."""
    import secrets

    if channel not in ("EMAIL", "SMS"):
        raise InvalidInput("channel must be EMAIL or SMS.")
    if channel == "EMAIL":
        if not isinstance(email_adapter, EmailDeliveryAdapter):
            raise EmailDeliveryError("Email delivery provider is not configured.")
        normalized = normalize_email_address(target)
        masked = mask_email_address(normalized)
    else:
        if not isinstance(sms_adapter, SmsDeliveryAdapter):
            raise SmsDeliveryError("SMS delivery provider is not configured.")
        normalized = normalize_mobile_number(target)
        masked = mask_mobile_number(normalized)

    challenge_id: int | None = None
    otp_code: str | None = None
    account_id: int | None = None
    expires_at = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        account = session.scalar(
            select(UserAccount)
            .where(UserAccount.id == auth_session.user_id)
            .with_for_update()
        )
        if account is None or account.account_status != ACTIVE:
            raise AccessDenied("Account is not active.", reason="ACCOUNT_INACTIVE")
        if session.scalar(
            select(EmergencySuspension.id)
            .where(
                EmergencySuspension.user_id == account.id,
                EmergencySuspension.status == ACTIVE,
            )
            .limit(1)
        ) is not None:
            raise AccessDenied("Account is suspended.", reason="ACCOUNT_SUSPENDED")
        require_fresh_reauth(
            session,
            auth_session,
            now=now,
            message="Fresh reauthentication is required before linking a contact.",
        )
        account_id = account.id
        current = account.verified_email if channel == "EMAIL" else account.verified_mobile
        if replace and current == normalized:
            raise Conflict("That contact is already verified on this account.")

        if channel == "EMAIL":
            if account.email_verified_at is not None and not replace:
                raise Conflict("A verified email address is already linked to this account.")
        elif account.mobile_verified_at is not None and not replace:
            raise Conflict("A verified mobile number is already linked to this account.")

        prior = list(
            session.scalars(
                select(ContactLinkChallenge)
                .where(
                    ContactLinkChallenge.user_id == account.id,
                    ContactLinkChallenge.channel == channel,
                    ContactLinkChallenge.status == "PENDING",
                )
                .order_by(ContactLinkChallenge.id.desc())
                .with_for_update()
            )
        )
        for item in prior:
            if item.expires_at > now and item.created_at + OTP_RESEND_COOLDOWN > now:
                remaining = int((item.created_at + OTP_RESEND_COOLDOWN - now).total_seconds()) + 1
                raise OtpCooldownError(
                    "Please wait before requesting another verification code.",
                    retry_after_seconds=remaining,
                )
            item.status = "EXPIRED" if item.expires_at <= now else "SUPERSEDED"

        otp_code = generate_otp_code()
        salt = secrets.token_hex(16)
        digest = compute_channel_otp_hmac(
            channel=f"LINK_{channel}",
            purpose="CONTACT_LINK",
            target=f"{account.id}:{normalized}",
            salt=salt,
            otp_code=otp_code,
        )
        expires_at = now + OTP_TTL
        challenge = ContactLinkChallenge(
            user_id=account.id,
            channel=channel,
            target_value=normalized,
            otp_salt=salt,
            otp_hmac=digest,
            status="PENDING",
            attempts_used=0,
            max_attempts=OTP_MAX_ATTEMPTS,
            expires_at=expires_at,
        )
        session.add(challenge)
        session.flush()
        cleanup_expired_challenges(session, ContactLinkChallenge, now=now)
        challenge_id = challenge.id

    assert challenge_id is not None and otp_code is not None and account_id is not None
    ttl_sec = int(OTP_TTL.total_seconds())
    delivery_err: Exception | None = None
    try:
        if channel == "EMAIL":
            assert isinstance(email_adapter, EmailDeliveryAdapter)
            res = email_adapter.send_otp(
                email=normalized,
                otp_code=otp_code,
                purpose="CONTACT_LINK",
                expires_in_seconds=ttl_sec,
            )
            if res.status != "SENT":
                delivery_err = EmailDeliveryError("Unable to deliver verification code.", reason=res.status)
        else:
            assert isinstance(sms_adapter, SmsDeliveryAdapter)
            res = sms_adapter.send_otp(
                mobile_number=normalized,
                otp_code=otp_code,
                purpose="CONTACT_LINK",
                expires_in_seconds=ttl_sec,
            )
            if res.status != "SENT":
                delivery_err = SmsDeliveryError("Unable to deliver verification code.", reason=res.status)
    except Exception:
        delivery_err = (
            EmailDeliveryError("Unable to deliver verification code.")
            if channel == "EMAIL"
            else SmsDeliveryError("Unable to deliver verification code.")
        )

    with service_transaction(session):
        ch = session.get(ContactLinkChallenge, challenge_id)
        if delivery_err is not None:
            if ch is not None:
                ch.status = "EXPIRED"
        elif ch is not None:
            platform_event(
                session,
                None,
                "contact_link.initiated",
                ch,
                changes={"user_id": account_id, "channel": channel},
            )
    if delivery_err is not None:
        raise delivery_err

    return {
        "status": "OTP_SENT",
        "channel": channel,
        "masked_target": masked,
        "expires_at": expires_at,
    }


@authority_operation
def verify_contact_link(
    session: Session,
    *,
    auth_session: AuthSession,
    channel: str,
    target: str,
    otp_code: str,
    replace: bool = False,
    notices: list[SecurityNotice] | None = None,
) -> UserAccount:
    """Verify contact-link OTP and atomically activate verified email or mobile on ``UserAccount``.

    Replacing a verified contact also ends, in the same transaction, everything the old
    contact could still be used for and every other session of the account (AUTH-022).
    """
    if channel not in ("EMAIL", "SMS"):
        raise InvalidInput("channel must be EMAIL or SMS.")
    normalized = (
        normalize_email_address(target) if channel == "EMAIL" else normalize_mobile_number(target)
    )
    # L-2: switching SMS off also stops codes issued before the switch.
    if channel == "SMS" and not mobile_otp_enabled():
        raise AccessDenied("Invalid or expired verification code.", reason="INVALID_OTP")

    failure_reason: str | None = None
    updated_account: UserAccount | None = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        account = session.scalar(
            select(UserAccount)
            .where(
                UserAccount.id == auth_session.user_id,
                UserAccount.account_status == ACTIVE,
                not_suspended(UserAccount.id),
            )
            .with_for_update()
        )
        if account is None:
            raise AccessDenied("User account is inactive, suspended, or missing.")
        require_fresh_reauth(
            session,
            auth_session,
            now=now,
            message="Fresh reauthentication is required before verifying a contact.",
        )
        previous = account.verified_email if channel == "EMAIL" else account.verified_mobile

        challenge = session.scalar(
            select(ContactLinkChallenge)
            .where(
                ContactLinkChallenge.user_id == account.id,
                ContactLinkChallenge.channel == channel,
                ContactLinkChallenge.target_value == normalized,
                ContactLinkChallenge.status == "PENDING",
            )
            .order_by(ContactLinkChallenge.id.desc())
            .limit(1)
            .with_for_update()
        )
        if challenge is None:
            failure_reason = "INVALID_OTP"
        elif challenge.expires_at <= now:
            challenge.status = "EXPIRED"
            failure_reason = "INVALID_OTP"
        elif challenge.attempts_used >= challenge.max_attempts:
            challenge.status = "LOCKED"
            failure_reason = "INVALID_OTP"
        elif not verify_channel_otp_hmac(
            channel=f"LINK_{channel}",
            purpose="CONTACT_LINK",
            target=f"{account.id}:{normalized}",
            salt=challenge.otp_salt,
            otp_code=otp_code.strip(),
            expected_hmac=challenge.otp_hmac,
        ):
            challenge.attempts_used += 1
            if challenge.attempts_used >= challenge.max_attempts:
                challenge.status = "LOCKED"
            failure_reason = "INVALID_OTP"
        else:
            contact = UserAccount.verified_email if channel == "EMAIL" else UserAccount.verified_mobile
            verified_at = account.email_verified_at if channel == "EMAIL" else account.mobile_verified_at
            if verified_at is not None and not replace:
                name = "email address" if channel == "EMAIL" else "mobile number"
                raise Conflict(f"A verified {name} is already linked to this account.")
            challenge.status = "CONSUMED"
            challenge.consumed_at = now
            if session.scalar(select(UserAccount.id).where(contact == normalized).limit(1)) is not None:
                # Control is proved, so a conflict may be reported; the code is spent.
                failure_reason = "CONTACT_CONFLICT"
            else:
                if channel == "EMAIL":
                    account.login_email = normalized
                    account.email_verified_at = now
                else:
                    account.mobile_number = normalized
                    account.mobile_verified_at = now
                session.flush()
                session.refresh(account)
                updated_account = account
                changes: dict[str, Any] = {"user_id": account.id, "channel": channel}
                if previous is not None:
                    changes.update(
                        _invalidate_after_contact_change(
                            session, auth_session, channel=channel, previous=previous, now=now
                        )
                    )
                platform_event(
                    session,
                    None,
                    f"user_account.{channel.lower()}_"
                    + ("linked" if previous is None else "replaced"),
                    account,
                    changes=changes,
                )
                former = [] if previous is None else [(channel, previous)]
                queue_notices(
                    session,
                    account,
                    f"{'EMAIL' if channel == 'EMAIL' else 'MOBILE'}_"
                    + ("ADDED" if previous is None else "CHANGED"),
                    former + verified_destinations(account),
                    notices,
                )

    if failure_reason is not None or updated_account is None:
        record_auth_security_event(
            session,
            action_code=f"auth.contacts.{channel.lower()}.verify",
            outcome=DENIED,
            reason_code=failure_reason or "INVALID_OTP",
            actor_type="USER",
            actor_id=auth_session.user_id,
            category="CONTACT_LINK",
        )
        if failure_reason == "CONTACT_CONFLICT":
            raise Conflict(CONTACT_CONFLICT)
        raise AccessDenied("Invalid or expired verification code.", reason="INVALID_OTP")
    return updated_account


def _invalidate_after_contact_change(
    session: Session,
    auth_session: AuthSession,
    *,
    channel: str,
    previous: str,
    now: datetime,
) -> dict[str, int]:
    """AUTH-022 AC-06, inside the change's own transaction."""
    supersede_contact_challenges(
        session, user_id=auth_session.user_id, channel=channel, target=previous
    )
    return {
        "recovery_tokens_superseded": supersede_recovery_tokens(
            session, user_id=auth_session.user_id
        ),
        "other_sessions_revoked": end_sessions(
            session,
            user_id=auth_session.user_id,
            reason="CONTACT_CHANGED",
            now=now,
            keep_session_id=auth_session.id,
        ),
    }


@authority_operation
def remove_verified_contact(
    session: Session,
    *,
    auth_session: AuthSession,
    channel: str,
    notices: list[SecurityNotice] | None = None,
) -> UserAccount:
    """Remove a verified email or mobile, keeping the account able to sign in (AUTH-022/023)."""
    if channel not in ("EMAIL", "SMS"):
        raise InvalidInput("channel must be EMAIL or SMS.")
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        account = _require_active_non_suspended_user(session, auth_session.user_id)
        require_fresh_reauth(
            session,
            auth_session,
            now=now,
            message="Fresh reauthentication is required before removing a contact.",
        )
        previous = account.verified_email if channel == "EMAIL" else account.verified_mobile
        if previous is None:
            raise Conflict("There is no verified contact of that kind to remove.")
        if channel == "EMAIL" and session.scalar(
            select(PlatformOperator.id).where(PlatformOperator.user_id == account.id).limit(1)
        ) is not None:
            raise CodedConflict(
                "A platform operator must keep a verified email address.",
                reason="OPERATOR_EMAIL_REQUIRED",
            )
        other = account.verified_mobile if channel == "EMAIL" else account.verified_email
        username_login = account.username is not None and session.scalar(
            select(PasswordCredential.id).where(PasswordCredential.user_id == account.id).limit(1)
        ) is not None
        external = session.scalar(
            select(ExternalIdentity.id)
            .where(ExternalIdentity.user_id == account.id, ExternalIdentity.status == ACTIVE)
            .limit(1)
        )
        if other is None and not username_login and external is None:
            raise CodedConflict(
                "Removing this contact would leave no way to sign in. Add and verify another "
                "contact, or set up a username and password, first.",
                reason="CONTACT_REMOVAL_WOULD_LOCK_OUT",
            )
        if channel == "EMAIL":
            account.login_email = None
            account.email_verified_at = None
        else:
            account.mobile_number = None
            account.mobile_verified_at = None
        session.flush()
        session.refresh(account)
        changes: dict[str, Any] = {"user_id": account.id, "channel": channel}
        changes.update(
            _invalidate_after_contact_change(
                session, auth_session, channel=channel, previous=previous, now=now
            )
        )
        platform_event(
            session,
            None,
            f"user_account.{channel.lower()}_removed",
            account,
            changes=changes,
        )
        queue_notices(
            session,
            account,
            "EMAIL_REMOVED" if channel == "EMAIL" else "MOBILE_REMOVED",
            [(channel, previous)] + verified_destinations(account),
            notices,
        )
    return account


def get_contact_link_status(session: Session, *, auth_session: AuthSession) -> dict[str, Any]:
    """Return masked verified contact status for ``auth_session.user_id``."""
    account = get_user_account(session, auth_session.user_id)
    has_password = session.scalar(
        select(PasswordCredential.id).where(PasswordCredential.user_id == account.id).limit(1)
    )
    # L-1: only the methods this account can actually use, so none is offered and refused.
    reauth = ["PASSWORD"] if has_password is not None else []
    change = ["CURRENT_PASSWORD"] if has_password is not None else []
    if account.email_verified_at is not None:
        reauth.append("EMAIL_OTP")
        change += ["EMAIL_OTP"] if has_password is not None else []
    if (
        account.mobile_verified_at is not None
        and mobile_otp_enabled()
        and not has_independent_credential(session, account)
    ):
        reauth.append("SMS_OTP")
    return {
        "reauthentication_methods": reauth,
        "password_change_methods": change,
        "has_password": has_password is not None,
        "has_verified_email": account.email_verified_at is not None,
        "masked_email": (
            mask_email_address(account.login_email)
            if account.email_verified_at is not None and account.login_email
            else None
        ),
        "has_verified_mobile": account.mobile_verified_at is not None,
        "masked_mobile": (
            mask_mobile_number(account.mobile_number)
            if account.mobile_verified_at is not None and account.mobile_number
            else None
        ),
    }


def _require_active_non_suspended_user(session: Session, user_id: int) -> UserAccount:
    """Lock and return the caller's account, refusing inactive or emergency-suspended users."""
    account = session.scalar(
        select(UserAccount).where(UserAccount.id == user_id).with_for_update()
    )
    if account is None or account.account_status != ACTIVE:
        raise AccessDenied("Account is not active.", reason="ACCOUNT_INACTIVE")
    suspended = session.scalar(
        select(EmergencySuspension.id)
        .where(EmergencySuspension.user_id == user_id, EmergencySuspension.status == ACTIVE)
        .limit(1)
    )
    if suspended is not None:
        raise AccessDenied("Account is suspended.", reason="ACCOUNT_SUSPENDED")
    return account


def _issue_session_code(
    session: Session,
    *,
    auth_session: AuthSession,
    channel: str,
    purpose: str,
) -> tuple[dict[str, Any], PendingOtpDelivery]:
    """A code for one session and one purpose, sent to the account's own verified contact.

    The destination is never taken from the client.
    """
    if channel not in ("EMAIL", "SMS"):
        raise InvalidInput("channel must be EMAIL or SMS.")
    with service_transaction(session):
        account = _require_active_non_suspended_user(session, auth_session.user_id)
        now = session.scalar(select(UTC_NOW))
        live = require_live_session(session, auth_session, now=now)
        if channel == "SMS":
            if has_independent_credential(session, account):
                raise AccessDenied(
                    "Confirm with your password or a code sent to your verified email.",
                    reason="STRONGER_PROOF_REQUIRED",
                )
            target = account.verified_mobile
            masked = mask_mobile_number(target) if target else None
        else:
            target = account.verified_email
            masked = mask_email_address(target) if target else None
        if not target:
            raise AccessDenied(
                "No verified contact is available for this channel.",
                reason="REAUTH_CONTACT_UNAVAILABLE",
            )
        if channel == "SMS":
            challenge, code = begin_mobile_challenge(
                session,
                purpose=purpose,
                mobile_number=target,
                user_id=account.id,
                session_id=live.id,
            )
        else:
            challenge, code = begin_email_challenge(
                session,
                purpose=purpose,
                email=target,
                user_id=account.id,
                session_id=live.id,
            )
        pending = PendingOtpDelivery(
            channel=channel,
            challenge_id=challenge.id,
            account_id=account.id,
            target=target,
            otp_code=code,
            purpose=purpose,
        )
        body = {
            "status": "OTP_REQUESTED",
            "channel": channel,
            "masked_destination": masked,
            "expires_at": challenge.expires_at,
            "resend_available_at": challenge.resend_available_at,
        }
    return body, pending


@authority_operation
def issue_reauth_otp(
    session: Session,
    *,
    auth_session: AuthSession,
    channel: str,
) -> tuple[dict[str, Any], PendingOtpDelivery]:
    """Send a reauthentication code; returns the public body and the pending delivery."""
    return _issue_session_code(
        session, auth_session=auth_session, channel=channel, purpose="REAUTH"
    )


@authority_operation
def issue_password_change_otp(
    session: Session,
    *,
    auth_session: AuthSession,
    channel: str,
) -> tuple[dict[str, Any], PendingOtpDelivery]:
    """Send a code that can authorize one password change from this session."""
    with service_transaction(session):
        configured = session.scalar(
            select(PasswordCredential.id)
            .where(PasswordCredential.user_id == auth_session.user_id)
            .limit(1)
        )
    if configured is None:
        raise Conflict("This account does not have a password credential configured.")
    return _issue_session_code(
        session, auth_session=auth_session, channel=channel, purpose="PASSWORD_CHANGE"
    )


@authority_operation
def issue_invitation_code(
    session: Session, *, auth_session: AuthSession, invitation_id: int
) -> tuple[dict[str, Any], PendingOtpDelivery]:
    """A code to the number a mobile invitation names, to prove it now, for this session."""
    refused = AccessDenied("Invitation is invalid or unavailable.", reason="INVITATION_UNAVAILABLE")
    if not mobile_otp_enabled():
        raise refused
    with service_transaction(session):
        account = _require_active_non_suspended_user(session, auth_session.user_id)
        now = session.scalar(select(UTC_NOW))
        live = require_live_session(session, auth_session, now=now)
        number = session.scalar(
            select(UserInvitation.invited_mobile).where(
                UserInvitation.id == invitation_id,
                UserInvitation.status == "PENDING",
                UserInvitation.expires_at > now,
            )
        )
        if number is None or number != account.verified_mobile:
            raise refused
        challenge, code = begin_mobile_challenge(
            session, purpose="INVITATION", mobile_number=number, user_id=account.id,
            session_id=live.id,
        )
        pending = PendingOtpDelivery(
            channel="SMS", challenge_id=challenge.id, account_id=account.id, target=number,
            otp_code=code, purpose="INVITATION",
        )
        body = {
            "status": "OTP_REQUESTED",
            "channel": "SMS",
            "masked_destination": mask_mobile_number(number),
            "expires_at": challenge.expires_at,
            "resend_available_at": challenge.resend_available_at,
        }
    return body, pending


def _consume_session_code(
    session: Session,
    *,
    account: UserAccount,
    session_id: int,
    channel: str,
    purpose: str,
    otp_code: str,
) -> str | None:
    """Consume a session-bound code inside the caller tx; returns a failure reason or None."""
    target = account.verified_mobile if channel == "SMS" else account.verified_email
    if not target:
        return "REAUTH_CONTACT_UNAVAILABLE"
    if channel == "SMS" and has_independent_credential(session, account):
        return "STRONGER_PROOF_REQUIRED"
    bound = {"purpose": purpose, "user_id": account.id, "session_id": session_id}
    if channel == "SMS":
        matched, _ = attempt_challenge_verification(
            session, mobile_number=target, otp_code=otp_code.strip(), **bound
        )
    else:
        matched, _ = attempt_email_challenge_verification(
            session, email=target, otp_code=otp_code.strip(), **bound
        )
    return None if matched else "INVALID_OTP"


@authority_operation
def reauthenticate_session(
    session: Session,
    *,
    auth_session: AuthSession,
    password: str | None = None,
    otp_channel: str | None = None,
    otp_code: str | None = None,
) -> AuthSession:
    """Verify live credential proof and persist ``last_reauthenticated_at``.

    Exactly one proof is accepted: the account password, or a one-time code sent to the
    account's own verified email/mobile (see :func:`issue_reauth_otp`). A failed attempt
    never touches the timestamp.
    """
    from app.authn.passwords import hash_password, needs_rehash, verify_password

    use_otp = bool(otp_code) or bool(otp_channel)
    if bool(password) == use_otp:
        raise InvalidInput("Provide either a password or an otp_channel with otp_code.")
    if use_otp and (otp_channel not in ("EMAIL", "SMS") or not otp_code):
        raise InvalidInput("otp_channel (EMAIL or SMS) and otp_code are both required.")

    failed_reason: str | None = None
    updated_session: AuthSession | None = None

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        account = _require_active_non_suspended_user(session, auth_session.user_id)
        sess = session.scalar(
            select(AuthSession)
            .where(AuthSession.id == auth_session.id, AuthSession.status == ACTIVE)
            .with_for_update()
        )
        if sess is None or sess.expires_at <= now:
            raise AccessDenied("Session is not active.", reason="SESSION_INACTIVE")

        if use_otp:
            assert otp_code is not None and otp_channel is not None
            failed_reason = _consume_session_code(
                session,
                account=account,
                session_id=sess.id,
                channel=otp_channel,
                purpose="REAUTH",
                otp_code=otp_code,
            )
            if failed_reason is None:
                sess.last_reauthenticated_at = now
                updated_session = sess
        else:
            assert password is not None
            cred = session.scalar(
                select(PasswordCredential)
                .where(PasswordCredential.user_id == account.id)
                .with_for_update()
            )
            if cred is None:
                failed_reason = "REAUTH_PASSWORD_UNAVAILABLE"
            elif not verify_password(cred.password_hash, password):
                failed_reason = "INVALID_CREDENTIALS"
            else:
                if needs_rehash(cred.password_hash):
                    cred.password_hash = hash_password(password)
                sess.last_reauthenticated_at = now
                updated_session = sess

        if failed_reason is None and updated_session is not None:
            record_auth_security_event(
                session,
                action_code="auth.reauthenticate",
                outcome=SUCCESS,
                reason_code="OK",
                actor_type="USER",
                actor_id=account.id,
                category="AUTH",
            )

    if failed_reason is not None or updated_session is None:
        record_auth_security_event(
            session,
            action_code="auth.reauthenticate",
            outcome=DENIED,
            reason_code=failed_reason or "REAUTH_FAILED",
            actor_type="USER",
            actor_id=auth_session.user_id,
            category="AUTH",
        )
        raise AccessDenied(
            "Reauthentication failed. Please verify your credentials."
            if failed_reason != "REAUTH_PASSWORD_UNAVAILABLE"
            else "This account has no local password; confirm with a code sent to your "
            "verified email or mobile number.",
            reason=failed_reason or "REAUTH_FAILED",
        )
    return updated_session


@authority_operation
def change_authenticated_password(
    session: Session,
    *,
    auth_session: AuthSession,
    new_password: str,
    current_password: str | None = None,
    otp_channel: str | None = None,
    otp_code: str | None = None,
    notices: list[SecurityNotice] | None = None,
) -> None:
    """Change the password, proved by the current password or a ``PASSWORD_CHANGE`` code."""
    from app.authn.passwords import hash_password, validate_password, verify_password

    use_otp = bool(otp_code) or bool(otp_channel)
    if bool(current_password) == use_otp:
        raise InvalidInput("Provide either current_password or an otp_channel with otp_code.")
    if use_otp and (otp_channel not in ("EMAIL", "SMS") or not otp_code):
        raise InvalidInput("otp_channel (EMAIL or SMS) and otp_code are both required.")

    failed_reason: str | None = None
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        account = _require_active_non_suspended_user(session, auth_session.user_id)
        live = require_live_session(session, auth_session, now=now)
        cred = session.scalar(
            select(PasswordCredential)
            .where(PasswordCredential.user_id == account.id)
            .with_for_update()
        )
        if cred is None:
            raise Conflict("This account does not have a password credential configured.")
        if use_otp:
            assert otp_code is not None and otp_channel is not None
            failed_reason = _consume_session_code(
                session,
                account=account,
                session_id=live.id,
                channel=otp_channel,
                purpose="PASSWORD_CHANGE",
                otp_code=otp_code,
            )
        else:
            assert current_password is not None
            if not verify_password(cred.password_hash, current_password):
                failed_reason = "INVALID_CURRENT_PASSWORD"
        if failed_reason is None:
            # A rejected new password rolls the whole transaction back, code included.
            validate_password(
                new_password,
                username=account.username,
                first_name=account.first_name,
                last_name=account.last_name,
                email=account.login_email,
                mobile_number=account.mobile_number,
            )
            cred.password_hash = hash_password(new_password)
            cred.algorithm = "argon2id"
            cred.password_updated_at = now
            live.last_reauthenticated_at = now

            superseded = supersede_recovery_tokens(session, user_id=account.id)
            revoked = end_sessions(
                session,
                user_id=account.id,
                reason="PASSWORD_CHANGED",
                now=now,
                keep_session_id=live.id,
            )
            platform_event(
                session,
                None,
                "password_credential.changed",
                account,
                changes={
                    "user_id": account.id,
                    "other_sessions_revoked": revoked,
                    "recovery_tokens_superseded": superseded,
                },
            )
            record_auth_security_event(
                session,
                action_code="auth.password.change",
                outcome=SUCCESS,
                reason_code="OK",
                actor_type="USER",
                actor_id=account.id,
                category="AUTH",
            )
            queue_notices(
                session, account, "PASSWORD_CHANGED", verified_destinations(account), notices
            )

    if failed_reason is not None:
        record_auth_security_event(
            session,
            action_code="auth.password.change",
            outcome=DENIED,
            reason_code=failed_reason,
            actor_type="USER",
            actor_id=auth_session.user_id,
            category="AUTH",
        )
        raise AccessDenied(
            "Current password is incorrect."
            if failed_reason == "INVALID_CURRENT_PASSWORD"
            else "Invalid or expired verification code.",
            reason=failed_reason,
        )


def list_user_sessions(
    session: Session,
    *,
    auth_session: AuthSession,
) -> list[AuthSession]:
    """List usable sessions of ``auth_session.user_id`` (not revoked, expired or idle-expired)."""
    from app.authn.policy import SessionPolicy

    policy = SessionPolicy()
    now = session.scalar(select(UTC_NOW))
    rows = list(
        session.scalars(
            select(AuthSession)
            .where(
                AuthSession.user_id == auth_session.user_id,
                AuthSession.status == ACTIVE,
                AuthSession.expires_at > now,
            )
            .order_by(AuthSession.issued_at.desc(), AuthSession.id.desc())
        )
    )
    if policy.idle_timeout is None:
        return rows
    return [row for row in rows if row.last_activity_at + policy.idle_timeout > now]


def session_auth_method(row: AuthSession) -> str | None:
    """Login method of a session; pre-0016 external-IdP sessions are inferred, others unknown."""
    if row.auth_method is not None:
        return row.auth_method
    if row.external_identity_id is not None:
        return "EXTERNAL_IDP"
    return None


@authority_operation
def revoke_user_session(
    session: Session,
    *,
    auth_session: AuthSession,
    target_session_id: int,
) -> tuple[AuthSession, bool]:
    """Revoke one session owned by ``auth_session.user_id``.

    Returns ``(row, already_revoked)``. Repeating a revocation is idempotent and reports
    ``already_revoked=True`` without a second audit event. Sessions of other users are
    indistinguishable from missing ones (NotFound).
    """
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        target = session.scalar(
            select(AuthSession)
            .where(
                AuthSession.id == target_session_id,
                AuthSession.user_id == auth_session.user_id,
            )
            .with_for_update()
        )
        if target is None:
            raise NotFound("Session not found.")
        if target.id != auth_session.id:
            # AUTH-023: ending another session needs recent credential proof.
            require_fresh_reauth(
                session,
                auth_session,
                now=now,
                message="Fresh reauthentication is required to end another session.",
            )
        else:
            require_live_session(session, auth_session, now=now)
        if target.status != ACTIVE:
            return target, True
        revoke_session_workspace_contexts(session, session_id=target.id)
        target.status = REVOKED
        target.revoked_at = now
        target.revocation_reason = "USER_REVOKED"
        record_auth_security_event(
            session,
            action_code="auth.session.revoke",
            outcome=SUCCESS,
            reason_code="OK",
            actor_type="USER",
            actor_id=auth_session.user_id,
            category="SESSION",
        )
        return target, False
