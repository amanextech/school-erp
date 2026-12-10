"""Customer-authorized, scoped, expiring support access (L6, 004-F support rules)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from org_support import (
    verify_operator_email,
    Sessions,
    administrator_role,
    deactivate_account,
    give,
    make_person,
    make_role,
    make_tenant,
    platform_of,
    race,
    run,
    start,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session, sessionmaker

from app.authz import repository as access_repository
from app.authz import service as access_service
from app.authz.context import ScopeType, SupportContext
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations import repository, service
from app.platform import admin, support
from app.platform import service as platform_service
from app.platform.models import SUPPORT

pytestmark = pytest.mark.integration


@pytest.fixture
def world(sessions: Sessions, migrator_engine: Engine):
    migrator = sessionmaker(migrator_engine, expire_on_commit=False)
    operator = run(migrator, admin.add_operator, login_email="s@platform.test", role_code=SUPPORT)
    verify_operator_email(sessions, operator.user_id)  # platform authority needs it
    return make_tenant(sessions, "A"), make_tenant(sessions, "B"), operator.user_id, migrator


def _request(operator: int, **changes):
    return {
        "operator_user_id": operator,
        "reason": "Synthetic ticket 1: school name looks wrong",
        "actions": ["school.view", "school.manage"],
        "scope": ScopeType.TENANT,
        "expires_at": datetime.now(UTC) + timedelta(hours=4),
        "correlation_id": str(uuid.uuid4()),
    } | changes


def _grant(sessions, tenant, operator, context=None, **changes):
    return run(
        sessions,
        support.authorize_support,
        context or tenant.context,
        **_request(operator, **changes),
    )


def _acting(operator: int, grant, organization_id=None) -> SupportContext:
    return SupportContext(
        actor_user_id=operator,
        organization_id=organization_id or grant.organization_id,
        grant_id=grant.id,
    )


def _rename(sessions, context, school):
    return run(
        sessions,
        service.update_school,
        context,
        school.id,
        expected_row_version=1,
        display_name="Corrected by support",
    )


def _denied(sessions, context) -> None:
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_schools, context)


def _sql(engine: Engine, statement: str, **values) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), values)


def test_a_grant_permits_exactly_its_actions(sessions: Sessions, world) -> None:
    a, _, operator, _ = world
    context = _acting(operator, _grant(sessions, a, operator))
    assert len(run(sessions, repository.list_schools, context)) == 2
    assert _rename(sessions, context, a.schools[0])
    for read in (repository.list_campuses, repository.get_organization):
        with pytest.raises(AccessDenied):  # action not granted
            run(sessions, read, context)
    with pytest.raises(AccessDenied):
        run(sessions, service.create_campus, context, name="x")
    with pytest.raises(AccessDenied):  # never grantable
        run(sessions, access_repository.list_members, context)
    with pytest.raises(AccessDenied):
        run(sessions, access_service.add_member, context, login_email="x@y.test")
    with pytest.raises(AccessDenied):  # a grant cannot extend itself
        run(sessions, support.authorize_support, context, **_request(operator))


def test_a_school_grant_stays_in_that_school(sessions: Sessions, world) -> None:
    a, _, operator, _ = world
    grant = _grant(
        sessions, a, operator, scope=ScopeType.SCHOOL, school_id=a.schools[0].id
    )
    context = _acting(operator, grant)
    assert [s.id for s in run(sessions, repository.list_schools, context)] == [a.schools[0].id]
    with pytest.raises(NotFound):
        _rename(sessions, context, a.schools[1])


def test_wrong_tenant_and_wrong_operator(sessions: Sessions, world) -> None:
    a, b, operator, migrator = world
    grant = _grant(sessions, a, operator)
    _denied(sessions, _acting(operator, grant, b.organization.id))
    other = run(migrator, admin.add_operator, login_email="t@platform.test", role_code=SUPPORT)
    for user_id in (other.user_id, platform_of(sessions).actor_user_id, a.admin.user_id):
        _denied(sessions, _acting(user_id, grant))


@pytest.mark.parametrize(
    "change",
    [
        {"actions": []},
        {"actions": ["role.manage"]},
        {"actions": ["support_grant.authorize"]},
        {"actions": ["*"]},
        {"actions": "school.view"},
        {"reason": "  "},
        {"correlation_id": "not-a-uuid"},
        {"scope": ScopeType.SCHOOL},
        {"expires_at": datetime.now(UTC) - timedelta(minutes=1)},
        {"expires_at": datetime.now(UTC) + timedelta(days=8)},
        {"expires_at": datetime(2030, 1, 1)},
        {"starts_at": datetime.now(UTC) - timedelta(days=1)},
    ],
    ids=lambda change: f"{next(iter(change))}",
)
def test_a_grant_must_be_bounded(sessions: Sessions, world, change: dict) -> None:
    a, _, operator, _ = world
    with pytest.raises(InvalidInput):
        _grant(sessions, a, operator, **change)
    assert run(sessions, support.list_support_grants, a.context) == []


def test_database_bounds_a_grant_too(sessions: Sessions, world, migrator_engine: Engine) -> None:
    a, _, operator, _ = world
    grant = _grant(sessions, a, operator)
    for statement in (
        "UPDATE support_access_grant SET expires_at = starts_at + INTERVAL 8 DAY WHERE id = :id",
        "UPDATE support_access_grant SET scope_type = 'SCHOOL' WHERE id = :id",
        "UPDATE support_access_grant SET status = 'REVOKED' WHERE id = :id",
    ):
        with pytest.raises(DatabaseError):
            _sql(migrator_engine, statement, id=grant.id)


def test_only_an_authorized_customer_user_may_grant(sessions: Sessions, world) -> None:
    a, b, operator, _ = world
    viewer = make_person(sessions, a, "viewer")
    give(sessions, a.context, viewer, make_role(sessions, a, "V", ["school.view"]))
    half = make_person(sessions, a, "half")
    give(
        sessions,
        a.context,
        half,
        make_role(sessions, a, "H", ["support_grant.authorize", "school.view"]),
    )
    for context in (viewer.context, b.context.__class__(
        actor_user_id=b.admin.user_id,
        organization_id=a.organization.id,
        scope=ScopeType.TENANT,
    )):
        with pytest.raises(AccessDenied):
            _grant(sessions, a, operator, context)
    with pytest.raises(AccessDenied):  # cannot authorize more than they hold
        _grant(sessions, a, operator, half.context)
    assert _grant(sessions, a, operator, half.context, actions=["school.view"])


def test_grants_need_a_real_operator_and_own_school(sessions: Sessions, world) -> None:
    a, b, operator, _ = world
    with pytest.raises(NotFound):  # someone else's ordinary user is not an operator
        _grant(sessions, a, b.admin.user_id)
    with pytest.raises(NotFound):
        _grant(sessions, a, operator, scope=ScopeType.SCHOOL, school_id=b.schools[0].id)


def test_nobody_authorizes_support_for_themselves_or_as_platform_staff(
    sessions: Sessions, world
) -> None:
    """FOUNDATION-FIX-001 F-08: explicit, not only structural."""
    a, _, operator, migrator = world
    with pytest.raises(AccessDenied) as own:
        _grant(sessions, a, a.admin.user_id)
    assert own.value.reason == "SELF_GRANT_FORBIDDEN"
    # Even if a tenant administrator's account were somehow also a platform operator
    # (structurally prevented elsewhere), it still could not authorize anyone.
    with migrator() as s, s.begin():
        s.execute(
            text(
                "INSERT INTO platform_operator (user_id, status, row_version) "
                "VALUES (:u, 'ACTIVE', 1)"
            ),
            {"u": a.admin.user_id},
        )
    with pytest.raises(AccessDenied) as staff:
        _grant(sessions, a, operator)
    assert staff.value.reason == "SELF_GRANT_FORBIDDEN"
    assert run(sessions, support.list_support_grants, a.context) == []


def test_a_replayed_request_makes_no_second_grant(sessions: Sessions, world) -> None:
    a, _, operator, _ = world
    request = _request(operator)
    first = run(sessions, support.authorize_support, a.context, **request)
    # FOUNDATION-FIX-001 F-08: a retry with the same key returns the grant already made.
    again = run(sessions, support.authorize_support, a.context, **request)
    assert again.id == first.id
    with pytest.raises(Conflict):  # the same key for something different is refused
        run(
            sessions,
            support.authorize_support,
            a.context,
            **(request | {"actions": ["school.view"]}),
        )
    fixed = _request(operator, correlation_id=str(uuid.UUID(int=7)))
    outcomes = race(
        [lambda: run(sessions, support.authorize_support, a.context, **fixed)] * 4
    )
    assert set(outcomes) == {"saved"}, outcomes  # every concurrent retry gets the one grant
    assert len(run(sessions, support.list_support_grants, a.context)) == 2


def test_expiry_and_future_start_fail_closed(
    sessions: Sessions, world, migrator_engine: Engine
) -> None:
    a, _, operator, _ = world
    context = _acting(operator, _grant(sessions, a, operator))
    move = (
        "UPDATE support_access_grant SET starts_at = UTC_TIMESTAMP(6) + INTERVAL :start HOUR,"
        " expires_at = UTC_TIMESTAMP(6) + INTERVAL :end HOUR WHERE id = :id"
    )
    _sql(migrator_engine, move, start=1, end=2, id=context.grant_id)
    _denied(sessions, context)
    _sql(migrator_engine, move, start=-2, end=-1, id=context.grant_id)
    _denied(sessions, context)


def test_revocation_is_immediate_and_visible(sessions: Sessions, world) -> None:
    a, b, operator, _ = world
    grant = _grant(sessions, a, operator)
    context = _acting(operator, grant)
    with pytest.raises(NotFound):  # another customer cannot touch it
        run(sessions, support.revoke_support, b.context, grant_id=grant.id)
    run(sessions, support.revoke_support, a.context, grant_id=grant.id)
    _denied(sessions, context)
    with pytest.raises(Conflict):
        run(sessions, support.revoke_support, a.context, grant_id=grant.id)
    ((stored, actions),) = run(sessions, support.list_support_grants, a.context)
    assert (stored.status, actions) == ("REVOKED", {"school.view", "school.manage"})
    assert stored.revoked_at and stored.revoked_by_membership_id == a.admin.membership.id
    assert stored.reason.startswith("Synthetic ticket")
    assert run(sessions, support.list_support_grants, b.context) == []


def test_grant_records_need_the_view_permission(sessions: Sessions, world) -> None:
    a, _, _, _ = world
    viewer = make_person(sessions, a, "viewer")
    give(sessions, a.context, viewer, make_role(sessions, a, "V", ["school.view"]))
    with pytest.raises(AccessDenied):
        run(sessions, support.list_support_grants, viewer.context)


def test_inactive_organization(sessions: Sessions, world) -> None:
    a, _, operator, _ = world
    context = _acting(operator, _grant(sessions, a, operator))
    run(
        sessions,
        service.set_organization_status,
        platform_of(sessions),
        a.organization.id,
        "INACTIVE",
    )
    _denied(sessions, context)
    with pytest.raises(Conflict):
        _grant(sessions, a, operator)


def test_inactive_operator(sessions: Sessions, world) -> None:
    a, _, operator, migrator = world
    context = _acting(operator, _grant(sessions, a, operator))
    run(migrator, admin.set_operator_status, user_id=operator, status="INACTIVE")
    _denied(sessions, context)
    with pytest.raises(NotFound):
        _grant(sessions, a, operator)


@pytest.mark.parametrize("loss", ["suspended", "role withdrawn", "account deactivated"])
def test_a_grant_does_not_outlive_its_authorizers_authority(
    sessions: Sessions, world, loss: str
) -> None:
    a, _, operator, _ = world
    second = make_person(sessions, a, "second")
    held = give(sessions, a.context, second, administrator_role(sessions, a))
    context = _acting(operator, _grant(sessions, a, operator, second.context))
    assert run(sessions, repository.list_schools, context)
    if loss == "suspended":
        run(
            sessions,
            access_service.set_membership_status,
            a.context,
            membership_id=second.membership.id,
            status="SUSPENDED",
            expected_row_version=second.membership.row_version,
        )
    elif loss == "role withdrawn":
        run(sessions, access_service.revoke_assignment, a.context, assignment_id=held.id)
    else:
        deactivate_account(sessions, second.user_id)
    _denied(sessions, context)


def test_revocation_waits_for_a_running_action_and_stops_the_next(
    sessions: Sessions, world, app_engine: Engine
) -> None:
    a, _, operator, _ = world
    grant = _grant(sessions, a, operator)
    done: list[str] = []

    def revoke() -> None:
        run(sessions, support.revoke_support, a.context, grant_id=grant.id)
        done.append("revoked")

    with app_engine.connect() as action:  # a support change in progress
        action.execute(
            text("SELECT id FROM organization WHERE id = :id LOCK IN SHARE MODE"),
            {"id": a.organization.id},
        )
        thread = start(revoke)
        thread.join(1.5)
        assert thread.is_alive() and not done
        action.rollback()
    thread.join(30)
    assert done == ["revoked"]


@pytest.mark.parametrize("round_", range(5))
def test_simultaneous_revocation_and_use(sessions: Sessions, world, round_: int) -> None:
    a, _, operator, _ = world
    grant = _grant(sessions, a, operator)
    context = _acting(operator, grant)
    outcomes = race(
        [
            lambda: run(sessions, support.revoke_support, a.context, grant_id=grant.id),
            lambda: _rename(sessions, context, a.schools[0]),
        ]
    )
    changed = run(sessions, repository.get_school, a.context, a.schools[0].id).row_version == 2
    # Either the change finished first, or it was refused; never applied after.
    # A refused operator is told the school does not exist for them.
    assert outcomes == (["saved", "saved"] if changed else ["NotFound", "saved"])
    _denied(sessions, context)
