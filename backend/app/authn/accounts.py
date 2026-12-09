"""Reusable UserAccount and User-Chosen Username foundation services (AUTH-001, AUTH-002).

Supports email-optional accounts and globally unique, case-insensitive,
user-chosen usernames while keeping global identity strictly separate from
Trust, School, Campus, Student, and Platform authorization.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authn.contracts import VerifiedPasswordIdentity, build_verified_password_identity
from app.authn.models import AuthSession, PasswordCredential
from app.authn.passwords import (
    MAX_PASSWORD_LENGTH,
    dummy_password_hash,
    hash_password,
    needs_rehash,
    validate_password,
    verify_password,
)
from app.authz.access import lock_organization, not_suspended
from app.authz.models import OrganizationMembership, UserAccount
from app.authz.service import keeping_an_administrator
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import (
    AccessDenied,
    ConcurrentUpdate,
    Conflict,
    InvalidInput,
    LastAdministrator,
    NotFound,
)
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
) -> UserAccount:
    """Register a new global ``UserAccount`` + ``PasswordCredential`` atomically.

    Requires no email or mobile number and grants zero Trust, School, Campus,
    Student, or Platform privileges.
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


@authority_operation
def authenticate_username_password(
    session: Session,
    *,
    username: str,
    password: str,
) -> VerifiedPasswordIdentity:
    """Verify username and Argon2id password without disclosing account existence or state.

    Performs a calibrated Argon2id verification even when the username is unknown,
    lacks a password credential, or belongs to an inactive/suspended account.
    Upgrades stale Argon2id hashes in place when ``needs_rehash`` returns True.
    """
    if not isinstance(password, str) or not password or len(password) > MAX_PASSWORD_LENGTH:
        verify_password(dummy_password_hash(), "invalid-password-timing-pad")
        raise AccessDenied("Invalid username or password.", reason="INVALID_CREDENTIALS")

    try:
        normalized_username = normalize_username(username)
    except InvalidInput:
        verify_password(dummy_password_hash(), password)
        raise AccessDenied("Invalid username or password.", reason="INVALID_CREDENTIALS") from None

    with service_transaction(session):
        row = session.execute(
            select(UserAccount, PasswordCredential)
            .outerjoin(PasswordCredential, PasswordCredential.user_id == UserAccount.id)
            .where(UserAccount.username == normalized_username)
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
    )
