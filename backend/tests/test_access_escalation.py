"""Privilege escalation and the last administrator (L4)."""

import pytest
from org_support import (
    Sessions,
    administrator_role,
    give,
    make_person,
    make_principal,
    make_role,
    make_tenant,
    platform_of,
    race,
    run,
    start,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import DatabaseError

from app.authz import repository, service
from app.authz.permissions import ALL, RESERVED_GOVERNANCE
from app.errors import AccessDenied, Conflict, InvalidInput, LastAdministrator, NotFound
from app.platform import service as platform_service

pytestmark = pytest.mark.integration

DELEGATE = ["school.view", "role.view", "role.manage", "role.assign", "membership.manage"]


@pytest.fixture
def world(sessions: Sessions):
    """A tenant and a delegate who may manage roles and members, but little else."""
    tenant = make_tenant(sessions, "A")
    delegate = make_person(sessions, tenant, "delegate")
    own_role = make_role(sessions, tenant, "DELEGATE", DELEGATE)
    give(sessions, tenant.context, delegate, own_role)
    return tenant, delegate, own_role


def _permissions(sessions, tenant, role):
    return run(sessions, repository.get_role_permissions, tenant.context, role.id)


def _set(sessions, context, role, permissions):
    return run(
        sessions,
        service.set_role_permissions,
        context,
        role_id=role.id,
        permissions=permissions,
        expected_row_version=role.row_version,
    )


def _admin_assignment(sessions, tenant, membership_id):
    return next(
        a
        for a in run(sessions, repository.list_role_assignments, tenant.context)
        if a.membership_id == membership_id and a.status == "ACTIVE"
    )


# --- Self-elevation and the delegation ceiling ---


def test_nobody_assigns_a_role_to_themselves(sessions: Sessions, world) -> None:
    tenant, delegate, _ = world
    harmless = make_role(sessions, tenant, "VIEW", ["school.view"])
    for actor in (delegate, tenant.admin):
        with pytest.raises(AccessDenied, match="yourself"):
            give(sessions, actor.context, actor, harmless)


def test_a_new_role_cannot_exceed_its_creator(sessions: Sessions, world) -> None:
    _, delegate, _ = world
    with pytest.raises(AccessDenied, match="school.create"):
        run(
            sessions,
            service.create_role,
            delegate.context,
            role_code="BIG",
            display_name="Big",
            permissions=["school.view", "school.create"],
        )


def test_a_larger_role_cannot_be_handed_out(sessions: Sessions, world) -> None:
    tenant, delegate, _ = world
    other = make_person(sessions, tenant, "other")
    bigger = make_role(sessions, tenant, "BIG", ["school.view", "school.create"])
    with pytest.raises(AccessDenied):
        give(sessions, delegate.context, other, bigger)


def test_nobody_widens_their_own_role(sessions: Sessions, world) -> None:
    tenant, delegate, own_role = world
    with pytest.raises(AccessDenied):
        _set(sessions, delegate.context, own_role, DELEGATE + ["school.create"])
    assert _permissions(sessions, tenant, own_role) == set(DELEGATE)


def test_a_temporary_permission_cannot_be_made_permanent(sessions: Sessions, world) -> None:
    tenant, delegate, own_role = world
    temporary = make_role(sessions, tenant, "TEMP", ["campus.manage"])
    give(sessions, tenant.context, delegate, temporary)
    with pytest.raises(AccessDenied, match="a role that you hold"):
        _set(sessions, delegate.context, own_role, DELEGATE + ["campus.manage"])


def test_shared_role_edits_cannot_escalate_others(sessions: Sessions, world) -> None:
    tenant, delegate, _ = world
    shared = make_role(sessions, tenant, "SHARED", ["school.view"])
    give(sessions, tenant.context, make_person(sessions, tenant, "holder"), shared)
    with pytest.raises(AccessDenied):
        _set(sessions, delegate.context, shared, ["school.view", "support_grant.authorize"])
    assert _permissions(sessions, tenant, shared) == {"school.view"}


def test_a_role_beyond_the_actor_cannot_be_trimmed_or_switched(sessions: Sessions, world) -> None:
    tenant, delegate, _ = world
    bigger = make_role(sessions, tenant, "BIG", ["school.view", "school.create"])
    with pytest.raises(AccessDenied):
        _set(sessions, delegate.context, bigger, ["school.view"])
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.update_role,
            delegate.context,
            role_id=bigger.id,
            status="INACTIVE",
            expected_row_version=bigger.row_version,
        )


def test_a_senior_member_cannot_be_suspended_by_a_junior(sessions: Sessions, world) -> None:
    tenant, delegate, _ = world
    for target in (tenant.admin,):
        with pytest.raises(AccessDenied):
            run(
                sessions,
                service.set_membership_status,
                delegate.context,
                membership_id=target.membership.id,
                status="SUSPENDED",
                expected_row_version=target.membership.row_version,
            )


def test_unknown_permissions_are_refused(sessions: Sessions, world) -> None:
    tenant, _, _ = world
    for codes in (["*"], ["platform.owner"], ["school.view", "school.delete"], "school.view"):
        with pytest.raises(InvalidInput):
            make_role(sessions, tenant, "X", codes)


# --- The protected administrator role ---


def test_the_administrator_role_is_complete_and_immutable(sessions: Sessions, world) -> None:
    tenant, _, _ = world
    role = administrator_role(sessions, tenant)
    assert _permissions(sessions, tenant, role) == ALL
    with pytest.raises(Conflict, match="protected"):
        _set(sessions, tenant.context, role, ["school.view"])
    for change in ({"status": "INACTIVE"}, {"display_name": "Other"}):
        with pytest.raises(Conflict, match="protected"):
            run(
                sessions,
                service.update_role,
                tenant.context,
                role_id=role.id,
                expected_row_version=role.row_version,
                **change,
            )


def test_database_keeps_the_administrator_role_active(
    sessions: Sessions, world, app_engine: Engine
) -> None:
    tenant, _, _ = world
    role = administrator_role(sessions, tenant)
    with pytest.raises(DatabaseError), app_engine.begin() as connection:
        connection.execute(
            text("UPDATE role SET status = 'INACTIVE' WHERE id = :id"), {"id": role.id}
        )


def test_only_an_administrator_handles_the_administrator_role(sessions: Sessions, world) -> None:
    tenant, _, _ = world
    # Every permission, but not the administrator role itself.
    almost = make_person(sessions, tenant, "almost")
    give(sessions, tenant.context, almost, make_role(sessions, tenant, "ALL", sorted(ALL - RESERVED_GOVERNANCE)))
    role = administrator_role(sessions, tenant)
    other = make_person(sessions, tenant, "other")
    with pytest.raises(AccessDenied, match="administrator"):
        give(sessions, almost.context, other, role)
    with pytest.raises(AccessDenied, match="administrator"):
        run(
            sessions,
            service.revoke_assignment,
            almost.context,
            assignment_id=_admin_assignment(sessions, tenant, tenant.admin.membership.id).id,
        )


def test_the_administrator_role_cannot_be_dated_or_school_level(sessions: Sessions, world) -> None:
    tenant, _, _ = world
    role = administrator_role(sessions, tenant)
    other = make_person(sessions, tenant, "other")
    with pytest.raises(Conflict):
        give(sessions, tenant.context, other, role, tenant.schools[0])
    from datetime import UTC, datetime, timedelta

    with pytest.raises(InvalidInput):
        give(
            sessions,
            tenant.context,
            other,
            role,
            ends_at=datetime.now(UTC) + timedelta(days=1),
        )


# --- A school-level delegate ---


def test_a_principal_delegates_only_within_their_school(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    other_principal = make_principal(sessions, tenant, "other", 1)
    newcomer = make_person(sessions, tenant, "newcomer")
    viewer = make_role(sessions, tenant, "VIEW", ["school.view"])
    editor = make_role(sessions, tenant, "ARCHIVE", ["school.view", "campus_assignment.manage"])

    assert give(sessions, principal.context, newcomer, viewer, tenant.schools[0])
    for school in (tenant.schools[1], None):  # another school, then organization-wide
        with pytest.raises(AccessDenied):
            give(sessions, principal.context, newcomer, viewer, school)
    with pytest.raises((AccessDenied, Conflict)):
        give(sessions, principal.context, newcomer, editor, tenant.schools[0])

    theirs = _admin_assignment(sessions, tenant, other_principal.membership.id)
    with pytest.raises(NotFound):
        run(sessions, service.revoke_assignment, principal.context, assignment_id=theirs.id)
    visible = run(sessions, repository.list_role_assignments, principal.context)
    assert {a.school_id for a in visible} == {tenant.schools[0].id}


# --- The last administrator ---


def _removals(sessions: Sessions, tenant, actor, target):
    """Every way of taking ``target``'s administrator role away."""
    assignment = _admin_assignment(sessions, tenant, target.membership.id)
    membership = target.membership
    return {
        "revoke the role": lambda: run(
            sessions, service.revoke_assignment, actor, assignment_id=assignment.id
        ),
        "suspend": lambda: run(
            sessions,
            service.set_membership_status,
            actor,
            membership_id=membership.id,
            status="SUSPENDED",
            expected_row_version=membership.row_version,
        ),
        "remove": lambda: run(
            sessions,
            service.set_membership_status,
            actor,
            membership_id=membership.id,
            status="REVOKED",
            expected_row_version=membership.row_version,
        ),
    }


@pytest.mark.parametrize("way", ["revoke the role", "suspend", "remove"])
def test_the_last_administrator_cannot_be_lost(sessions: Sessions, way: str) -> None:
    tenant = make_tenant(sessions, "A")
    with pytest.raises(LastAdministrator):
        _removals(sessions, tenant, tenant.context, tenant.admin)[way]()
    assert run(sessions, repository.list_roles, tenant.context)  # still an administrator


@pytest.mark.parametrize("way", ["revoke the role", "suspend", "remove"])
def test_with_a_second_administrator_one_may_go(sessions: Sessions, way: str) -> None:
    tenant = make_tenant(sessions, "A")
    second = make_person(sessions, tenant, "second")
    give(sessions, tenant.context, second, administrator_role(sessions, tenant))
    _removals(sessions, tenant, second.context, tenant.admin)[way]()
    with pytest.raises(AccessDenied):
        run(sessions, repository.list_roles, tenant.context)


@pytest.mark.parametrize(
    "ways",
    [
        ("revoke the role", "revoke the role"),
        ("suspend", "remove"),
        ("remove", "remove"),
        ("revoke the role", "suspend"),
    ],
    ids="/".join,
)
@pytest.mark.parametrize("round_", range(3))
def test_two_administrators_cannot_remove_each_other_at_once(
    sessions: Sessions, ways, round_: int
) -> None:
    tenant = make_tenant(sessions, "A")
    second = make_person(sessions, tenant, "second")
    give(sessions, tenant.context, second, administrator_role(sessions, tenant))
    jobs = [
        _removals(sessions, tenant, second.context, tenant.admin)[ways[0]],
        _removals(sessions, tenant, tenant.context, second)[ways[1]],
    ]
    outcomes = race(jobs)
    assert outcomes.count("saved") == 1, outcomes
    assert set(outcomes) - {"saved"} <= {"AccessDenied", "LastAdministrator"}, outcomes


def test_a_revocation_waits_for_work_already_running(
    sessions: Sessions, app_engine: Engine
) -> None:
    """Work holds the organization lock shared; withdrawing access takes it exclusively."""
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    held = give(sessions, tenant.context, person, make_role(sessions, tenant, "V", ["school.view"]))
    done: list[str] = []

    def revoke() -> None:
        run(sessions, service.revoke_assignment, tenant.context, assignment_id=held.id)
        done.append("revoked")

    with app_engine.connect() as work:
        work.execute(
            text("SELECT id FROM organization WHERE id = :id LOCK IN SHARE MODE"),
            {"id": tenant.organization.id},
        )
        thread = start(revoke)
        thread.join(1.5)
        assert thread.is_alive() and not done, "the revocation did not wait"
        work.rollback()
    thread.join(30)
    assert done == ["revoked"]
