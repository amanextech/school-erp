"""Non-production, capture-only email and SMS delivery adapters (AUTH-CLOSURE-002).

These adapters implement the existing ``EmailDeliveryAdapter`` / ``SmsDeliveryAdapter``
contracts so OTP, contact-verification, reauthentication and password-recovery journeys
can be exercised locally without any real provider. Nothing is ever sent externally.

Safety properties
-----------------
* **Disabled by default.** Enabled only by ``SCHOOL_ERP_DELIVERY_CAPTURE`` set to
  ``memory`` or ``file``.
* **Fail closed outside development/test.** In ``staging`` or ``production`` (or any
  strict environment) the presence of the variable aborts startup.
* **No HTTP exposure.** There is no endpoint that reads captured messages. The ``memory``
  outbox is reachable only from the same Python process (automated tests); the ``file``
  sink writes to a directory the *test harness* created for one run, so a browser test
  harness running outside the application can read it. No user-facing route, bundle or
  log line carries a captured secret.
* **Per-run isolation.** ``file`` mode requires ``SCHOOL_ERP_DELIVERY_CAPTURE_DIR``: an
  existing, absolute, empty-at-start directory whose name contains
  ``SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID``. The harness deletes it when the run ends.
* **Honest provider identity.** ``provider_name`` is ``DEV_CAPTURE_NOT_DELIVERED`` so the
  audit trail never presents a captured message as an externally delivered one.

Secrets are never written to Python logging by this module.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.authn import sms_templates
from app.authn.config import SecurityConfigurationError
from app.authn.contracts import EmailDeliveryResult, SecurityNoticeResult, SmsDeliveryResult

CAPTURE_MODE_VAR = "SCHOOL_ERP_DELIVERY_CAPTURE"
CAPTURE_DIR_VAR = "SCHOOL_ERP_DELIVERY_CAPTURE_DIR"
CAPTURE_RUN_ID_VAR = "SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID"
CAPTURE_PROVIDER_NAME = "DEV_CAPTURE_NOT_DELIVERED"
CAPTURE_ALLOWED_ENVIRONMENTS = frozenset({"development", "test"})
MAX_CAPTURED_MESSAGES = 500


@dataclass(frozen=True, slots=True)
class CapturedMessage:
    """One captured message. ``secret`` is the OTP code or recovery token."""

    message_id: str
    channel: str  # "EMAIL" | "SMS"
    kind: str  # "OTP" | "PASSWORD_RECOVERY"
    recipient: str
    purpose: str
    secret: str
    expires_in_seconds: int
    captured_at: str

    def __repr__(self) -> str:  # never print the secret by accident
        return (
            f"CapturedMessage(channel={self.channel!r}, kind={self.kind!r}, "
            f"purpose={self.purpose!r}, secret='[REDACTED]')"
        )

    __str__ = __repr__


class CaptureOutbox:
    """Bounded, thread-safe outbox shared by the capture adapters of one application."""

    def __init__(self, *, directory: Path | None = None, run_id: str | None = None) -> None:
        self._lock = threading.Lock()
        self._messages: list[CapturedMessage] = []
        self._directory = directory
        self._run_id = run_id

    @property
    def directory(self) -> Path | None:
        return self._directory

    def record(self, message: CapturedMessage) -> None:
        with self._lock:
            self._messages.append(message)
            if len(self._messages) > MAX_CAPTURED_MESSAGES:
                del self._messages[: len(self._messages) - MAX_CAPTURED_MESSAGES]
            if self._directory is not None:
                payload = {**asdict(message), "run_id": self._run_id}
                path = self._directory / "outbox.jsonl"
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(payload) + "\n")

    def messages(self, *, recipient: str | None = None) -> list[CapturedMessage]:
        with self._lock:
            items = list(self._messages)
        if recipient is not None:
            items = [item for item in items if item.recipient == recipient]
        return items

    def latest(self, *, recipient: str, kind: str | None = None) -> CapturedMessage | None:
        for item in reversed(self.messages(recipient=recipient)):
            if kind is None or item.kind == kind:
                return item
        return None

    def clear(self) -> None:
        with self._lock:
            self._messages.clear()
            if self._directory is not None:
                path = self._directory / "outbox.jsonl"
                if path.exists():
                    path.unlink()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return f"capture-{uuid.uuid4().hex}"


def _capture_notice(
    outbox: CaptureOutbox, channel: str, destination: str, notice: str
) -> SecurityNoticeResult:
    outbox.record(
        CapturedMessage(
            message_id=_new_id(),
            channel=channel,
            kind="SECURITY_NOTICE",
            recipient=destination,
            purpose=notice,
            secret="",
            expires_in_seconds=0,
            captured_at=_now(),
        )
    )
    return SecurityNoticeResult(status="SENT")


class CaptureEmailDeliveryAdapter:
    """``EmailDeliveryAdapter`` that records instead of sending."""

    def __init__(self, outbox: CaptureOutbox) -> None:
        self._outbox = outbox

    @property
    def provider_name(self) -> str:
        return CAPTURE_PROVIDER_NAME

    def send_otp(
        self, *, email: str, otp_code: str, purpose: str, expires_in_seconds: int
    ) -> EmailDeliveryResult:
        message_id = _new_id()
        self._outbox.record(
            CapturedMessage(
                message_id=message_id,
                channel="EMAIL",
                kind="OTP",
                recipient=email,
                purpose=purpose,
                secret=otp_code,
                expires_in_seconds=expires_in_seconds,
                captured_at=_now(),
            )
        )
        return EmailDeliveryResult(status="SENT", provider_message_id=message_id)

    def send_password_recovery(
        self, *, email: str, reset_token: str, expires_in_seconds: int
    ) -> EmailDeliveryResult:
        message_id = _new_id()
        self._outbox.record(
            CapturedMessage(
                message_id=message_id,
                channel="EMAIL",
                kind="PASSWORD_RECOVERY",
                recipient=email,
                purpose="PASSWORD_RECOVERY",
                secret=reset_token,
                expires_in_seconds=expires_in_seconds,
                captured_at=_now(),
            )
        )
        return EmailDeliveryResult(status="SENT", provider_message_id=message_id)

    def send_security_notice(self, *, destination: str, notice: str) -> SecurityNoticeResult:
        return _capture_notice(self._outbox, "EMAIL", destination, notice)

    def send_operator_invitation(
        self, *, email: str, invitation_token: str, expires_in_seconds: int
    ) -> EmailDeliveryResult:
        message_id = _new_id()
        self._outbox.record(
            CapturedMessage(
                message_id=message_id,
                channel="EMAIL",
                kind="OPERATOR_INVITATION",
                recipient=email,
                purpose="PLATFORM_OPERATOR_INVITATION",
                secret=invitation_token,
                expires_in_seconds=expires_in_seconds,
                captured_at=_now(),
            )
        )
        return EmailDeliveryResult(status="SENT", provider_message_id=message_id)

    def send_activation(
        self, *, email: str, activation_token: str, otp_code: str, expires_in_seconds: int
    ) -> EmailDeliveryResult:
        message_id = _new_id()
        for kind, secret in (("ACTIVATION_LINK", activation_token), ("ACTIVATION_CODE", otp_code)):
            self._outbox.record(
                CapturedMessage(
                    message_id=message_id,
                    channel="EMAIL",
                    kind=kind,
                    recipient=email,
                    purpose="ACTIVATION",
                    secret=secret,
                    expires_in_seconds=expires_in_seconds,
                    captured_at=_now(),
                )
            )
        return EmailDeliveryResult(status="SENT", provider_message_id=message_id)


class CaptureSmsDeliveryAdapter:
    """``SmsDeliveryAdapter`` that records instead of sending."""

    def __init__(self, outbox: CaptureOutbox) -> None:
        self._outbox = outbox

    @property
    def provider_name(self) -> str:
        return CAPTURE_PROVIDER_NAME

    def send_otp(
        self, *, mobile_number: str, otp_code: str, purpose: str, expires_in_seconds: int
    ) -> SmsDeliveryResult:
        sms_templates.code_message(purpose, otp_code, expires_in_seconds)  # wording must exist
        message_id = _new_id()
        self._outbox.record(
            CapturedMessage(
                message_id=message_id,
                channel="SMS",
                kind="OTP",
                recipient=mobile_number,
                purpose=purpose,
                secret=otp_code,
                expires_in_seconds=expires_in_seconds,
                captured_at=_now(),
            )
        )
        return SmsDeliveryResult(status="SENT", provider_message_id=message_id)

    def send_security_notice(self, *, destination: str, notice: str) -> SecurityNoticeResult:
        sms_templates.notice_message(notice)
        return _capture_notice(self._outbox, "SMS", destination, notice)

    def send_password_recovery(
        self, *, mobile_number: str, reset_token: str, expires_in_seconds: int
    ) -> SmsDeliveryResult:
        message_id = _new_id()
        self._outbox.record(
            CapturedMessage(
                message_id=message_id,
                channel="SMS",
                kind="PASSWORD_RECOVERY",
                recipient=mobile_number,
                purpose="PASSWORD_RECOVERY",
                secret=reset_token,
                expires_in_seconds=expires_in_seconds,
                captured_at=_now(),
            )
        )
        return SmsDeliveryResult(status="SENT", provider_message_id=message_id)


def build_capture_adapters_from_env(
    environ: dict[str, str] | None = None,
) -> tuple[CaptureEmailDeliveryAdapter, CaptureSmsDeliveryAdapter, CaptureOutbox] | None:
    """Build capture adapters when explicitly enabled; ``None`` when disabled (the default).

    Raises ``SecurityConfigurationError`` (startup must fail) when capture is requested in
    any environment other than development/test, or when its configuration is unsafe.
    """
    env = os.environ if environ is None else environ
    mode = env.get(CAPTURE_MODE_VAR, "").strip().lower()
    if not mode:
        return None
    environment = env.get("SCHOOL_ERP_ENV", "").strip().lower() or "development"
    if environment not in CAPTURE_ALLOWED_ENVIRONMENTS:
        raise SecurityConfigurationError(
            f"{CAPTURE_MODE_VAR} is set but SCHOOL_ERP_ENV={environment!r}: capture-only "
            "delivery adapters are refused outside development and test."
        )
    if mode == "memory":
        outbox = CaptureOutbox()
    elif mode == "file":
        raw_dir = env.get(CAPTURE_DIR_VAR, "").strip()
        run_id = env.get(CAPTURE_RUN_ID_VAR, "").strip()
        if not raw_dir or not run_id:
            raise SecurityConfigurationError(
                f"{CAPTURE_MODE_VAR}=file needs {CAPTURE_DIR_VAR} and {CAPTURE_RUN_ID_VAR}."
            )
        if len(run_id) < 8 or not run_id.replace("-", "").isalnum():
            raise SecurityConfigurationError(f"{CAPTURE_RUN_ID_VAR} must be >= 8 alphanumerics.")
        directory = Path(raw_dir)
        if not directory.is_absolute() or not directory.is_dir():
            raise SecurityConfigurationError(f"{CAPTURE_DIR_VAR} must be an existing absolute directory.")
        if run_id not in directory.name:
            raise SecurityConfigurationError(
                f"{CAPTURE_DIR_VAR} must be a per-run directory named with {CAPTURE_RUN_ID_VAR}."
            )
        outbox = CaptureOutbox(directory=directory, run_id=run_id)
    else:
        raise SecurityConfigurationError(f"{CAPTURE_MODE_VAR} must be 'memory' or 'file'.")
    return CaptureEmailDeliveryAdapter(outbox), CaptureSmsDeliveryAdapter(outbox), outbox
