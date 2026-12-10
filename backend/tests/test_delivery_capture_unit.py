"""AUTH-CLOSURE-002: capture-only delivery adapters (no database needed)."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from app.authn.config import SecurityConfigurationError
from app.authn.contracts import EmailDeliveryAdapter, SmsDeliveryAdapter
from app.authn.delivery_capture import (
    CAPTURE_PROVIDER_NAME,
    CaptureEmailDeliveryAdapter,
    CaptureOutbox,
    CaptureSmsDeliveryAdapter,
    build_capture_adapters_from_env,
)


def test_disabled_by_default() -> None:
    assert build_capture_adapters_from_env({}) is None
    assert build_capture_adapters_from_env({"SCHOOL_ERP_ENV": "development"}) is None


@pytest.mark.parametrize("env", ["staging", "production", "STAGING", "Production"])
@pytest.mark.parametrize("mode", ["memory", "file"])
def test_refused_in_strict_environments(env: str, mode: str) -> None:
    with pytest.raises(SecurityConfigurationError):
        build_capture_adapters_from_env({"SCHOOL_ERP_ENV": env, "SCHOOL_ERP_DELIVERY_CAPTURE": mode})


def test_unknown_mode_and_environment_refused() -> None:
    with pytest.raises(SecurityConfigurationError):
        build_capture_adapters_from_env({"SCHOOL_ERP_DELIVERY_CAPTURE": "smtp"})
    with pytest.raises(SecurityConfigurationError):
        build_capture_adapters_from_env(
            {"SCHOOL_ERP_ENV": "qa", "SCHOOL_ERP_DELIVERY_CAPTURE": "memory"}
        )


def test_memory_mode_implements_contracts_and_is_honest() -> None:
    built = build_capture_adapters_from_env(
        {"SCHOOL_ERP_ENV": "test", "SCHOOL_ERP_DELIVERY_CAPTURE": "memory"}
    )
    assert built is not None
    email, sms, outbox = built
    assert isinstance(email, EmailDeliveryAdapter)
    assert isinstance(sms, SmsDeliveryAdapter)
    assert email.provider_name == sms.provider_name == CAPTURE_PROVIDER_NAME
    assert "NOT_DELIVERED" in CAPTURE_PROVIDER_NAME

    result = email.send_otp(email="a@capture.test", otp_code="123456", purpose="LOGIN", expires_in_seconds=300)
    assert result.status == "SENT" and result.provider_message_id.startswith("capture-")
    sms.send_password_recovery(mobile_number="+919876500001", reset_token="tok-abc", expires_in_seconds=60)
    assert outbox.latest(recipient="a@capture.test").secret == "123456"
    assert outbox.latest(recipient="+919876500001", kind="PASSWORD_RECOVERY").secret == "tok-abc"
    # Secrets never appear in the repr/str of a captured message.
    assert "123456" not in repr(outbox.latest(recipient="a@capture.test"))
    assert "123456" not in str(outbox.messages())
    outbox.clear()
    assert outbox.messages() == []


def test_file_mode_requires_a_per_run_directory(tmp_path: Path) -> None:
    base = {"SCHOOL_ERP_ENV": "development", "SCHOOL_ERP_DELIVERY_CAPTURE": "file"}
    with pytest.raises(SecurityConfigurationError):
        build_capture_adapters_from_env(base)
    with pytest.raises(SecurityConfigurationError):  # run id missing from directory name
        build_capture_adapters_from_env(
            {**base, "SCHOOL_ERP_DELIVERY_CAPTURE_DIR": str(tmp_path), "SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID": "abcd1234"}
        )
    with pytest.raises(SecurityConfigurationError):  # relative path
        build_capture_adapters_from_env(
            {**base, "SCHOOL_ERP_DELIVERY_CAPTURE_DIR": "run-abcd1234", "SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID": "abcd1234"}
        )
    run_dir = tmp_path / "capture-abcd1234"
    run_dir.mkdir()
    built = build_capture_adapters_from_env(
        {**base, "SCHOOL_ERP_DELIVERY_CAPTURE_DIR": str(run_dir), "SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID": "abcd1234"}
    )
    assert built is not None
    email, _sms, outbox = built
    email.send_otp(email="b@capture.test", otp_code="654321", purpose="LOGIN", expires_in_seconds=300)
    content = (run_dir / "outbox.jsonl").read_text(encoding="utf-8")
    assert '"run_id": "abcd1234"' in content and '"654321"' in content
    outbox.clear()
    assert not (run_dir / "outbox.jsonl").exists()


def test_adapters_write_nothing_to_logging(caplog: pytest.LogCaptureFixture) -> None:
    outbox = CaptureOutbox()
    caplog.set_level(logging.DEBUG)
    CaptureEmailDeliveryAdapter(outbox).send_otp(
        email="c@capture.test", otp_code="777111", purpose="LOGIN", expires_in_seconds=300
    )
    CaptureSmsDeliveryAdapter(outbox).send_otp(
        mobile_number="+919876500002", otp_code="777222", purpose="LOGIN", expires_in_seconds=300
    )
    assert "777111" not in caplog.text and "777222" not in caplog.text


def test_create_app_fails_closed_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    monkeypatch.setenv("SCHOOL_ERP_ENV", "production")
    monkeypatch.setenv("SCHOOL_ERP_DELIVERY_CAPTURE", "memory")
    monkeypatch.setenv("SCHOOL_ERP_CSRF_SECRET", "x9" * 20)
    monkeypatch.setenv("SCHOOL_ERP_OTP_SECRET", "y8" * 20)
    with pytest.raises(SecurityConfigurationError):
        create_app(rate_limiter_backend=object())  # type: ignore[arg-type]


def test_create_app_without_capture_has_no_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    monkeypatch.delenv("SCHOOL_ERP_DELIVERY_CAPTURE", raising=False)
    app = create_app()
    assert getattr(app.state, "email_delivery_adapter", None) is None
    assert getattr(app.state, "sms_delivery_adapter", None) is None
    assert getattr(app.state, "delivery_capture_outbox", None) is None
