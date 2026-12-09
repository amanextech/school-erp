"""Test-only fake OIDC adapter; never imported or reachable from ``app/``."""

from __future__ import annotations

from datetime import UTC, datetime

from app.authn.contracts import VerifiedIdentity, build_verified_identity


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
