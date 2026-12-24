"""AUTH-032: Microsoft 365 transactional email through Microsoft Graph (app-only).

The application authenticates with its own client credential (never a mailbox password) and
needs only the ``Mail.Send`` application permission, restricted to the one sending mailbox by
an Exchange application access policy. It never reads mail. Endpoints are fixed; redirects
are not followed. Nothing here logs a recipient, code, link, token or secret.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path

from app.authn import email_templates as templates
from app.authn.abuse import InMemorySharedRateLimiterBackend, SharedRateLimiterBackend
from app.authn.config import (
    SecurityConfigurationError,
    current_environment,
    is_production_env,
)
from app.authn.contracts import EmailDeliveryResult, SecurityNoticeResult

LOGIN_ENDPOINT = "https://login.microsoftonline.com"
GRAPH_ENDPOINT = "https://graph.microsoft.com/v1.0"
TIMEOUT_SECONDS = 15.0
PROVIDER_NAME = "microsoft_graph"

#: (url, body, headers, timeout) -> (status, response body)
Transport = Callable[[str, bytes, Mapping[str, str], float], tuple[int, bytes]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D102
        return None


def _urllib_transport(url, body, headers, timeout):
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with opener.open(request, timeout=timeout) as response:  # noqa: S310 - fixed https hosts
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


@dataclass(frozen=True, slots=True)
class GraphMailConfig:
    tenant_id: str
    client_id: str
    client_secret: str = field(repr=False)
    sender: str = ""
    web_url: str = ""
    allowed_recipients: tuple[str, ...] = ()
    max_per_minute: int = 30
    max_per_recipient_per_hour: int = 10


def load_graph_config(env: Mapping[str, str] | None = None) -> GraphMailConfig | None:
    """``None`` when email transport is not selected. A partial configuration fails closed."""
    env = os.environ if env is None else env

    def value(name: str) -> str:
        return env.get(name, "").strip()

    transport = value("SCHOOL_ERP_MAIL_TRANSPORT").lower()
    if not transport:
        return None
    if transport != "graph":
        raise SecurityConfigurationError("SCHOOL_ERP_MAIL_TRANSPORT must be 'graph' or unset.")

    secret = value("SCHOOL_ERP_GRAPH_CLIENT_SECRET")
    secret_file = value("SCHOOL_ERP_GRAPH_CLIENT_SECRET_FILE")
    if secret_file:
        try:
            secret = Path(secret_file).read_text(encoding="utf-8").strip()
        except OSError:
            raise SecurityConfigurationError(
                "SCHOOL_ERP_GRAPH_CLIENT_SECRET_FILE cannot be read."
            ) from None
    ids = {}
    for name in ("SCHOOL_ERP_GRAPH_TENANT_ID", "SCHOOL_ERP_GRAPH_CLIENT_ID"):
        try:
            ids[name] = str(uuid.UUID(value(name)))
        except ValueError:
            raise SecurityConfigurationError(f"{name} must be a UUID.") from None
    sender = value("SCHOOL_ERP_MAIL_FROM")
    web_url = value("SCHOOL_ERP_PUBLIC_WEB_URL").rstrip("/")
    parsed = urllib.parse.urlsplit(web_url)
    local = current_environment() in ("development", "test") and parsed.hostname == "localhost"
    if not parsed.hostname or parsed.query or parsed.fragment or not (parsed.scheme == "https" or local):
        raise SecurityConfigurationError("SCHOOL_ERP_PUBLIC_WEB_URL must be an https address.")
    if sender.count("@") != 1 or any(c.isspace() for c in sender):
        raise SecurityConfigurationError("SCHOOL_ERP_MAIL_FROM must be one mailbox address.")
    if not secret:
        raise SecurityConfigurationError("The Microsoft Graph client secret is not configured.")

    allowed = tuple(
        item.strip().lower()
        for item in value("SCHOOL_ERP_MAIL_ALLOWED_RECIPIENTS").split(",")
        if item.strip()
    )
    if current_environment() != "production" and not allowed:
        raise SecurityConfigurationError(
            "SCHOOL_ERP_MAIL_ALLOWED_RECIPIENTS is required outside production."
        )

    def limit(name: str, default: int) -> int:
        raw = value(name)
        if not raw:
            return default
        if not raw.isdecimal() or int(raw) < 1:
            raise SecurityConfigurationError(f"{name} must be a positive whole number.")
        return int(raw)

    return GraphMailConfig(
        tenant_id=ids["SCHOOL_ERP_GRAPH_TENANT_ID"],
        client_id=ids["SCHOOL_ERP_GRAPH_CLIENT_ID"],
        client_secret=secret,
        sender=sender,
        web_url=web_url,
        allowed_recipients=allowed,
        max_per_minute=limit("SCHOOL_ERP_MAIL_MAX_PER_MINUTE", 30),
        max_per_recipient_per_hour=limit("SCHOOL_ERP_MAIL_MAX_PER_RECIPIENT_HOUR", 10),
    )


class _SendBudget:
    """Overall and per-recipient limits held in the shared rate-limiter backend.

    Every application instance counts against the same buckets. Recipients appear only as a
    keyed hash, and each key expires with its window. If the backend cannot answer, nothing
    is sent.
    """

    def __init__(self, backend: SharedRateLimiterBackend, config: GraphMailConfig) -> None:
        self._backend = backend
        self._key = config.client_secret.encode()
        self._limits = (config.max_per_recipient_per_hour, config.max_per_minute)

    def refusal(self, recipient: str) -> str | None:
        """``None`` to send, else why not."""
        digest = hmac.new(self._key, recipient.lower().encode(), hashlib.sha256).hexdigest()[:32]
        buckets = (
            (f"mail:recipient:{digest}", self._limits[0], 3600),
            ("mail:overall", self._limits[1], 60),
        )
        try:
            # Checked first so that one exhausted limit does not use up the other.
            if any(
                self._backend.is_limited(key, limit=limit, window_seconds=window)
                for key, limit, window in buckets
            ):
                return "SEND_LIMIT"
            for key, limit, window in buckets:
                if not self._backend.increment(key, limit=limit, window_seconds=window):
                    return "SEND_LIMIT"
        except Exception:  # noqa: BLE001 - an unavailable limiter never means "unlimited"
            return "LIMIT_UNAVAILABLE"
        return None


class GraphEmailDeliveryAdapter:
    """``EmailDeliveryAdapter``, activation sender and ``SecurityNoticeSender``."""

    def __init__(
        self,
        config: GraphMailConfig,
        transport: Transport = _urllib_transport,
        clock: Callable[[], float] = time.monotonic,
        *,
        limiter: SharedRateLimiterBackend | None = None,
    ) -> None:
        self._config = config
        self._transport = transport
        self._clock = clock
        if limiter is None:
            if is_production_env():
                raise SecurityConfigurationError("Live email requires the shared rate limiter.")
            limiter = InMemorySharedRateLimiterBackend()
        self._budget = _SendBudget(limiter, config)
        self._token_lock = threading.Lock()
        self._token: str | None = None
        self._token_expires = 0.0

    @property
    def provider_name(self) -> str:
        return PROVIDER_NAME

    def _allowed(self, recipient: str) -> bool:
        allowed = self._config.allowed_recipients
        if not allowed:
            return True
        address = recipient.lower()
        return address in allowed or any(
            entry.startswith("@") and address.endswith(entry) for entry in allowed
        )

    def _access_token(self) -> str | None:
        with self._token_lock:
            if self._token and self._clock() < self._token_expires:
                return self._token
            status, body = self._transport(
                f"{LOGIN_ENDPOINT}/{self._config.tenant_id}/oauth2/v2.0/token",
                urllib.parse.urlencode(
                    {
                        "grant_type": "client_credentials",
                        "client_id": self._config.client_id,
                        "client_secret": self._config.client_secret,
                        "scope": "https://graph.microsoft.com/.default",
                    }
                ).encode(),
                {"Content-Type": "application/x-www-form-urlencoded"},
                TIMEOUT_SECONDS,
            )
            if status != 200:
                return None
            payload = json.loads(body)
            self._token = payload["access_token"]
            self._token_expires = self._clock() + max(int(payload.get("expires_in", 0)) - 120, 0)
            return self._token

    def _send(self, recipient: str, message: templates.Message) -> EmailDeliveryResult:
        if not self._allowed(recipient):
            return EmailDeliveryResult(status="REJECTED", error_code="RECIPIENT_NOT_ALLOWED")
        refusal = self._budget.refusal(recipient)
        if refusal:
            return EmailDeliveryResult(status="TEMPORARY_FAILURE", error_code=refusal)
        try:
            # EmailMessage refuses header injection through the recipient or subject.
            mime = EmailMessage()
            mime["From"] = self._config.sender
            mime["To"] = recipient
            mime["Subject"] = message.subject
            mime.set_content(message.text)
            mime.add_alternative(message.html, subtype="html")
        except ValueError:
            return EmailDeliveryResult(status="REJECTED", error_code="INVALID_MESSAGE")
        body = base64.b64encode(mime.as_bytes())
        url = f"{GRAPH_ENDPOINT}/users/{urllib.parse.quote(self._config.sender)}/sendMail"
        try:
            for retry_auth in (True, False):
                token = self._access_token()
                if token is None:
                    return EmailDeliveryResult(status="TEMPORARY_FAILURE", error_code="AUTHENTICATION")
                status, _ = self._transport(
                    url,
                    body,
                    {"Authorization": f"Bearer {token}", "Content-Type": "text/plain"},
                    TIMEOUT_SECONDS,
                )
                if status != 401 or not retry_auth:
                    break
                self._token = None  # refused before processing: one retry is safe
        except (TimeoutError, OSError):
            # The provider may or may not have accepted it; never resent from here.
            return EmailDeliveryResult(status="TIMEOUT", error_code="TIMEOUT")
        except (ValueError, KeyError):
            return EmailDeliveryResult(status="TEMPORARY_FAILURE", error_code="BAD_PROVIDER_RESPONSE")
        if status == 202:
            return EmailDeliveryResult(status="SENT", provider_message_id=None)
        if status == 429 or status >= 500 or status == 401:
            return EmailDeliveryResult(status="TEMPORARY_FAILURE", error_code=f"HTTP_{status}")
        return EmailDeliveryResult(status="REJECTED", error_code=f"HTTP_{status}")

    def _link(self, path: str) -> str:
        return f"{self._config.web_url}{path}"

    def send_otp(self, *, email, otp_code, purpose, expires_in_seconds):
        return self._send(email, templates.code_message(purpose, otp_code, expires_in_seconds))

    def send_password_recovery(self, *, email, reset_token, expires_in_seconds):
        link = self._link(f"/reset-password#token={urllib.parse.quote(reset_token)}")
        return self._send(email, templates.reset_link_message(link, expires_in_seconds))

    def send_operator_invitation(self, *, email, invitation_token, expires_in_seconds):
        link = self._link(f"/platform/invitations/accept#token={urllib.parse.quote(invitation_token)}")
        return self._send(email, templates.operator_invitation_message(link, expires_in_seconds))

    def send_activation(self, *, email, activation_token, otp_code, expires_in_seconds):
        # A fragment never reaches a server log or a Referer header.
        link = self._link(f"/activate#token={urllib.parse.quote(activation_token)}")
        return self._send(email, templates.activation_message(link, otp_code, expires_in_seconds))

    def send_security_notice(self, *, destination, notice):
        result = self._send(destination, templates.notice_message(notice, self._config.web_url))
        return SecurityNoticeResult(status=result.status)
