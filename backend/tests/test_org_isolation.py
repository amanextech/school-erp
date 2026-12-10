"""Tenant and school isolation: what the application enforces, and what the
database enforces even if application code is wrong."""

from datetime import date

import os

import pytest
from org_support import (
    Sessions,
    assign,
    make_principal,
    make_tenant,
    run,
    school_context,
    sql,
    tenant_context,
)
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.organizations import repository, service
from app.errors import AccessDenied, NotFound

pytestmark = pytest.mark.integration


def _campus_permission_diagnostics(sessions: Sessions, tenant, error: AccessDenied) -> str:
    """Capture non-sensitive authorization/DB state if fixture setup unexpectedly denies campus.manage."""
    org_id = tenant.organization.id
    user_id = tenant.admin.user_id
    db_info = sql(sessions, "SELECT DATABASE(), CONNECTION_ID(), CURRENT_USER(), UTC_TIMESTAMP(6)")
    membership = sql(
        sessions,
        "SELECT id, membership_status FROM organization_membership"
        " WHERE organization_id = :o AND user_id = :u",
        o=org_id,
        u=user_id,
    )
    assignments = sql(
        sessions,
        "SELECT ra.id, ra.status, ra.scope_type, ra.starts_at, ra.ends_at, r.is_system_role, r.status"
        " FROM role_assignment ra JOIN role r ON r.organization_id = ra.organization_id AND r.id = ra.role_id"
        " WHERE ra.organization_id = :o AND ra.membership_id = :m",
        o=org_id,
        m=tenant.admin.membership.id,
    )
    campus_perm = sql(
        sessions,
        "SELECT p.code, rp.grant_status FROM role_permission rp"
        " JOIN permission p ON p.id = rp.permission_id"
        " JOIN role_assignment ra ON ra.organization_id = rp.organization_id AND ra.role_id = rp.role_id"
        " WHERE rp.organization_id = :o AND ra.membership_id = :m AND p.code = 'campus.manage'",
        o=org_id,
        m=tenant.admin.membership.id,
    )
    return (
        f"{error} | run_id={os.environ.get('SCHOOL_ERP_DISPOSABLE_RUN_ID')!r}"
        f" org_id={org_id} user_id={user_id} db_info={db_info!r}"
        f" membership={membership!r} assignments={assignments!r} campus_manage={campus_perm!r}"
    )


@pytest.fixture
def world(sessions: Sessions):
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    for tenant, s_idx, c_idx in ((a, 0, 0), (a, 1, 1), (b, 0, 0)):
        try:
            assign(sessions, tenant, s_idx, c_idx, "2026-04-01")
        except AccessDenied as error:
            raise AccessDenied(_campus_permission_diagnostics(sessions, tenant, error), reason=error.reason) from error
    return a, b


# --- Application-enforced ---


def test_a_tenant_sees_only_its_own_records(sessions: Sessions, world) -> None:
    a, b = world
    for listing in (
        repository.list_schools,
        repository.list_campuses,
        repository.list_assignments,
    ):
        rows = run(sessions, listing, a.context)
        assert rows and {row.organization_id for row in rows} == {a.organization.id}
    assert run(sessions, repository.get_organization, a.context).id == a.organization.id
    with pytest.raises(NotFound):
        run(sessions, repository.get_school, a.context, b.schools[0].id)
    with pytest.raises(NotFound):
        run(sessions, repository.get_campus, a.context, b.campuses[0].id)
    assert run(sessions, repository.list_assignments, a.context, school_id=b.schools[0].id) == []
    assert run(sessions, repository.list_assignments, a.context, campus_id=b.campuses[0].id) == []


def test_school_scope_limits_what_is_returned(sessions: Sessions, world) -> None:
    a, _ = world
    principal = make_principal(sessions, a, "principal", 0)
    narrowed = school_context(a.organization.id, a.admin.user_id, a.schools[0].id)
    # A school-level role, and an administrator narrowing a request to that school.
    for context in (principal.context, narrowed):
        schools = run(sessions, repository.list_schools, context)
        assert [s.id for s in schools] == [a.schools[0].id]
        campuses = run(sessions, repository.list_campuses, context)
        assert [c.id for c in campuses] == [a.campuses[0].id]
        rows = run(sessions, repository.list_assignments, context)
        assert {r.school_id for r in rows} == {a.schools[0].id}
        with pytest.raises(NotFound):
            run(sessions, repository.get_school, context, a.schools[1].id)
        with pytest.raises(NotFound):
            run(sessions, repository.get_campus, context, a.campuses[1].id)
        assert run(sessions, repository.list_assignments, context, school_id=a.schools[1].id) == []


def test_naming_other_schools_never_widens_a_request(sessions: Sessions, world) -> None:
    a, b = world
    principal = make_principal(sessions, a, "principal", 0)
    foreign = [school.id for school in b.schools]
    # As if a client's school IDs from another tenant had reached the context.
    for user_id, school_ids in [
        (principal.user_id, foreign),
        (principal.user_id, [a.schools[1].id]),
    ]:
        context = school_context(a.organization.id, user_id, *school_ids)
        with pytest.raises(AccessDenied):
            run(sessions, repository.list_schools, context)
    context = school_context(a.organization.id, a.admin.user_id, *foreign)
    assert run(sessions, repository.list_schools, context) == []
    assert run(sessions, repository.list_campuses, context) == []
    assert run(sessions, repository.list_assignments, context) == []


def test_selecting_another_organization_gives_nothing(sessions: Sessions, world) -> None:
    a, b = world
    for organization_id in (b.organization.id, 999_999):
        context = tenant_context(organization_id, a.admin.user_id)
        for read in (
            repository.get_organization,
            repository.list_schools,
            repository.list_campuses,
            repository.list_assignments,
        ):
            with pytest.raises(AccessDenied):
                run(sessions, read, context)
        with pytest.raises(AccessDenied):
            run(sessions, service.create_campus, context, name="Intruder")


def test_changes_cannot_reach_another_tenant(sessions: Sessions, world) -> None:
    a, b = world
    their_row = run(sessions, repository.list_assignments, b.context)[0]
    attempts = [
        (service.update_school, (a.context, b.schools[0].id), {"expected_row_version": 1}),
        (service.update_campus, (a.context, b.campuses[0].id), {"expected_row_version": 1}),
        (
            service.assign_campus,
            (a.context,),
            {
                "school_id": a.schools[0].id,
                "campus_id": b.campuses[1].id,
                "starts_on": date(2026, 4, 1),
            },
        ),
        (
            service.assign_campus,
            (a.context,),
            {
                "school_id": b.schools[1].id,
                "campus_id": a.campuses[0].id,
                "starts_on": date(2026, 4, 1),
            },
        ),
        (
            service.end_assignment,
            (a.context,),
            {
                "school_id": b.schools[0].id,
                "assignment_id": their_row.id,
                "ends_on": date(2026, 10, 1),
            },
        ),
        (
            service.cancel_assignment,
            (a.context,),
            {"school_id": a.schools[0].id, "assignment_id": their_row.id},
        ),
    ]
    for function, args, kwargs in attempts:
        with pytest.raises(NotFound):
            run(sessions, function, *args, **kwargs)
    unchanged = run(sessions, repository.list_assignments, b.context)
    assert [(r.id, r.status, r.ends_on, r.row_version) for r in unchanged] == [
        (their_row.id, "ACTIVE", None, 1)
    ]


def test_school_scope_cannot_change_structure(sessions: Sessions, world) -> None:
    a, _ = world
    principal = make_principal(sessions, a, "principal", 0)
    narrowed = school_context(a.organization.id, a.admin.user_id, a.schools[0].id)
    for context in (principal.context, narrowed):
        with pytest.raises(AccessDenied):
            run(sessions, service.create_campus, context, name="Mine")
        with pytest.raises(AccessDenied):
            run(
                sessions,
                service.assign_campus,
                context,
                school_id=a.schools[0].id,
                campus_id=a.campuses[1].id,
                starts_on=date(2026, 4, 1),
            )


# --- Database-enforced (raw SQL, bypassing every application check) ---

INSERT = text(
    "INSERT INTO school_campus_assignment (organization_id, school_id, campus_id,"
    " starts_on, status, row_version) VALUES (:o, :s, :c, '2030-01-01', 'ACTIVE', 1)"
)


@pytest.mark.parametrize(
    "organization, school, campus",
    [
        ("a", "b", "a"),  # school of another tenant
        ("a", "a", "b"),  # campus of another tenant
        ("a", "b", "b"),  # both of another tenant
        ("b", "a", "a"),  # row filed under the wrong tenant
    ],
)
def test_database_rejects_cross_tenant_assignment(
    sessions: Sessions, world, organization: str, school: str, campus: str
) -> None:
    tenants = dict(zip("ab", world))
    values = {
        "o": tenants[organization].organization.id,
        "s": tenants[school].schools[1].id,
        "c": tenants[campus].campuses[1].id,
    }
    with sessions() as session:
        with pytest.raises(IntegrityError) as error:
            with session.begin():
                session.execute(INSERT, values)
        assert error.value.orig.args[0] == 1452


@pytest.mark.parametrize("missing", ["o", "s", "c"])
def test_database_has_no_null_bypass(sessions: Sessions, world, missing: str) -> None:
    a, _ = world
    values = {"o": a.organization.id, "s": a.schools[0].id, "c": a.campuses[1].id}
    values[missing] = None
    with sessions() as session:
        with pytest.raises(IntegrityError) as error:
            with session.begin():
                session.execute(INSERT, values)
        assert error.value.orig.args[0] == 1048


def test_a_rejected_write_rolls_back_its_whole_transaction(sessions: Sessions, world) -> None:
    a, b = world
    before = len(run(sessions, repository.list_assignments, a.context))
    good = {"o": a.organization.id, "s": a.schools[0].id, "c": a.campuses[1].id}
    bad = good | {"c": b.campuses[0].id}
    with sessions() as session:
        with pytest.raises(IntegrityError):
            with session.begin():
                session.execute(INSERT, good)
                session.execute(INSERT, bad)
        with session.begin():  # the session is usable again
            assert session.scalar(text("SELECT 1")) == 1
    assert len(run(sessions, repository.list_assignments, a.context)) == before
