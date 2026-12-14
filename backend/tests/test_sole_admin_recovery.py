"""Recovery of an organization's only administrator (M1A-CLOSE-02).

These cover what exists before authentication: recording, independent decision,
audit, notices and the refusals. No operator context here is evidence of anyone's
identity, and nothing here restores access.
"""

import inspect
import os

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
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from app.authz.context import PlatformContext
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations import repository
from app.platform import emergency, recovery
from app.platform import service as platform_service

pytestmark = pytest.mark.integration


@pytest.fixture
def world(sessions: Sessions):
    """The only administrator is suspended. Three security operators."""
    tenant = make_tenant(sessions, "A")
    initiator = security_operator(sessions)
    suspension = suspend_account(
        sessions, initiator, tenant.organization.id, tenant.admin.user_id
    )
    return tenant, suspension, initiator, security_operator(sessions), security_operator(sessions)


def _request(sessions: Sessions, actor, tenant, suspension, **changes):
    request = {
        "organization_id": tenant.organization.id,
        "suspension_id": suspension.id,
        "case_reference": "REC-0001",
        "justification": "Synthetic: no administrator can sign in",
    } | changes
    return run(sessions, recovery.request_recovery, actor, **request)


def _decide(sessions: Sessions, actor, case, decision: str = "APPROVED"):
    return run(
        sessions,
        recovery.decide_recovery,
        actor,
        case_id=case.id,
        decision=decision,
        reason="Synthetic decision",
    )


def _access_snapshot(sessions: Sessions) -> list:
    return [
        tuple(row)
        for table in ("organization_membership", "role_assignment", "role", "role_permission")
        for row in sql(sessions, f"SELECT * FROM {table} ORDER BY id")
    ]


def _still_locked_out(sessions: Sessions, tenant) -> None:
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, tenant.context)
    assert sql(sessions, "SELECT status FROM emergency_suspension")[0][0] == "ACTIVE"


def test_the_only_administrator_cannot_be_released_by_review_alone(
    sessions: Sessions, world
) -> None:
    tenant, suspension, _, reviewer, _ = world
    with pytest.raises(AccessDenied, match="only administrator"):
        review(sessions, reviewer, suspension)
    _still_locked_out(sessions, tenant)
    (refusal,) = events(
        sessions, "platform_security_event", action_code="emergency_suspension.review"
    )
    assert refusal["reason_code"] == "RECOVERY_REQUIRED"
    review(sessions, reviewer, suspension, "CONTINUE", "Reviewed")  # still reviewable
    _still_locked_out(sessions, tenant)


def test_a_case_is_recorded_with_audit_and_notice_and_changes_no_access(
    sessions: Sessions, world
) -> None:
    tenant, suspension, initiator, reviewer, _ = world
    before = _access_snapshot(sessions)
    case = _request(sessions, initiator, tenant, suspension)
    assert (case.status, case.identity_status, case.membership_id) == (
        "REQUESTED",
        "NOT_VERIFIED",
        tenant.admin.membership.id,
    )
    _decide(sessions, reviewer, case)
    assert _access_snapshot(sessions) == before
    _still_locked_out(sessions, tenant)
    for action, actor in (
        ("account.recovery_requested", initiator),
        ("account.recovery_approved", reviewer),
    ):
        for table in ("audit_event", "security_event", "platform_audit_event"):
            (event,) = events(sessions, table, action_code=action)
            assert event["actor_id"] == actor.actor_user_id
            assert "no administrator can sign in" not in str(event)
    notices = sql(
        sessions,
        "SELECT event_type, status, recovery_case_id FROM notification_obligation ORDER BY id",
    )
    assert [tuple(r) for r in notices] == [
        ("EMERGENCY_SUSPENSION", "PENDING", None),
        ("RECOVERY_REQUESTED", "PENDING", case.id),
        ("RECOVERY_APPROVED", "PENDING", case.id),
    ]


def test_approval_does_not_open_the_release(sessions: Sessions, world) -> None:
    tenant, suspension, initiator, reviewer, third = world
    _decide(sessions, reviewer, _request(sessions, initiator, tenant, suspension))
    for actor in (reviewer, third):
        with pytest.raises(AccessDenied, match="not available yet"):
            review(sessions, actor, suspension)
    _still_locked_out(sessions, tenant)


@pytest.mark.parametrize("who", ["requester", "initiator"])
def test_the_decision_is_independent(sessions: Sessions, world, who: str) -> None:
    tenant, suspension, initiator, second, third = world
    requester = second
    case = _request(sessions, requester, tenant, suspension)
    actor = requester if who == "requester" else initiator
    with pytest.raises(AccessDenied, match="neither asked"):
        _decide(sessions, actor, case)
    with pytest.raises(DBAPIError):  # the database agrees
        sql(
            sessions,
            "UPDATE recovery_case SET status = 'APPROVED', decided_by_operator_id ="
            " requested_by_operator_id, decided_at = UTC_TIMESTAMP(6), decision_reason = 'x'",
        )
    assert _decide(sessions, third, case).status == "APPROVED"


@pytest.mark.parametrize("who", ["platform owner", "the customer's own account", "nobody known"])
def test_only_security_operators_may_ask_or_decide(
    sessions: Sessions, world, who: str
) -> None:
    tenant, suspension, initiator, _, _ = world
    actor = {
        "platform owner": platform_of(sessions),
        "the customer's own account": PlatformContext(actor_user_id=tenant.admin.user_id),
        "nobody known": PlatformContext(actor_user_id=999_999),
    }[who]
    with pytest.raises(AccessDenied):
        _request(sessions, actor, tenant, suspension)
    assert sql(sessions, "SELECT id FROM recovery_case") == []
    case = _request(sessions, initiator, tenant, suspension)
    with pytest.raises(AccessDenied):
        _decide(sessions, actor, case)


def test_the_suspended_administrator_cannot_ask_as_a_tenant_user(
    sessions: Sessions, world
) -> None:
    tenant, suspension = world[0], world[1]
    with pytest.raises(AccessDenied):
        _request(sessions, tenant.context, tenant, suspension)


def test_not_for_ordinary_account_work(sessions: Sessions) -> None:
    """Another administrator exists, or the person is not one: use the normal review."""
    tenant = make_tenant(sessions, "A")
    second = make_person(sessions, tenant, "second")
    give(sessions, tenant.context, second, administrator_role(sessions, tenant))
    principal = make_principal(sessions, tenant, "principal", 0)
    initiator, reviewer = security_operator(sessions), security_operator(sessions)
    for user_id, reference in ((tenant.admin.user_id, "INC-1"), (principal.user_id, "INC-2")):
        suspension = suspend_account(
            sessions, initiator, tenant.organization.id, user_id, incident_reference=reference
        )
        with pytest.raises(Conflict, match="only administrator"):
            _request(sessions, initiator, tenant, suspension, case_reference=reference)
        assert review(sessions, reviewer, suspension).outcome == "RELEASE"


def test_when_every_administrator_is_suspended_none_is_released(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    second = make_person(sessions, tenant, "second")
    give(sessions, tenant.context, second, administrator_role(sessions, tenant))
    initiator, reviewer = security_operator(sessions), security_operator(sessions)
    suspensions = [
        suspend_account(
            sessions, initiator, tenant.organization.id, user_id, incident_reference=f"INC-{user_id}"
        )
        for user_id in (tenant.admin.user_id, second.user_id)
    ]
    for suspension in suspensions:
        with pytest.raises(AccessDenied, match="only administrator"):
            review(sessions, reviewer, suspension)


def test_another_customer_cannot_be_named(sessions: Sessions, world) -> None:
    tenant, suspension, initiator = world[0], world[1], world[2]
    other = make_tenant(sessions, "B")
    with pytest.raises(NotFound):
        _request(sessions, initiator, other, suspension)


def test_replays_open_one_case_and_a_rejection_keeps_the_suspension(
    sessions: Sessions, world
) -> None:
    tenant, suspension, initiator, reviewer, _ = world
    case = _request(sessions, initiator, tenant, suspension)
    for reference in ("REC-0001", "REC-0002"):
        with pytest.raises(Conflict):
            _request(sessions, initiator, tenant, suspension, case_reference=reference)
    assert _decide(sessions, reviewer, case, "REJECTED").status == "REJECTED"
    _still_locked_out(sessions, tenant)
    with pytest.raises(Conflict):
        _decide(sessions, reviewer, case)
    with pytest.raises(Conflict):  # a used reference stays used
        _request(sessions, initiator, tenant, suspension)
    again = _request(sessions, initiator, tenant, suspension, case_reference="REC-0002")
    assert again.id != case.id


@pytest.mark.parametrize(
    "change", [{"case_reference": ""}, {"justification": "  "}], ids=["reference", "justification"]
)
def test_a_reference_and_justification_are_required(
    sessions: Sessions, world, change: dict
) -> None:
    with pytest.raises(InvalidInput):
        _request(sessions, world[2], world[0], world[1], **change)


def test_identity_cannot_be_declared_verified_by_anyone(
    sessions: Sessions, world, authority_engine: Engine
) -> None:
    _request(sessions, world[2], world[0], world[1])
    # Migration 0025 (A02-11) allows verified identity with an evidence reference on `authority_engine`,
    # while unreferenced verification and unattributed execution remain blocked by check constraints.
    with pytest.raises(DBAPIError):
        with authority_engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE recovery_case SET identity_status = 'VERIFIED',"
                    " identity_evidence_reference = NULL"
                )
            )
    with authority_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE recovery_case SET identity_status = 'VERIFIED',"
                " identity_evidence_reference = 'self'"
            )
        )
    with pytest.raises(DBAPIError):
        sql(sessions, "UPDATE recovery_case SET status = 'EXECUTED'")


def test_there_is_no_way_to_verify_execute_or_replace() -> None:
    public = {
        name
        for name, function in inspect.getmembers(recovery, inspect.isfunction)
        if function.__module__ == recovery.__name__ and not name.startswith("_")
    }
    assert public == {
        "request_recovery",
        "decide_recovery",
        "execute_recovery",
        "get_recovery_case",
        "list_recovery_cases",
    }
    assert not hasattr(emergency, "release")
    assert not hasattr(platform_service, "set_user_status")


def test_no_replacement_administrator_can_be_appointed(sessions: Sessions, world) -> None:
    tenant, suspension, initiator, reviewer, _ = world
    _decide(sessions, reviewer, _request(sessions, initiator, tenant, suspension))
    with pytest.raises(Conflict, match="already had an administrator"):
        run(
            sessions,
            platform_service.appoint_first_administrator,
            platform_of(sessions),
            organization_id=tenant.organization.id,
            login_email="replacement@org.test",
        )
    assert sql(
        sessions,
        "SELECT m.id FROM organization_membership m JOIN platform_operator o"
        " ON o.user_id = m.user_id",
    ) == []


def _recovery_diagnostics(sessions: Sessions, tenant, suspension, error: Exception) -> str:
    """Capture non-sensitive recovery precondition state on unexpected Conflict (RISK-001)."""
    org_id = tenant.organization.id
    user_id = tenant.admin.user_id
    db_info = sql(sessions, "SELECT DATABASE(), CONNECTION_ID(), CURRENT_USER(), UTC_TIMESTAMP(6)")
    susp_rows = sql(
        sessions,
        "SELECT id, status, user_id, organization_id FROM emergency_suspension WHERE id = :s",
        s=suspension.id,
    )
    mem_rows = sql(
        sessions,
        "SELECT id, membership_status FROM organization_membership WHERE organization_id = :o AND user_id = :u",
        o=org_id,
        u=user_id,
    )
    role_rows = sql(
        sessions,
        "SELECT ra.id, ra.status, ra.scope_type, ra.starts_at, ra.ends_at, r.is_system_role"
        " FROM role_assignment ra JOIN role r ON r.organization_id = ra.organization_id AND r.id = ra.role_id"
        " WHERE ra.organization_id = :o AND ra.membership_id = :m",
        o=org_id,
        m=tenant.admin.membership.id,
    )
    case_rows = sql(sessions, "SELECT id, status FROM recovery_case WHERE organization_id = :o", o=org_id)
    notice_rows = sql(
        sessions,
        "SELECT id, event_type, status FROM notification_obligation WHERE organization_id = :o",
        o=org_id,
    )
    return (
        f"{error} | run_id={os.environ.get('SCHOOL_ERP_DISPOSABLE_RUN_ID')!r}"
        f" org_id={org_id} user_id={user_id} db_info={db_info!r}"
        f" suspension={susp_rows!r} membership={mem_rows!r} roles={role_rows!r}"
        f" cases={case_rows!r} notices={notice_rows!r}"
    )


@pytest.mark.parametrize(
    "table, condition",
    [
        ("audit_event", "action_code <> 'account.recovery_requested'"),
        ("security_event", "action_code <> 'account.recovery_requested'"),
        ("platform_audit_event", "action_code <> 'account.recovery_requested'"),
        ("notification_obligation", "event_type <> 'RECOVERY_REQUESTED'"),
    ],
)
def test_no_case_unless_everything_is_recorded(
    sessions: Sessions, world, migrator_engine: Engine, table: str, condition: str
) -> None:
    tenant, suspension, initiator = world[0], world[1], world[2]
    with writes_failing(migrator_engine, table, condition):
        with pytest.raises(DBAPIError):
            try:
                _request(sessions, initiator, tenant, suspension)
            except Conflict as error:
                raise AssertionError(
                    _recovery_diagnostics(sessions, tenant, suspension, error)
                ) from error
    assert sql(sessions, "SELECT id FROM recovery_case") == []


def test_no_decision_unless_recorded(
    sessions: Sessions, world, migrator_engine: Engine
) -> None:
    tenant, suspension, initiator, reviewer, _ = world
    case = _request(sessions, initiator, tenant, suspension)
    condition = "action_code <> 'account.recovery_approved'"
    with writes_failing(migrator_engine, "audit_event", condition):
        with pytest.raises(DBAPIError):
            _decide(sessions, reviewer, case)
    assert sql(sessions, "SELECT status FROM recovery_case")[0][0] == "REQUESTED"


@pytest.mark.parametrize("round_", range(3))
def test_simultaneous_requests_and_decisions(sessions: Sessions, world, round_: int) -> None:
    tenant, suspension, initiator, second, third = world
    outcomes = race(
        [
            lambda: _request(sessions, initiator, tenant, suspension, case_reference="A"),
            lambda: _request(sessions, initiator, tenant, suspension, case_reference="B"),
        ]
    )
    assert outcomes.count("saved") == 1, outcomes
    assert set(outcomes) <= {"saved", "Conflict", "ConcurrentUpdate"}, outcomes
    (case,) = sql(sessions, "SELECT id FROM recovery_case")
    outcomes = race(
        [
            lambda: _decide(sessions, second, case, "APPROVED"),
            lambda: _decide(sessions, third, case, "REJECTED"),
        ]
    )
    assert outcomes.count("saved") == 1, outcomes
    assert set(outcomes) <= {"saved", "Conflict", "ConcurrentUpdate"}, outcomes
    assert len(sql(sessions, "SELECT id FROM notification_obligation")) == 3
