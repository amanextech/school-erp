"""Shared-state rate-limiting abstraction and fail-closed production wrapper (AUTH-021)."""

from __future__ import annotations

import threading
import time
from typing import Protocol, runtime_checkable

from app.authn.config import is_production_env


class RateLimiterUnavailable(RuntimeError):
    """Raised when a mandatory shared rate-limiter backend is unavailable."""


@runtime_checkable
class SharedRateLimiterBackend(Protocol):
    """Contract for multi-instance atomic rate-limiting backends (e.g., Redis)."""

    def is_limited(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool: ...

    def increment(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
        """Increment bucket atomically; return True if admitted, False if limit exceeded."""
        ...


class InMemorySharedRateLimiterBackend:
    """Thread-safe in-memory backend for local dev, unit tests, and simulated multi-worker tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, int]] = {}

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    def is_limited(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        with self._lock:
            entry = self._buckets.get(bucket_key)
            if entry is None:
                return False
            started, count = entry
            if now - started >= window_seconds:
                self._buckets.pop(bucket_key, None)
                return False
            return count >= limit

    def increment(self, bucket_key: str, *, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        with self._lock:
            entry = self._buckets.get(bucket_key)
            if entry is None or (now - entry[0]) >= window_seconds:
                self._buckets[bucket_key] = (now, 1)
                return True
            started, count = entry
            if count >= limit:
                return False
            self._buckets[bucket_key] = (started, count + 1)
            return True

    def admit_all(
        self,
        buckets: tuple[tuple[str, int], ...],
        *,
        window_seconds: float,
    ) -> bool:
        """Atomically check every bucket before incrementing any bucket."""
        now = time.monotonic()
        with self._lock:
            for bucket_key, limit in buckets:
                if limit <= 0:
                    return False
                entry = self._buckets.get(bucket_key)
                if entry is not None:
                    started, count = entry
                    if now - started >= window_seconds:
                        self._buckets.pop(bucket_key, None)
                    elif count >= limit:
                        return False
            for bucket_key, _limit in buckets:
                entry = self._buckets.get(bucket_key)
                if entry is None or (now - entry[0]) >= window_seconds:
                    self._buckets[bucket_key] = (now, 1)
                else:
                    started, count = entry
                    self._buckets[bucket_key] = (started, count + 1)
            return True


class SharedRateLimiter:
    """Rate limiter compatible with ``RateLimiter`` interface backed by ``SharedRateLimiterBackend``."""

    def __init__(
        self,
        *,
        namespace: str,
        backend: SharedRateLimiterBackend | None = None,
        window: float = 300,
        per_key: int = 5,
        per_actor: int = 20,
        total: int | None = None,
    ) -> None:
        self.namespace = namespace
        self.backend = backend
        self.window = window
        self.per_key = per_key
        self.per_actor = per_actor
        self.total = total

    def reset(self) -> None:
        if self.backend is not None and hasattr(self.backend, "reset"):
            self.backend.reset()

    def _buckets(self, actor: object, key: object) -> tuple[tuple[str, int], ...]:
        buckets: list[tuple[str, int]] = []
        if self.total is not None:
            buckets.append((f"{self.namespace}:total", self.total))
        buckets.append((f"{self.namespace}:actor:{actor}", self.per_actor))
        buckets.append((f"{self.namespace}:key:{actor}:{key}", self.per_key))
        return tuple(buckets)

    def _require_backend(self) -> SharedRateLimiterBackend:
        if self.backend is None:
            if is_production_env():
                raise RateLimiterUnavailable(
                    "Shared rate-limiter backend is required in production."
                )
            self.backend = InMemorySharedRateLimiterBackend()
        return self.backend

    def is_limited(self, actor: object, key: object) -> bool:
        backend = self._require_backend()
        try:
            buckets = self._buckets(actor, key)
            return any(
                backend.is_limited(bkey, limit=limit, window_seconds=self.window)
                for bkey, limit in buckets
            )
        except RateLimiterUnavailable:
            raise
        except Exception as exc:
            raise RateLimiterUnavailable("Shared rate-limiter backend error.") from exc

    def admit(self, actor: object, key: object) -> int | None:
        """Admit a request across all configured buckets (total, actor, key).

        Uses the backend's optional atomic ``admit_all()`` method when available (e.g.
        ``ValkeyRateLimiterBackend`` single multi-key Lua script and
        ``InMemorySharedRateLimiterBackend``) so rejected requests never consume quota in
        other buckets. Falls back to sequential ``is_limited()``/``increment()`` only for
        legacy custom backends that implement only the base two-method protocol.
        """
        backend = self._require_backend()
        try:
            buckets = self._buckets(actor, key)
            admit_all = getattr(backend, "admit_all", None)
            if callable(admit_all):
                return 0 if admit_all(buckets, window_seconds=self.window) else None
            if any(
                backend.is_limited(bkey, limit=limit, window_seconds=self.window)
                for bkey, limit in buckets
            ):
                return None
            for bkey, limit in buckets:
                if not backend.increment(bkey, limit=limit, window_seconds=self.window):
                    return None
            return 0
        except RateLimiterUnavailable:
            raise
        except Exception as exc:
            raise RateLimiterUnavailable("Shared rate-limiter backend error.") from exc
