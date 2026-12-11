"""PRE-COMMIT-HEALTH-001 / PERF-002: SQL statement budgets for the main read paths.

Each request's statements are counted on both database identities. The budgets are
fixed numbers, independent of how many rows a page returns, so an N+1 pattern (one
query per listed row) fails here. A ``/auth/me`` read whose session is not due for an
activity touch must issue no write.
"""

from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import event

from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as


@contextmanager
def _counting(sessions: Sessions):
    engines = {sessions.kw["bind"], sessions.kw["info"]["authority"].kw["bind"]}
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        statements.append(statement.split(None, 1)[0].upper())

    for engine in engines:
        event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        for engine in engines:
            event.remove(engine, "before_cursor_execute", record)


def _measure(client, path: str, sessions: Sessions) -> list[str]:
    client.get(path)  # warm: the first request may touch the session
    with _counting(sessions) as statements:
        response = client.get(path)
    assert response.status_code == 200, (path, response.text)
    return statements


def test_read_paths_stay_within_fixed_statement_budgets(sessions: Sessions) -> None:
    for index in range(6):
        sup.make_tenant(sessions, f"Budget Trust {index}")
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])

    budgets = {
        "/api/v1/auth/me": 12,
        "/api/v1/platform/metrics": 20,
        "/api/v1/platform/organizations?limit=100": 20,
        "/api/v1/platform/schools?limit=100": 20,
        "/api/v1/platform/operators": 20,
        "/api/v1/platform/audit-events?limit=100": 20,
        "/api/v1/platform/support-grants": 20,
    }
    seen = {}
    for path, budget in budgets.items():
        statements = _measure(owner, path, sessions)
        seen[path] = len(statements)
        assert len(statements) <= budget, (path, statements)
    print(f"PERF-002 statements per request: {seen}")

    me = _measure(owner, "/api/v1/auth/me", sessions)
    assert not {"UPDATE", "INSERT", "DELETE"} & set(me), me


def test_listing_cost_does_not_grow_with_rows(sessions: Sessions) -> None:
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    sup.make_tenant(sessions, "Budget One")
    one = len(_measure(owner, "/api/v1/platform/organizations?limit=100", sessions))
    for index in range(8):
        sup.make_tenant(sessions, f"Budget Many {index}")
    many = len(_measure(owner, "/api/v1/platform/organizations?limit=100", sessions))
    schools = len(_measure(owner, "/api/v1/platform/schools?limit=100", sessions))
    print(f"PERF-002 organizations: 1 org -> {one} statements, 9 orgs -> {many}; schools page -> {schools}")
    assert many == one
