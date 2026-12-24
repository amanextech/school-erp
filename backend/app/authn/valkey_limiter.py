"""Production-capable Valkey backend for ``SharedRateLimiterBackend`` (UAT-AD-002).

Configured via ``SCHOOL_ERP_RATE_LIMITER_FACTORY=app.authn.valkey_limiter:create_valkey_rate_limiter_backend``.
All credentials are supplied via environment variables or a mounted password file and are
never embedded in source code or logged. Every backend error fails closed by raising
``RateLimiterUnavailable``.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.authn.abuse import RateLimiterUnavailable
from app.authn.config import STRICT_ENVIRONMENTS, SecurityConfigurationError

# Atomic single-bucket check-and-increment with millisecond expiration.
# Prevents incrementing above ``limit`` and heals keys missing a TTL (pttl < 0).
_ATOMIC_INCREMENT_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
if limit <= 0 then
    return 0
end
local current = redis.call('GET', key)
if current and tonumber(current) >= limit then
    return 0
end
local updated = redis.call('INCR', key)
if updated == 1 then
    redis.call('PEXPIRE', key, window_ms)
else
    local pttl = redis.call('PTTL', key)
    if pttl < 0 then
        redis.call('PEXPIRE', key, window_ms)
    end
end
if updated > limit then
    return 0
end
return 1
"""

# Atomic multi-bucket check-then-increment across all supplied buckets (UAT-003A-R1).
# ARGV[1] = window_ms; ARGV[2..n+1] = per-key limit matching KEYS[1..n].
# Rejects before mutating any key if any bucket is at/above its limit.
_ATOMIC_ADMIT_ALL_LUA = """
local window_ms = tonumber(ARGV[1])
local count = #KEYS
if count == 0 then
    return 1
end
for i = 1, count do
    local limit = tonumber(ARGV[i + 1])
    if limit == nil or limit <= 0 then
        return 0
    end
    local current = redis.call('GET', KEYS[i])
    if current and tonumber(current) >= limit then
        return 0
    end
end
for i = 1, count do
    local key = KEYS[i]
    local updated = redis.call('INCR', key)
    if updated == 1 then
        redis.call('PEXPIRE', key, window_ms)
    else
        local pttl = redis.call('PTTL', key)
        if pttl < 0 then
            redis.call('PEXPIRE', key, window_ms)
        end
    end
end
return 1
"""


def _read_password_file(path_value: str) -> str:
    path = Path(path_value)
    if not path.is_file():
        raise SecurityConfigurationError("SCHOOL_ERP_VALKEY_PASSWORD_FILE does not exist.")
    try:
        password = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise SecurityConfigurationError("SCHOOL_ERP_VALKEY_PASSWORD_FILE is unreadable.") from exc
    if not password:
        raise SecurityConfigurationError("SCHOOL_ERP_VALKEY_PASSWORD_FILE is empty.")
    return password


def _parse_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def _parse_positive_float(raw: str, name: str, default: float) -> float:
    cleaned = raw.strip()
    if not cleaned:
        return default
    try:
        parsed = float(cleaned)
    except ValueError as exc:
        raise SecurityConfigurationError(f"{name} must be a positive number.") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise SecurityConfigurationError(f"{name} must be a positive number.")
    return parsed


def _parse_non_negative_int(raw: str, name: str, default: int) -> int:
    cleaned = raw.strip()
    if not cleaned:
        return default
    if not cleaned.isdecimal():
        raise SecurityConfigurationError(f"{name} must be a non-negative integer.")
    return int(cleaned)


class ValkeyRateLimiterBackend:
    """Atomic Valkey-backed implementation of ``SharedRateLimiterBackend``.

    Guarantees single-bucket atomicity across concurrent workers via a server-side Lua
    script. Note: ``SharedRateLimiter.admit()`` currently performs multiple sequential
    ``is_limited()``/``increment()`` calls across ``total``, ``actor``, and ``key`` buckets;
    see ``app.authn.abuse`` docstring for the documented multi-bucket atomicity limitation.
    """

    def __init__(
        self,
        client: Any,
        *,
        key_prefix: str = "veenakshara:rl",
    ) -> None:
        cleaned_prefix = key_prefix.strip().rstrip(":")
        if not cleaned_prefix:
            raise ValueError("key_prefix must be non-empty.")
        self._client = client
        self._key_prefix = cleaned_prefix
        self._increment_script = client.register_script(_ATOMIC_INCREMENT_LUA)
        self._admit_all_script = client.register_script(_ATOMIC_ADMIT_ALL_LUA)

    def _full_key(self, bucket_key: str) -> str:
        return f"{self._key_prefix}:{bucket_key}"

    @staticmethod
    def _window_ms(window_seconds: float) -> int:
        if not math.isfinite(window_seconds) or window_seconds <= 0:
            raise RateLimiterUnavailable("Invalid rate-limiter window configuration.")
        return max(1, int(math.ceil(window_seconds * 1000.0)))

    def ping(self) -> None:
        """Verify connectivity and authentication; fail closed on any error."""
        try:
            ok = self._client.ping()
        except Exception as exc:  # noqa: BLE001
            raise RateLimiterUnavailable(
                f"Valkey rate-limiter ping failed: {type(exc).__name__}."
            ) from exc
        if not ok:
            raise RateLimiterUnavailable("Valkey rate-limiter ping returned false.")

    def is_limited(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
        if limit <= 0:
            return True
        self._window_ms(window_seconds)
        try:
            raw = self._client.get(self._full_key(bucket_key))
        except Exception as exc:  # noqa: BLE001
            raise RateLimiterUnavailable(
                f"Valkey rate-limiter read failed: {type(exc).__name__}."
            ) from exc
        if raw is None:
            return False
        try:
            return int(raw) >= limit
        except (TypeError, ValueError) as exc:
            raise RateLimiterUnavailable("Valkey rate-limiter returned invalid counter data.") from exc

    def increment(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
        if limit <= 0:
            return False
        window_ms = self._window_ms(window_seconds)
        try:
            result = self._increment_script(
                keys=[self._full_key(bucket_key)],
                args=[int(limit), window_ms],
            )
        except RateLimiterUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RateLimiterUnavailable(
                f"Valkey rate-limiter increment failed: {type(exc).__name__}."
            ) from exc
        return int(result) == 1

    def admit_all(
        self,
        buckets: tuple[tuple[str, int], ...],
        *,
        window_seconds: float,
    ) -> bool:
        """Atomically check all buckets and increment only when every bucket permits."""
        if not buckets:
            return True
        for _bkey, limit in buckets:
            if limit <= 0:
                return False
        window_ms = self._window_ms(window_seconds)
        keys = [self._full_key(bkey) for bkey, _limit in buckets]
        args = [window_ms, *(int(limit) for _bkey, limit in buckets)]
        try:
            result = self._admit_all_script(keys=keys, args=args)
        except RateLimiterUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RateLimiterUnavailable(
                f"Valkey rate-limiter admit_all failed: {type(exc).__name__}."
            ) from exc
        return int(result) == 1

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        verify_connection: bool = True,
    ) -> ValkeyRateLimiterBackend:
        """Construct a ``ValkeyRateLimiterBackend`` from environment configuration."""
        try:
            import valkey
        except ImportError as exc:
            raise SecurityConfigurationError("The 'valkey' package is not installed.") from exc

        env = os.environ if env is None else env
        key_prefix = env.get("SCHOOL_ERP_VALKEY_KEY_PREFIX", "veenakshara:rl").strip() or "veenakshara:rl"
        socket_timeout = _parse_positive_float(
            env.get("SCHOOL_ERP_VALKEY_SOCKET_TIMEOUT", ""),
            "SCHOOL_ERP_VALKEY_SOCKET_TIMEOUT",
            1.0,
        )
        connect_timeout = _parse_positive_float(
            env.get("SCHOOL_ERP_VALKEY_CONNECT_TIMEOUT", ""),
            "SCHOOL_ERP_VALKEY_CONNECT_TIMEOUT",
            1.0,
        )

        url = env.get("SCHOOL_ERP_VALKEY_URL", "").strip()
        if url:
            strict = env.get("SCHOOL_ERP_ENV", "").strip().lower() in STRICT_ENVIRONMENTS
            if strict and not urlsplit(url).password:
                raise SecurityConfigurationError(
                    "SCHOOL_ERP_VALKEY_URL must carry a password in this environment."
                )
            client = valkey.Valkey.from_url(
                url,
                socket_timeout=socket_timeout,
                socket_connect_timeout=connect_timeout,
                decode_responses=True,
                health_check_interval=30,
            )
        else:
            host = env.get("SCHOOL_ERP_VALKEY_HOST", "").strip()
            if not host:
                raise SecurityConfigurationError(
                    "Set SCHOOL_ERP_VALKEY_URL or SCHOOL_ERP_VALKEY_HOST for the Valkey rate limiter."
                )
            port = _parse_non_negative_int(
                env.get("SCHOOL_ERP_VALKEY_PORT", ""),
                "SCHOOL_ERP_VALKEY_PORT",
                6379,
            )
            if not 0 < port < 65536:
                raise SecurityConfigurationError("SCHOOL_ERP_VALKEY_PORT must be a valid port number.")
            db = _parse_non_negative_int(
                env.get("SCHOOL_ERP_VALKEY_DB", ""),
                "SCHOOL_ERP_VALKEY_DB",
                0,
            )
            username = env.get("SCHOOL_ERP_VALKEY_USERNAME", "").strip() or None
            password_file = env.get("SCHOOL_ERP_VALKEY_PASSWORD_FILE", "").strip()
            if password_file:
                password: str | None = _read_password_file(password_file)
            else:
                raw_pw = env.get("SCHOOL_ERP_VALKEY_PASSWORD", "")
                password = raw_pw if raw_pw else None
            use_tls = _parse_bool(env.get("SCHOOL_ERP_VALKEY_TLS"))
            environment = env.get("SCHOOL_ERP_ENV", "").strip().lower()
            if environment in STRICT_ENVIRONMENTS and not password:
                raise SecurityConfigurationError(
                    "Set SCHOOL_ERP_VALKEY_PASSWORD_FILE: an unauthenticated Valkey is refused "
                    "in this environment."
                )
            client = valkey.Valkey(
                host=host,
                port=port,
                db=db,
                username=username,
                password=password,
                ssl=use_tls,
                socket_timeout=socket_timeout,
                socket_connect_timeout=connect_timeout,
                decode_responses=True,
                health_check_interval=30,
            )

        backend = cls(client, key_prefix=key_prefix)
        if verify_connection:
            try:
                backend.ping()
            except RateLimiterUnavailable as exc:
                try:
                    client.close()
                except Exception:  # noqa: BLE001
                    pass
                raise SecurityConfigurationError(
                    "Valkey rate-limiter connectivity/authentication check failed."
                ) from exc
        return backend


def create_valkey_rate_limiter_backend() -> ValkeyRateLimiterBackend:
    """Zero-argument factory for ``SCHOOL_ERP_RATE_LIMITER_FACTORY``."""
    return ValkeyRateLimiterBackend.from_env(verify_connection=True)
