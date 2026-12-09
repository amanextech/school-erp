"""Session-bound HMAC-SHA256 CSRF token generation and verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from datetime import UTC, datetime, timedelta

CSRF_HEADER_NAME = "X-CSRF-Token"
CSRF_TTL_SECONDS = 3600
LOGIN_CSRF_COOKIE_NAME = "school_erp_login_csrf"
LOGIN_CSRF_TTL_SECONDS = 900

# Process-local fallback key when SCHOOL_ERP_CSRF_SECRET is not configured.
_EPHEMERAL_SECRET = secrets.token_bytes(32)


def _secret_key() -> bytes:
    configured = os.environ.get("SCHOOL_ERP_CSRF_SECRET", "").strip()
    if configured:
        return hashlib.sha256(configured.encode("utf-8")).digest()
    return _EPHEMERAL_SECRET


def issue_csrf_token(session_id: int, *, ttl_seconds: int = CSRF_TTL_SECONDS) -> tuple[str, datetime]:
    """Issue a signed, expiring CSRF token bound to ``session_id``."""
    issued_at = int(time.time())
    nonce = secrets.token_urlsafe(16)
    payload = f"{session_id}.{issued_at}.{nonce}"
    sig = hmac.new(_secret_key(), payload.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    token = f"{payload}.{sig_b64}"
    expires_at = datetime.fromtimestamp(issued_at + ttl_seconds, tz=UTC)
    return token, expires_at


def verify_csrf_token(token: str | None, session_id: int, *, ttl_seconds: int = CSRF_TTL_SECONDS) -> bool:
    """Verify signature, session binding, and expiration in constant time."""
    if not isinstance(token, str) or not token:
        return False
    parts = token.split(".")
    if len(parts) != 4:
        return False
    sid_str, ts_str, nonce, presented_sig = parts
    if not sid_str.isdigit() or not ts_str.isdigit() or not nonce:
        return False
    if int(sid_str) != session_id:
        return False

    now = int(time.time())
    issued_at = int(ts_str)
    if issued_at > now + 30 or now - issued_at > ttl_seconds:
        return False

    payload = f"{sid_str}.{ts_str}.{nonce}"
    expected = hmac.new(_secret_key(), payload.encode("utf-8"), hashlib.sha256).digest()
    expected_b64 = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
    return hmac.compare_digest(presented_sig, expected_b64)


def issue_login_csrf_token(
    *, ttl_seconds: int = LOGIN_CSRF_TTL_SECONDS
) -> tuple[str, str, datetime]:
    """Issue a pre-authentication CSRF cookie nonce and matching signed header token."""
    issued_at = int(time.time())
    nonce = secrets.token_urlsafe(16)
    payload = f"login.{nonce}.{issued_at}"
    sig = hmac.new(_secret_key(), payload.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    token = f"{payload}.{sig_b64}"
    expires_at = datetime.fromtimestamp(issued_at + ttl_seconds, tz=UTC)
    return nonce, token, expires_at


def verify_login_csrf_token(
    token: str | None,
    cookie_nonce: str | None,
    *,
    ttl_seconds: int = LOGIN_CSRF_TTL_SECONDS,
) -> bool:
    """Verify pre-authentication login CSRF token against the HttpOnly cookie nonce."""
    if not isinstance(token, str) or not token:
        return False
    if not isinstance(cookie_nonce, str) or not cookie_nonce:
        return False
    parts = token.split(".")
    if len(parts) != 4:
        return False
    purpose, nonce, ts_str, presented_sig = parts
    if purpose != "login" or not nonce or not ts_str.isdigit():
        return False
    if not hmac.compare_digest(nonce, cookie_nonce):
        return False

    now = int(time.time())
    issued_at = int(ts_str)
    if issued_at > now + 30 or now - issued_at > ttl_seconds:
        return False

    payload = f"login.{nonce}.{ts_str}"
    expected = hmac.new(_secret_key(), payload.encode("utf-8"), hashlib.sha256).digest()
    expected_b64 = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
    return hmac.compare_digest(presented_sig, expected_b64)
