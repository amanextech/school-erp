"""Argon2id password hashing, verification, and minimum baseline validation (AUTH-004)."""

from __future__ import annotations

import secrets
from functools import lru_cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.errors import InvalidInput

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

# OWASP-aligned Argon2id parameters (64 MiB, 3 iterations, 2 lanes, 16-byte random salt).
_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

_COMMON_PASSWORDS = frozenset(
    {
        "123456789012",
        "1234567890123",
        "123456789012345",
        "1234567890123456",
        "admin1234567",
        "administrator",
        "administrator123",
        "changeme1234",
        "changeme1234567",
        "letmein12345",
        "letmein12345678",
        "password1234",
        "password1234567",
        "passwordpassword",
        "qwerty123456",
        "qwertyuiopas",
        "qwertyuiopasdfg",
        "schoolerp123",
        "schoolerp123456",
        "trustadmin12",
        "welcome12345",
        "welcome12345678",
    }
)


def validate_password(
    password: object,
    *,
    username: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
    email: str | None = None,
    mobile_number: str | None = None,
) -> str:
    """Enforce centralized password strength policy without silent trimming or complexity rules."""
    if not isinstance(password, str):
        raise InvalidInput("password must be a string.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidInput(
            f"password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise InvalidInput(
            f"password must be at most {MAX_PASSWORD_LENGTH} characters long."
        )
    if not password.strip():
        raise InvalidInput("password cannot be blank.")

    lowered = password.lower()
    if len(set(lowered)) <= 2:
        raise InvalidInput("password is too predictable.")
    if lowered in _COMMON_PASSWORDS:
        raise InvalidInput("This password is too common; choose a stronger passphrase.")

    email_local = email.partition("@")[0] if email else None
    mobile_digits = (
        "".join(ch for ch in mobile_number if ch.isdigit()) if mobile_number else None
    )
    mobile_local = mobile_digits[-10:] if mobile_digits and len(mobile_digits) > 10 else None

    for label, token in (
        ("username", username),
        ("first name", first_name),
        ("last name", last_name),
        ("email", email_local),
        ("mobile number", mobile_digits),
        ("mobile number", mobile_local),
    ):
        if token and len(token.strip()) >= 3 and token.strip().lower() in lowered:
            raise InvalidInput(f"password must not contain your {label}.")
    return password


def hash_password(password: str) -> str:
    """Hash ``password`` with Argon2id and a fresh cryptographic salt."""
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify ``password`` against an Argon2id PHC hash in constant time."""
    if not isinstance(password_hash, str) or not isinstance(password, str) or not password:
        return False
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return True if ``password_hash`` should be upgraded on next successful login."""
    try:
        return _HASHER.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    """Return a calibrated Argon2id hash for constant-work unknown-account verification."""
    return _HASHER.hash(secrets.token_urlsafe(32))
