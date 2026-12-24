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
_MOBILE_VERIFICATION_SEAL = object()
_EMAIL_VERIFICATION_SEAL = object()


@runtime_checkable
class PasswordCredentialVerifier(Protocol):
    """Contract for trusted native username/password verification services."""

    @property
    def method(self) -> str: ...


@runtime_checkable
class MobileOtpService(Protocol):
    """Boundary contract for AUTH-007 OTP issuance, SMS delivery, and verification."""

    @property
    def provider_name(self) -> str: ...

    def issue_registration_otp(self, *, intent_id: int, mobile_number: str) -> int: ...

    def verify_registration_otp(
        self, *, intent_id: int, otp_code: str
    ) -> bool: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class SmsDeliveryResult:
    """Outcome of attempting to hand off an OTP SMS to an external provider."""

    status: str  # "SENT" | "REJECTED" | "TEMPORARY_FAILURE" | "TIMEOUT"
    provider_message_id: str | None = None
    error_code: str | None = None


@runtime_checkable
class SmsDeliveryAdapter(Protocol):
    """Provider-independent SMS delivery interface (no live vendor coupled here)."""

    @property
    def provider_name(self) -> str: ...

    def send_otp(
        self,
        *,
        mobile_number: str,
        otp_code: str,
        purpose: str,
        expires_in_seconds: int,
    ) -> SmsDeliveryResult: ...

    def send_password_recovery(
        self,
        *,
        mobile_number: str,
        reset_token: str,
        expires_in_seconds: int,
    ) -> SmsDeliveryResult: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class EmailDeliveryResult:
    """Outcome of attempting to hand off an OTP email to an external provider (AUTH-009)."""

    status: str  # "SENT" | "REJECTED" | "TEMPORARY_FAILURE" | "TIMEOUT"
    provider_message_id: str | None = None
    error_code: str | None = None


@runtime_checkable
class EmailDeliveryAdapter(Protocol):
    """Provider-independent email delivery interface for AUTH-009 (no live vendor coupled)."""

    @property
    def provider_name(self) -> str: ...

    def send_otp(
        self,
        *,
        email: str,
        otp_code: str,
        purpose: str,
        expires_in_seconds: int,
    ) -> EmailDeliveryResult: ...

    def send_password_recovery(
        self,
        *,
        email: str,
        reset_token: str,
        expires_in_seconds: int,
    ) -> EmailDeliveryResult: ...

    def send_operator_invitation(
        self,
        *,
        email: str,
        invitation_token: str,
        expires_in_seconds: int,
    ) -> EmailDeliveryResult: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class SecurityNoticeResult:
    status: str  # "SENT" | "REJECTED" | "TEMPORARY_FAILURE" | "TIMEOUT"


@runtime_checkable
class AccountActivationSender(Protocol):
    """Optional capability of an email adapter: send a first-time activation (AUTH-033)."""

    def send_activation(
        self, *, email: str, activation_token: str, otp_code: str, expires_in_seconds: int
    ) -> EmailDeliveryResult: ...


@runtime_checkable
class SecurityNoticeSender(Protocol):
    """Optional capability of an email or SMS adapter: tell a contact its account changed.

    Kept apart from the delivery protocols so an adapter without it stays usable. The
    message carries an event code only; it never contains a code, token or contact value.
    """

    def send_security_notice(self, *, destination: str, notice: str) -> SecurityNoticeResult: ...


@runtime_checkable
class MobileOtpVerifier(Protocol):
    """Contract for trusted mobile OTP verification services."""

    @property
    def method(self) -> str: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedMobileIdentity:
    """Immutable, sealed outcome of mobile OTP verification."""

    user_id: int
    auth_time: datetime
    amr: frozenset[str] = frozenset({"otp"})
    proof_marker: str | None = field(default=None, repr=False, compare=False)
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _MOBILE_VERIFICATION_SEAL:
            raise AccessDenied(
                "VerifiedMobileIdentity can only be constructed by a trusted verifier."
            )
        if not isinstance(self.user_id, int) or isinstance(self.user_id, bool) or self.user_id < 1:
            raise InvalidInput("user_id must be a positive integer.")
        object.__setattr__(self, "auth_time", instant_value(self.auth_time, "auth_time"))
        if not isinstance(self.amr, frozenset) or not all(
            isinstance(item, str) and item.strip() for item in self.amr
        ):
            raise InvalidInput("amr must be a frozenset of non-empty strings.")


def build_verified_mobile_identity(
    verifier: MobileOtpVerifier,
    *,
    user_id: int,
    auth_time: datetime,
    proof_marker: str | None = None,
) -> VerifiedMobileIdentity:
    """Construct a ``VerifiedMobileIdentity`` on behalf of a trusted OTP verifier."""
    if not isinstance(verifier, MobileOtpVerifier) or verifier.method != "mobile_otp":
        raise AccessDenied("A trusted MobileOtpVerifier is required.")
    if auth_time.tzinfo is None:
        auth_time_utc = auth_time.replace(tzinfo=UTC)
    else:
        auth_time_utc = auth_time.astimezone(UTC)
    return VerifiedMobileIdentity(
        user_id=user_id,
        auth_time=auth_time_utc,
        amr=frozenset({"otp"}),
        proof_marker=proof_marker,
        _seal=_MOBILE_VERIFICATION_SEAL,
    )


@runtime_checkable
class EmailOtpVerifier(Protocol):
    """Contract for trusted email OTP verification services."""

    @property
    def method(self) -> str: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedEmailIdentity:
    """Immutable, sealed outcome of email OTP verification."""

    user_id: int
    auth_time: datetime
    amr: frozenset[str] = frozenset({"otp"})
    proof_marker: str | None = field(default=None, repr=False, compare=False)
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _EMAIL_VERIFICATION_SEAL:
            raise AccessDenied(
                "VerifiedEmailIdentity can only be constructed by a trusted verifier."
            )
        if not isinstance(self.user_id, int) or isinstance(self.user_id, bool) or self.user_id < 1:
            raise InvalidInput("user_id must be a positive integer.")
        object.__setattr__(self, "auth_time", instant_value(self.auth_time, "auth_time"))
        if not isinstance(self.amr, frozenset) or not all(
            isinstance(item, str) and item.strip() for item in self.amr
        ):
            raise InvalidInput("amr must be a frozenset of non-empty strings.")


def build_verified_email_identity(
    verifier: EmailOtpVerifier,
    *,
    user_id: int,
    auth_time: datetime,
    proof_marker: str | None = None,
) -> VerifiedEmailIdentity:
    """Construct a ``VerifiedEmailIdentity`` on behalf of a trusted email OTP verifier."""
    if not isinstance(verifier, EmailOtpVerifier) or verifier.method != "email_otp":
        raise AccessDenied("A trusted EmailOtpVerifier is required.")
    if auth_time.tzinfo is None:
        auth_time_utc = auth_time.replace(tzinfo=UTC)
    else:
        auth_time_utc = auth_time.astimezone(UTC)
    return VerifiedEmailIdentity(
        user_id=user_id,
        auth_time=auth_time_utc,
        amr=frozenset({"otp"}),
        proof_marker=proof_marker,
        _seal=_EMAIL_VERIFICATION_SEAL,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifiedPasswordIdentity:
    """Immutable, sealed outcome of native username/password verification.

    Establishes *who* authenticated via ``PasswordCredential``. Confers no
    tenant, school, or platform authorization.
    """

    user_id: int
    auth_time: datetime
    amr: frozenset[str] = frozenset({"pwd"})
    proof_marker: str | None = field(default=None, repr=False, compare=False)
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
    proof_marker: str | None = None,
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
        proof_marker=proof_marker,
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
