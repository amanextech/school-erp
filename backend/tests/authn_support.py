"""Test-only fake OIDC adapter; never imported or reachable from ``app/``."""

from __future__ import annotations

from datetime import UTC, datetime

from app.authn.contracts import (
    EmailDeliveryResult,
    SmsDeliveryResult,
    VerifiedIdentity,
    build_verified_identity,
)


class FakeIdentityAdapter:
    """In-memory ``IdentityProviderAdapter`` for M1B-B tests."""

    def __init__(self, issuer: str = "https://idp.example.test", audience: str = "school-erp"):
        self._issuer = issuer
        self._audience = audience

    @property
    def issuer(self) -> str:
        return self._issuer

    def verify_credential(self, credential: str) -> VerifiedIdentity:
        # Format for tests only: "sub:<subject>|email:<email>|verified:<0|1>|amr:<a,b>"
        parts = dict(item.split(":", 1) for item in credential.split("|") if ":" in item)
        amr = [x for x in parts.get("amr", "").split(",") if x]
        return build_verified_identity(
            self,
            issuer=self._issuer,
            subject=parts["sub"],
            audience=self._audience,
            auth_time=datetime.now(UTC),
            email=parts.get("email"),
            email_verified=parts.get("verified") == "1",
            amr=amr,
        )


class FakeSmsDeliveryAdapter:
    """In-memory ``SmsDeliveryAdapter`` for AUTH-007 tests; never reachable from ``app/``."""

    def __init__(self, provider_name: str = "test-sms") -> None:
        self._provider_name = provider_name
        self.sent: list[dict[str, object]] = []
        self.recovery_sent: list[dict[str, object]] = []
        self.invitations_sent: list[dict[str, object]] = []
        self.next_status: str = "SENT"
        self.raise_on_send: Exception | None = None

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def send_otp(
        self,
        *,
        mobile_number: str,
        otp_code: str,
        purpose: str,
        expires_in_seconds: int,
    ) -> SmsDeliveryResult:
        if self.raise_on_send is not None:
            raise self.raise_on_send
        if self.next_status != "SENT":
            return SmsDeliveryResult(status=self.next_status, error_code=self.next_status)
        self.sent.append(
            {
                "mobile_number": mobile_number,
                "otp_code": otp_code,
                "purpose": purpose,
                "expires_in_seconds": expires_in_seconds,
            }
        )
        return SmsDeliveryResult(
            status="SENT",
            provider_message_id=f"msg-{len(self.sent)}",
        )

    def send_password_recovery(
        self,
        *,
        mobile_number: str,
        reset_token: str,
        expires_in_seconds: int,
    ) -> SmsDeliveryResult:
        if self.raise_on_send is not None:
            raise self.raise_on_send
        if self.next_status != "SENT":
            return SmsDeliveryResult(status=self.next_status, error_code=self.next_status)
        self.recovery_sent.append(
            {
                "mobile_number": mobile_number,
                "reset_token": reset_token,
                "expires_in_seconds": expires_in_seconds,
            }
        )
        return SmsDeliveryResult(
            status="SENT",
            provider_message_id=f"rec-sms-{len(self.recovery_sent)}",
        )


class FakeEmailDeliveryAdapter:
    """In-memory ``EmailDeliveryAdapter`` for AUTH-009 tests; never reachable from ``app/``."""

    def __init__(self, provider_name: str = "test-email") -> None:
        self._provider_name = provider_name
        self.sent: list[dict[str, object]] = []
        self.recovery_sent: list[dict[str, object]] = []
        self.invitations_sent: list[dict[str, object]] = []
        self.next_status: str = "SENT"
        self.raise_on_send: Exception | None = None

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def send_otp(
        self,
        *,
        email: str,
        otp_code: str,
        purpose: str,
        expires_in_seconds: int,
    ) -> EmailDeliveryResult:
        if self.raise_on_send is not None:
            raise self.raise_on_send
        if self.next_status != "SENT":
            return EmailDeliveryResult(status=self.next_status, error_code=self.next_status)
        self.sent.append(
            {
                "email": email,
                "otp_code": otp_code,
                "purpose": purpose,
                "expires_in_seconds": expires_in_seconds,
            }
        )
        return EmailDeliveryResult(
            status="SENT",
            provider_message_id=f"email-{len(self.sent)}",
        )

    def send_password_recovery(
        self,
        *,
        email: str,
        reset_token: str,
        expires_in_seconds: int,
    ) -> EmailDeliveryResult:
        if self.raise_on_send is not None:
            raise self.raise_on_send
        if self.next_status != "SENT":
            return EmailDeliveryResult(status=self.next_status, error_code=self.next_status)
        self.recovery_sent.append(
            {
                "email": email,
                "reset_token": reset_token,
                "expires_in_seconds": expires_in_seconds,
            }
        )
        return EmailDeliveryResult(
            status="SENT",
            provider_message_id=f"rec-email-{len(self.recovery_sent)}",
        )

    def send_operator_invitation(
        self,
        *,
        email: str,
        invitation_token: str,
        expires_in_seconds: int,
    ) -> EmailDeliveryResult:
        if self.raise_on_send is not None:
            raise self.raise_on_send
        if self.next_status != "SENT":
            return EmailDeliveryResult(status=self.next_status, error_code=self.next_status)
        self.invitations_sent.append(
            {
                "email": email,
                "invitation_token": invitation_token,
                "expires_in_seconds": expires_in_seconds,
            }
        )
        return EmailDeliveryResult(
            status="SENT",
            provider_message_id=f"inv-email-{len(self.invitations_sent)}",
        )
