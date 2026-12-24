"""Production security configuration and mandatory secret validation (AUTH-021)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from app.authn.proxy import TrustedProxyConfig

MIN_SECRET_LENGTH = 32
_PLACEHOLDER_MARKERS = ("changeme", "default", "example", "placeholder", "test-secret")
_ALLOWED_ENVIRONMENTS = frozenset({"development", "test", "staging", "production"})
# Environments that serve real traffic or shared data and therefore never fall back to
# ephemeral per-process secrets or an in-memory rate limiter.
STRICT_ENVIRONMENTS = frozenset({"staging", "production"})
RATE_LIMITER_FACTORY_VAR = "SCHOOL_ERP_RATE_LIMITER_FACTORY"
logger = logging.getLogger(__name__)


class SecurityConfigurationError(RuntimeError):
    """Raised when production security configuration is missing or insecure."""


@dataclass(frozen=True, slots=True)
class SecurityConfig:
    environment: str
    cookie_secure: bool
    csrf_secret_configured: bool
    otp_secret_configured: bool
    shared_limiter_configured: bool


def current_environment() -> str:
    """Normalized ``SCHOOL_ERP_ENV``. Unset means ``development`` (see docs: not recommended)."""
    return os.environ.get("SCHOOL_ERP_ENV", "").strip().lower() or "development"


def is_production_env() -> bool:
    """True for strict environments (production and staging): no insecure fallbacks."""
    return current_environment() in STRICT_ENVIRONMENTS


def _is_strong_secret(value: str | None) -> bool:
    if not value:
        return False
    cleaned = value.strip()
    if len(cleaned) < MIN_SECRET_LENGTH:
        return False
    lowered = cleaned.lower()
    return not any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


# Independently managed keys and separate database identities (AUTH-026).
_SECRET_SETTINGS = (
    "SCHOOL_ERP_GRAPH_CLIENT_SECRET",
    "SCHOOL_ERP_CSRF_SECRET",
    "SCHOOL_ERP_OTP_SECRET",
    "SCHOOL_ERP_TURNSTILE_SECRET_KEY",
    "SCHOOL_ERP_DB_APP_PASSWORD",
    "SCHOOL_ERP_DB_AUTHORITY_PASSWORD",
    "SCHOOL_ERP_DB_MIGRATOR_PASSWORD",
    "SCHOOL_ERP_VALKEY_PASSWORD",
)
_DATABASE_USER_SETTINGS = (
    "SCHOOL_ERP_DB_APP_USER",
    "SCHOOL_ERP_DB_AUTHORITY_USER",
    "SCHOOL_ERP_DB_MIGRATOR_USER",
)


def _reused_secrets(env) -> list[str]:
    """Problems naming the settings that share a secret or a database identity. No values.

    Valkey takes its credential from the URL when one is set, otherwise from the password
    file, otherwise from the password setting. Supplying a URL and a separate credential is
    ambiguous and refused, and every supplied Valkey credential is compared.
    """
    secrets = [(name, env.get(name, "").strip()) for name in _SECRET_SETTINGS]
    password_file = env.get("SCHOOL_ERP_VALKEY_PASSWORD_FILE", "").strip()
    if password_file:
        try:
            with open(password_file, encoding="utf-8") as handle:
                secrets.append(("SCHOOL_ERP_VALKEY_PASSWORD_FILE", handle.read().strip()))
        except OSError:
            pass  # the limiter itself refuses an unreadable file
    problems: list[str] = []
    url = env.get("SCHOOL_ERP_VALKEY_URL", "").strip()
    if url:
        try:
            parts = urlsplit(url)
            query = {name.lower() for name in parse_qs(parts.query, keep_blank_values=True)}
            secrets.append(("SCHOOL_ERP_VALKEY_URL", unquote(parts.password or "")))
        except ValueError:
            query = set()
            problems.append("SCHOOL_ERP_VALKEY_URL is not a valid URL")
        if query & {"password", "username"}:
            problems.append("SCHOOL_ERP_VALKEY_URL must not carry credentials in its query")
        if password_file or env.get("SCHOOL_ERP_VALKEY_PASSWORD", "").strip():
            problems.append(
                "SCHOOL_ERP_VALKEY_URL must not be combined with a separate Valkey password"
            )
    users = [(name, env.get(name, "").strip()) for name in _DATABASE_USER_SETTINGS]
    for kind, values in (("secret", secrets), ("database user", users)):
        seen: dict[str, str] = {}
        for name, value in values:
            first = seen.setdefault(value, name)
            both_valkey = "VALKEY" in name and "VALKEY" in first
            if value and first != name and not both_valkey:
                problems.append(f"{name} must differ from {first} (shared {kind})")
    return problems


def validate_production_security_config(
    *,
    has_shared_limiter: bool = False,
    require_shared_limiter: bool = False,
) -> SecurityConfig:
    """Validate mandatory secrets, proxy CIDRs, and secure flags; fail closed in production."""
    env = current_environment()
    if env not in _ALLOWED_ENVIRONMENTS:
        raise SecurityConfigurationError(
            f"Unsupported SCHOOL_ERP_ENV={env!r}; expected one of {sorted(_ALLOWED_ENVIRONMENTS)}."
        )
    cookie_secure_raw = os.environ.get("SCHOOL_ERP_COOKIE_SECURE", "").strip().lower()
    if env in STRICT_ENVIRONMENTS:
        cookie_secure = cookie_secure_raw != "false"
    else:
        cookie_secure = cookie_secure_raw != "false" if cookie_secure_raw else True

    csrf_secret = os.environ.get("SCHOOL_ERP_CSRF_SECRET", "")
    otp_secret = os.environ.get("SCHOOL_ERP_OTP_SECRET", "")

    csrf_ok = _is_strong_secret(csrf_secret)
    otp_ok = _is_strong_secret(otp_secret)

    try:
        TrustedProxyConfig.from_env()
    except ValueError as exc:
        raise SecurityConfigurationError(f"Invalid SCHOOL_ERP_TRUSTED_PROXIES: {exc}") from exc

    if "SCHOOL_ERP_ENV" not in os.environ:
        logger.warning(
            "SCHOOL_ERP_ENV is not set; running as 'development' with ephemeral secrets and an "
            "in-memory rate limiter. Set it explicitly (production/staging) on any shared host."
        )

    if env in STRICT_ENVIRONMENTS:
        missing: list[str] = []
        if not csrf_ok:
            missing.append("SCHOOL_ERP_CSRF_SECRET (>= 32 non-placeholder chars)")
        if not otp_ok:
            missing.append("SCHOOL_ERP_OTP_SECRET (>= 32 non-placeholder chars)")
        if not cookie_secure:
            missing.append("SCHOOL_ERP_COOKIE_SECURE must not be false")
        missing.extend(_reused_secrets(os.environ))
        if require_shared_limiter and not has_shared_limiter:
            missing.append(
                "a shared RateLimiterBackend is required "
                f"(set {RATE_LIMITER_FACTORY_VAR}=<module>:<callable>)"
            )
        if missing:
            raise SecurityConfigurationError(
                "Refusing to start in production without mandatory security configuration: "
                + ", ".join(missing)
            )

    return SecurityConfig(
        environment=env,
        cookie_secure=cookie_secure,
        csrf_secret_configured=csrf_ok,
        otp_secret_configured=otp_ok,
        shared_limiter_configured=has_shared_limiter,
    )


def load_rate_limiter_backend_from_env():
    """Build the shared rate-limiter backend named by ``SCHOOL_ERP_RATE_LIMITER_FACTORY``.

    The value is ``<module>:<callable>``; the callable takes no arguments and returns an
    object implementing ``SharedRateLimiterBackend`` (atomic ``increment`` with TTL, e.g. a
    Redis-backed class). The factory is operator-supplied deployment code: this module does
    not choose or bundle any external service. Returns ``None`` when unset.
    """
    import importlib

    from app.authn.abuse import SharedRateLimiterBackend

    spec = os.environ.get(RATE_LIMITER_FACTORY_VAR, "").strip()
    if not spec:
        return None
    module_name, sep, attr = spec.partition(":")
    if not sep or not module_name or not attr:
        raise SecurityConfigurationError(
            f"{RATE_LIMITER_FACTORY_VAR} must have the form '<module>:<callable>'."
        )
    try:
        factory = getattr(importlib.import_module(module_name), attr)
        backend = factory()
    except Exception as exc:  # noqa: BLE001
        raise SecurityConfigurationError(
            f"{RATE_LIMITER_FACTORY_VAR} could not be loaded: {type(exc).__name__}."
        ) from exc
    if not isinstance(backend, SharedRateLimiterBackend):
        raise SecurityConfigurationError(
            f"{RATE_LIMITER_FACTORY_VAR} must return an object implementing "
            "SharedRateLimiterBackend (is_limited, increment)."
        )
    return backend


def mobile_otp_enabled() -> bool:
    """AUTH-022: SMS codes and SMS recovery stay off in strict environments.

    A mobile OTP proves possession of a number, not that the same person still holds it.
    Deliberately not configurable: enabling it is a reviewed code change, made once the
    reassignment safeguards, the provider and independent acceptance are in place.
    """
    return current_environment() not in STRICT_ENVIRONMENTS
