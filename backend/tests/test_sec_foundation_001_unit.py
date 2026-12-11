"""SECURITY-FOUNDATION-001 unit tests (no database).

SEC-BOT-001  Turnstile configuration policy, server-side verification and HTTP refusals.
SEC-APP-001  API browser security headers.

Provider calls here use a controlled test double (``FakeSiteverify``); the opt-in real
Cloudflare check lives in ``test_turnstile_provider.py``.
"""

from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.authn.config import SecurityConfigurationError
from app.authn.turnstile import (
    OFFICIAL_VERIFY_URL,
    TOKEN_HEADER,
    ProviderUnavailable,
    TurnstileAction,
    TurnstileConfig,
    TurnstileVerifier,
    is_test_secret,
)
from app.db.session import get_authority_session, get_session
from app.main import create_app

PASS_SECRET = "1x0000000000000000000000000000000AA"
REAL_LOOKING_SECRET = "0x4AAAAAAAsyntheticSecretValueForTests000"  # synthetic, not a credential
DUMMY_TOKEN = "XXXX.DUMMY.TOKEN.XXXX"


class FakeSiteverify:
    """Records requests and replies with a scripted Siteverify answer."""

    def __init__(self, reply=None, *, status: int = 200, raw: bytes | None = None, exc: Exception | None = None):
        self.reply = reply if reply is not None else {"success": True, "hostname": "erp.example.com", "action": "login", "error-codes": []}
        self.status = status
        self.raw = raw
        self.exc = exc
        self.calls: list[tuple[str, bytes, float]] = []

    def __call__(self, url: str, body: bytes, timeout: float):
        self.calls.append((url, body, timeout))
        if self.exc is not None:
            raise self.exc
        return self.status, self.raw if self.raw is not None else json.dumps(self.reply).encode()


def _real_config(**overrides) -> TurnstileConfig:
    values = dict(
        enabled=True,
        secret_key=REAL_LOOKING_SECRET,
        expected_hostnames=frozenset({"erp.example.com"}),
        timeout_seconds=5.0,
        test_secret=False,
    )
    values.update(overrides)
    return TurnstileConfig(**values)


def _first_use():
    seen: set[str] = set()

    def guard(digest: str) -> bool:
        if digest in seen:
            return False
        seen.add(digest)
        return True

    return guard


# --------------------------------------------------------------------------- configuration


STRICT_BASE = {
    "SCHOOL_ERP_ENV": "production",
    "SCHOOL_ERP_TURNSTILE_MODE": "enforce",
    "SCHOOL_ERP_TURNSTILE_SECRET_KEY": REAL_LOOKING_SECRET,
    "SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES": "erp.example.com",
}


@pytest.mark.parametrize("env", ["production", "staging"])
def test_strict_environment_refuses_disabled_bot_protection(env):
    with pytest.raises(SecurityConfigurationError, match="bot protection is required"):
        TurnstileConfig.from_env({"SCHOOL_ERP_ENV": env})
    with pytest.raises(SecurityConfigurationError):
        TurnstileConfig.from_env({"SCHOOL_ERP_ENV": env, "SCHOOL_ERP_TURNSTILE_MODE": "off"})


@pytest.mark.parametrize(
    "secret",
    [
        "1x0000000000000000000000000000000AA",
        "2x0000000000000000000000000000000AA",
        "3x0000000000000000000000000000000AA",
    ],
)
def test_strict_environment_rejects_official_test_secrets(secret):
    assert is_test_secret(secret)
    with pytest.raises(SecurityConfigurationError, match="test secret"):
        TurnstileConfig.from_env({**STRICT_BASE, "SCHOOL_ERP_TURNSTILE_SECRET_KEY": secret})


def test_strict_environment_requires_secret_and_hostnames():
    with pytest.raises(SecurityConfigurationError, match="SECRET_KEY is required"):
        TurnstileConfig.from_env({**STRICT_BASE, "SCHOOL_ERP_TURNSTILE_SECRET_KEY": ""})
    with pytest.raises(SecurityConfigurationError, match="EXPECTED_HOSTNAMES is required"):
        TurnstileConfig.from_env({**STRICT_BASE, "SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES": ""})


def test_strict_environment_refuses_verify_url_override():
    with pytest.raises(SecurityConfigurationError, match="may not be overridden"):
        TurnstileConfig.from_env({**STRICT_BASE, "SCHOOL_ERP_TURNSTILE_VERIFY_URL": "http://127.0.0.1:9/x"})


def test_strict_environment_accepts_complete_real_configuration():
    config = TurnstileConfig.from_env(STRICT_BASE)
    assert config.enabled and not config.test_secret
    assert config.verify_url == OFFICIAL_VERIFY_URL
    assert config.expected_hostnames == frozenset({"erp.example.com"})


def test_development_defaults_to_off_and_allows_test_secret():
    assert TurnstileConfig.from_env({"SCHOOL_ERP_ENV": "development"}).enabled is False
    cfg = TurnstileConfig.from_env(
        {"SCHOOL_ERP_ENV": "test", "SCHOOL_ERP_TURNSTILE_MODE": "enforce", "SCHOOL_ERP_TURNSTILE_SECRET_KEY": PASS_SECRET}
    )
    assert cfg.enabled and cfg.test_secret


def test_development_verify_url_may_only_be_a_local_stub():
    base = {"SCHOOL_ERP_ENV": "development", "SCHOOL_ERP_TURNSTILE_MODE": "enforce", "SCHOOL_ERP_TURNSTILE_SECRET_KEY": PASS_SECRET}
    ok = TurnstileConfig.from_env({**base, "SCHOOL_ERP_TURNSTILE_VERIFY_URL": "http://127.0.0.1:8765/siteverify"})
    assert ok.verify_url.startswith("http://127.0.0.1")
    with pytest.raises(SecurityConfigurationError, match="local stub"):
        TurnstileConfig.from_env({**base, "SCHOOL_ERP_TURNSTILE_VERIFY_URL": "https://evil.example.net/siteverify"})


@pytest.mark.parametrize("value", ["0", "0.5", "11", "abc"])
def test_timeout_must_be_bounded(value):
    with pytest.raises(SecurityConfigurationError):
        TurnstileConfig.from_env({**STRICT_BASE, "SCHOOL_ERP_TURNSTILE_TIMEOUT_SECONDS": value})


def test_unknown_mode_is_refused():
    with pytest.raises(SecurityConfigurationError):
        TurnstileConfig.from_env({"SCHOOL_ERP_ENV": "development", "SCHOOL_ERP_TURNSTILE_MODE": "bypass"})


def test_secret_never_appears_in_repr():
    config = _real_config()
    assert REAL_LOOKING_SECRET not in repr(config)
    assert "[REDACTED]" in repr(config)


def test_create_app_refuses_production_without_bot_protection(monkeypatch):
    monkeypatch.setenv("SCHOOL_ERP_ENV", "production")
    monkeypatch.setenv("SCHOOL_ERP_CSRF_SECRET", "s" * 16 + "Z" * 32)
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", "o" * 16 + "Q" * 32)
    monkeypatch.delenv("SCHOOL_ERP_TURNSTILE_MODE", raising=False)
    from app.authn.abuse import InMemorySharedRateLimiterBackend

    with pytest.raises(SecurityConfigurationError, match="bot protection is required"):
        create_app(rate_limiter_backend=InMemorySharedRateLimiterBackend())


# --------------------------------------------------------------------------- verifier


def _verify(fake, *, config=None, token=DUMMY_TOKEN, action=TurnstileAction.LOGIN, guard=None):
    verifier = TurnstileVerifier(config or _real_config(), transport=fake, replay_guard=guard or _first_use())
    return verifier.verify(token, action=action, remote_ip="203.0.113.7")


def test_successful_verification_sends_expected_form():
    fake = FakeSiteverify()
    result = _verify(fake)
    assert result.ok and result.reason == "VERIFIED"
    url, body, timeout = fake.calls[0]
    assert url == OFFICIAL_VERIFY_URL and timeout == 5.0
    form = dict(pair.split("=", 1) for pair in body.decode().split("&"))
    assert form["response"] == DUMMY_TOKEN
    assert form["remoteip"] == "203.0.113.7"
    assert len(form["idempotency_key"]) == 36


def test_missing_and_malformed_tokens_never_reach_provider():
    fake = FakeSiteverify()
    assert _verify(fake, token="").reason == "TOKEN_MISSING"
    assert _verify(fake, token="x" * 2049).reason == "TOKEN_MALFORMED"
    assert _verify(fake, token="bad token<script>").reason == "TOKEN_MALFORMED"
    assert fake.calls == []


def test_invalid_token_is_refused():
    fake = FakeSiteverify({"success": False, "error-codes": ["invalid-input-response"]})
    assert _verify(fake).reason == "TOKEN_INVALID"


def test_expired_or_duplicate_token_is_refused():
    fake = FakeSiteverify({"success": False, "error-codes": ["timeout-or-duplicate"]})
    assert _verify(fake).reason == "TOKEN_EXPIRED_OR_DUPLICATE"


def test_local_replay_is_refused_before_provider_call():
    fake = FakeSiteverify()
    guard = _first_use()
    assert _verify(fake, guard=guard).ok
    second = _verify(fake, guard=guard)
    assert not second.ok and second.reason == "TOKEN_REPLAYED"
    assert len(fake.calls) == 1


def test_test_secret_skips_only_the_local_replay_guard():
    # Cloudflare's test site keys issue one constant dummy token; with a test secret (refused
    # in staging/production) the local guard is skipped and Siteverify still decides.
    test_config = _real_config(secret_key=PASS_SECRET, test_secret=True)
    guard = _first_use()
    fake = FakeSiteverify({"success": True, "hostname": "example.com"})
    assert _verify(fake, config=test_config, guard=guard).ok
    assert _verify(fake, config=test_config, guard=guard).ok
    assert len(fake.calls) == 2
    refused = FakeSiteverify({"success": False, "error-codes": ["invalid-input-response"]})
    assert _verify(refused, config=test_config, guard=guard).reason == "TOKEN_INVALID"
    assert _verify(FakeSiteverify(), config=test_config, token="bad token!").reason == "TOKEN_MALFORMED"


def test_unexpected_hostname_is_refused():
    fake = FakeSiteverify({"success": True, "hostname": "attacker.example.net", "action": "login"})
    assert _verify(fake).reason == "HOSTNAME_MISMATCH"
    fake = FakeSiteverify({"success": True, "action": "login"})
    assert _verify(fake).reason == "HOSTNAME_MISMATCH"


def test_unexpected_action_is_refused():
    fake = FakeSiteverify({"success": True, "hostname": "erp.example.com", "action": "register"})
    assert _verify(fake, action=TurnstileAction.LOGIN).reason == "ACTION_MISMATCH"
    fake = FakeSiteverify({"success": True, "hostname": "erp.example.com"})
    assert _verify(fake).reason == "ACTION_MISMATCH"


def test_test_secret_skips_hostname_and_action_only_because_provider_omits_them():
    # Cloudflare's test secrets answer hostname "example.com" with no action.
    fake = FakeSiteverify({"success": True, "hostname": "example.com", "error-codes": []})
    config = _real_config(secret_key=PASS_SECRET, test_secret=True, expected_hostnames=frozenset())
    assert _verify(fake, config=config).ok


@pytest.mark.parametrize(
    "fake",
    [
        FakeSiteverify(exc=ProviderUnavailable("TimeoutError")),
        FakeSiteverify(status=500, raw=b""),
        FakeSiteverify(status=200, raw=b"<html>not json</html>"),
        FakeSiteverify(status=200, raw=b'{"success": "yes"}'),
        FakeSiteverify(status=200, raw=b"[]"),
        FakeSiteverify({"success": False, "error-codes": "not-a-list"}),
        FakeSiteverify({"success": False, "error-codes": ["internal-error"]}),
        FakeSiteverify({"success": False, "error-codes": ["invalid-input-secret"]}),
    ],
    ids=["timeout", "http500", "html", "bad-success", "array", "bad-errors", "internal", "secret-rejected"],
)
def test_provider_failure_is_unavailable_not_success(fake):
    with pytest.raises(ProviderUnavailable):
        _verify(fake)


def test_urllib_transport_timeout_becomes_provider_unavailable(monkeypatch):
    import urllib.request

    from app.authn import turnstile

    def boom(*_args, **_kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(ProviderUnavailable):
        turnstile.urllib_transport(OFFICIAL_VERIFY_URL, b"x=1", 1.0)


# --------------------------------------------------------------------------- HTTP refusals


class _NoDatabase:
    """Records that a request got past the bot check and reached database work.

    Unexpected errors become the generic 500 envelope, so tests read ``touched``.
    """

    touched: list[str] = []

    def __getattr__(self, name):
        _NoDatabase.touched.append(name)
        raise RuntimeError("synthetic: no database in unit tests")


def _client(fake=None, config=None, monkeypatch=None) -> TestClient:
    app = create_app(turnstile_config=config or _real_config(), turnstile_transport=fake or FakeSiteverify())

    def _no_db():
        yield _NoDatabase()

    app.dependency_overrides[get_authority_session] = _no_db
    app.dependency_overrides[get_session] = _no_db
    _NoDatabase.touched.clear()
    return TestClient(app, base_url="https://testserver", raise_server_exceptions=False)


def _csrf(client: TestClient) -> str:
    return client.get("/api/v1/auth/login/csrf").json()["csrf_token"]


PROTECTED = [
    ("/api/v1/auth/login/password", {"identifier_type": "username", "identifier": "asha.rao", "password": "Synthetic Passphrase 2026"}, "login"),
    ("/api/v1/auth/login/username", {"username": "asha.rao", "password": "Synthetic Passphrase 2026"}, "login"),
    ("/api/v1/auth/login/email/otp", {"email": "asha@synthetic.example"}, "login"),
    ("/api/v1/auth/login/mobile/otp", {"mobile_number": "+919800000001"}, "login"),
    ("/api/v1/auth/register/username", {"first_name": "Asha", "last_name": "Rao", "username": "asha.rao", "password": "Synthetic Passphrase 2026", "password_confirmation": "Synthetic Passphrase 2026"}, "register"),
    ("/api/v1/auth/register/email/otp", {"intent_token": "synthetic-intent-token"}, "register"),
    ("/api/v1/auth/register/mobile/otp", {"intent_token": "synthetic-intent-token"}, "register"),
    ("/api/v1/auth/password/forgot", {"identifier": "asha.rao"}, "password_recovery"),
]


@pytest.mark.parametrize("path,body,_action", PROTECTED, ids=[p[0].rsplit("/auth/", 1)[1] for p in PROTECTED])
def test_protected_operation_without_token_is_refused_before_any_work(path, body, _action):
    client = _client()
    response = client.post(path, json=body, headers={"X-CSRF-Token": _csrf(client)})
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "BOT_CHECK_REQUIRED"
    assert response.headers["cache-control"] == "no-store"
    assert not _NoDatabase.touched


@pytest.mark.parametrize("path,body,_action", PROTECTED, ids=[p[0].rsplit("/auth/", 1)[1] for p in PROTECTED])
def test_csrf_is_still_checked_before_the_bot_check(path, body, _action):
    fake = FakeSiteverify()
    client = _client(fake)
    response = client.post(path, json=body, headers={TOKEN_HEADER: DUMMY_TOKEN})
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_INVALID"
    assert fake.calls == []


@pytest.mark.parametrize("path,body,action", PROTECTED, ids=[p[0].rsplit("/auth/", 1)[1] for p in PROTECTED])
def test_wrong_action_token_is_refused_per_operation(path, body, action):
    other = "register" if action != "register" else "login"
    client = _client(FakeSiteverify({"success": True, "hostname": "erp.example.com", "action": other}))
    response = client.post(path, json=body, headers={"X-CSRF-Token": _csrf(client), TOKEN_HEADER: DUMMY_TOKEN})
    assert response.status_code == 403
    assert response.json()["code"] == "BOT_CHECK_FAILED"


def test_invalid_token_gets_generic_failure_and_no_internals():
    client = _client(FakeSiteverify({"success": False, "error-codes": ["invalid-input-response"]}))
    response = client.post("/api/v1/auth/password/forgot", json={"identifier": "asha.rao"},
                           headers={"X-CSRF-Token": _csrf(client), TOKEN_HEADER: DUMMY_TOKEN})
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "BOT_CHECK_FAILED"
    assert "invalid-input-response" not in response.text


def test_provider_outage_fails_closed_with_503():
    client = _client(FakeSiteverify(exc=ProviderUnavailable("TimeoutError")))
    response = client.post("/api/v1/auth/password/forgot", json={"identifier": "asha.rao"},
                           headers={"X-CSRF-Token": _csrf(client), TOKEN_HEADER: DUMMY_TOKEN})
    assert response.status_code == 503
    assert response.json()["code"] == "BOT_CHECK_UNAVAILABLE"


def test_replayed_token_is_refused_over_http():
    fake = FakeSiteverify({"success": True, "hostname": "erp.example.com", "action": "password_recovery"})
    client = _client(fake)
    # The first use passes the bot check and proceeds to the operation itself.
    first = client.post("/api/v1/auth/password/forgot", json={"identifier": "asha.rao"},
                        headers={"X-CSRF-Token": _csrf(client), TOKEN_HEADER: DUMMY_TOKEN})
    assert first.status_code != 403 and not first.json()["code"].startswith("BOT_CHECK")
    _NoDatabase.touched.clear()
    second = client.post("/api/v1/auth/password/forgot", json={"identifier": "asha.rao"},
                         headers={"X-CSRF-Token": _csrf(client), TOKEN_HEADER: DUMMY_TOKEN})
    assert second.status_code == 403 and second.json()["code"] == "BOT_CHECK_FAILED"
    assert not _NoDatabase.touched
    assert len(fake.calls) == 1


def test_repeated_bot_check_failures_are_rate_limited_without_provider_calls():
    fake = FakeSiteverify({"success": False, "error-codes": ["invalid-input-response"]})
    client = _client(fake)
    codes = []
    for i in range(12):
        r = client.post("/api/v1/auth/password/forgot", json={"identifier": "asha.rao"},
                        headers={"X-CSRF-Token": _csrf(client), TOKEN_HEADER: f"tok-{i}"})
        codes.append(r.status_code)
    assert codes[:10] == [403] * 10
    assert codes[10:] == [429, 429]
    assert len(fake.calls) == 10


def test_disabled_bot_protection_leaves_routes_unchanged():
    client = _client(config=TurnstileConfig.disabled())
    response = client.post("/api/v1/auth/password/forgot", json={"identifier": "asha.rao"},
                           headers={"X-CSRF-Token": _csrf(client)})
    assert response.status_code != 403 and not response.json()["code"].startswith("BOT_CHECK")


def test_bot_check_logs_contain_no_token_or_secret(caplog):
    caplog.set_level(logging.DEBUG)
    secret_token = "ZZsyntheticTurnstileToken0123456789"
    client = _client(FakeSiteverify({"success": False, "error-codes": ["invalid-input-secret"]}))
    client.post("/api/v1/auth/password/forgot", json={"identifier": "asha.rao"},
                headers={"X-CSRF-Token": _csrf(client), TOKEN_HEADER: secret_token})
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert secret_token not in text
    assert REAL_LOOKING_SECRET not in text


# --------------------------------------------------------------------------- headers (SEC-APP-001)


def test_api_responses_carry_security_headers():
    client = _client(config=TurnstileConfig.disabled())
    for response in (client.get("/api/v1/health"), client.get("/api/v1/auth/me"), client.get("/api/v1/nope")):
        h = response.headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["content-security-policy"].startswith("default-src 'none'")
        assert "camera=()" in h["permissions-policy"]
        assert h["cache-control"] == "no-store"
        assert "strict-transport-security" not in h  # never in local development


def test_hsts_only_in_strict_environments():
    from starlette.datastructures import MutableHeaders

    from app.security_headers import apply_security_headers

    dev, prod = MutableHeaders(), MutableHeaders()
    apply_security_headers("/api/v1/health", dev, strict=False)
    apply_security_headers("/api/v1/health", prod, strict=True)
    assert "strict-transport-security" not in dev
    assert prod["strict-transport-security"] == "max-age=31536000"


def test_route_cache_policy_is_preserved():
    from starlette.datastructures import MutableHeaders

    from app.security_headers import apply_security_headers

    headers = MutableHeaders({"Cache-Control": "private, max-age=5"})
    apply_security_headers("/api/v1/x", headers, strict=False)
    assert headers["cache-control"] == "private, max-age=5"


def test_api_explorers_are_disabled_in_strict_environments(monkeypatch):
    monkeypatch.setenv("SCHOOL_ERP_ENV", "production")
    monkeypatch.setenv("SCHOOL_ERP_CSRF_SECRET", "s" * 16 + "Z" * 32)
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", "o" * 16 + "Q" * 32)
    from app.authn.abuse import InMemorySharedRateLimiterBackend

    app = create_app(rate_limiter_backend=InMemorySharedRateLimiterBackend(), turnstile_config=_real_config())
    client = TestClient(app, base_url="https://testserver")
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    health = client.get("/api/v1/health")
    assert health.headers["strict-transport-security"] == "max-age=31536000"
