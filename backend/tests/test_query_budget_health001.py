"""PRE-COMMIT-HEALTH-001 / PERF-002: SQL statement budgets for the main read paths.

Each request's statements are counted on both database identities. The budgets are
fixed numbers, independent of how many rows a page returns, so an N+1 pattern (one
query per listed row) fails here. A ``/auth/me`` read whose session is not due for an
activity touch must issue no write.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import event, select

from app.authz.models import OrganizationMembership, Role, RoleAssignment
from app.authz.permissions import SUPER_ADMIN_ROLE_CODE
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


def _join(sessions: Sessions, user_id: int, organization_id: int) -> None:
    """Make an existing account an organization-wide administrator of another institution."""
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        role_id = s.scalar(
            select(Role.id).where(
                Role.organization_id == organization_id, Role.role_code == SUPER_ADMIN_ROLE_CODE
            )
        )
        membership = OrganizationMembership(
            organization_id=organization_id, user_id=user_id, membership_status="ACTIVE"
        )
        s.add(membership)
        s.flush()
        s.add(
            RoleAssignment(
                organization_id=organization_id,
                membership_id=membership.id,
                role_id=role_id,
                scope_type="TENANT",
                starts_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5),
                status="ACTIVE",
            )
        )


def test_institutional_sign_in_cost_per_membership(sessions: Sessions) -> None:
    """PERF-FIX-001: an institutional account's reads resolve access once per membership.

    The cost therefore grows with memberships (a known, recorded limitation, not a fixed
    budget). This fails if the cost of one membership grows, or growth stops being linear.
    """
    tenants = [sup.make_tenant(sessions, f"Member Trust {index}") for index in range(3)]
    user_id = tenants[0].admin.user_id
    client = _client_as(sessions, user_id)

    per_membership = {"/api/v1/auth/me": 10, "/api/v1/auth/workspaces": 14}
    seen: dict[str, list[int]] = {path: [] for path in per_membership}
    for count in (1, 2, 3):
        if count > 1:
            _join(sessions, user_id, tenants[count - 1].organization.id)
        assert len(client.get("/api/v1/auth/me").json()["memberships"]) == count
        for path in per_membership:
            statements = _measure(client, path, sessions)
            assert not {"UPDATE", "INSERT", "DELETE"} & set(statements), (path, statements)
            seen[path].append(len(statements))
    print(f"PERF-FIX-001 statements for 1, 2, 3 memberships: {seen}")

    for path, (one, two, three) in seen.items():
        assert two - one == three - two, (path, seen[path])
        assert two - one <= per_membership[path], (path, seen[path])
        assert one <= 8 + per_membership[path], (path, seen[path])
