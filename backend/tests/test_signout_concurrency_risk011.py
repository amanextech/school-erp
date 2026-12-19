"""RISK-011: sign-out must succeed while the same session is busy, and stay revoked.

Each test forces one interleaving: the other transaction is held part-way, logout is
started against it, and only then is the other transaction allowed to finish.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, update

from app.authn import service as authn
from app.audit.models import PlatformAuditEvent
from app.authn.models import AuthSession
from app.authz import workspaces
from app.authz.models import WorkspaceContext
from app.authz.context import ScopeType
from app.errors import ServiceError
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PAUSE = 1.0  # long enough for the second transaction to reach its lock


def _signed_in(sessions: Sessions):
    tenant = sup.make_tenant(sessions, "SignOutOrg")
    person = sup.make_person(sessions, tenant, "leaver")
    role = sup.make_role(sessions, tenant, "viewer", ("organization.view", "school.view"))
    sup.give(sessions, tenant.context, person, role)
    token = _bind_and_issue(sessions, person.user_id, "signout-sess")
    with sessions.kw["info"]["authority"]() as s:
        auth_session = authn.lookup_valid_session(s, token)
    return tenant, auth_session, token


def _select(sessions: Sessions, tenant, auth_session) -> None:
    with sessions.kw["info"]["authority"]() as s:
        workspaces.select_workspace_context(
            s,
            auth_session=auth_session,
            organization_id=tenant.organization.id,
            scope_type=ScopeType.TENANT,
        )


def _logout(sessions: Sessions, session_id: int) -> None:
    with sessions.kw["info"]["authority"]() as s:
        authn.revoke_session(s, session_id=session_id, reason="LOGOUT")


def _state(sessions: Sessions, session_id: int) -> tuple[str, int]:
    with sessions.kw["info"]["authority"]() as s:
        status = s.scalar(select(AuthSession.status).where(AuthSession.id == session_id))
        live = s.scalar(
            select(func.count())
            .select_from(WorkspaceContext)
            .where(WorkspaceContext.session_id == session_id, WorkspaceContext.status == "ACTIVE")
        )
    return status, live


def _logouts_recorded(sessions: Sessions, session_id: int) -> int:
    with sessions.kw["info"]["authority"]() as s:
        return s.scalar(
            select(func.count())
            .select_from(PlatformAuditEvent)
            .where(
                PlatformAuditEvent.action_code == "auth_session.revoked",
                PlatformAuditEvent.subject_id == session_id,
            )
        )


def _outcome(future) -> str:
    try:
        future.result(timeout=30)
    except Exception as error:  # reported, then asserted on
        cause = error.__cause__
        original = getattr(cause, "orig", None)
        code = original.args[0] if original is not None else None
        statement = " ".join(str(getattr(cause, "statement", "")).split())[:120]
        return f"{type(error).__name__} code={code} statement={statement!r}"
    return "ok"


def test_logout_waits_for_a_workspace_selection_in_flight(sessions: Sessions, monkeypatch) -> None:
    tenant, auth_session, _ = _signed_in(sessions)
    _select(sessions, tenant, auth_session)  # an existing context, as after an earlier page load
    holding, resume = threading.Event(), threading.Event()
    real = workspaces._hash_token

    def pause(token: str) -> str:  # called after the context rows are locked, before the insert
        holding.set()
        resume.wait(10)
        return real(token)

    monkeypatch.setattr(workspaces, "_hash_token", pause)
    with ThreadPoolExecutor(max_workers=2) as pool:
        selecting = pool.submit(_select, sessions, tenant, auth_session)
        assert holding.wait(10)
        leaving = pool.submit(_logout, sessions, auth_session.id)
        threading.Event().wait(PAUSE)
        resume.set()
        outcomes = (_outcome(selecting), _outcome(leaving))

    assert outcomes == ("ok", "ok"), outcomes
    assert _state(sessions, auth_session.id) == ("REVOKED", 0)
    assert _logouts_recorded(sessions, auth_session.id) == 1


def test_logout_waits_for_an_activity_update_in_flight(sessions: Sessions) -> None:
    tenant, auth_session, token = _signed_in(sessions)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with sessions.kw["info"]["authority"]() as other, other.begin():
            other.execute(
                update(AuthSession)
                .where(AuthSession.id == auth_session.id)
                .values(last_activity_at=func.utc_timestamp(6))
            )
            leaving = pool.submit(_logout, sessions, auth_session.id)
            threading.Event().wait(PAUSE)
        outcome = _outcome(leaving)

    assert outcome == "ok", outcome
    with sessions.kw["info"]["authority"]() as s:
        assert authn.lookup_valid_session(s, token) is None


def test_a_revoked_session_can_neither_select_a_workspace_nor_sign_out_again(sessions: Sessions) -> None:
    tenant, auth_session, _ = _signed_in(sessions)
    _logout(sessions, auth_session.id)
    with pytest.raises(ServiceError):
        _select(sessions, tenant, auth_session)
    with pytest.raises(ServiceError):
        _logout(sessions, auth_session.id)
    assert _state(sessions, auth_session.id) == ("REVOKED", 0)
    assert _logouts_recorded(sessions, auth_session.id) == 1  # the refusal records nothing
