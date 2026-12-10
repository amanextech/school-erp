"""F-10: expiry is enforced at use, and the maintenance operation tidies state safely."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from sqlalchemy import func, select

from app.audit.models import PlatformAuditEvent
from app.authn import maintenance
from app.authn.models import (
    ContactLinkChallenge,
    EmailOtpChallenge,
    MobileRegistrationIntent,
    PasswordRecoveryToken,
)
from app.authn.otp import attempt_email_challenge_verification, compute_channel_otp_hmac
from app.authn.tokens import generate_token
from app.authz.models import UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import service_transaction
from tests.test_authn_accounts import Sessions, _csrf_post, _make_auth_client

PW = "AutumnMapleRiver!2026"


def _user(client, authority) -> int:
    reg = _csrf_post(
        client,
        "/api/v1/auth/register/username",
        json={
            "first_name": "Mia",
            "last_name": "Tidy",
            "username": "mia.tidy",
            "password": PW,
            "password_confirmation": PW,
        },
    )
    assert reg.status_code == 201
    return int(reg.json()["user_id"])


def _seed_expired(authority, user_id: int, *, tokens: int = 1) -> tuple[list[str], str]:
    """Insert expired-but-still-PENDING rows of every kind; return recovery tokens + OTP."""
    plain_tokens: list[str] = []
    with authority() as s, s.begin():
        now = s.scalar(select(UTC_NOW))
        created, expired = now - timedelta(hours=2), now - timedelta(hours=1)
        for _ in range(tokens):
            plain, digest = generate_token()
            plain_tokens.append(plain)
            s.add(
                PasswordRecoveryToken(
                    user_id=user_id, channel="EMAIL", token_hash=digest, status="PENDING",
                    created_at=created, expires_at=expired, cooldown_until=expired,
                )
            )
        salt = "s" * 16
        s.add(
            EmailOtpChallenge(
                purpose="LOGIN", email="mia.tidy@school.edu.in", user_id=user_id,
                otp_salt=salt,
                otp_hmac=compute_channel_otp_hmac(
                    channel="EMAIL", purpose="LOGIN", target="mia.tidy@school.edu.in",
                    salt=salt, otp_code="123456",
                ),
                status="PENDING", created_at=created, expires_at=expired,
                resend_available_at=expired,
            )
        )
        s.add(
            ContactLinkChallenge(
                user_id=user_id, channel="EMAIL", target_value="x@school.edu.in",
                otp_salt=salt, otp_hmac=b"\x00" * 32, status="PENDING",
                created_at=created, expires_at=expired,
            )
        )
        s.add(
            MobileRegistrationIntent(
                intent_token_hash=generate_token()[1], first_name="A", last_name="B",
                mobile_number="+919876543210", status="PENDING_OTP",
                created_at=created, expires_at=expired,
            )
        )
    return plain_tokens, "123456"


def _statuses(authority, model) -> list[str]:
    with authority() as s:
        return sorted(s.scalars(select(model.status)))


def test_expired_artifacts_are_rejected_before_and_after_cleanup(sessions: Sessions) -> None:
    client = _make_auth_client(sessions)
    authority = sessions.kw["info"]["authority"]
    user_id = _user(client, authority)
    tokens, otp = _seed_expired(authority, user_id)

    def reset(token: str) -> int:
        new = "WinterCedarValley!2026"
        return _csrf_post(
            client,
            "/api/v1/auth/password/reset",
            json={"token": token, "new_password": new, "new_password_confirmation": new},
        ).status_code

    # Expiry is enforced at use even though nothing cleaned the PENDING rows.
    assert _statuses(authority, PasswordRecoveryToken) == ["PENDING"]
    assert reset(tokens[0]) == 401
    with authority() as s, service_transaction(s):
        ok, _ = attempt_email_challenge_verification(
            s, purpose="LOGIN", email="mia.tidy@school.edu.in", otp_code=otp
        )
        assert ok is False

    # Cleanup, then replay is still rejected and nothing was ever consumed.
    with authority() as s:
        audit_before = s.scalar(select(func.count()).select_from(PlatformAuditEvent))
        s.rollback()
        counts = maintenance.expire_authentication_artifacts(s)
    assert counts["mobile_registration_intent"] == 1
    assert counts["contact_link_challenge"] == 1
    # The rejected reset already moved its own token to EXPIRED at the point of use.
    assert counts["password_recovery_token"] == 0
    assert _statuses(authority, PasswordRecoveryToken) == ["EXPIRED"]
    assert reset(tokens[0]) == 401
    assert "CONSUMED" not in _statuses(authority, PasswordRecoveryToken)
    with authority() as s:
        assert s.scalar(select(func.count()).select_from(PlatformAuditEvent)) == audit_before


def test_cleanup_is_idempotent_bounded_and_skips_live_rows(sessions: Sessions) -> None:
    client = _make_auth_client(sessions)
    authority = sessions.kw["info"]["authority"]
    user_id = _user(client, authority)
    _seed_expired(authority, user_id, tokens=5)
    live_plain, live_digest = generate_token()
    with authority() as s, s.begin():
        now = s.scalar(select(UTC_NOW))
        s.add(
            PasswordRecoveryToken(
                user_id=user_id, channel="EMAIL", token_hash=live_digest, status="PENDING",
                expires_at=now + timedelta(hours=1), cooldown_until=now + timedelta(minutes=1),
            )
        )
    with authority() as s:
        first = maintenance.expire_authentication_artifacts(s, batch_size=2)
    assert first["password_recovery_token"] == 2  # bounded per call
    with authority() as s:
        second = maintenance.expire_authentication_artifacts(s, batch_size=100)
    assert second["password_recovery_token"] == 3
    with authority() as s:
        third = maintenance.expire_authentication_artifacts(s)
    assert set(third.values()) == {0}  # repeat is a no-op
    assert _statuses(authority, PasswordRecoveryToken).count("PENDING") == 1  # live row kept
    with authority() as s:
        row = s.scalar(select(PasswordRecoveryToken).where(PasswordRecoveryToken.status == "EXPIRED"))
        assert row.row_version >= 2
        assert s.scalar(select(func.count()).select_from(UserAccount)) >= 1  # nothing deleted


def test_concurrent_cleanup_never_double_counts(sessions: Sessions) -> None:
    client = _make_auth_client(sessions)
    authority = sessions.kw["info"]["authority"]
    user_id = _user(client, authority)
    _seed_expired(authority, user_id, tokens=12)
    barrier = Barrier(3)

    def run() -> int:
        with authority() as s:
            barrier.wait()
            return maintenance.expire_authentication_artifacts(s, batch_size=4)[
                "password_recovery_token"
            ]

    with ThreadPoolExecutor(3) as pool:
        done = sorted(pool.map(lambda _: run(), range(3)))
    with authority() as s:
        rest = maintenance.expire_authentication_artifacts(s, batch_size=50)
    assert sum(done) + rest["password_recovery_token"] == 12
    assert set(_statuses(authority, PasswordRecoveryToken)) == {"EXPIRED"}
