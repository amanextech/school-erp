"""Provider-neutral verified identity contract.

Only a trusted ``IdentityProviderAdapter`` implementation may construct a
``VerifiedIdentity`` after validating token signature, issuer, audience, expiry,
and token purpose. Raw dicts, unsigned tokens, or caller-supplied user IDs cannot
construct a ``VerifiedIdentity``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from app.errors import AccessDenied, InvalidInput
from app.validation import email_value, instant_value, text_value

_VERIFICATION_SEAL = object()
_NATIVE_VERIFICATION_SEAL = object()


@runtime_checkable
class PasswordCredentialVerifier(Protocol):
    """Contract for trusted native username/password verification services."""

    @property
    def method(self) -> str: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedPasswordIdentity:
    """Immutable, sealed outcome of native username/password verification.

    Establishes *who* authenticated via ``PasswordCredential``. Confers no
    tenant, school, or platform authorization.
    """

    user_id: int
    auth_time: datetime
    amr: frozenset[str] = frozenset({"pwd"})
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _NATIVE_VERIFICATION_SEAL:
            raise AccessDenied(
                "VerifiedPasswordIdentity can only be constructed by a trusted verifier."
            )
        if not isinstance(self.user_id, int) or isinstance(self.user_id, bool) or self.user_id < 1:
            raise InvalidInput("user_id must be a positive integer.")
        object.__setattr__(self, "auth_time", instant_value(self.auth_time, "auth_time"))
        if not isinstance(self.amr, frozenset) or not all(
            isinstance(item, str) and item.strip() for item in self.amr
        ):
            raise InvalidInput("amr must be a frozenset of non-empty strings.")


def build_verified_password_identity(
    verifier: PasswordCredentialVerifier,
    *,
    user_id: int,
    auth_time: datetime,
) -> VerifiedPasswordIdentity:
    """Construct a ``VerifiedPasswordIdentity`` on behalf of a trusted password verifier."""
    if not isinstance(verifier, PasswordCredentialVerifier) or verifier.method != "password":
        raise AccessDenied("A trusted PasswordCredentialVerifier is required.")
    if auth_time.tzinfo is None:
        auth_time_utc = auth_time.replace(tzinfo=UTC)
    else:
        auth_time_utc = auth_time.astimezone(UTC)
    return VerifiedPasswordIdentity(
        user_id=user_id,
        auth_time=auth_time_utc,
        amr=frozenset({"pwd"}),
        _seal=_NATIVE_VERIFICATION_SEAL,
    )


@runtime_checkable
class IdentityProviderAdapter(Protocol):
    """Contract for future OIDC/IdP adapters (Keycloak or managed OIDC)."""

    @property
    def issuer(self) -> str: ...

    def verify_credential(self, credential: str) -> VerifiedIdentity: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedIdentity:
    """Immutable, provider-verified identity claims.

    Establishes *who* authenticated at an external provider. Confers no tenant,
    school, or platform authorization.
    """

    issuer: str
    subject: str
    audience: str
    auth_time: datetime
    email: str | None = None
    email_verified: bool = False
    amr: frozenset[str] = frozenset()
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _VERIFICATION_SEAL:
            raise AccessDenied("VerifiedIdentity can only be constructed by a trusted adapter.")
        object.__setattr__(self, "issuer", text_value(self.issuer, "issuer", 255))
        object.__setattr__(self, "subject", text_value(self.subject, "subject", 255))
        object.__setattr__(self, "audience", text_value(self.audience, "audience", 255))
        object.__setattr__(self, "auth_time", instant_value(self.auth_time, "auth_time"))
        if not isinstance(self.email_verified, bool):
            raise InvalidInput("email_verified must be a boolean.")
        if self.email is not None:
            object.__setattr__(self, "email", email_value(self.email).lower())
        elif self.email_verified:
            raise InvalidInput("email_verified cannot be True without email.")
        if not isinstance(self.amr, frozenset) or not all(
            isinstance(item, str) and item.strip() for item in self.amr
        ):
            raise InvalidInput("amr must be a frozenset of non-empty strings.")

    @property
    def has_mfa(self) -> bool:
        """Whether the provider asserted a multi-factor authentication method."""
        return bool(self.amr & {"mfa", "totp", "otp", "hwk", "webauthn"})


def build_verified_identity(
    adapter: IdentityProviderAdapter,
    *,
    issuer: str,
    subject: str,
    audience: str,
    auth_time: datetime,
    email: str | None = None,
    email_verified: bool = False,
    amr: Iterable[str] = (),
) -> VerifiedIdentity:
    """Construct a ``VerifiedIdentity`` on behalf of a trusted adapter."""
    if not isinstance(adapter, IdentityProviderAdapter):
        raise AccessDenied("A trusted IdentityProviderAdapter is required.")
    if issuer.strip() != adapter.issuer:
        raise AccessDenied("Token issuer does not match adapter issuer.")
    # Ensure auth_time is UTC-aware before validation.
    if auth_time.tzinfo is None:
        raise InvalidInput("auth_time must include a timezone.")
    auth_time_utc = auth_time.astimezone(UTC)
    return VerifiedIdentity(
        issuer=issuer,
        subject=subject,
        audience=audience,
        auth_time=auth_time_utc,
        email=email,
        email_verified=email_verified,
        amr=frozenset(item.strip() for item in amr),
        _seal=_VERIFICATION_SEAL,
    )
