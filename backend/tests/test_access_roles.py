"""Roles, scoped assignments and what they permit (L2, L3, and Phase F)."""

from datetime import UTC, datetime, timedelta

import pytest
from org_support import (
    Sessions,
    assign,
    give,
    make_person,
    make_principal,
    make_role,
    make_tenant,
    platform_of,
    run,
    school_context,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import DatabaseError

from app.authz import repository, service
from app.authz.context import ScopeType
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.organizations import repository as organizations
from app.organizations import service as organization_service

pytestmark = pytest.mark.integration


def _rename(sessions, context, school, name="Renamed"):
    return run(
        sessions,
        organization_service.update_school,
        context,
        school.id,
        expected_row_version=run(sessions, organizations.get_school, context, school.id).row_version,
        display_name=name,
    )


def _revoke(sessions, context, assignment):
    return run(sessions, service.revoke_assignment, context, assignment_id=assignment.id)


# --- What a school-level and an organization-wide role permit ---


def test_a_principal_manages_their_own_school_only(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    mine, other = tenant.schools
    principal = make_principal(sessions, tenant, "principal", 0)
    assert _rename(sessions, principal.context, mine).display_name == "Renamed"
    with pytest.raises(NotFound):
        run(
            sessions,
            organization_service.update_school,
            principal.context,
            other.id,
            expected_row_version=1,
            display_name="Not yours",
        )
    assert run(sessions, organizations.get_school, tenant.context, other.id).row_version == 1


@pytest.mark.parametrize("change", [{"school_code": "NEW"}, {"status": "INACTIVE"}])
def test_school_identifiers_and_lifecycle_stay_with_the_organization(
    sessions: Sessions, change: dict
) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    with pytest.raises(AccessDenied):
        run(
            sessions,
            organization_service.update_school,
            principal.context,
            tenant.schools[0].id,
            expected_row_version=1,
            display_name="Also refused",
            **change,
        )
    stored = run(sessions, organizations.get_school, tenant.context, tenant.schools[0].id)
    assert stored.row_version == 1


def test_a_school_role_never_changes_organization_structure(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0, 1)  # every school
    attempts = [
        (organization_service.update_organization, {"expected_row_version": 1}),
        (
            organization_service.create_school,
            {"school_code": "S9", "legal_name": "x", "display_name": "x"},
        ),
        (organization_service.create_campus, {"name": "x"}),
        (service.add_member, {"login_email": "x@y.test"}),
        (service.create_role, {"role_code": "X", "display_name": "x", "permissions": []}),
    ]
    for function, arguments in attempts:
        with pytest.raises(AccessDenied):
            run(sessions, function, principal.context, **arguments)


def test_a_trustee_manages_the_whole_organization(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    trustee = make_person(sessions, tenant, "trustee")
    role = make_role(
        sessions,
        tenant,
        "TRUSTEE",
        ["school.view", "school.create", "school.manage", "school.administer"],
    )
    give(sessions, tenant.context, trustee, role)
    created = run(
        sessions,
        organization_service.create_school,
        trustee.context,
        school_code="S3",
        legal_name="x",
        display_name="x",
    )
    assert len(run(sessions, organizations.list_schools, trustee.context)) == 3
    assert _rename(sessions, trustee.context, created)
    with pytest.raises(AccessDenied):  # not part of this role
        run(sessions, organization_service.create_campus, trustee.context, name="x")


def test_permissions_not_role_names_decide(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    grand, humble = make_person(sessions, tenant, "grand"), make_person(sessions, tenant, "humble")
    give(
        sessions,
        tenant.context,
        grand,
        make_role(sessions, tenant, "SUPER-ADMIN-PRINCIPAL", ["school.view"]),
    )
    give(
        sessions,
        tenant.context,
        humble,
        make_role(sessions, tenant, "VISITOR", ["school.view", "school.manage"]),
    )
    with pytest.raises(AccessDenied):
        _rename(sessions, grand.context, tenant.schools[0])
    assert _rename(sessions, humble.context, tenant.schools[0])


def test_campus_use_is_an_organization_level_power(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    row_s0 = assign(sessions, tenant, 0, 0, "2026-04-01")
    row_s1 = assign(sessions, tenant, 1, 0, "2026-04-01")
    with pytest.raises(Conflict):  # organization-level reserved/shared powers cannot be school-scoped
        make_principal(
            sessions, tenant, "bad-shared", 0, permissions=["school.view", "campus.manage_shared"]
        )
    clerk = make_principal(
        sessions, tenant, "clerk", 0, permissions=["school.view", "campus_assignment.manage"]
    )
    # School-scoped Principal/clerk without campus_assignment.manage is denied.
    principal = make_principal(sessions, tenant, "principal", 0)
    with pytest.raises(AccessDenied):
        run(
            sessions,
            organization_service.cancel_assignment,
            principal.context,
            school_id=tenant.schools[0].id,
            assignment_id=row_s0.id,
        )
    # Authorized school-scoped clerk can cancel own school's assignment, but not sibling school's.
    with pytest.raises(AccessDenied):
        run(
            sessions,
            organization_service.cancel_assignment,
            clerk.context,
            school_id=tenant.schools[1].id,
            assignment_id=row_s1.id,
        )
    cancelled = run(
        sessions,
        organization_service.cancel_assignment,
        clerk.context,
        school_id=tenant.schools[0].id,
        assignment_id=row_s0.id,
    )
    assert cancelled.status == "CANCELLED"


# --- Assignments ---


def test_scope_is_always_explicit(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "VIEW", ["school.view"])
    for scope, school_id in [
        (ScopeType.SCHOOL, None),
        (ScopeType.TENANT, tenant.schools[0].id),
        ("TENANT", None),
    ]:
        with pytest.raises(InvalidInput):
            run(
                sessions,
                service.assign_role,
                tenant.context,
                membership_id=person.membership.id,
                role_id=role.id,
                scope=scope,
                school_id=school_id,
            )
    assert not [
        a
        for a in run(sessions, repository.list_role_assignments, tenant.context)
        if a.membership_id == person.membership.id
    ]


@pytest.mark.parametrize(
    "scope, school, error",
    [
        ("SCHOOL", "NULL", 4025),  # a school scope without a school
        ("TENANT", "own", 4025),  # a tenant scope naming one
        ("CLASS", "own", 4025),  # no other scopes in Release 1
        ("SCHOOL", "foreign", 1452),  # another organization's school
    ],
)
def test_database_rejects_an_invalid_scope(
    sessions: Sessions, migrator_engine: Engine, scope: str, school: str, error: int
) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    person = make_person(sessions, a, "p")
    role = make_role(sessions, a, "VIEW", ["school.view"])
    school_id = {"NULL": None, "own": a.schools[0].id, "foreign": b.schools[0].id}[school]
    with pytest.raises(DatabaseError) as raised, migrator_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO role_assignment (organization_id, membership_id, role_id,"
                " scope_type, school_id, starts_at, status, row_version)"
                " VALUES (:o, :m, :r, :scope, :s, UTC_TIMESTAMP(6), 'ACTIVE', 1)"
            ),
            {
                "o": a.organization.id,
                "m": person.membership.id,
                "r": role.id,
                "scope": scope,
                "s": school_id,
            },
        )
    assert raised.value.orig.args[0] == error


@pytest.mark.parametrize("foreign", ["membership", "role", "school"])
def test_another_organizations_records_cannot_be_combined(
    sessions: Sessions, foreign: str
) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    parts = {}
    for tenant in (a, b):
        parts[tenant.organization.id] = {
            "membership": make_person(sessions, tenant, "p").membership.id,
            "role": make_role(sessions, tenant, "VIEW", ["school.view"]).id,
            "school": tenant.schools[0].id,
        }
    chosen = dict(parts[a.organization.id])
    chosen[foreign] = parts[b.organization.id][foreign]
    with pytest.raises(NotFound):
        run(
            sessions,
            service.assign_role,
            a.context,
            membership_id=chosen["membership"],
            role_id=chosen["role"],
            scope=ScopeType.SCHOOL,
            school_id=chosen["school"],
        )


def test_a_role_with_organization_powers_cannot_be_held_at_a_school(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "BUILDER", ["school.view", "school.create"])
    with pytest.raises(Conflict):
        give(sessions, tenant.context, person, role, tenant.schools[0])


def test_withdrawal_applies_to_the_next_operation(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "VIEW", ["school.view"])
    held = give(sessions, tenant.context, person, role, tenant.schools[0])
    assert run(sessions, organizations.list_schools, person.context)
    assert _revoke(sessions, tenant.context, held).status == "REVOKED"
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_schools, person.context)
    with pytest.raises(Conflict):
        _revoke(sessions, tenant.context, held)
    give(sessions, tenant.context, person, role, tenant.schools[0])  # a new row
    history = run(sessions, repository.list_role_assignments, tenant.context)
    assert [a.status for a in history if a.membership_id == person.membership.id] == [
        "REVOKED",
        "ACTIVE",
    ]


def test_changing_or_disabling_a_role_applies_immediately(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "VIEW", ["school.view", "school.manage"])
    give(sessions, tenant.context, person, role, tenant.schools[0])
    assert _rename(sessions, person.context, tenant.schools[0])

    role = run(
        sessions,
        service.set_role_permissions,
        tenant.context,
        role_id=role.id,
        permissions=["school.view"],
        expected_row_version=role.row_version,
    )
    with pytest.raises(AccessDenied):
        _rename(sessions, person.context, tenant.schools[0], "Again")
    with pytest.raises(ConcurrentUpdate):  # an editor working from the old list
        run(
            sessions,
            service.set_role_permissions,
            tenant.context,
            role_id=role.id,
            permissions=[],
            expected_row_version=role.row_version - 1,
        )
    run(
        sessions,
        service.update_role,
        tenant.context,
        role_id=role.id,
        status="INACTIVE",
        expected_row_version=role.row_version,
    )
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_schools, person.context)


def _hours(count: int) -> datetime:
    return datetime.now(UTC) + timedelta(hours=count)


def test_an_assignment_works_only_inside_its_period(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "VIEW", ["school.view"])
    held = give(
        sessions, tenant.context, person, role, starts_at=_hours(1), ends_at=_hours(2)
    )
    with pytest.raises(AccessDenied):  # not yet
        run(sessions, organizations.list_schools, person.context)

    def move(start: int, end: int) -> None:
        with migrator_engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE role_assignment SET"
                    " starts_at = UTC_TIMESTAMP(6) + INTERVAL :start HOUR,"
                    " ends_at = UTC_TIMESTAMP(6) + INTERVAL :end HOUR WHERE id = :id"
                ),
                {"start": start, "end": end, "id": held.id},
            )

    move(-1, 1)
    assert run(sessions, organizations.list_schools, person.context)
    move(-2, -1)
    with pytest.raises(AccessDenied):  # over, with no cleanup job
        run(sessions, organizations.list_schools, person.context)
    give(sessions, tenant.context, person, role)  # the lapsed row does not block this


def test_dates_must_be_sensible(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "VIEW", ["school.view"])
    for dates in [
        {"ends_at": _hours(-1)},
        {"starts_at": _hours(2), "ends_at": _hours(1)},
        {"ends_at": datetime(2030, 1, 1)},  # no time zone
    ]:
        with pytest.raises(InvalidInput):
            give(sessions, tenant.context, person, role, **dates)


def test_an_open_duplicate_is_refused(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "VIEW", ["school.view"])
    for school in (None, tenant.schools[0]):
        give(sessions, tenant.context, person, role, school)
        with pytest.raises(Conflict):
            give(sessions, tenant.context, person, role, school)


# --- Lifecycle of the hierarchy (Foundation 2A behaviour, now role-based) ---


def test_an_inactive_school_can_be_viewed_but_not_changed_by_its_principal(
    sessions: Sessions,
) -> None:
    tenant = make_tenant(sessions, "A")
    school = tenant.schools[0]
    assign(sessions, tenant, 0, 0, "2026-04-01")
    principal = make_principal(sessions, tenant, "principal", 0)
    run(
        sessions,
        organization_service.update_school,
        tenant.context,
        school.id,
        expected_row_version=1,
        status="INACTIVE",
    )
    assert run(sessions, organizations.get_school, principal.context, school.id)
    assert run(sessions, organizations.list_campuses, principal.context)
    with pytest.raises(AccessDenied):
        _rename(sessions, principal.context, school)
    with pytest.raises(Conflict):  # and no new roles there
        give(
            sessions,
            tenant.context,
            make_person(sessions, tenant, "late"),
            make_role(sessions, tenant, "VIEW", ["school.view"]),
            school,
        )


def test_a_suspended_organization_stops_new_activity_but_allows_withdrawal(
    sessions: Sessions,
) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    run(
        sessions,
        organization_service.set_organization_status,
        platform_of(sessions),
        tenant.organization.id,
        "INACTIVE",
    )
    assert run(sessions, organizations.list_schools, tenant.context)
    for function, arguments in [
        (service.add_member, {"login_email": "x@y.test"}),
        (service.create_role, {"role_code": "X", "display_name": "x", "permissions": []}),
        (organization_service.create_campus, {"name": "x"}),
    ]:
        with pytest.raises(Conflict):
            run(sessions, function, tenant.context, **arguments)
    held = next(
        a
        for a in run(sessions, repository.list_role_assignments, tenant.context)
        if a.membership_id == principal.membership.id
    )
    assert _revoke(sessions, tenant.context, held).status == "REVOKED"


def test_narrowing_a_request_removes_organization_powers(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    narrowed = school_context(tenant.organization.id, tenant.admin.user_id, tenant.schools[0].id)
    assert _rename(sessions, narrowed, tenant.schools[0])
    with pytest.raises(AccessDenied):
        run(sessions, service.add_member, narrowed, login_email="x@y.test")


# --- Code normalization (proven against MariaDB) ---


@pytest.mark.parametrize(
    "duplicate",
    [
        "north  wing",  # run of spaces
        " North Wing\t",
        "NORTH WING",
        "Ｎｏｒｔｈ Ｗｉｎｇ",  # full width
        "North Wing",  # no-break space
        "Nórth Wíng",  # accents are ignored by the collation
    ],
)
def test_look_alike_codes_are_one_code(sessions: Sessions, duplicate: str) -> None:
    tenant = make_tenant(sessions, "A")

    def create(code: str):
        return run(
            sessions,
            organization_service.create_school,
            tenant.context,
            school_code=code,
            legal_name="x",
            display_name="x",
        )

    assert create("North Wing").school_code == "North Wing"
    with pytest.raises(Conflict):
        create(duplicate)


@pytest.mark.parametrize("code", ["N​W", "N\x00W", "N﻿W"])
def test_invisible_characters_are_refused(sessions: Sessions, code: str) -> None:
    tenant = make_tenant(sessions, "A")
    with pytest.raises(InvalidInput):
        make_role(sessions, tenant, code, [])


def test_distinct_scripts_and_codes_stay_distinct(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    for code in ("SCH-1", "SCH 1", "SCH1", "શાળા-૧", "શાળા-૨"):
        run(sessions, organization_service.create_campus, tenant.context, name="x", campus_code=code)
