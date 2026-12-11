"""REL-001: concurrent reads of one authentication session (``GET /auth/me``).

Several browser requests for the same session can arrive together (a page and its
session provider, React development double effects, a refocused tab). Each one validates
the session and, once per ``touch_interval``, records activity on it. These tests force
that path and require every concurrent, authorized read to succeed — no 409, no 500 —
while revocation, expiry and unauthenticated refusal keep working.

Diagnostics: failures are summarised by exception class and MariaDB error number only;
no session token, cookie or secret is ever printed.
"""

from __future__ import annotations

import threading
from collections import Counter
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app.authn import service as authn
from app.authn.models import AuthSession
from app.authn.policy import SessionPolicy
from tests.authn_support import FakeIdentityAdapter
from tests.test_security_foundation_001 import _client_as

ROUNDS = 12
WORKERS = 6


def _issue(sessions, user_id: int) -> tuple[int, str]:
    adapter = FakeIdentityAdapter()
    identity = adapter.verify_credential(f"sub:rel001-{user_id}-{uuid4().hex[:6]}")
    with sessions.kw["info"]["authority"]() as s:
        authn.bind_external_identity(s, user_id=user_id, issuer=identity.issuer, subject=identity.subject)
    with sessions.kw["info"]["authority"]() as s:
        found, token = authn.issue_session_for_verified_identity(s, identity)
        return found.id, token


def _age(sessions, session_id: int, minutes: int = 5) -> None:
    """Make the session due for an activity touch (as after a quiet minute)."""
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        s.execute(
            update(AuthSession)
            .where(AuthSession.id == session_id)
            .values(last_activity_at=text(f"UTC_TIMESTAMP(6) - INTERVAL {minutes} MINUTE"))
        )


def _describe(error: BaseException) -> str:
    code = ""
    if isinstance(error, DBAPIError) and error.orig is not None and error.orig.args:
        code = f" {error.orig.args[0]}"
    cause = error.__cause__
    if cause is not None and not isinstance(error, DBAPIError):
        return f"{type(error).__name__} <- {_describe(cause)}"
    return f"{type(error).__name__}{code}"


def _race(count: int, call) -> Counter:
    barrier = threading.Barrier(count)
    outcomes: Counter = Counter()
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        try:
            result = call()
        except BaseException as error:  # noqa: BLE001 - every failure is the finding
            result = _describe(error)
        with lock:
            outcomes[result] += 1

    threads = [threading.Thread(target=worker) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return outcomes


def test_concurrent_session_validation_never_fails(sessions) -> None:
    owner = sessions.kw["info"]["platform_owner"]
    session_id, token = _issue(sessions, owner)
    authority = sessions.kw["info"]["authority"]

    def validate() -> str:
        with authority() as s:
            return "valid" if authn.lookup_valid_session(s, token) is not None else "invalid"

    totals: Counter = Counter()
    for _ in range(ROUNDS):
        _age(sessions, session_id)
        totals.update(_race(WORKERS, validate))
    print(f"REL-001 service outcomes: {dict(totals)}")
    assert totals == Counter({"valid": ROUNDS * WORKERS})

    # Activity was still recorded: the touch is not simply skipped.
    with authority() as s:
        last = s.scalar(select(AuthSession.last_activity_at).where(AuthSession.id == session_id))
        now = s.scalar(text("SELECT UTC_TIMESTAMP(6)"))
    assert now - last < timedelta(minutes=1)


def test_concurrent_auth_me_requests_all_succeed(sessions) -> None:
    owner = sessions.kw["info"]["platform_owner"]
    client = _client_as(sessions, owner)
    with sessions.kw["info"]["authority"]() as s:
        session_id = s.scalar(
            select(AuthSession.id).where(AuthSession.user_id == owner).order_by(AuthSession.id.desc())
        )

    totals: Counter = Counter()
    for _ in range(ROUNDS):
        _age(sessions, session_id)
        totals.update(_race(WORKERS, lambda: client.get("/api/v1/auth/me").status_code))
    print(f"REL-001 HTTP outcomes: {dict(totals)}")
    assert totals == Counter({200: ROUNDS * WORKERS})


def test_revoked_expired_and_missing_sessions_are_still_refused(sessions) -> None:
    owner = sessions.kw["info"]["platform_owner"]
    authority = sessions.kw["info"]["authority"]

    revoked_id, revoked = _issue(sessions, owner)
    with authority() as s:
        authn.revoke_session(s, session_id=revoked_id)
    with authority() as s:
        assert authn.lookup_valid_session(s, revoked) is None

    idle_id, idle = _issue(sessions, owner)
    _age(sessions, idle_id, minutes=45)
    with authority() as s:
        assert authn.lookup_valid_session(s, idle) is None

    with authority() as s:
        assert authn.lookup_valid_session(s, "not-a-session") is None

    # A refused token is never touched back to life.
    with authority() as s:
        assert authn.lookup_valid_session(s, idle, policy=SessionPolicy(idle_timeout=None)) is not None

    client = _client_as(sessions, owner)
    client.cookies.set("school_erp_session", revoked)
    assert client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize("workers", [2])
def test_sign_out_during_concurrent_reads_ends_the_session(sessions, workers: int) -> None:
    owner = sessions.kw["info"]["platform_owner"]
    session_id, token = _issue(sessions, owner)
    authority = sessions.kw["info"]["authority"]
    _age(sessions, session_id)

    def read() -> str:
        with authority() as s:
            return "valid" if authn.lookup_valid_session(s, token) is not None else "invalid"

    def revoke() -> str:
        with authority() as s:
            authn.revoke_session(s, session_id=session_id)
        return "revoked"

    calls = [read] * workers + [revoke]
    barrier = threading.Barrier(len(calls))
    outcomes: Counter = Counter()

    def run(call) -> None:
        barrier.wait()
        try:
            outcomes[call()] += 1
        except BaseException as error:  # noqa: BLE001
            outcomes[_describe(error)] += 1

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert outcomes["revoked"] == 1
    assert set(outcomes) <= {"revoked", "valid", "invalid"}, dict(outcomes)
    with authority() as s:
        assert authn.lookup_valid_session(s, token) is None
