"""Delegated authority never outlives its source (F2B-Q4), and support grants are
temporary, bounded and never extended (F2B-Q1).

A permanent appointment made by a permanent administrator is the organization's own
and survives that administrator (Product Owner decision, 7 December 2026).
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from audit_support import events
from org_support import (
    verify_operator_email,
    Sessions,
    administrator_role,
    give,
    make_person,
    make_role,
    make_tenant,
    race,
    run,
    sql,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from app.authz import service as access_service
from app.authz.context import ScopeType, SupportContext
from app.errors import AccessDenied, InvalidInput, NotFound
from app.organizations import repository
from app.platform import admin, support
from app.platform.models import SUPPORT

pytestmark = pytest.mark.integration

DELEGATOR = ["role.assign", "role.manage", "school.view", "support_grant.authorize"]


def _soon(**delta) -> datetime:
    return datetime.now(UTC) + timedelta(**delta)


@pytest.fixture
def world(sessions: Sessions):
    """An organization, a time-limited delegator, and a role that views schools."""
    tenant = make_tenant(sessions, "A")
    boss = make_person(sessions, tenant, "boss")
    source = give(
        sessions,
        tenant.context,
        boss,
        make_role(sessions, tenant, "ACTING", DELEGATOR),
        ends_at=_soon(days=2),
    )
    viewer = make_role(sessions, tenant, "VIEWER", ["school.view"])
    return tenant, boss, source, viewer


def _schools(sessions: Sessions, person) -> int:
    return len(run(sessions, repository.list_schools, person.context))


def _refused(sessions: Sessions, person_or_context) -> None:
    context = getattr(person_or_context, "context", person_or_context)
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, context)


def _revoke(sessions: Sessions, tenant, assignment) -> None:
    run(sessions, access_service.revoke_assignment, tenant.context, assignment_id=assignment.id)


def _expire(sessions: Sessions, assignment) -> None:
    sql(
        sessions,
        "UPDATE role_assignment SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 2 DAY,"
        " ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 SECOND WHERE id = :id",
        id=assignment.id,
    )


# --- Role assignments ---


@pytest.mark.parametrize("ends", [None, {"days": 3}], ids=["permanent", "later than the source"])
def test_a_temporary_delegator_cannot_exceed_their_own_period(
    sessions: Sessions, world, ends
) -> None:
    tenant, boss, _, viewer = world
    delegate = make_person(sessions, tenant, "delegate")
    with pytest.raises(AccessDenied, match="must end no later"):
        give(
            sessions,
            boss.context,
            delegate,
            viewer,
            ends_at=None if ends is None else _soon(**ends),
        )
    _refused(sessions, delegate)


@pytest.mark.parametrize("ending", [_revoke, _expire], ids=["revoked", "expired"])
def test_delegated_access_stops_with_its_source(sessions: Sessions, world, ending) -> None:
    tenant, boss, source, viewer = world
    delegate = make_person(sessions, tenant, "delegate")
    give(sessions, boss.context, delegate, viewer, ends_at=_soon(days=1))
    assert _schools(sessions, delegate) == 2
    (record,) = events(
        sessions, action_code="role_assignment.created", actor_id=boss.user_id
    )
    assert record["changes_json"]["delegated_from_assignment_ids"] == [source.id]

    if ending is _revoke:
        _revoke(sessions, tenant, source)
    else:
        _expire(sessions, source)
    _refused(sessions, delegate)


def test_giving_the_source_again_does_not_revive_what_was_delegated(
    sessions: Sessions, world
) -> None:
    tenant, boss, source, viewer = world
    delegate = make_person(sessions, tenant, "delegate")
    give(sessions, boss.context, delegate, viewer, ends_at=_soon(days=1))
    _revoke(sessions, tenant, source)
    role = sql(sessions, "SELECT id FROM role WHERE role_code = 'ACTING'")[0].id
    run(
        sessions,
        access_service.assign_role,
        tenant.context,
        membership_id=boss.membership.id,
        role_id=role,
        scope=ScopeType.TENANT,
        ends_at=_soon(days=2),
    )
    _refused(sessions, delegate)


def test_chains_end_together_and_never_lengthen(sessions: Sessions, world) -> None:
    """DEC-RBAC-006 / AC-023-08: onward re-delegation from delegated authority is prohibited."""
    tenant, boss, source, viewer = world
    second = make_person(sessions, tenant, "second")
    third = make_person(sessions, tenant, "third")
    passing_on = make_role(sessions, tenant, "PASS", ["role.assign", "school.view"])
    # Under DEC-RBAC-002, handing out role.assign requires access_admin.manage.
    with pytest.raises(AccessDenied):
        give(sessions, boss.context, second, passing_on, ends_at=_soon(days=1))
    # Even if a delegated assignment already holds role.assign, DEC-RBAC-006 blocks onward delegation.
    give(sessions, tenant.context, second, passing_on, ends_at=_soon(days=1))
    sql(
        sessions,
        "INSERT INTO delegation_source (organization_id, source_assignment_id, dependent_assignment_id, created_at) "
        "SELECT :o, :s, id, UTC_TIMESTAMP(6) FROM role_assignment WHERE organization_id = :o AND membership_id = :m AND status = 'ACTIVE' LIMIT 1",
        o=tenant.organization.id,
        s=source.id,
        m=second.membership.id,
    )
    with pytest.raises(AccessDenied, match="re-delegation"):
        give(sessions, second.context, third, viewer, ends_at=_soon(hours=1))
    # Revoking source still stops second's delegated access.
    _revoke(sessions, tenant, source)
    _refused(sessions, second)
    _refused(sessions, third)


def test_a_delegated_role_never_grows_beyond_its_source(sessions: Sessions, world) -> None:
    tenant, boss, _, viewer = world
    delegate = make_person(sessions, tenant, "delegate")
    give(sessions, boss.context, delegate, viewer, ends_at=_soon(days=1))
    run(
        sessions,
        access_service.set_role_permissions,
        tenant.context,
        role_id=viewer.id,
        permissions=["school.view", "campus.view"],  # the source never held campus.view
        expected_row_version=viewer.row_version,
    )
    assert _schools(sessions, delegate) == 2
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_campuses, delegate.context)


def test_a_permanent_appointment_survives_the_appointer(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    second = make_person(sessions, tenant, "second")
    held = give(sessions, tenant.context, second, administrator_role(sessions, tenant))
    principal = make_person(sessions, tenant, "principal")
    give(
        sessions,
        second.context,
        principal,
        make_role(sessions, tenant, "PRINCIPAL", ["school.view"]),
    )
    _revoke(sessions, tenant, held)
    assert _schools(sessions, principal) == 2
    assert sql(sessions, "SELECT id FROM delegation_source") == []


@pytest.mark.parametrize("change", ["create a role", "widen a role", "add a member"])
def test_temporary_authority_makes_no_lasting_change(
    sessions: Sessions, world, change: str
) -> None:
    tenant, boss, _, viewer = world
    manager = make_role(sessions, tenant, "MEMBERS", ["membership.manage"])
    give(sessions, tenant.context, boss, manager, ends_at=_soon(days=1))
    with pytest.raises(AccessDenied, match="time-limited"):
        if change == "create a role":
            make_role_as(sessions, boss.context, "COPY", ["school.view"])
        elif change == "widen a role":
            empty = make_role(sessions, tenant, "EMPTY", [])
            run(
                sessions,
                access_service.set_role_permissions,
                boss.context,
                role_id=empty.id,
                permissions=["school.view"],
                expected_row_version=empty.row_version,
            )
        else:
            run(sessions, access_service.add_member, boss.context, login_email="n@y.test")


def make_role_as(sessions: Sessions, context, code: str, permissions) -> None:
    run(
        sessions,
        access_service.create_role,
        context,
        role_code=code,
        display_name=code,
        permissions=permissions,
    )


def test_a_temporary_permission_cannot_be_added_to_a_role_the_actor_keeps(
    sessions: Sessions,
) -> None:
    """The defect found in Foundation 2B, with the temporary permission actually dated."""
    tenant = make_tenant(sessions, "A")
    actor = make_person(sessions, tenant, "actor")
    kept = make_role(sessions, tenant, "KEPT", ["role.manage", "school.view"])
    give(sessions, tenant.context, actor, kept)
    temporary = make_role(sessions, tenant, "TEMP", ["campus.manage"])
    held = give(sessions, tenant.context, actor, temporary, ends_at=_soon(hours=1))
    with pytest.raises(AccessDenied, match="a role that you hold"):
        run(
            sessions,
            access_service.set_role_permissions,
            actor.context,
            role_id=kept.id,
            permissions=["role.manage", "school.view", "campus.manage"],
            expected_row_version=kept.row_version,
        )
    with pytest.raises(AccessDenied, match="time-limited"):  # nor by way of a new role
        make_role_as(sessions, actor.context, "LAUNDER", ["campus.manage"])
    _expire(sessions, held)
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_campuses, actor.context)


@pytest.mark.parametrize("round_", range(4))
def test_delegating_while_the_source_is_withdrawn_leaves_nothing(
    sessions: Sessions, world, round_: int
) -> None:
    tenant, boss, source, viewer = world
    delegate = make_person(sessions, tenant, "delegate")
    outcomes = race(
        [
            lambda: _revoke(sessions, tenant, source),
            lambda: give(sessions, boss.context, delegate, viewer, ends_at=_soon(days=1)),
        ]
    )
    assert set(outcomes) <= {"saved", "AccessDenied"}, outcomes
    _refused(sessions, delegate)


# --- Support grants ---


@pytest.fixture
def operator(sessions: Sessions) -> int:
    user_id = run(
        sessions.kw["info"]["migrator"],
        admin.add_operator,
        login_email="s@platform.test",
        role_code=SUPPORT,
    ).user_id
    verify_operator_email(sessions, user_id)
    return user_id


def _grant(sessions: Sessions, context, operator: int, **changes):
    request = {
        "operator_user_id": operator,
        "reason": "Synthetic ticket",
        "actions": ["school.view"],
        "scope": ScopeType.TENANT,
        "expires_at": _soon(hours=2),
        "correlation_id": str(uuid.uuid4()),
    } | changes
    return run(sessions, support.authorize_support, context, **request)


def _using(operator: int, grant) -> SupportContext:
    return SupportContext(
        actor_user_id=operator, organization_id=grant.organization_id, grant_id=grant.id
    )


@pytest.mark.parametrize(
    "period", [{"minutes": 10}, {"days": 7, "seconds": -30}], ids=["short", "seven days"]
)
def test_shorter_periods_up_to_seven_days_are_allowed(
    sessions: Sessions, operator: int, period: dict
) -> None:
    tenant = make_tenant(sessions, "A")
    grant = _grant(sessions, tenant.context, operator, expires_at=_soon(**period))
    assert run(sessions, repository.list_schools, _using(operator, grant))


def test_more_than_seven_days_is_refused_even_when_dated_ahead(
    sessions: Sessions, operator: int
) -> None:
    tenant = make_tenant(sessions, "A")
    for changes in (
        {"expires_at": _soon(days=7, minutes=1)},
        {"starts_at": _soon(days=6), "expires_at": _soon(days=12)},
    ):
        with pytest.raises(InvalidInput, match="within 7 days"):
            _grant(sessions, tenant.context, operator, **changes)


def test_an_expired_grant_is_renewed_only_by_a_new_decision(
    sessions: Sessions, operator: int, authority_engine: Engine
) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    old = _grant(sessions, a.context, operator)
    sql(
        sessions,
        "UPDATE support_access_grant SET starts_at = UTC_TIMESTAMP(6) - INTERVAL 3 HOUR,"
        " expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 HOUR WHERE id = :id",
        id=old.id,
    )
    _refused(sessions, _using(operator, old))
    # No application account can push the expiry out.
    with pytest.raises(OperationalError) as error:
        with authority_engine.begin() as connection:
            connection.execute(
                text("UPDATE support_access_grant SET expires_at = expires_at WHERE id = :id"),
                {"id": old.id},
            )
    assert error.value.orig.args[0] == 1143
    with pytest.raises(NotFound):  # another customer cannot refer to it
        _grant(sessions, b.context, operator, renews_grant_id=old.id)

    new = _grant(sessions, a.context, operator, renews_grant_id=old.id)
    assert new.id != old.id and new.renews_grant_id == old.id
    assert run(sessions, repository.list_schools, _using(operator, new))
    _refused(sessions, _using(operator, old))
    renewed = events(sessions, action_code="support_grant.authorized")[-1]
    assert renewed["changes_json"]["renews_grant_id"] == old.id


def test_granting_and_revoking_are_recorded_for_both_sides(
    sessions: Sessions, operator: int
) -> None:
    tenant = make_tenant(sessions, "A")
    grant = _grant(sessions, tenant.context, operator)
    run(sessions, support.revoke_support, tenant.context, grant_id=grant.id)
    for table in ("audit_event", "platform_audit_event", "security_event"):
        recorded = [
            e["action_code"]
            for e in events(sessions, table)
            if e["action_code"].startswith("support_grant.")
        ]
        assert recorded == ["support_grant.authorized", "support_grant.revoked"], table


def test_a_temporary_authorizer_cannot_outlast_themselves(
    sessions: Sessions, world, operator: int
) -> None:
    tenant, boss, source, _ = world
    with pytest.raises(AccessDenied, match="must expire no later"):
        _grant(sessions, boss.context, operator, expires_at=_soon(days=3))
    grant = _grant(sessions, boss.context, operator)
    context = _using(operator, grant)
    assert run(sessions, repository.list_schools, context)
    _expire(sessions, source)
    _refused(sessions, context)


def test_a_revived_authorizer_does_not_revive_the_grant(
    sessions: Sessions, operator: int
) -> None:
    tenant = make_tenant(sessions, "A")
    second = make_person(sessions, tenant, "second")
    role = administrator_role(sessions, tenant)
    held = give(sessions, tenant.context, second, role)
    context = _using(operator, _grant(sessions, second.context, operator))
    _revoke(sessions, tenant, held)
    give(sessions, tenant.context, second, role)
    _refused(sessions, context)


def test_a_grant_without_a_recorded_source_gives_nothing(
    sessions: Sessions, operator: int
) -> None:
    """The state of any grant made before migration 0004."""
    tenant = make_tenant(sessions, "A")
    context = _using(operator, _grant(sessions, tenant.context, operator))
    sql(sessions, "DELETE FROM delegation_source")
    _refused(sessions, context)


def test_support_use_creates_no_lasting_rights(sessions: Sessions, operator: int) -> None:
    tenant = make_tenant(sessions, "A")
    context = _using(operator, _grant(sessions, tenant.context, operator))
    with pytest.raises(AccessDenied):
        make_role_as(sessions, context, "SELF", ["school.view"])
    with pytest.raises(AccessDenied):
        _grant(sessions, context, operator)
    assert sql(
        sessions,
        "SELECT id FROM organization_membership WHERE user_id = :id",
        id=operator,
    ) == []
