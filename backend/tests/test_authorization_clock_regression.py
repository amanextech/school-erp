"""AUTHORIZATION-INTERMITTENT-DEFECT-001: a role assignment granted "now" stays in force when the
database clock is later read as earlier than the moment it was granted.

The clock is moved with MariaDB's session ``timestamp`` variable, which changes what
``UTC_TIMESTAMP()`` returns to that one connection. No row is altered and nothing sleeps.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.authz import repository, service
from app.authz.access import resolve
from app.authz.workspaces import has_ambiguous_multi_school_scope
from app.errors import AccessDenied
from tests import org_support as sup
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

APP = Path(__file__).resolve().parents[1] / "app"


@contextmanager
def database_clock(sessions: Sessions, seconds: int) -> Iterator[Session]:
    """A session whose database clock reads ``seconds`` away from the true time."""
    with sessions.kw["bind"].connect() as connection:
        connection.exec_driver_sql(f"SET @@timestamp = UNIX_TIMESTAMP(SYSDATE(6)) + ({int(seconds)})")
        connection.commit()
        try:
            with Session(bind=connection, expire_on_commit=False) as session:
                yield session
        finally:
            connection.rollback()
            connection.exec_driver_sql("SET @@timestamp = DEFAULT")
            connection.commit()


def _can_view_roles(sessions: Sessions, context, seconds: int) -> bool:
    with database_clock(sessions, seconds) as session:
        access = resolve(session, context)
    return access.school_filter("role.view") != frozenset()


def test_the_clock_helper_moves_only_its_own_connection(sessions: Sessions) -> None:
    with database_clock(sessions, -3600) as session:
        moved = session.scalar(text("SELECT UTC_TIMESTAMP(6)"))
    true_now = sup.sql(sessions, "SELECT UTC_TIMESTAMP(6)")[0][0]
    assert timedelta(minutes=59) < true_now - moved < timedelta(minutes=61), (moved, true_now)


def test_grants_made_now_survive_a_backward_clock_step(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Clock")
    principal = sup.make_principal(sessions, tenant, "principal", 0)
    org_id = tenant.organization.id

    with database_clock(sessions, -30) as session:
        # The call that failed intermittently, with the same context.
        listed = repository.list_role_assignments(session, tenant.context)
    assert {a.membership_id for a in listed} >= {tenant.admin.membership.id, principal.membership.id}

    assert _can_view_roles(sessions, principal.context, -30)
    with database_clock(sessions, -30) as session, session.begin():
        assert service.count_administrators(session, org_id) == 1
        assert service.holds_administrator_role(session, org_id, tenant.admin.user_id)
        assert not has_ambiguous_multi_school_scope(
            session, user_id=principal.user_id, organization_id=org_id
        )


def test_scheduled_expired_and_revoked_assignments_are_still_enforced(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Clock")
    role = sup.make_role(sessions, tenant, "VIEWROLES", ["school.view", "role.view"])
    now = sup.sql(sessions, "SELECT UTC_TIMESTAMP(6)")[0][0].replace(tzinfo=UTC)

    scheduled = sup.make_person(sessions, tenant, "scheduled")
    sup.give(sessions, tenant.context, scheduled, role, starts_at=now + timedelta(hours=1))
    assert not _can_view_roles(sessions, scheduled.context, 0)
    assert not _can_view_roles(sessions, scheduled.context, -30)
    assert _can_view_roles(sessions, scheduled.context, 7200)  # it starts when its time comes

    expiring = sup.make_person(sessions, tenant, "expiring")
    sup.give(sessions, tenant.context, expiring, role, ends_at=now + timedelta(hours=1))
    assert _can_view_roles(sessions, expiring.context, -30)
    assert not _can_view_roles(sessions, expiring.context, 7200)

    removed = sup.make_person(sessions, tenant, "removed")
    assignment = sup.give(sessions, tenant.context, removed, role)
    sup.run(sessions, service.revoke_assignment, tenant.context, assignment_id=assignment.id)
    assert not _can_view_roles(sessions, removed.context, -30)
    with database_clock(sessions, -30) as session, pytest.raises(AccessDenied):
        repository.list_role_assignments(session, removed.context)


def test_every_start_check_uses_the_shared_predicate() -> None:
    direct = {
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if "RoleAssignment.starts_at <=" in path.read_text(encoding="utf-8")
    }
    assert direct == {"authz/access.py"}
