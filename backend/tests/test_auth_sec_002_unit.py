"""AUTH-SEC-002 regression tests that need no database."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.authn.abuse import InMemorySharedRateLimiterBackend
from app.authn.config import SecurityConfigurationError, load_rate_limiter_backend_from_env
from app.main import create_app

STRONG = "k" * 40


def _prod_env(monkeypatch: pytest.MonkeyPatch, env: str = "production") -> None:
    monkeypatch.setenv("SCHOOL_ERP_ENV", env)
    monkeypatch.setenv("SCHOOL_ERP_CSRF_SECRET", STRONG)
    monkeypatch.setenv("SCHOOL_ERP_COOKIE_SECURE", "true")
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", STRONG + "-otp")
    # SECURITY-FOUNDATION-001: strict environments refuse to start without an enforced bot
    # check, a non-test secret and expected hostnames. Synthetic value, never a real key.
    monkeypatch.setenv("SCHOOL_ERP_TURNSTILE_MODE", "enforce")
    monkeypatch.setenv("SCHOOL_ERP_TURNSTILE_SECRET_KEY", "0x4AAAAAAAsyntheticSecretValueForTests000")
    monkeypatch.setenv("SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES", "erp.example.com")


# ---- F-08 uniform error envelope -----------------------------------------------------
def test_error_envelope_for_404_405_and_validation_carries_correlation_id() -> None:
    client = TestClient(create_app())
    for response in (
        client.get("/api/v1/nope"),
        client.post("/api/v1/health"),
        client.post("/api/v1/auth/login/csrf"),
    ):
        body = response.json()
        assert set(body) == {"code", "message", "details", "correlation_id"}
        assert body["correlation_id"] == response.headers["X-Correlation-ID"]
    assert client.get("/api/v1/nope").json()["code"] == "NOT_FOUND"
    assert client.post("/api/v1/health").json()["code"] == "METHOD_NOT_ALLOWED"


def test_correlation_id_is_echoed_only_when_safe() -> None:
    client = TestClient(create_app())
    ok = client.get("/api/v1/nope", headers={"X-Correlation-ID": "abc12345-req"})
    assert ok.json()["correlation_id"] == "abc12345-req"
    bad = client.get("/api/v1/nope", headers={"X-Correlation-ID": "x\ninject <b>"})
    assert bad.json()["correlation_id"] != "x\ninject <b>"


def test_unhandled_error_is_generic_and_leaks_nothing() -> None:
    app = create_app()

    @app.get("/boom")
    def boom():  # pragma: no cover - executed through the client
        raise RuntimeError("SELECT secret FROM t WHERE password='hunter2'")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "INTERNAL_ERROR"
    assert "hunter2" not in response.text and "SELECT" not in response.text
    assert body["correlation_id"] == response.headers["X-Correlation-ID"]


def test_http_exception_with_structured_detail_keeps_envelope() -> None:
    app = create_app()

    @app.get("/teapot")
    def teapot():
        raise HTTPException(418, detail={"code": "TEAPOT", "message": "short"})

    body = TestClient(app).get("/teapot").json()
    assert body["code"] == "TEAPOT" and body["correlation_id"]


# ---- F-11 / N-4 production entrypoint -----------------------------------------------
def test_strict_environment_refuses_to_start_without_shared_limiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for env in ("production", "staging"):
        _prod_env(monkeypatch, env)
        with pytest.raises(SecurityConfigurationError):
            create_app()


def test_strict_environment_starts_with_shared_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    _prod_env(monkeypatch)
    app = create_app(rate_limiter_backend=InMemorySharedRateLimiterBackend())
    assert TestClient(app).get("/api/v1/health").status_code == 200


def test_limiter_factory_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCHOOL_ERP_RATE_LIMITER_FACTORY", raising=False)
    assert load_rate_limiter_backend_from_env() is None
    monkeypatch.setenv(
        "SCHOOL_ERP_RATE_LIMITER_FACTORY", "app.authn.abuse:InMemorySharedRateLimiterBackend"
    )
    assert isinstance(load_rate_limiter_backend_from_env(), InMemorySharedRateLimiterBackend)
    for bad in ("nocolon", "app.authn.abuse:missing", "os:getcwd"):
        monkeypatch.setenv("SCHOOL_ERP_RATE_LIMITER_FACTORY", bad)
        with pytest.raises(SecurityConfigurationError):
            load_rate_limiter_backend_from_env()


# ---- AUTH-SEC-003 / F-02: published public contract -----------------------------------
def test_login_otp_and_forgot_contracts_are_privacy_neutral() -> None:
    spec = create_app().openapi()
    schemas = spec["components"]["schemas"]
    for path, model in (
        ("/api/v1/auth/login/mobile/otp", "MobileLoginOtpRequestOut"),
        ("/api/v1/auth/login/email/otp", "EmailLoginOtpRequestOut"),
    ):
        op = spec["paths"][path]["post"]
        assert "202" in op["responses"] and "200" not in op["responses"]
        assert schemas[model]["properties"]["status"]["const"] == "OTP_REQUESTED"
        # No field may reveal delivery or account existence.
        assert not {"sent", "delivered", "user_id", "account_exists"} & set(
            schemas[model]["properties"]
        )
    forgot = spec["paths"]["/api/v1/auth/password/forgot"]["post"]
    assert "202" in forgot["responses"]
