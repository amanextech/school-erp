"""Cloudflare Turnstile bot protection for public authentication operations (SEC-BOT-001).

The FastAPI backend is authoritative: the browser widget only produces a short-lived
token, and this module redeems it with Cloudflare's server-side Siteverify interface
before a protected public operation does any work. Turnstile proves "probably not an
automated client" for one request; it is **not** authentication or authorization and
never replaces CSRF, rate limits, password checks, OTP controls or session safeguards.

Configuration (backend-only environment variables):

``SCHOOL_ERP_TURNSTILE_MODE``
    ``off`` (default in development/test) or ``enforce``. Strict environments
    (staging/production) refuse to start unless it is ``enforce``.
``SCHOOL_ERP_TURNSTILE_SECRET_KEY``
    The widget secret. Never logged, never returned, never sent to the browser.
    Cloudflare's published *test* secrets are refused in strict environments.
``SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES``
    Comma-separated hostnames the widget may be served from. Mandatory in strict
    environments; when set, a token solved on any other hostname is refused.
``SCHOOL_ERP_TURNSTILE_TIMEOUT_SECONDS``
    Siteverify request timeout, ``1``-``10`` seconds (default ``5``).
``SCHOOL_ERP_TURNSTILE_VERIFY_URL``
    Development/test only: points verification at a local stub for disposable
    integration testing. Strict environments accept only Cloudflare's official URL.

Expected actions are fixed in code per protected operation (``TurnstileAction``), not
configured, so a deployment cannot accidentally widen them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from fastapi import HTTPException, Request, status

from app.authn.proxy import resolve_client_ip
from app.authn.config import STRICT_ENVIRONMENTS, SecurityConfigurationError, current_environment

logger = logging.getLogger(__name__)

OFFICIAL_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TOKEN_HEADER = "X-Turnstile-Token"
# Cloudflare: tokens are at most 2048 characters and valid for 300 seconds.
MAX_TOKEN_LENGTH = 2048
TOKEN_VALIDITY_SECONDS = 300
DEFAULT_TIMEOUT_SECONDS = 5.0
MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 10.0

# Cloudflare's published test secrets ("1x…AA" always passes, "2x…AA" always fails,
# "3x…AA" always reports a spent token). Any secret of that shape is a test secret.
OFFICIAL_TEST_SECRETS = frozenset(
    {
        "1x0000000000000000000000000000000AA",
        "2x0000000000000000000000000000000AA",
        "3x0000000000000000000000000000000AA",
    }
)
_TEST_SECRET_SHAPE = re.compile(r"^[123]x0{20,}[A-Z]{2}$")
# Tokens are opaque; this only refuses obviously malformed input before any network call.
_TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9._:\-]+$")
_HOSTNAME_SHAPE = re.compile(r"^[a-z0-9.-]{1,253}$")

_MODES = frozenset({"off", "enforce"})


class TurnstileAction(StrEnum):
    """One action per public journey, so one widget serves every step of that journey."""

    LOGIN = "login"  # password sign-in, login-code request and resend
    REGISTER = "register"  # username registration, registration-code request and resend
    PASSWORD_RECOVERY = "password_recovery"  # password recovery initiation


def is_test_secret(secret: str) -> bool:
    cleaned = secret.strip()
    return cleaned in OFFICIAL_TEST_SECRETS or bool(_TEST_SECRET_SHAPE.fullmatch(cleaned))


@dataclass(frozen=True, slots=True)
class TurnstileConfig:
    enabled: bool
    secret_key: str = ""
    expected_hostnames: frozenset[str] = frozenset()
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    verify_url: str = OFFICIAL_VERIFY_URL
    test_secret: bool = False

    def __repr__(self) -> str:  # never expose the secret through repr/logging
        return (
            f"TurnstileConfig(enabled={self.enabled}, secret_key='[REDACTED]', "
            f"expected_hostnames={sorted(self.expected_hostnames)}, "
            f"timeout_seconds={self.timeout_seconds}, test_secret={self.test_secret})"
        )

    @classmethod
    def disabled(cls) -> "TurnstileConfig":
        return cls(enabled=False)

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "TurnstileConfig":
        """Read and validate configuration; fail closed in strict environments."""
        env = os.environ if environ is None else environ
        environment = current_environment() if environ is None else (
            env.get("SCHOOL_ERP_ENV", "").strip().lower() or "development"
        )
        strict = environment in STRICT_ENVIRONMENTS
        mode = env.get("SCHOOL_ERP_TURNSTILE_MODE", "").strip().lower() or "off"
        if mode not in _MODES:
            raise SecurityConfigurationError(
                "SCHOOL_ERP_TURNSTILE_MODE must be 'off' or 'enforce'."
            )
        if strict and mode != "enforce":
            raise SecurityConfigurationError(
                "Refusing to start: bot protection is required in this environment "
                "(set SCHOOL_ERP_TURNSTILE_MODE=enforce)."
            )
        if mode == "off":
            return cls.disabled()

        secret = env.get("SCHOOL_ERP_TURNSTILE_SECRET_KEY", "").strip()
        if not secret:
            raise SecurityConfigurationError(
                "SCHOOL_ERP_TURNSTILE_SECRET_KEY is required when bot protection is enforced."
            )
        test_secret = is_test_secret(secret)
        if strict and test_secret:
            raise SecurityConfigurationError(
                "Refusing to start: a Cloudflare Turnstile test secret is not allowed in this "
                "environment."
            )

        hostnames = frozenset(
            item.strip().lower()
            for item in env.get("SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES", "").split(",")
            if item.strip()
        )
        bad = [name for name in hostnames if not _HOSTNAME_SHAPE.fullmatch(name)]
        if bad:
            raise SecurityConfigurationError(
                "SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES contains an invalid hostname."
            )
        if strict and not hostnames:
            raise SecurityConfigurationError(
                "Refusing to start: SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES is required in this "
                "environment."
            )

        raw_timeout = env.get("SCHOOL_ERP_TURNSTILE_TIMEOUT_SECONDS", "").strip()
        try:
            timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_SECONDS
        except ValueError:
            raise SecurityConfigurationError(
                "SCHOOL_ERP_TURNSTILE_TIMEOUT_SECONDS must be a number."
            ) from None
        if not (MIN_TIMEOUT_SECONDS <= timeout <= MAX_TIMEOUT_SECONDS):
            raise SecurityConfigurationError(
                "SCHOOL_ERP_TURNSTILE_TIMEOUT_SECONDS must be between 1 and 10."
            )

        verify_url = env.get("SCHOOL_ERP_TURNSTILE_VERIFY_URL", "").strip() or OFFICIAL_VERIFY_URL
        if verify_url != OFFICIAL_VERIFY_URL:
            if strict:
                raise SecurityConfigurationError(
                    "Refusing to start: SCHOOL_ERP_TURNSTILE_VERIFY_URL may not be overridden in "
                    "this environment."
                )
            parsed = urllib.parse.urlsplit(verify_url)
            if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
                raise SecurityConfigurationError(
                    "SCHOOL_ERP_TURNSTILE_VERIFY_URL may only point to a local stub "
                    "(http://127.0.0.1 or http://localhost) outside strict environments."
                )

        return cls(
            enabled=True,
            secret_key=secret,
            expected_hostnames=hostnames,
            timeout_seconds=timeout,
            verify_url=verify_url,
            test_secret=test_secret,
        )


# --- Transport -------------------------------------------------------------------

Transport = Callable[[str, bytes, float], tuple[int, bytes]]


class ProviderUnavailable(Exception):
    """Siteverify could not give a trustworthy answer (timeout, network, 5xx, malformed)."""


def urllib_transport(url: str, body: bytes, timeout: float) -> tuple[int, bytes]:
    """POST form-encoded ``body``; bounded by ``timeout``; returns (status, bytes)."""
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URL
            return resp.status, resp.read(64 * 1024)
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderUnavailable(type(exc).__name__) from None


# --- Verification ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class VerificationResult:
    ok: bool
    reason: str  # stable, secret-free code for audit/logs


# Cloudflare error codes that mean "this visitor's token is not acceptable".
_TOKEN_ERRORS = frozenset({"missing-input-response", "invalid-input-response", "timeout-or-duplicate"})
# Codes that mean our own configuration is broken: never the visitor's fault.
_CONFIG_ERRORS = frozenset({"missing-input-secret", "invalid-input-secret"})


class TurnstileVerifier:
    """Redeems one token with Siteverify and applies hostname/action/replay checks."""

    def __init__(
        self,
        config: TurnstileConfig,
        *,
        transport: Transport | None = None,
        replay_guard: Callable[[str], bool] | None = None,
    ) -> None:
        self.config = config
        self._transport = transport or urllib_transport
        # Returns True when the token digest is seen for the first time.
        self._replay_guard = replay_guard

    def verify(self, token: str, *, action: TurnstileAction, remote_ip: str | None) -> VerificationResult:
        """Return a result for token problems; raise ``ProviderUnavailable`` when unsure."""
        if not token:
            return VerificationResult(False, "TOKEN_MISSING")
        if len(token) > MAX_TOKEN_LENGTH or not _TOKEN_SHAPE.fullmatch(token):
            return VerificationResult(False, "TOKEN_MALFORMED")

        # Local single-use enforcement. Cloudflare's own replay detection is eventually
        # consistent (closely spaced redemptions may both succeed), so a token digest is
        # remembered for the token's whole validity period and a second use is refused
        # before any provider call. Cloudflare's published test site keys always issue the
        # same dummy token, so with a test secret (refused in staging/production, like the
        # hostname/action checks below) the guard would refuse every request after the first.
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        guard = None if self.config.test_secret else self._replay_guard
        if guard is not None and not guard(digest):
            return VerificationResult(False, "TOKEN_REPLAYED")

        form = {
            "secret": self.config.secret_key,
            "response": token,
            "idempotency_key": str(uuid.uuid4()),
        }
        if remote_ip:
            form["remoteip"] = remote_ip
        body = urllib.parse.urlencode(form).encode("ascii")

        status_code, raw = self._transport(self.config.verify_url, body, self.config.timeout_seconds)
        if status_code != 200:
            raise ProviderUnavailable(f"HTTP_{status_code}")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ProviderUnavailable("MALFORMED_RESPONSE") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("success"), bool):
            raise ProviderUnavailable("MALFORMED_RESPONSE")
        errors = payload.get("error-codes") or []
        if not isinstance(errors, list):
            raise ProviderUnavailable("MALFORMED_RESPONSE")
        error_set = {str(code) for code in errors}

        if not payload["success"]:
            if error_set & _CONFIG_ERRORS:
                # Our secret is wrong: an outage of protection, not a visitor failure.
                logger.error("Turnstile verification refused the configured secret (%s).",
                             ",".join(sorted(error_set & _CONFIG_ERRORS)))
                raise ProviderUnavailable("CONFIG_REJECTED")
            if "internal-error" in error_set or "bad-request" in error_set:
                raise ProviderUnavailable("PROVIDER_ERROR")
            if "timeout-or-duplicate" in error_set:
                return VerificationResult(False, "TOKEN_EXPIRED_OR_DUPLICATE")
            return VerificationResult(False, "TOKEN_INVALID")

        # Cloudflare's test secrets return hostname "example.com" and no action, so these
        # checks are applied only with real keys (test secrets never pass startup in
        # strict environments).
        if not self.config.test_secret:
            hostname = payload.get("hostname")
            if self.config.expected_hostnames and (
                not isinstance(hostname, str) or hostname.lower() not in self.config.expected_hostnames
            ):
                return VerificationResult(False, "HOSTNAME_MISMATCH")
            if payload.get("action") != action.value:
                return VerificationResult(False, "ACTION_MISMATCH")
        return VerificationResult(True, "VERIFIED")


# --- FastAPI integration -----------------------------------------------------------


def configure_turnstile(app, *, config: TurnstileConfig | None = None, transport: Transport | None = None) -> None:
    """Bind the verifier to ``app.state``; replay digests share the rate-limiter backend."""
    cfg = TurnstileConfig.from_env() if config is None else config
    app.state.turnstile_config = cfg
    app.state.turnstile_transport = transport


def _replay_guard_for(request: Request) -> Callable[[str], bool]:
    backend = getattr(request.app.state, "rate_limiter_backend", None)

    def first_use(digest: str) -> bool:
        if backend is None:  # development without a shared backend: in-process only
            return _LOCAL_SEEN.first_use(digest)
        return backend.increment(
            f"turnstile_token:{digest}", limit=1, window_seconds=TOKEN_VALIDITY_SECONDS
        )

    return first_use


class _LocalSeen:
    def __init__(self) -> None:
        from app.authn.abuse import InMemorySharedRateLimiterBackend

        self._backend = InMemorySharedRateLimiterBackend()

    def first_use(self, digest: str) -> bool:
        return self._backend.increment(
            f"turnstile_token:{digest}", limit=1, window_seconds=TOKEN_VALIDITY_SECONDS
        )


_LOCAL_SEEN = _LocalSeen()

_FAILURE_MESSAGE = (
    "The automated-access check did not succeed. Complete the check again and resubmit."
)


def _refuse(status_code: int, code: str, message: str, headers: dict[str, str] | None = None) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        headers={"Cache-Control": "no-store", **(headers or {})},
        detail={"code": code, "message": message},
    )


def enforce_turnstile(request: Request, action: TurnstileAction) -> None:
    """Verify the request's Turnstile token for ``action`` or raise a safe refusal.

    Refusals: ``403 BOT_CHECK_REQUIRED`` (no token), ``403 BOT_CHECK_FAILED`` (invalid,
    expired, replayed, wrong hostname/action), ``429 RATE_LIMITED`` (repeated failures
    from one client), ``503 BOT_CHECK_UNAVAILABLE`` (provider timeout, error or malformed
    reply; never a silent bypass).
    """
    config: TurnstileConfig = getattr(request.app.state, "turnstile_config", None) or TurnstileConfig.disabled()
    if not config.enabled:
        return

    client_ip = resolve_client_ip(request, getattr(request.app.state, "trusted_proxy_config", None))
    failure_limiter = getattr(request.app.state, "turnstile_failure_limiter", None)
    if failure_limiter is not None and failure_limiter.is_limited(client_ip, action.value):
        raise _refuse(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "RATE_LIMITED",
            "Too many attempts. Please wait a moment and try again.",
            {"Retry-After": str(int(failure_limiter.window))},
        )

    token = request.headers.get(TOKEN_HEADER, "").strip()
    if not token:
        logger.info("bot check refused action=%s reason=TOKEN_MISSING", action.value)
        raise _refuse(
            status.HTTP_403_FORBIDDEN,
            "BOT_CHECK_REQUIRED",
            "Complete the automated-access check, then submit again.",
        )

    verifier = TurnstileVerifier(
        config,
        transport=getattr(request.app.state, "turnstile_transport", None),
        replay_guard=_replay_guard_for(request),
    )
    try:
        result = verifier.verify(token, action=action, remote_ip=client_ip)
    except ProviderUnavailable as exc:
        # Fail closed. The reason is a fixed code; no token, secret or body is logged.
        logger.warning("bot check unavailable action=%s reason=%s", action.value, exc)
        raise _refuse(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "BOT_CHECK_UNAVAILABLE",
            "The automated-access check is temporarily unavailable. Please try again shortly.",
        ) from None

    if not result.ok:
        if failure_limiter is not None:
            failure_limiter.admit(client_ip, action.value)
        logger.info("bot check refused action=%s reason=%s", action.value, result.reason)
        raise _refuse(status.HTTP_403_FORBIDDEN, "BOT_CHECK_FAILED", _FAILURE_MESSAGE)


def require_turnstile(action: TurnstileAction):
    """FastAPI dependency factory; list it after the pre-auth CSRF dependency."""

    def _dependency(request: Request) -> None:
        enforce_turnstile(request, action)

    _dependency.__name__ = f"require_turnstile_{action.value}"
    return _dependency
