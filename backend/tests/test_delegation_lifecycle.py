"""A suspended source pauses delegated authority; it resumes only if everything it
rested on is still there (M1A-CLOSE-04).

The world: a time-limited delegator ("boss") has given a delegate a viewing role, and
authorized a support grant. Both are checked together wherever the rule is the same.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from org_support import (
    verify_operator_email,
    Sessions,
    administrator_role,
    give,
    make_person,
    make_role,
    make_tenant,
    race,
    review,
    run,
    security_operator,
    sql,
    suspend_account,
)

from app.authz import service as access_service
from app.authz.context import ScopeType, SupportContext
from app.errors import AccessDenied
from app.organizations import repository
from app.platform import admin, support
from app.platform.models import SUPPORT

pytestmark = pytest.mark.integration

DELEGATOR = ["role.assign", "school.view", "campus.view", "support_grant.authorize"]
VIEWING = ["school.view", "campus.view"]


def _soon(**delta) -> datetime:
    return datetime.now(UTC) + timedelta(**delta)


class World:
    def __init__(self, sessions: Sessions, school: bool = False):
        self.sessions = sessions
        self.tenant = make_tenant(sessions, "A")
        self.at = self.tenant.schools[0] if school else None
        self.boss = make_person(sessions, self.tenant, "boss")
        codes = [c for c in DELEGATOR if not school or c != "support_grant.authorize"]
        self.acting = make_role(sessions, self.tenant, "ACTING", codes)
        self.source = give(
            sessions,
            self.tenant.context,
            self.boss,
            self.acting,
            self.at,
            ends_at=_soon(days=2),
        )
        self.viewer = make_role(sessions, self.tenant, "VIEWER", VIEWING)
        self.delegate = make_person(sessions, self.tenant, "delegate")
        self.held = give(
            sessions,
            self.boss.context,
            self.delegate,
            self.viewer,
            self.at,
            ends_at=_soon(days=1),
        )
        self.operator = run(
            sessions.kw["info"]["migrator"],
            admin.add_operator,
            login_email="s@platform.test",
            role_code=SUPPORT,
        ).user_id
        verify_operator_email(sessions, self.operator)
        self.grant = None
        if not school:
            self.grant = run(
                sessions,
                support.authorize_support,
                self.boss.context,
                operator_user_id=self.operator,
                reason="Synthetic",
                actions=VIEWING,
                scope=ScopeType.TENANT,
                expires_at=_soon(hours=2),
                correlation_id=str(uuid.uuid4()),
            )
        self.guard = security_operator(sessions)
        self.reviewer = security_operator(sessions)

    def contexts(self) -> list:
        found = [self.delegate.context]
        if self.grant is not None:
            found.append(
                SupportContext(
                    actor_user_id=self.operator,
                    organization_id=self.grant.organization_id,
                    grant_id=self.grant.id,
                )
            )
        return found

    def suspend(self):
        return suspend_account(
            self.sessions,
            self.guard,
            self.tenant.organization.id,
            self.boss.user_id,
            incident_reference=f"INC-{uuid.uuid4().hex[:6]}",
        )

    def restore(self, suspension) -> None:
        review(self.sessions, self.reviewer, suspension)

    def reads(self, context, listing=repository.list_schools) -> bool:
        try:
            return bool(run(self.sessions, listing, context))
        except AccessDenied:
            return False

    def works(self, listing=repository.list_schools) -> list[bool]:
        return [self.reads(context, listing) for context in self.contexts()]

    def set_permissions(self, role, codes) -> None:
        version = sql(
            self.sessions, "SELECT row_version FROM role WHERE id = :id", id=role.id
        )[0][0]
        run(
            self.sessions,
            access_service.set_role_permissions,
            self.tenant.context,
            role_id=role.id,
            permissions=codes,
            expected_row_version=version,
        )

    def revoke(self, assignment) -> None:
        run(
            self.sessions,
            access_service.revoke_assignment,
            self.tenant.context,
            assignment_id=assignment.id,
        )

    def revoke_grant(self) -> None:
        run(self.sessions, support.revoke_support, self.tenant.context, grant_id=self.grant.id)

    def expire(self, table: str, column: str, record_id: int) -> None:
        start = "starts_at"
        sql(
            self.sessions,
            f"UPDATE {table} SET {start} = UTC_TIMESTAMP(6) - INTERVAL 2 DAY,"
            f" {column} = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND WHERE id = :id",
            id=record_id,
        )


@pytest.fixture
def world(sessions: Sessions) -> World:
    return World(sessions)


def test_1_to_3_active_then_paused_then_resumed(world: World) -> None:
    assert world.works() == [True, True]
    suspension = world.suspend()
    assert world.works() == [False, False]
    # Paused, not revoked: nothing was written to the delegated records.
    assert {r.status for r in sql(world.sessions, "SELECT status FROM role_assignment")} == {
        "ACTIVE"
    }
    world.restore(suspension)
    assert world.works() == [True, True]


@pytest.mark.parametrize("what", ["membership", "role"])
def test_other_pauses_resume_too(world: World, what: str) -> None:
    def switch(status_for_membership: str, status_for_role: str) -> None:
        if what == "membership":
            version = sql(
                world.sessions,
                "SELECT row_version FROM organization_membership WHERE id = :id",
                id=world.boss.membership.id,
            )[0][0]
            run(
                world.sessions,
                access_service.set_membership_status,
                world.tenant.context,
                membership_id=world.boss.membership.id,
                status=status_for_membership,
                expected_row_version=version,
            )
        else:
            version = sql(
                world.sessions, "SELECT row_version FROM role WHERE id = :id", id=world.acting.id
            )[0][0]
            run(
                world.sessions,
                access_service.update_role,
                world.tenant.context,
                role_id=world.acting.id,
                expected_row_version=version,
                status=status_for_role,
            )

    switch("SUSPENDED", "INACTIVE")
    assert world.works() == [False, False]
    switch("ACTIVE", "ACTIVE")
    assert world.works() == [True, True]


@pytest.mark.parametrize("ending", ["revoked", "expired"])
def test_4_and_5_a_source_revoked_or_expired_while_paused_stays_gone(
    world: World, ending: str
) -> None:
    suspension = world.suspend()
    if ending == "revoked":
        world.revoke(world.source)
    else:
        world.expire("role_assignment", "ends_at", world.source.id)
    world.restore(suspension)
    assert world.works() == [False, False]


@pytest.mark.parametrize("ending", ["revoked", "expired"])
def test_6_and_7_a_dependent_revoked_or_expired_while_paused_never_resumes(
    world: World, ending: str
) -> None:
    suspension = world.suspend()
    if ending == "revoked":
        world.revoke(world.held)
        world.revoke_grant()
    else:
        world.expire("role_assignment", "ends_at", world.held.id)
        world.expire("support_access_grant", "expires_at", world.grant.id)
    world.restore(suspension)
    assert world.works() == [False, False]


def test_8_a_permission_removed_while_paused_is_not_restored(world: World) -> None:
    suspension = world.suspend()
    world.set_permissions(world.acting, [c for c in DELEGATOR if c != "campus.view"])
    world.restore(suspension)
    assert world.works() == [True, True]
    assert world.works(repository.list_campuses) == [False, False]


@pytest.mark.parametrize("where", ["source", "delegate"])
def test_8_nor_does_removing_and_adding_it_again_bring_it_back(
    world: World, where: str
) -> None:
    role, all_codes = (
        (world.acting, DELEGATOR) if where == "source" else (world.viewer, VIEWING)
    )
    world.set_permissions(role, [c for c in all_codes if c != "campus.view"])
    world.set_permissions(role, all_codes)
    assert world.reads(world.delegate.context) is True
    assert world.reads(world.delegate.context, repository.list_campuses) is False


def test_8_without_the_right_to_delegate_nothing_delegated_stands(world: World) -> None:
    suspension = world.suspend()
    world.set_permissions(
        world.acting, ["school.view", "campus.view"]
    )  # no role.assign, no support_grant.authorize
    world.restore(suspension)
    assert world.works() == [False, False]


def test_delegated_authority_never_gains_what_was_added_later(world: World) -> None:
    suspension = world.suspend()
    world.set_permissions(world.acting, [*DELEGATOR, "membership.view"])
    world.set_permissions(world.viewer, [*VIEWING, "membership.view"])
    world.restore(suspension)
    with pytest.raises(AccessDenied):
        from app.authz import repository as access_repository

        run(world.sessions, access_repository.list_members, world.delegate.context)
    assert world.works() == [True, True]


def test_9_a_source_given_again_more_narrowly_restores_nothing(sessions: Sessions) -> None:
    world = World(sessions)
    suspension = world.suspend()
    world.revoke(world.source)
    world.restore(suspension)
    give(
        sessions,
        world.tenant.context,
        world.boss,
        make_role(sessions, world.tenant, "NARROW", ["role.assign", "school.view"]),
        world.tenant.schools[0],
        ends_at=_soon(days=2),
    )
    assert world.works() == [False, False]


def test_9_resumed_access_keeps_its_school(sessions: Sessions) -> None:
    world = World(sessions, school=True)
    suspension = world.suspend()
    assert world.works() == [False]
    world.restore(suspension)
    seen = run(sessions, repository.list_schools, world.delegate.context)
    assert [s.id for s in seen] == [world.tenant.schools[0].id]


def test_10_suspension_and_release_extend_nothing(world: World) -> None:
    ends = "SELECT id, ends_at FROM role_assignment ORDER BY id"
    expiry = "SELECT starts_at, expires_at FROM support_access_grant"
    before = (sql(world.sessions, ends), sql(world.sessions, expiry))
    suspension = world.suspend()
    world.restore(suspension)
    assert (sql(world.sessions, ends), sql(world.sessions, expiry)) == before
    (row,) = sql(
        world.sessions,
        "SELECT TIMESTAMPDIFF(SECOND, starts_at, expires_at) AS seconds FROM support_access_grant",
    )
    assert row.seconds <= 7 * 24 * 3600


@pytest.mark.parametrize("round_", range(3))
def test_11_restoring_the_source_while_revoking_the_grant(
    sessions: Sessions, round_: int
) -> None:
    world = World(sessions)
    suspension = world.suspend()
    outcomes = race(
        [
            lambda: world.restore(suspension),
            world.revoke_grant,
            lambda: world.revoke(world.held),
        ]
    )
    assert outcomes == ["saved"] * 3, outcomes
    assert world.works() == [False, False]


@pytest.mark.parametrize("round_", range(3))
def test_11_suspending_while_the_source_delegates(sessions: Sessions, round_: int) -> None:
    world = World(sessions)
    late = make_person(sessions, world.tenant, "late")
    outcomes = race(
        [
            world.suspend,
            lambda: give(
                sessions, world.boss.context, late, world.viewer, ends_at=_soon(hours=1)
            ),
        ]
    )
    assert set(outcomes) <= {"saved", "AccessDenied"}, outcomes
    assert world.reads(late.context) is False


def test_12_a_permanent_appointment_has_its_own_life(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    second = make_person(sessions, tenant, "second")
    give(sessions, tenant.context, second, administrator_role(sessions, tenant))
    appointee = make_person(sessions, tenant, "appointee")
    role = make_role(sessions, tenant, "VIEWER", ["school.view"])
    give(sessions, second.context, appointee, role)
    initiator = security_operator(sessions)
    suspend_account(sessions, initiator, tenant.organization.id, second.user_id)
    assert run(sessions, repository.list_schools, appointee.context)
    assert sql(sessions, "SELECT id FROM delegation_source") == []
