"""Unit, concurrency, and disposable integration tests for ValkeyRateLimiterBackend (UAT-AD-002)."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.authn.abuse import RateLimiterUnavailable, SharedRateLimiterBackend
from app.authn.config import SecurityConfigurationError, load_rate_limiter_backend_from_env
from app.authn.valkey_limiter import ValkeyRateLimiterBackend


class _FakeValkeyClient:
    """Thread-safe minimal fake matching the client interface used by ValkeyRateLimiterBackend."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, tuple[int, float]] = {}

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            val, exp = entry
            if time.monotonic() >= exp:
                self._data.pop(key, None)
                return None
            return str(val)

    def register_script(self, lua: str):
        is_admit_all = "#KEYS" in lua

        def _run(*, keys: list[str], args: list[int]) -> int:
            now = time.monotonic()
            if is_admit_all:
                window_ms = int(args[0])
                limits = [int(x) for x in args[1:]]
                with self._lock:
                    for key, limit in zip(keys, limits, strict=True):
                        if limit <= 0:
                            return 0
                        entry = self._data.get(key)
                        if entry is not None and now >= entry[1]:
                            self._data.pop(key, None)
                            entry = None
                        if entry is not None and entry[0] >= limit:
                            return 0
                    for key in keys:
                        entry = self._data.get(key)
                        if entry is None:
                            self._data[key] = (1, now + window_ms / 1000.0)
                        else:
                            self._data[key] = (entry[0] + 1, entry[1])
                    return 1

            key = keys[0]
            limit, window_ms = int(args[0]), int(args[1])
            if limit <= 0:
                return 0
            with self._lock:
                entry = self._data.get(key)
                if entry is not None and now >= entry[1]:
                    entry = None
                    self._data.pop(key, None)
                if entry is not None and entry[0] >= limit:
                    return 0
                if entry is None:
                    self._data[key] = (1, now + window_ms / 1000.0)
                    return 1
                updated = entry[0] + 1
                self._data[key] = (updated, entry[1])
                return 1 if updated <= limit else 0

        return _run


def test_valkey_backend_satisfies_protocol_and_limits() -> None:
    backend = ValkeyRateLimiterBackend(_FakeValkeyClient(), key_prefix="test:rl")
    assert isinstance(backend, SharedRateLimiterBackend)
    assert backend.is_limited("k1", limit=2, window_seconds=1.0) is False
    assert backend.increment("k1", limit=2, window_seconds=1.0) is True
    assert backend.increment("k1", limit=2, window_seconds=1.0) is True
    assert backend.is_limited("k1", limit=2, window_seconds=1.0) is True
    assert backend.increment("k1", limit=2, window_seconds=1.0) is False


def test_valkey_backend_fails_closed_on_client_errors() -> None:
    client = MagicMock()
    client.get.side_effect = ConnectionError("down")
    script = MagicMock(side_effect=ConnectionError("down"))
    client.register_script.return_value = script
    backend = ValkeyRateLimiterBackend(client, key_prefix="test:rl")

    with pytest.raises(RateLimiterUnavailable):
        backend.is_limited("k1", limit=5, window_seconds=60)
    with pytest.raises(RateLimiterUnavailable):
        backend.increment("k1", limit=5, window_seconds=60)


def test_valkey_backend_zero_limit_fails_closed() -> None:
    backend = ValkeyRateLimiterBackend(_FakeValkeyClient())
    assert backend.is_limited("k", limit=0, window_seconds=60) is True
    assert backend.increment("k", limit=0, window_seconds=60) is False


def test_valkey_backend_from_env_reads_password_file_and_validates(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    with pytest.raises(SecurityConfigurationError, match="does not exist"):
        ValkeyRateLimiterBackend.from_env(
            {"SCHOOL_ERP_VALKEY_HOST": "127.0.0.1", "SCHOOL_ERP_VALKEY_PASSWORD_FILE": str(missing)},
            verify_connection=False,
        )

    pw_file = tmp_path / "valkey.pw"
    pw_file.write_text("synthetic-test-pw\n", encoding="utf-8")
    backend = ValkeyRateLimiterBackend.from_env(
        {
            "SCHOOL_ERP_VALKEY_HOST": "127.0.0.1",
            "SCHOOL_ERP_VALKEY_PORT": "6399",
            "SCHOOL_ERP_VALKEY_PASSWORD_FILE": str(pw_file),
        },
        verify_connection=False,
    )
    assert isinstance(backend, SharedRateLimiterBackend)


def test_valkey_backend_unavailable_at_startup_fails_closed() -> None:
    with pytest.raises(SecurityConfigurationError, match="connectivity/authentication"):
        ValkeyRateLimiterBackend.from_env(
            {
                "SCHOOL_ERP_VALKEY_HOST": "127.0.0.1",
                "SCHOOL_ERP_VALKEY_PORT": "1",
                "SCHOOL_ERP_VALKEY_CONNECT_TIMEOUT": "0.2",
                "SCHOOL_ERP_VALKEY_SOCKET_TIMEOUT": "0.2",
            },
            verify_connection=True,
        )


def test_valkey_backend_concurrent_fake_never_exceeds_limit() -> None:
    backend = ValkeyRateLimiterBackend(_FakeValkeyClient())
    limit = 10
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(
            pool.map(lambda _: backend.increment("race", limit=limit, window_seconds=30), range(60))
        )
    assert results.count(True) == limit
    assert results.count(False) == 50


def test_admit_all_rejected_request_does_not_burn_other_buckets() -> None:
    from app.authn.abuse import InMemorySharedRateLimiterBackend, SharedRateLimiter

    for backend in (InMemorySharedRateLimiterBackend(), ValkeyRateLimiterBackend(_FakeValkeyClient())):
        limiter = SharedRateLimiter(
            namespace="auth",
            backend=backend,
            window=60,
            per_key=2,
            per_actor=5,
            total=10,
        )
        assert limiter.admit("actor1", "k1") == 0
        assert limiter.admit("actor1", "k1") == 0
        # k1 is now exhausted (2/2), so rejected attempts must NOT consume actor1 or total quota.
        for _ in range(5):
            assert limiter.admit("actor1", "k1") is None
        # Remaining actor1 quota must still be 3 (for k2/k3).
        assert limiter.admit("actor1", "k2") == 0
        assert limiter.admit("actor1", "k2") == 0
        assert limiter.admit("actor1", "k3") == 0
        assert limiter.admit("actor1", "k3") is None


def _valkey_integration_enabled() -> bool:
    return os.environ.get("SCHOOL_ERP_RUN_VALKEY_TESTS") == "1"


@pytest.mark.skipif(not _valkey_integration_enabled(), reason="SCHOOL_ERP_RUN_VALKEY_TESTS!=1")
def test_valkey_integration_multi_bucket_admit_all_atomic_and_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.authn.abuse import SharedRateLimiter

    monkeypatch.setenv(
        "SCHOOL_ERP_RATE_LIMITER_FACTORY",
        "app.authn.valkey_limiter:create_valkey_rate_limiter_backend",
    )
    backend = load_rate_limiter_backend_from_env()
    assert isinstance(backend, ValkeyRateLimiterBackend)

    ns = f"mb:{time.time_ns()}"
    limiter = SharedRateLimiter(
        namespace=ns,
        backend=backend,
        window=1.0,
        per_key=3,
        per_actor=6,
        total=10,
    )
    # 20 concurrent requests on the same key: exactly 3 admitted.
    with ThreadPoolExecutor(max_workers=16) as pool:
        k1_results = list(pool.map(lambda _: limiter.admit("a1", "k1"), range(20)))
    assert k1_results.count(0) == 3
    assert k1_results.count(None) == 17

    # Because rejected k1 requests did NOT burn a1 or total, another key still gets 3.
    assert limiter.admit("a1", "k2") == 0
    assert limiter.admit("a1", "k2") == 0
    assert limiter.admit("a1", "k2") == 0
    assert limiter.admit("a1", "k2") is None
    # Now a1 is at 6/6; another actor still gets 4 from total (10 - 6 = 4).
    with ThreadPoolExecutor(max_workers=10) as pool:
        a2_results = list(
            pool.map(lambda i: limiter.admit("a2", f"k{i}"), range(10))
        )
    assert a2_results.count(0) == 4
    assert a2_results.count(None) == 6

    time.sleep(1.15)
    assert limiter.admit("a1", "k1") == 0


@pytest.mark.skipif(not _valkey_integration_enabled(), reason="SCHOOL_ERP_RUN_VALKEY_TESTS!=1")
def test_valkey_integration_auth_concurrency_expiry_and_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "SCHOOL_ERP_RATE_LIMITER_FACTORY",
        "app.authn.valkey_limiter:create_valkey_rate_limiter_backend",
    )
    backend = load_rate_limiter_backend_from_env()
    assert isinstance(backend, ValkeyRateLimiterBackend)

    bucket = f"it:{time.time_ns()}"
    limit = 10
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(
            pool.map(lambda _: backend.increment(bucket, limit=limit, window_seconds=0.8), range(50))
        )
    assert results.count(True) == limit
    assert results.count(False) == 40
    assert backend.is_limited(bucket, limit=limit, window_seconds=0.8) is True

    time.sleep(1.0)
    assert backend.is_limited(bucket, limit=limit, window_seconds=0.8) is False
    assert backend.increment(bucket, limit=limit, window_seconds=0.8) is True


@pytest.mark.skipif(not _valkey_integration_enabled(), reason="SCHOOL_ERP_RUN_VALKEY_TESTS!=1")
def test_valkey_integration_wrong_password_fails_closed() -> None:
    env = dict(os.environ)
    env.pop("SCHOOL_ERP_VALKEY_URL", None)
    env.pop("SCHOOL_ERP_VALKEY_PASSWORD_FILE", None)
    env["SCHOOL_ERP_VALKEY_PASSWORD"] = "definitely-wrong-password"
    with pytest.raises(SecurityConfigurationError, match="connectivity/authentication"):
        ValkeyRateLimiterBackend.from_env(env, verify_connection=True)
