"""Independent review of emergency suspensions (M1A-CLOSE-01)."""

from datetime import timedelta

import pytest
from audit_support import events, writes_failing
from org_support import (
    Sessions,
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

from app.authz.context import PlatformContext
from app.errors import AccessDenied, Conflict, InvalidInput
from app.organizations import repository
from app.platform import admin, emergency
from app.platform.models import SECURITY

pytestmark = pytest.mark.integration


@pytest.fixture
def world(sessions: Sessions):
    """A suspended principal, the operator who suspended them, and a second one."""
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    initiator = security_operator(sessions)
    suspension = suspend_account(sessions, initiator, tenant.organization.id, principal.user_id)
    return tenant, principal, initiator, security_operator(sessions), suspension


def _view(sessions: Sessions, tenant):
    return run(sessions, emergency.list_for_organization, tenant.context)[0]


def _stopped(sessions: Sessions, principal) -> None:
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, principal.context)


def _miss_the_deadline(sessions: Sessions, suspension) -> None:
    sql(
        sessions,
        "UPDATE emergency_suspension SET created_at = created_at - INTERVAL 25 HOUR,"
        " review_due_at = review_due_at - INTERVAL 25 HOUR WHERE id = :id",
        id=suspension.id,
    )


def test_the_deadline_is_24_hours_after_suspension(sessions: Sessions, world) -> None:
    tenant, suspension = world[0], world[4]
    assert suspension.review_due_at - suspension.created_at == timedelta(hours=24)
    view = _view(sessions, tenant)
    assert (view.review_due_at, view.review_state) == (suspension.review_due_at, "PENDING")
    with pytest.raises(DBAPIError):  # the database allows nothing later
        sql(
            sessions,
            "UPDATE emergency_suspension SET review_due_at = created_at + INTERVAL 25 HOUR",
        )


@pytest.mark.parametrize("outcome", ["CONTINUE", "RELEASE"])
def test_the_initiator_cannot_review_their_own_suspension(
    sessions: Sessions, world, outcome: str
) -> None:
    _, principal, initiator, _, suspension = world
    with pytest.raises(AccessDenied, match="cannot review it"):
        review(sessions, initiator, suspension, outcome)
    _stopped(sessions, principal)
    assert sql(sessions, "SELECT id FROM suspension_review") == []
    (refusal,) = events(
        sessions, "platform_security_event", action_code="emergency_suspension.review"
    )
    assert refusal["reason_code"] == "SEPARATION_OF_DUTIES"


def test_nor_can_the_database_record_it(sessions: Sessions, world) -> None:
    suspension = world[4]
    with pytest.raises(DBAPIError):
        sql(
            sessions,
            "INSERT INTO suspension_review (emergency_suspension_id, suspended_by_operator_id,"
            " reviewer_operator_id, outcome, reason, correlation_id)"
            " VALUES (:id, :op, :op, 'RELEASE', 'x', UUID())",
            id=suspension.id,
            op=suspension.suspended_by_operator_id,
        )
    # Nor mark it released without a review to point to.
    with pytest.raises(DBAPIError):
        sql(
            sessions,
            "UPDATE emergency_suspension SET status = 'RELEASED', released_at = UTC_TIMESTAMP(6),"
            " released_by_operator_id = suspended_by_operator_id, review_note = 'x'",
        )


def test_a_different_operator_can_release(sessions: Sessions, world) -> None:
    tenant, principal, initiator, reviewer, suspension = world
    decision = review(sessions, reviewer, suspension, reason="Password reset verified")
    assert (decision.outcome, decision.reason) == ("RELEASE", "Password reset verified")
    assert decision.reviewed_at and decision.correlation_id == reviewer.correlation_id
    assert run(sessions, repository.list_schools, principal.context)
    assert _view(sessions, tenant).review_state == "REVIEWED"
    (row,) = sql(sessions, "SELECT * FROM emergency_suspension")
    assert row.release_review_id == decision.id
    assert row.released_by_operator_id != row.suspended_by_operator_id
    for table in ("audit_event", "security_event", "platform_audit_event"):
        (event,) = events(sessions, table, action_code="account.emergency_released")
        assert event["actor_id"] == reviewer.actor_user_id
        assert "Password reset verified" not in str(event)


def test_reviewing_is_not_releasing(sessions: Sessions, world) -> None:
    tenant, principal, _, reviewer, suspension = world
    review(sessions, reviewer, suspension, "CONTINUE", "Still investigating")
    _stopped(sessions, principal)
    view = _view(sessions, tenant)
    assert (view.status, view.review_state, view.released_at) == ("ACTIVE", "REVIEWED", None)
    # Recorded, but nothing new is owed to the customer.
    assert len(sql(sessions, "SELECT id FROM notification_obligation")) == 1
    (event,) = events(sessions, action_code="account.emergency_reviewed")
    assert event["changes_json"]["outcome"] == "CONTINUE"
    review(sessions, reviewer, suspension)  # a later decision may still release
    assert run(sessions, repository.list_schools, principal.context)


def test_a_missed_deadline_is_visible_and_releases_nothing(sessions: Sessions, world) -> None:
    tenant, principal, initiator, reviewer, suspension = world
    assert run(sessions, emergency.list_overdue, reviewer) == ([], 0)
    _miss_the_deadline(sessions, suspension)
    for who in (initiator, reviewer, platform_of(sessions)):
        items, total = run(sessions, emergency.list_overdue, who)
        assert total == 1
        (overdue,) = items
        assert (overdue.suspension_id, overdue.incident_reference) == (suspension.id, "INC-0001")
    assert _view(sessions, tenant).review_state == "OVERDUE"
    assert _view(sessions, tenant).status == "ACTIVE"
    _stopped(sessions, principal)
    # Being late changes nothing about who may decide.
    with pytest.raises(AccessDenied):
        review(sessions, initiator, suspension)
    review(sessions, reviewer, suspension, "CONTINUE", "Late review")
    assert run(sessions, emergency.list_overdue, reviewer) == ([], 0)
    assert _view(sessions, tenant).review_state == "REVIEWED_LATE"
    assert events(sessions, action_code="account.emergency_reviewed")[0]["changes_json"]["overdue"]
    _stopped(sessions, principal)


def test_overdue_reviews_are_not_for_customers(sessions: Sessions, world) -> None:
    outsider = PlatformContext(actor_user_id=world[0].admin.user_id)
    with pytest.raises(AccessDenied):
        run(sessions, emergency.list_overdue, outsider)


@pytest.mark.parametrize("change", ["role withdrawn", "operator deactivated"])
def test_the_reviewers_authority_is_checked_when_they_act(
    sessions: Sessions, world, change: str
) -> None:
    _, principal, _, reviewer, suspension = world
    migrator = sessions.kw["info"]["migrator"]
    if change == "role withdrawn":
        run(
            migrator,
            admin.revoke_operator_role,
            user_id=reviewer.actor_user_id,
            role_code=SECURITY,
        )
    else:
        run(migrator, admin.set_operator_status, user_id=reviewer.actor_user_id, status="INACTIVE")
    with pytest.raises(AccessDenied):
        review(sessions, reviewer, suspension)
    _stopped(sessions, principal)


def test_the_outcome_must_be_stated(sessions: Sessions, world) -> None:
    with pytest.raises(InvalidInput, match="CONTINUE or RELEASE"):
        review(sessions, world[3], world[4], "APPROVED")


@pytest.mark.parametrize("round_", range(3))
def test_simultaneous_reviews_release_once(sessions: Sessions, world, round_: int) -> None:
    _, _, initiator, reviewer, suspension = world
    other = security_operator(sessions)
    outcomes = race(
        [
            lambda: review(sessions, reviewer, suspension),
            lambda: review(sessions, other, suspension),
            lambda: review(sessions, initiator, suspension),
        ]
    )
    assert outcomes.count("saved") == 1, outcomes
    assert set(outcomes) <= {"saved", "AccessDenied", "Conflict", "ConcurrentUpdate"}, outcomes
    (row,) = sql(sessions, "SELECT * FROM emergency_suspension")
    assert row.released_by_operator_id != row.suspended_by_operator_id
    assert len(sql(sessions, "SELECT id FROM suspension_review")) == 1
    assert len(events(sessions, action_code="account.emergency_released")) == 1


@pytest.mark.parametrize(
    "table, condition",
    [
        ("suspension_review", "outcome <> 'RELEASE'"),
        ("audit_event", "action_code <> 'account.emergency_released'"),
        ("security_event", "action_code <> 'account.emergency_released'"),
        ("platform_audit_event", "action_code <> 'account.emergency_released'"),
        ("notification_obligation", "event_type <> 'EMERGENCY_RELEASE'"),
    ],
)
def test_no_release_unless_everything_is_recorded(
    sessions: Sessions, world, migrator_engine: Engine, table: str, condition: str
) -> None:
    tenant, principal, _, reviewer, suspension = world
    with writes_failing(migrator_engine, table, condition):
        with pytest.raises(DBAPIError):
            review(sessions, reviewer, suspension)
    assert _view(sessions, tenant).status == "ACTIVE"
    assert sql(sessions, "SELECT id FROM suspension_review") == []
    _stopped(sessions, principal)


def test_a_review_decides_only_its_own_suspension(sessions: Sessions, world) -> None:
    tenant, _, _, reviewer, suspension = world
    second = make_principal(sessions, tenant, "second", 1)
    other = suspend_account(
        sessions, world[2], tenant.organization.id, second.user_id, incident_reference="INC-2"
    )
    decision = review(sessions, reviewer, suspension)
    with pytest.raises(DBAPIError):  # one suspension's review cannot release another
        sql(
            sessions,
            "UPDATE emergency_suspension SET status = 'RELEASED', released_at = UTC_TIMESTAMP(6),"
            " released_by_operator_id = :by, review_note = 'x', release_review_id = :review"
            " WHERE id = :id",
            by=sql(sessions, "SELECT reviewer_operator_id FROM suspension_review")[0][0],
            review=decision.id,
            id=other.id,
        )
    with pytest.raises(Conflict):
        review(sessions, reviewer, suspension)
