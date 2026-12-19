"""RISK-012: recording session activity must not leave a transaction open.

Authentication and the route it protects share one authority session. When a request is the
first one after ``touch_interval``, authentication records the activity; the route's own
``service_transaction`` must still be able to start. Each test ages ``last_activity_at`` so
that the request under test is the one that records it. The CSRF token is issued here rather
than fetched, because a preceding request would record the activity instead.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.authn.csrf import CSRF_HEADER_NAME, issue_csrf_token
from app.authn import service as authn
from app.authn.models import AuthSession
from app.authn.policy import SessionPolicy
from app.authz.models import WorkspaceContext
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

DUE = SessionPolicy().touch_interval + timedelta(minutes=1)


def _person(sessions: Sessions):
    tenant = sup.make_tenant(sessions, "TouchOrg")
    person = sup.make_person(sessions, tenant, "returner")
    role = sup.make_role(sessions, tenant, "viewer", ("organization.view", "school.view"))
    sup.give(sessions, tenant.context, person, role)
    return tenant, person


def _sign_in(sessions: Sessions, user_id: int, label: str) -> tuple[str, int]:
    token = _bind_and_issue(sessions, user_id, label)
    with sessions.kw["info"]["authority"]() as s:
        return token, authn.lookup_valid_session(s, token).id


def _first_request_client(sessions: Sessions, token: str, session_id: int):
    client = _client_for(sessions, auto_csrf=False)
    client.cookies.set("school_erp_session", token)
    client.headers[CSRF_HEADER_NAME] = issue_csrf_token(session_id)[0]
    return client


def _row(sessions: Sessions, session_id: int) -> tuple[str, datetime]:
    with sessions.kw["info"]["authority"]() as s:
        return s.execute(
            select(AuthSession.status, AuthSession.last_activity_at).where(AuthSession.id == session_id)
        ).one()


def _age(sessions: Sessions, session_id: int, by: timedelta = DUE) -> datetime:
    """Move the last activity into the past and return the value now stored."""
    past = _row(sessions, session_id)[1] - by
    with sessions.kw["info"]["authority"]() as s, s.begin():
        s.execute(update(AuthSession).where(AuthSession.id == session_id).values(last_activity_at=past))
    return past


def test_lookup_that_records_activity_leaves_no_transaction_open(sessions: Sessions) -> None:
    _, person = _person(sessions)
    token, session_id = _sign_in(sessions, person.user_id, "lookup")
    aged = _age(sessions, session_id)
    with sessions.kw["info"]["authority"]() as s:
        found = authn.lookup_valid_session(s, token)
        assert not s.in_transaction()
        assert found.last_activity_at > aged
        assert found not in s.dirty
    assert _row(sessions, session_id)[1] == found.last_activity_at  # recorded


def test_sign_out_as_the_request_that_records_activity(sessions: Sessions) -> None:
    _, person = _person(sessions)
    token, session_id = _sign_in(sessions, person.user_id, "logout")
    client = _first_request_client(sessions, token, session_id)
    aged = _age(sessions, session_id)
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 200, response.text
    status, recorded = _row(sessions, session_id)
    assert status == "REVOKED" and recorded > aged
    assert client.get("/api/v1/auth/me").status_code == 401


def test_workspace_selection_as_the_request_that_records_activity(sessions: Sessions) -> None:
    tenant, person = _person(sessions)
    token, session_id = _sign_in(sessions, person.user_id, "select")
    client = _first_request_client(sessions, token, session_id)
    aged = _age(sessions, session_id)
    response = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": tenant.organization.id, "scope_type": "TENANT"},
    )
    assert response.status_code == 200, response.text
    assert _row(sessions, session_id)[1] > aged
    with sessions.kw["info"]["authority"]() as s:
        contexts = s.scalars(
            select(WorkspaceContext.status).where(WorkspaceContext.session_id == session_id)
        ).all()
    assert contexts == ["ACTIVE"]


def test_session_revocation_as_the_request_that_records_activity(sessions: Sessions) -> None:
    _, person = _person(sessions)
    token, current = _sign_in(sessions, person.user_id, "current")
    _, other = _sign_in(sessions, person.user_id, "other")
    client = _first_request_client(sessions, token, current)
    aged = _age(sessions, current)
    response = client.post(f"/api/v1/auth/sessions/{other}/revoke")
    assert response.status_code == 200, response.text
    assert _row(sessions, other)[0] == "REVOKED"
    assert _row(sessions, current)[0] == "ACTIVE"
    assert _row(sessions, current)[1] > aged


def test_idle_session_is_still_refused_and_not_revived(sessions: Sessions) -> None:
    _, person = _person(sessions)
    token, session_id = _sign_in(sessions, person.user_id, "idle")
    client = _first_request_client(sessions, token, session_id)
    aged = _age(sessions, session_id, SessionPolicy().idle_timeout + timedelta(minutes=1))
    assert client.post("/api/v1/auth/logout").status_code == 401
    assert _row(sessions, session_id)[1] == aged
