"""Unit tests for M1B-A/B token hashing, session policy, and VerifiedIdentity contract."""

from datetime import UTC, datetime, timedelta

import pytest

from app.audit.denials import RateLimiter
from app.authn.contracts import (
    VerifiedIdentity,
    VerifiedPasswordIdentity,
    build_verified_identity,
    build_verified_password_identity,
)
from app.authn.csrf import issue_login_csrf_token, verify_login_csrf_token
from app.authn.passwords import dummy_password_hash, needs_rehash, verify_password
from app.authn.policy import SessionPolicy
from app.authn.tokens import generate_token, hash_token, tokens_match
from app.errors import AccessDenied, InvalidInput
from tests.authn_support import FakeIdentityAdapter


def test_generated_tokens_are_unique_and_hashed() -> None:
    t1, d1 = generate_token()
    t2, d2 = generate_token()
    assert t1 != t2
    assert d1 != d2
    assert len(d1) == 32
    assert t1.encode("utf-8") not in d1
    assert tokens_match(t1, d1)
    assert not tokens_match(t2, d1)
    assert not tokens_match("", d1)


def test_hash_token_rejects_empty() -> None:
    with pytest.raises(ValueError):
        hash_token("")


def test_session_policy_rejects_invalid_timeouts_and_touch_intervals() -> None:
    with pytest.raises(ValueError):
        SessionPolicy(absolute_timeout=timedelta(0))
    with pytest.raises(ValueError):
        SessionPolicy(idle_timeout=timedelta(seconds=-1))
    with pytest.raises(ValueError):
        SessionPolicy(touch_interval=timedelta(seconds=-1))
    with pytest.raises(ValueError):
        SessionPolicy(idle_timeout=timedelta(minutes=5), touch_interval=timedelta(minutes=5))
    policy = SessionPolicy(
        absolute_timeout=timedelta(hours=4),
        idle_timeout=None,
        touch_interval=timedelta(minutes=2),
    )
    assert policy.idle_timeout is None


def test_verified_identity_cannot_be_forged_without_adapter_seal() -> None:
    with pytest.raises(AccessDenied):
        VerifiedIdentity(
            issuer="https://idp.example.test",
            subject="sub-1",
            audience="school-erp",
            auth_time=datetime.now(UTC),
            _seal=object(),
        )


def test_build_verified_identity_rejects_untrusted_adapter_or_mismatch() -> None:
    with pytest.raises(AccessDenied):
        build_verified_identity(
            object(),  # type: ignore[arg-type]
            issuer="https://idp.example.test",
            subject="sub-1",
            audience="school-erp",
            auth_time=datetime.now(UTC),
        )

    adapter = FakeIdentityAdapter(issuer="https://idp.example.test")
    with pytest.raises(AccessDenied):
        build_verified_identity(
            adapter,
            issuer="https://other.example.test",
            subject="sub-1",
            audience="school-erp",
            auth_time=datetime.now(UTC),
        )

    with pytest.raises(InvalidInput):
        build_verified_identity(
            adapter,
            issuer="https://idp.example.test",
            subject="sub-1",
            audience="school-erp",
            auth_time=datetime.now(UTC),
            email=None,
            email_verified=True,
        )


def test_verified_identity_adapter_produces_immutable_mfa_aware_claims() -> None:
    adapter = FakeIdentityAdapter()
    identity = adapter.verify_credential("sub:u-1|email:User@School.Test|verified:1|amr:pwd,mfa")
    assert identity.subject == "u-1"
    assert identity.email == "user@school.test"
    assert identity.email_verified is True
    assert identity.has_mfa is True
    with pytest.raises(AttributeError):
        identity.subject = "tampered"  # type: ignore[misc]


def test_verified_password_identity_cannot_be_forged() -> None:
    with pytest.raises(AccessDenied):
        VerifiedPasswordIdentity(
            user_id=1,
            auth_time=datetime.now(UTC),
            _seal=object(),
        )
    with pytest.raises(AccessDenied):
        build_verified_password_identity(
            object(),  # type: ignore[arg-type]
            user_id=1,
            auth_time=datetime.now(UTC),
        )


def test_dummy_password_hash_matches_active_argon2id_parameters() -> None:
    digest = dummy_password_hash()
    assert digest.startswith("$argon2id$")
    assert needs_rehash(digest) is False
    assert verify_password(digest, "not-the-dummy-secret") is False


def test_login_csrf_token_binding_and_expiration() -> None:
    nonce, token, expires_at = issue_login_csrf_token(ttl_seconds=60)
    assert expires_at > datetime.now(UTC)
    assert verify_login_csrf_token(token, nonce, ttl_seconds=60) is True
    assert verify_login_csrf_token(token, "wrong-nonce", ttl_seconds=60) is False
    assert verify_login_csrf_token(None, nonce, ttl_seconds=60) is False
    assert verify_login_csrf_token(token, None, ttl_seconds=60) is False
    assert verify_login_csrf_token(token + "tamper", nonce, ttl_seconds=60) is False
    assert verify_login_csrf_token(token, nonce, ttl_seconds=-1) is False


def test_rate_limiter_is_limited_checks_without_mutating() -> None:
    limiter = RateLimiter(window=60, per_key=2, per_actor=3, total=5)
    assert limiter.is_limited("1.2.3.4", "alice") is False
    assert limiter.admit("1.2.3.4", "alice") == 0
    assert limiter.is_limited("1.2.3.4", "alice") is False
    assert limiter.admit("1.2.3.4", "alice") == 0
    assert limiter.is_limited("1.2.3.4", "alice") is True
    # Different key for same actor is still allowed up to per_actor=3.
    assert limiter.is_limited("1.2.3.4", "bob") is False
