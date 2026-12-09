"""Emergency security suspension, the only way the platform stops a customer account
(F2B-Q3)."""

import pytest
from audit_support import events, writes_failing
from org_support import (
    Sessions,
    administrator_role,
    give,
    make_person,
    make_principal,
    make_tenant,
    platform_of,
    race,
    review,
    run,
    security_operator,
    sql,
    suspend_account,
)
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError

from app.authz import service as access_service
from app.errors import AccessDenied, Conflict, InvalidInput, LastAdministrator, NotFound
from app.organizations import repository
from app.platform import admin, emergency
from app.platform import service as platform_service
from app.platform.models import SUPPORT

pytestmark = pytest.mark.integration


@pytest.fixture
def world(sessions: Sessions):
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    return tenant, principal, security_operator(sessions)


def _suspend(sessions: Sessions, world, **changes):
    tenant, principal, guard = world
    return suspend_account(sessions, guard, tenant.organization.id, principal.user_id, **changes)


def _release(sessions: Sessions, suspension):
    """By a second operator, as policy requires."""
    return review(sessions, security_operator(sessions), suspension)


def _view(sessions: Sessions, context):
    return run(sessions, emergency.list_for_organization, context)


def _count(sessions: Sessions, table: str) -> int:
    return sql(sessions, f"SELECT COUNT(*) FROM {table}")[0][0]


def test_there_is_no_ordinary_platform_deactivation() -> None:
    assert not hasattr(platform_service, "set_user_status")


def test_suspension_stops_access_and_deletes_nothing(sessions: Sessions, world) -> None:
    tenant, principal, guard = world
    before = [
        _count(sessions, table)
        for table in ("user_account", "organization_membership", "role_assignment")
    ]
    suspension = _suspend(sessions, world)
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, principal.context)
    assert before == [
        _count(sessions, table)
        for table in ("user_account", "organization_membership", "role_assignment")
    ]
    assert sql(
        sessions, "SELECT account_status FROM user_account WHERE id = :id", id=principal.user_id
    )[0][0] == "ACTIVE"
    with pytest.raises(Conflict):  # nor can anything new be given meanwhile
        give(sessions, tenant.context, principal, administrator_role(sessions, tenant))

    _release(sessions, suspension)
    assert run(sessions, repository.list_schools, principal.context)


def test_everything_is_recorded_and_the_customer_must_be_told(
    sessions: Sessions, world
) -> None:
    tenant, principal, guard = world
    suspension = _suspend(sessions, world)
    for table in ("audit_event", "security_event", "platform_audit_event"):
        (event,) = events(sessions, table, action_code="account.emergency_suspended")
        assert (event["actor_type"], event["actor_id"]) == (
            "PLATFORM_OPERATOR",
            guard.actor_user_id,
        )
        assert event["correlation_id"] == guard.correlation_id
        assert "credentials reported stolen" not in str(event)
    (view,) = _view(sessions, tenant.context)
    assert (view.user_id, view.incident_reference, view.status) == (
        principal.user_id,
        "INC-0001",
        "ACTIVE",
    )
    assert view.reason.startswith("Synthetic") and view.suspended_at
    # An obligation is recorded; nothing has been delivered.
    assert view.notification_status == "PENDING"
    assert [tuple(r) for r in sql(
        sessions, "SELECT event_type, status, delivered_at FROM notification_obligation"
    )] == [("EMERGENCY_SUSPENSION", "PENDING", None)]

    _release(sessions, suspension)
    (view,) = _view(sessions, tenant.context)
    assert view.status == "RELEASED" and view.released_at
    assert _count(sessions, "notification_obligation") == 2
    assert events(sessions, action_code="account.emergency_released")


def test_a_confidential_reason_is_withheld(sessions: Sessions, world) -> None:
    tenant = world[0]
    _suspend(sessions, world, confidential=True)
    (view,) = _view(sessions, tenant.context)
    assert view.reason is None and view.incident_reference == "INC-0001"


def test_every_affected_organization_is_told_and_only_it(sessions: Sessions, world) -> None:
    tenant, principal, guard = world
    other, unrelated = make_tenant(sessions, "B"), make_tenant(sessions, "C")
    # Linking one account to two organizations needs consent (M1B); arranged directly.
    sql(
        sessions,
        "INSERT INTO organization_membership (organization_id, user_id, membership_status,"
        " row_version) VALUES (:o, :u, 'ACTIVE', 1)",
        o=other.organization.id,
        u=principal.user_id,
    )
    suspension = _suspend(sessions, world)
    (mine,), (theirs,) = _view(sessions, tenant.context), _view(sessions, other.context)
    assert mine.reason and theirs.reason is None  # the incident is the first one's
    assert _view(sessions, unrelated.context) == []
    assert events(sessions, organization_id=unrelated.organization.id,
                  action_code="account.emergency_suspended") == []
    _release(sessions, suspension)
    assert _count(sessions, "notification_obligation") == 4


def test_the_operator_gains_no_access(sessions: Sessions, world) -> None:
    tenant, _, guard = world
    _suspend(sessions, world)
    for read in (repository.list_schools, repository.get_organization, emergency.list_for_organization):
        with pytest.raises(AccessDenied):
            run(sessions, read, guard)


@pytest.mark.parametrize("who", ["platform owner", "support operator", "tenant administrator"])
def test_only_the_security_role_may_suspend_or_release(
    sessions: Sessions, world, who: str
) -> None:
    from app.authz.context import PlatformContext

    tenant, principal, guard = world
    if who == "platform owner":  # also the command-line bootstrap identity
        actor = platform_of(sessions)
    elif who == "support operator":
        operator = run(
            sessions.kw["info"]["migrator"],
            admin.add_operator,
            login_email="s@platform.test",
            role_code=SUPPORT,
        )
        actor = PlatformContext(actor_user_id=operator.user_id)
    else:
        actor = PlatformContext(actor_user_id=tenant.admin.user_id)
    with pytest.raises(AccessDenied):
        suspend_account(sessions, actor, tenant.organization.id, principal.user_id)
    suspension = _suspend(sessions, world)
    with pytest.raises(AccessDenied):
        review(sessions, actor, suspension)
    assert _view(sessions, tenant.context)[0].status == "ACTIVE"
    refused = events(sessions, "platform_security_event", actor_id=actor.actor_user_id)
    assert {e["category"] for e in refused} == {"EMERGENCY_SUSPENSION"}


def test_withdrawing_the_security_role_takes_effect(sessions: Sessions, world) -> None:
    _, _, guard = world
    run(
        sessions.kw["info"]["migrator"],
        admin.revoke_operator_role,
        user_id=guard.actor_user_id,
        role_code="PLATFORM_SECURITY",
    )
    with pytest.raises(AccessDenied):
        _suspend(sessions, world)


@pytest.mark.parametrize(
    "change",
    [{"reason": " "}, {"reason": ""}, {"incident_reference": ""}, {"incident_reference": "x" * 81}],
    ids=["blank reason", "no reason", "no reference", "oversized reference"],
)
def test_justification_and_incident_reference_are_required(
    sessions: Sessions, world, change: dict
) -> None:
    with pytest.raises(InvalidInput):
        _suspend(sessions, world, **change)
    assert _count(sessions, "emergency_suspension") == 0


def test_the_affected_customer_and_user_must_be_real(sessions: Sessions, world) -> None:
    tenant, principal, guard = world
    other = make_tenant(sessions, "B")
    for organization_id, user_id in (
        (other.organization.id, principal.user_id),
        (999_999, principal.user_id),
        (tenant.organization.id, 999_999),
    ):
        with pytest.raises(NotFound):
            suspend_account(sessions, guard, organization_id, user_id)
    assert _count(sessions, "emergency_suspension") == 0


def test_release_needs_a_reason_and_happens_once(sessions: Sessions, world) -> None:
    suspension = _suspend(sessions, world)
    with pytest.raises(Conflict):
        _suspend(sessions, world)
    reviewer = security_operator(sessions)
    with pytest.raises(InvalidInput):
        review(sessions, reviewer, suspension, reason="  ")
    _release(sessions, suspension)
    with pytest.raises(Conflict):
        _release(sessions, suspension)
    with pytest.raises(NotFound):
        run(
            sessions,
            emergency.review,
            reviewer,
            suspension_id=999_999,
            outcome="RELEASE",
            reason="x",
        )
    assert _suspend(sessions, world, incident_reference="INC-0002").id != suspension.id


@pytest.mark.parametrize(
    "table, condition",
    [
        ("audit_event", "action_code <> 'account.emergency_suspended'"),
        ("security_event", "action_code <> 'account.emergency_suspended'"),
        ("platform_audit_event", "action_code <> 'account.emergency_suspended'"),
        ("notification_obligation", "event_type <> 'EMERGENCY_SUSPENSION'"),
    ],
)
def test_nothing_happens_unless_everything_is_recorded(
    sessions: Sessions, world, migrator_engine: Engine, table: str, condition: str
) -> None:
    principal = world[1]
    with writes_failing(migrator_engine, table, condition):
        with pytest.raises(DBAPIError):
            _suspend(sessions, world)
    assert _count(sessions, "emergency_suspension") == 0
    assert _count(sessions, "notification_obligation") == 0
    assert events(sessions, action_code="account.emergency_suspended") == []
    assert run(sessions, repository.list_schools, principal.context)


def test_release_stays_pending_unless_recorded(
    sessions: Sessions, world, migrator_engine: Engine
) -> None:
    tenant, principal, _ = world
    suspension = _suspend(sessions, world)
    condition = "action_code <> 'account.emergency_released'"
    with writes_failing(migrator_engine, "audit_event", condition):
        with pytest.raises(DBAPIError):
            _release(sessions, suspension)
    assert _view(sessions, tenant.context)[0].status == "ACTIVE"
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, principal.context)


def test_a_compromised_sole_administrator_can_still_be_stopped(
    sessions: Sessions, world
) -> None:
    tenant, _, guard = world
    suspend_account(sessions, guard, tenant.organization.id, tenant.admin.user_id)
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, tenant.context)


def test_a_suspended_account_does_not_count_as_an_administrator(
    sessions: Sessions, world
) -> None:
    tenant, _, guard = world
    second = make_person(sessions, tenant, "second")
    held = give(sessions, tenant.context, second, administrator_role(sessions, tenant))
    suspend_account(sessions, guard, tenant.organization.id, tenant.admin.user_id)
    with pytest.raises(LastAdministrator):
        run(sessions, access_service.revoke_assignment, second.context, assignment_id=held.id)


@pytest.mark.parametrize("round_", range(3))
def test_simultaneous_suspensions_make_one(sessions: Sessions, world, round_: int) -> None:
    outcomes = race([lambda: _suspend(sessions, world)] * 4)
    assert outcomes.count("saved") == 1, outcomes
    assert set(outcomes) <= {"saved", "Conflict", "ConcurrentUpdate"}, outcomes
    assert _count(sessions, "emergency_suspension") == 1
    assert _count(sessions, "notification_obligation") == 1


@pytest.mark.parametrize("round_", range(3))
def test_suspension_racing_the_users_own_change(
    sessions: Sessions, world, round_: int
) -> None:
    tenant, _, guard = world
    outcomes = race(
        [
            lambda: suspend_account(
                sessions, guard, tenant.organization.id, tenant.admin.user_id
            ),
            lambda: make_person(sessions, tenant, "late"),
        ]
    )
    assert set(outcomes) <= {"saved", "AccessDenied"}, outcomes
    with pytest.raises(AccessDenied):
        make_person(sessions, tenant, "later")
