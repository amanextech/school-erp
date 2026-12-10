"""Unit tests for M1B-A/B token hashing, session policy, and VerifiedIdentity contract."""

from datetime import UTC, datetime, timedelta

import pytest

from app.audit.denials import RateLimiter
from app.authn.contracts import (
    VerifiedEmailIdentity,
    VerifiedIdentity,
    VerifiedMobileIdentity,
    VerifiedPasswordIdentity,
    build_verified_email_identity,
    build_verified_identity,
    build_verified_mobile_identity,
    build_verified_password_identity,
)
from app.authn.csrf import issue_login_csrf_token, verify_login_csrf_token
from app.authn.emails import mask_email_address, normalize_email_address
from app.authn.otp import (
    compute_channel_otp_hmac,
    compute_otp_hmac,
    generate_otp_code,
    verify_channel_otp_hmac,
    verify_otp_hmac,
)
from app.authn.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    dummy_password_hash,
    needs_rehash,
    validate_password,
    verify_password,
)
from app.authn.phones import mask_mobile_number, normalize_mobile_number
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


def test_verified_identity_adapter_produces_immutable_claims() -> None:
    adapter = FakeIdentityAdapter()
    identity = adapter.verify_credential("sub:u-1|email:User@School.Test|verified:1|amr:pwd,mfa")
    assert identity.subject == "u-1"
    assert identity.email == "user@school.test"
    assert identity.email_verified is True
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


def test_mobile_number_normalization_and_masking() -> None:
    # Indian mobile numbers (local, leading zero, spaced/dashed, +91) normalize to E.164.
    for raw in ("9876543210", "09876543210", "+91 98765 43210", "+91-9876543210"):
        assert normalize_mobile_number(raw) == "+919876543210"

    # International mobile numbers with explicit country code are supported.
    assert normalize_mobile_number("+44 7911 123456") == "+447911123456"
    assert normalize_mobile_number("+1 415 555 2671") == "+14155552671"

    # Invalid, non-mobile, or oversized inputs are rejected.
    for bad in ("", "   ", "12345", "+91 22 2200 1234", "not-a-phone", "9" * 33, 9876543210):
        with pytest.raises(InvalidInput):
            normalize_mobile_number(bad)  # type: ignore[arg-type]

    assert mask_mobile_number("+919876543210") == "+91******3210"
    assert mask_mobile_number("+447911123456") == "+44******3456"


def test_otp_generation_hmac_binding_and_sealed_mobile_identity() -> None:
    codes = {generate_otp_code() for _ in range(10)}
    assert all(len(c) == 6 and c.isdigit() for c in codes)
    assert len(codes) >= 8

    hmac_reg = compute_otp_hmac(
        purpose="REGISTRATION",
        mobile_number="+919876543210",
        salt="salt-1",
        otp_code="123456",
    )
    assert verify_otp_hmac(
        purpose="REGISTRATION",
        mobile_number="+919876543210",
        salt="salt-1",
        otp_code="123456",
        expected_hmac=hmac_reg,
    )
    # Purpose, mobile number, salt, and format mismatches all fail.
    assert not verify_otp_hmac(
        purpose="LOGIN",
        mobile_number="+919876543210",
        salt="salt-1",
        otp_code="123456",
        expected_hmac=hmac_reg,
    )
    assert not verify_otp_hmac(
        purpose="REGISTRATION",
        mobile_number="+919876543211",
        salt="salt-1",
        otp_code="123456",
        expected_hmac=hmac_reg,
    )
    assert not verify_otp_hmac(
        purpose="REGISTRATION",
        mobile_number="+919876543210",
        salt="salt-1",
        otp_code="12345a",
        expected_hmac=hmac_reg,
    )

    with pytest.raises(AccessDenied):
        VerifiedMobileIdentity(user_id=1, auth_time=datetime.now(UTC), _seal=object())
    with pytest.raises(AccessDenied):
        build_verified_mobile_identity(object(), user_id=1, auth_time=datetime.now(UTC))  # type: ignore[arg-type]


def test_email_normalization_preserves_dots_plus_and_idna_and_masks() -> None:
    assert normalize_email_address("  Priya@Example.COM ") == "priya@example.com"
    assert normalize_email_address("principal@school.edu.in") == "principal@school.edu.in"
    # Gmail dots and + tags are never stripped.
    assert (
        normalize_email_address("Priya.Patel+admissions@Gmail.COM")
        == "priya.patel+admissions@gmail.com"
    )
    # IDNA Punycode domain normalization.
    assert normalize_email_address("User@münchen.de") == "user@xn--mnchen-3ya.de"
    assert normalize_email_address("User@xn--mnchen-3ya.de") == "user@xn--mnchen-3ya.de"

    for bad in ("", "   ", "not-an-email", "user@localhost", "a b@example.com", "a" * 250 + "@b.com", 123):
        with pytest.raises(InvalidInput):
            normalize_email_address(bad)  # type: ignore[arg-type]

    assert mask_email_address("priya@example.com") == "p***a@example.com"
    assert mask_email_address("ab@example.com") == "a*@example.com"
    assert mask_email_address("a@example.com") == "*@example.com"


def test_email_channel_otp_hmac_domain_separation_and_sealed_identity() -> None:
    hmac_email = compute_channel_otp_hmac(
        channel="EMAIL",
        purpose="REGISTRATION",
        target="priya@example.com",
        salt="salt-e1",
        otp_code="654321",
    )
    assert verify_channel_otp_hmac(
        channel="EMAIL",
        purpose="REGISTRATION",
        target="priya@example.com",
        salt="salt-e1",
        otp_code="654321",
        expected_hmac=hmac_email,
    )
    # Channel, purpose, target, and format mismatches fail.
    assert not verify_channel_otp_hmac(
        channel="MOBILE",
        purpose="REGISTRATION",
        target="priya@example.com",
        salt="salt-e1",
        otp_code="654321",
        expected_hmac=hmac_email,
    )
    assert not verify_channel_otp_hmac(
        channel="EMAIL",
        purpose="LOGIN",
        target="priya@example.com",
        salt="salt-e1",
        otp_code="654321",
        expected_hmac=hmac_email,
    )
    with pytest.raises(AccessDenied):
        VerifiedEmailIdentity(user_id=1, auth_time=datetime.now(UTC), _seal=object())
    with pytest.raises(AccessDenied):
        build_verified_email_identity(object(), user_id=1, auth_time=datetime.now(UTC))  # type: ignore[arg-type]


def test_auth010_password_strength_policy_rules() -> None:
    assert MIN_PASSWORD_LENGTH == 12
    assert MAX_PASSWORD_LENGTH == 128

    # 12-char lowercase, Unicode, and whitespace-padded passphrases are accepted without trimming.
    assert validate_password("alllowercase") == "alllowercase"
    assert validate_password("  શિક્ષણ પ્રણાલી 2026  ") == "  શિક્ષણ પ્રણાલી 2026  "
    max_pw = "a" * 126 + "bc"
    assert len(max_pw) == 128
    assert validate_password(max_pw) == max_pw

    # Too short (<12), too long (>128), common, and identifier-matching passwords are rejected
    # without leaking the password in exception text.
    bad_cases = [
        "elevenchars",
        "x" * 129,
        "password1234",
        "123456789012",
        "my_priya.patel_secret",
        "secret_kavita_pass",
        "9876543210_pass",
    ]
    for bad in bad_cases:
        with pytest.raises(InvalidInput) as exc_info:
            validate_password(
                bad,
                username="priya.patel",
                first_name="Priya",
                last_name="Patel",
                email="kavita@school.edu.in",
                mobile_number="+919876543210",
            )
        assert bad not in str(exc_info.value)


def test_auth021_shared_limiter_trusted_proxy_and_production_secrets(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.authn.abuse import (
        InMemorySharedRateLimiterBackend,
        RateLimiterUnavailable,
        SharedRateLimiter,
    )
    from app.authn.config import SecurityConfigurationError, validate_production_security_config
    from app.authn.proxy import TrustedProxyConfig, resolve_client_ip

    shared_backend = InMemorySharedRateLimiterBackend()
    inst1 = SharedRateLimiter(namespace="login", backend=shared_backend, window=60, per_key=2, per_actor=5, total=10)
    inst2 = SharedRateLimiter(namespace="login", backend=shared_backend, window=60, per_key=2, per_actor=5, total=10)
    assert inst1.admit("1.2.3.4", "alice") == 0
    assert inst2.admit("1.2.3.4", "alice") == 0
    assert inst1.is_limited("1.2.3.4", "alice") is True
    assert inst2.admit("1.2.3.4", "alice") is None

    class _BrokenBackend:
        def is_limited(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
            raise ConnectionError("Redis down")

        def increment(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
            raise ConnectionError("Redis down")

    broken = SharedRateLimiter(namespace="login", backend=_BrokenBackend())
    with pytest.raises(RateLimiterUnavailable):
        broken.is_limited("1.2.3.4", "alice")

    cfg = TrustedProxyConfig.from_env()
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.10"),
        headers={"x-forwarded-for": "203.0.113.99"},
    )
    assert resolve_client_ip(untrusted_req, cfg) == "198.51.100.10"  # type: ignore[arg-type]

    monkeypatch.setenv("SCHOOL_ERP_TRUSTED_PROXIES", "10.0.0.0/8")
    trusted_cfg = TrustedProxyConfig.from_env()
    proxied_req = SimpleNamespace(
        client=SimpleNamespace(host="10.1.2.3"),
        headers={"x-forwarded-for": "203.0.113.50, 10.1.2.1"},
    )
    assert resolve_client_ip(proxied_req, trusted_cfg) == "203.0.113.50"  # type: ignore[arg-type]

    monkeypatch.setenv("SCHOOL_ERP_ENV", "production")
    monkeypatch.delenv("SCHOOL_ERP_CSRF_SECRET", raising=False)
    monkeypatch.delenv("SCHOOL_ERP_OTP_SECRET", raising=False)
    with pytest.raises(SecurityConfigurationError):
        validate_production_security_config()

    monkeypatch.setenv("SCHOOL_ERP_CSRF_SECRET", "a" * 32)
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", "b" * 32)
    monkeypatch.setenv("SCHOOL_ERP_COOKIE_SECURE", "true")
    ok_cfg = validate_production_security_config()
    assert ok_cfg.environment == "production"
    assert ok_cfg.csrf_secret_configured is True
    assert ok_cfg.otp_secret_configured is True

    # F-11: production startup requires shared rate limiter when require_shared_limiter=True.
    with pytest.raises(SecurityConfigurationError):
        validate_production_security_config(has_shared_limiter=False, require_shared_limiter=True)
    assert (
        validate_production_security_config(has_shared_limiter=True, require_shared_limiter=True)
        .shared_limiter_configured
        is True
    )

    # F-11: overly broad trusted proxy network 0.0.0.0/0 is rejected.
    monkeypatch.setenv("SCHOOL_ERP_TRUSTED_PROXIES", "0.0.0.0/0")
    with pytest.raises(SecurityConfigurationError):
        validate_production_security_config()
    monkeypatch.delenv("SCHOOL_ERP_TRUSTED_PROXIES", raising=False)

    # F-06: SharedRateLimiter has no global cross-user DoS bucket by default.
    from app.authn.abuse import InMemorySharedRateLimiterBackend, SharedRateLimiter

    no_global = SharedRateLimiter(
        namespace="login_f06", backend=InMemorySharedRateLimiterBackend(), per_key=2, per_actor=2
    )
    assert no_global.admit("192.0.2.1", "user1") is not None
    assert no_global.admit("192.0.2.1", "user1") is not None
    assert no_global.admit("192.0.2.1", "user1") is None
    assert no_global.admit("192.0.2.2", "user2") is not None
