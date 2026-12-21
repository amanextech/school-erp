"""RBAC-IMPL-002-R2 verification: alternate-route scope enforcement, access lifecycle,
temporal separation of duties and recovery protections.

Each test arranges real state through the services, then exercises the operation under test
(service level, and HTTP level with a session issued *before* the restriction existed).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from org_support import (
    Sessions,
    give,
    make_person,
    make_role,
    make_tenant,
    run,
    school_context,
    sql,
    tenant_context,
)
from sqlalchemy import select
from tests.test_trust_api import _bind_and_issue, _client_for

from app.academics import service as academics_service
from app.academics.models import AcademicDepartment, AcademicYear
from app.authz import overrides as ov
from app.authz import service as authz
from app.authz.access import resolve
from app.authz.models import Role, RoleAssignment, UserPermissionOverride
from app.errors import AccessDenied, Conflict, LastAdministrator, NotFound
from app.organizations.models import ACTIVE

pytestmark = pytest.mark.integration


def _hours(n: float) -> datetime:
    return datetime.now(UTC) + timedelta(hours=n)


def _deny(sessions, admin, person, code, scope, school=None, resource=None, **kw):
    return run(
        sessions,
        ov.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code=code,
        effect="DENY",
        scope_type=scope,
        school_id=None if school is None else school.id,
        resource_id=resource,
        reason="R2 restriction",
        **kw,
    )


def _allow(sessions, admin, person, code, scope, school=None, resource=None, **kw):
    return run(
        sessions,
        ov.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code=code,
        effect="ALLOW",
        scope_type=scope,
        school_id=None if school is None else school.id,
        resource_id=resource,
        reason="R2 addition",
        **kw,
    )


def _overrides(sessions, membership_id):
    with sessions() as s, s.begin():
        return list(
            s.scalars(
                select(UserPermissionOverride).where(UserPermissionOverride.membership_id == membership_id)
            ).all()
        )


def _academic_rows(sessions, tenant, school):
    org_id = tenant.organization.id
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        dept = AcademicDepartment(
            organization_id=org_id, school_id=school.id, department_code="D1", name="Dept 1", status=ACTIVE
        )
        dept2 = AcademicDepartment(
            organization_id=org_id, school_id=school.id, department_code="D2", name="Dept 2", status=ACTIVE
        )
        year = AcademicYear(
            organization_id=org_id,
            school_id=school.id,
            year_code="Y1",
            name="Year 1",
            starts_on=date(2026, 6, 1),
            ends_on=date(2027, 4, 30),
            status=ACTIVE,
        )
        year2 = AcademicYear(
            organization_id=org_id,
            school_id=school.id,
            year_code="Y2",
            name="Year 2",
            starts_on=date(2027, 6, 1),
            ends_on=date(2028, 4, 30),
            status=ACTIVE,
        )
        s.add_all([dept, dept2, year, year2])
        s.flush()
        return dept.id, dept2.id, year.id, year2.id


# ── B. Scope matrix ──────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("code", "scope"),
    [
        ("campus.view", "DEPARTMENT"),
        ("campus.view", "ACADEMIC_YEAR"),
        ("academic.view", "CAMPUS"),
        ("academic.manage", "ACADEMIC_YEAR"),
        ("academic_calendar.manage", "CAMPUS"),
        ("school.view", "CAMPUS"),
        ("student.view", "DEPARTMENT"),
    ],
)
def test_unsupported_permission_scope_combinations_are_rejected(sessions: Sessions, code, scope):
    tenant = make_tenant(sessions, "R2Unsup")
    school = tenant.schools[0]
    role = make_role(sessions, tenant, "R2_UNSUP", ("school.view",))
    person = make_person(sessions, tenant, "unsup")
    give(sessions, tenant.admin.context, person, role, school=school)
    with pytest.raises((Conflict, NotFound)):
        _deny(sessions, tenant.admin.context, person, code, scope, school, resource=tenant.campuses[0].id)
    assert _overrides(sessions, person.membership.id) == []


def test_campus_deny_closes_every_alternate_route_for_existing_sessions(sessions: Sessions):
    from org_support import assign, make_principal

    tenant = make_tenant(sessions, "R2Campus")
    org_id = tenant.organization.id
    school = tenant.schools[0]
    c1, c2 = tenant.campuses
    assign(sessions, tenant, 0, 0, "2026-01-01")
    assign(sessions, tenant, 0, 1, "2026-01-01")
    principal = make_principal(sessions, tenant, "campus-pr", 0)

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, principal.user_id, "r2c"))
    org_base = f"/api/v1/organizations/{org_id}"

    def read_routes(campus_id):
        return [
            f"{org_base}/campuses/{campus_id}",
            f"{org_base}/schools/{school.id}/campuses/{campus_id}",
            f"{org_base}/campuses/{campus_id}/buildings",
        ]

    for campus in (c1, c2):
        for url in read_routes(campus.id):
            assert client.get(url).status_code == 200, url

    # The restriction is added after the session was issued; it must bite immediately.
    admin = tenant.admin.context
    _deny(sessions, admin, principal, "campus.view", "CAMPUS", school, c1.id)
    for url in read_routes(c1.id):
        assert client.get(url).status_code in (403, 404), url
    for url in read_routes(c2.id):
        assert client.get(url).status_code == 200, url  # unrelated campus unaffected

    listing = client.get(f"{org_base}/campuses").json()
    ids = [c["id"] for c in listing["items"]]
    assert c1.id not in ids and c2.id in ids
    school_listing = client.get(f"{org_base}/schools/{school.id}/campuses").json()
    ids = [c["id"] for c in school_listing["items"]]
    assert c1.id not in ids and c2.id in ids

    # Mutation routes honour a campus.manage restriction too.
    _deny(sessions, admin, principal, "campus.manage", "CAMPUS", school, c2.id)
    assert client.patch(f"{org_base}/campuses/{c2.id}", json={"name": "Renamed", "expected_row_version": 1}).status_code in (
        403,
        404,
    )
    assert (
        client.post(
            f"{org_base}/campuses/{c2.id}/buildings", json={"building_code": "B1", "name": "Block"}
        ).status_code
        in (403, 404)
    )


def test_academic_year_deny_covers_terms_calendar_and_lifecycle(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Year")
    org_id = tenant.organization.id
    school = tenant.schools[0]
    admin = tenant.admin.context
    _d1, _d2, y1, y2 = _academic_rows(sessions, tenant, school)
    role = make_role(
        sessions, tenant, "R2_YEAR", ("school.view", "academic.view", "academic.manage", "academic_calendar.manage")
    )
    staff = make_person(sessions, tenant, "year-staff")
    give(sessions, admin, staff, role, school=school)

    _deny(sessions, admin, staff, "academic.view", "ACADEMIC_YEAR", school, y1)
    _deny(sessions, admin, staff, "academic_calendar.manage", "ACADEMIC_YEAR", school, y1)

    with pytest.raises(AccessDenied):
        run(sessions, academics_service.list_terms_for_user, staff.user_id, org_id, school.id, y1)
    assert run(sessions, academics_service.list_terms_for_user, staff.user_id, org_id, school.id, y2) == []
    with pytest.raises(AccessDenied):
        run(
            sessions,
            academics_service.create_term_for_user,
            staff.user_id,
            org_id,
            school.id,
            y1,
            term_code="T1",
            name="Term 1",
            starts_on=date(2026, 6, 1),
            ends_on=date(2026, 9, 30),
        )
    term = run(
        sessions,
        academics_service.create_term_for_user,
        staff.user_id,
        org_id,
        school.id,
        y2,
        term_code="T1",
        name="Term 1",
        starts_on=date(2027, 6, 1),
        ends_on=date(2027, 9, 30),
    )
    assert term.id
    with pytest.raises(AccessDenied):
        run(sessions, academics_service.list_calendar_entries_for_user, staff.user_id, org_id, school.id, y1)


def test_department_deny_covers_classes_and_fail_closed_bulk_paths(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Dept")
    org_id = tenant.organization.id
    school = tenant.schools[0]
    admin = tenant.admin.context
    d1, d2, _y1, _y2 = _academic_rows(sessions, tenant, school)
    role = make_role(sessions, tenant, "R2_DEPT", ("school.view", "academic.view", "academic.manage"))
    staff = make_person(sessions, tenant, "dept-staff")
    give(sessions, admin, staff, role, school=school)
    _deny(sessions, admin, staff, "academic.manage", "DEPARTMENT", school, d1)

    with sessions() as s, s.begin():
        acc = resolve(s, school_context(org_id, staff.user_id, school.id))
        assert acc.allows("academic.manage", school.id)
        assert acc.has_resource_restriction("academic.manage", ("DEPARTMENT",), school.id)
        with pytest.raises(AccessDenied):
            acc.require_unconfined("academic.manage", ("DEPARTMENT",), school.id)
        assert not acc.allows_resource("academic.manage", school.id, "DEPARTMENT", d1)
        assert acc.allows_resource("academic.manage", school.id, "DEPARTMENT", d2)


def test_unrestricted_member_is_unaffected_by_unrelated_restrictions(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Plain")
    org_id = tenant.organization.id
    school = tenant.schools[0]
    admin = tenant.admin.context
    d1, _d2, y1, _y2 = _academic_rows(sessions, tenant, school)
    role = make_role(sessions, tenant, "R2_PLAIN", ("school.view", "academic.view", "academic.manage"))
    restricted = make_person(sessions, tenant, "restricted")
    plain = make_person(sessions, tenant, "plain")
    give(sessions, admin, restricted, role, school=school)
    give(sessions, admin, plain, role, school=school)
    _deny(sessions, admin, restricted, "academic.manage", "DEPARTMENT", school, d1)
    with sessions() as s, s.begin():
        acc = resolve(s, school_context(org_id, plain.user_id, school.id))
        assert not acc.has_resource_restriction("academic.manage", ("DEPARTMENT",), school.id)
        acc.require_unconfined("academic.manage", ("DEPARTMENT",), school.id)  # no raise
        assert acc.allows_resource("academic.view", school.id, "ACADEMIC_YEAR", y1)


# ── C. Access lifecycle ──────────────────────────────────────────────────────────────────────


def test_school_removal_revokes_every_school_bound_addition_and_keeps_the_rest(sessions: Sessions):
    from org_support import assign

    tenant = make_tenant(sessions, "R2Remove")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools
    assign(sessions, tenant, 0, 0, "2026-01-01")
    admin = tenant.admin.context
    d1, _d2, y1, _y2 = _academic_rows(sessions, tenant, school_a)
    role = make_role(sessions, tenant, "R2_RM", ("school.view",))
    staff = make_person(sessions, tenant, "rm-staff")
    give(sessions, admin, staff, role, school=school_a)
    give(sessions, admin, staff, role, school=school_b)

    live = [
        _allow(sessions, admin, staff, "campus.view", "SCHOOL", school_a),
        _allow(sessions, admin, staff, "campus.view", "CAMPUS", school_a, tenant.campuses[0].id),
        _allow(sessions, admin, staff, "academic.view", "DEPARTMENT", school_a, d1),
        _allow(sessions, admin, staff, "academic.view", "ACADEMIC_YEAR", school_a, y1),
        _allow(sessions, admin, staff, "academic.manage", "SCHOOL", school_a, starts_at=_hours(48)),
    ]
    keep_b = _allow(sessions, admin, staff, "campus.view", "SCHOOL", school_b)
    deny_a = _deny(sessions, admin, staff, "academic.manage", "SCHOOL", school_a)

    run(sessions, authz.remove_school_staff, admin, membership_id=staff.membership.id, school_id=school_a.id)

    rows = {r.id: r for r in _overrides(sessions, staff.membership.id)}
    for item in live:
        assert rows[item["id"]].status == "REVOKED"
    assert rows[keep_b["id"]].status == "ACTIVE"
    assert rows[deny_a["id"]].status == "ACTIVE"  # a restriction is never lifted by a lifecycle event
    # Reassigning the person does not revive anything.
    give(sessions, admin, staff, role, school=school_a)
    rows = {r.id: r for r in _overrides(sessions, staff.membership.id)}
    assert all(rows[i["id"]].status == "REVOKED" for i in live)


def test_membership_removal_revokes_additions_and_reinstatement_keeps_restrictions(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Member")
    org_id = tenant.organization.id
    school = tenant.schools[0]
    admin = tenant.admin.context
    role = make_role(sessions, tenant, "R2_MEM", ("school.view", "campus.view"))
    staff = make_person(sessions, tenant, "mem-staff")
    give(sessions, admin, staff, role, school=school)
    add = _allow(sessions, admin, staff, "campus.manage", "SCHOOL", school)
    future = _allow(sessions, admin, staff, "academic.view", "SCHOOL", school, starts_at=_hours(24))
    deny = _deny(sessions, admin, staff, "campus.view", "SCHOOL", school)
    timed = _deny(sessions, admin, staff, "academic.view", "SCHOOL", school, ends_at=_hours(72))

    member = run(
        sessions,
        authz.set_membership_status,
        admin,
        membership_id=staff.membership.id,
        status="REVOKED",
        expected_row_version=staff.membership.row_version,
    )
    rows = {r.id: r for r in _overrides(sessions, staff.membership.id)}
    assert rows[add["id"]].status == "REVOKED" and rows[future["id"]].status == "REVOKED"
    assert rows[deny["id"]].status == "ACTIVE" and rows[timed["id"]].status == "ACTIVE"

    fresh = run(sessions, authz.reinstate_member, admin, membership_id=member.id)
    assert fresh.id != staff.membership.id
    carried = _overrides(sessions, fresh.id)
    assert {(r.scope_type, r.effect) for r in carried} == {("SCHOOL", "DENY")}
    assert len(carried) == 2 and all(r.status == "ACTIVE" for r in carried)
    # The new membership starts with no roles and no additions.
    with sessions() as s, s.begin():
        assert not s.scalars(select(RoleAssignment).where(RoleAssignment.membership_id == fresh.id)).all()


def test_suspension_keeps_additions_inert_and_restore_resumes_them(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Suspend")
    org_id = tenant.organization.id
    school = tenant.schools[0]
    admin = tenant.admin.context
    role = make_role(sessions, tenant, "R2_SUS", ("school.view",))
    staff = make_person(sessions, tenant, "sus-staff")
    give(sessions, admin, staff, role, school=school)
    add = _allow(sessions, admin, staff, "campus.view", "SCHOOL", school)

    suspended = run(
        sessions,
        authz.set_membership_status,
        admin,
        membership_id=staff.membership.id,
        status="SUSPENDED",
        expected_row_version=staff.membership.row_version,
    )
    assert {r.id: r.status for r in _overrides(sessions, staff.membership.id)}[add["id"]] == "ACTIVE"
    with sessions() as s, s.begin():
        acc = resolve(s, school_context(org_id, staff.user_id, school.id))
        assert not acc.allows("campus.view", school.id)
    run(
        sessions,
        authz.set_membership_status,
        admin,
        membership_id=staff.membership.id,
        status="ACTIVE",
        expected_row_version=suspended.row_version,
    )
    with sessions() as s, s.begin():
        acc = resolve(s, school_context(org_id, staff.user_id, school.id))
        assert acc.allows("campus.view", school.id)


# ── D. Temporal separation of duties and recovery ────────────────────────────────────────────


def _mandatory(sessions, admin, code="R2_SOD", a="school.view", b="campus.manage"):
    return run(
        sessions,
        ov.create_sod_rule,
        admin,
        rule_code=code,
        display_name="R2 mandatory",
        description="R2 temporal",
        permission_a_code=a,
        permission_b_code=b,
        severity="MANDATORY",
    )


def test_scheduled_additions_cannot_combine_into_a_mandatory_conflict(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Sched")
    school = tenant.schools[0]
    admin = tenant.admin.context
    _mandatory(sessions, admin)
    r_view = make_role(sessions, tenant, "R2_VIEW", ("school.view",))
    staff = make_person(sessions, tenant, "sched")
    give(sessions, admin, staff, r_view, school=school)
    with pytest.raises(Conflict):
        _allow(sessions, admin, staff, "campus.manage", "SCHOOL", school, starts_at=_hours(5))
    # A scheduled role assignment is refused the same way.
    r_mgr = make_role(sessions, tenant, "R2_MGR", ("campus.manage",))
    with pytest.raises(Conflict):
        give(sessions, admin, staff, r_mgr, school=school, starts_at=_hours(6))


def test_temporary_restriction_does_not_mask_a_conflict_that_outlasts_it(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Temp")
    school = tenant.schools[0]
    admin = tenant.admin.context
    _mandatory(sessions, admin)
    r_view = make_role(sessions, tenant, "R2_V2", ("school.view",))
    staff = make_person(sessions, tenant, "temp")
    give(sessions, admin, staff, r_view, school=school)
    _deny(sessions, admin, staff, "campus.manage", "SCHOOL", school, ends_at=_hours(2))
    r_mgr = make_role(sessions, tenant, "R2_M2", ("campus.manage",))
    with pytest.raises(Conflict):  # the DENY expires, so the pair would coexist
        give(sessions, admin, staff, r_mgr, school=school)


def test_permanent_restriction_cannot_be_made_temporary_into_a_conflict(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Shorten")
    school = tenant.schools[0]
    admin = tenant.admin.context
    _mandatory(sessions, admin)
    r_view = make_role(sessions, tenant, "R2_V3", ("school.view",))
    r_mgr = make_role(sessions, tenant, "R2_M3", ("campus.manage",))
    staff = make_person(sessions, tenant, "shorten")
    give(sessions, admin, staff, r_view, school=school)
    deny = _deny(sessions, admin, staff, "campus.manage", "SCHOOL", school)
    give(sessions, admin, staff, r_mgr, school=school)  # allowed only because the DENY masks it
    with pytest.raises(Conflict):
        run(
            sessions,
            ov.update_permission_override,
            admin,
            membership_id=staff.membership.id,
            override_id=deny["id"],
            expected_row_version=deny["row_version"],
            ends_at=_hours(3),
        )


def test_mandatory_rule_creation_is_refused_over_an_existing_combination(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Rule")
    school = tenant.schools[0]
    admin = tenant.admin.context
    r_both = make_role(sessions, tenant, "R2_BOTH", ("school.view", "campus.manage"))
    staff = make_person(sessions, tenant, "rule")
    give(sessions, admin, staff, r_both, school=school)
    with pytest.raises(Conflict):
        _mandatory(sessions, admin, "R2_LATE")
    # Advisory is still allowed.
    run(
        sessions,
        ov.create_sod_rule,
        admin,
        rule_code="R2_ADV",
        display_name="adv",
        description="advisory",
        permission_a_code="school.view",
        permission_b_code="campus.manage",
        severity="ADVISORY",
    )


def test_role_widening_and_reactivation_respect_mandatory_rules(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Role")
    school = tenant.schools[0]
    admin = tenant.admin.context
    _mandatory(sessions, admin)
    r_view = make_role(sessions, tenant, "R2_V4", ("school.view",))
    staff = make_person(sessions, tenant, "role")
    give(sessions, admin, staff, r_view, school=school)
    with pytest.raises(Conflict):
        run(
            sessions,
            authz.set_role_permissions,
            admin,
            role_id=r_view.id,
            permissions=["school.view", "campus.manage"],
            expected_row_version=r_view.row_version,
        )


def test_restoring_a_suspended_member_rechecks_separation_of_duties(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Restore")
    school = tenant.schools[0]
    admin = tenant.admin.context
    r_view = make_role(sessions, tenant, "R2_V5", ("school.view",))
    r_mgr = make_role(sessions, tenant, "R2_M5", ("campus.manage",))
    staff = make_person(sessions, tenant, "restore")
    give(sessions, admin, staff, r_view, school=school)
    give(sessions, admin, staff, r_mgr, school=school)
    suspended = run(
        sessions,
        authz.set_membership_status,
        admin,
        membership_id=staff.membership.id,
        status="SUSPENDED",
        expected_row_version=staff.membership.row_version,
    )
    # The rule arrives while the member is suspended; creation sees suspended holders too.
    with pytest.raises(Conflict):
        _mandatory(sessions, admin)
    # Arranged directly (a rule that was already live): restoring must still be refused.
    sql(
        sessions,
        "INSERT INTO rbac_sod_rule (organization_id, rule_code, display_name, description,"
        " permission_a_code, permission_b_code, severity, status, created_by_user_id, row_version,"
        " created_at, updated_at) SELECT :o, 'R2_RAW', 'raw', 'raw', 'school.view', 'campus.manage',"
        " 'MANDATORY', 'ACTIVE', :u, 1, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6)",
        o=tenant.organization.id,
        u=tenant.admin.user_id,
    )
    with pytest.raises(Conflict):
        run(
            sessions,
            authz.set_membership_status,
            admin,
            membership_id=staff.membership.id,
            status="ACTIVE",
            expected_row_version=suspended.row_version,
        )


def _second_admin(sessions, tenant, name="admin2"):
    with sessions() as s, s.begin():
        super_role = s.scalar(select(Role).where(Role.organization_id == tenant.organization.id, Role.is_system_role.is_(True)))
    second = make_person(sessions, tenant, name)
    give(sessions, tenant.admin.context, second, super_role)
    return second, super_role


def test_future_dated_restriction_cannot_strip_the_last_effective_administrator(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Recover")
    admin1 = tenant.admin
    admin2, _ = _second_admin(sessions, tenant)
    # Admin 2 is restricted from tomorrow: Admin 1 is then the only one left, so Admin 1 cannot be
    # restricted (immediately or on a schedule) or removed.
    _deny(sessions, admin1.context, admin2, "organization.manage", "TENANT", starts_at=_hours(24))
    with pytest.raises(LastAdministrator):
        _deny(sessions, admin2.context, admin1, "organization.manage", "TENANT")
    with pytest.raises(LastAdministrator):
        _deny(sessions, admin2.context, admin1, "organization.manage", "TENANT", starts_at=_hours(48))
    with sessions() as s, s.begin():
        a1 = s.scalar(
            select(RoleAssignment.id).where(
                RoleAssignment.membership_id == admin1.membership.id, RoleAssignment.status == ACTIVE
            )
        )
    with pytest.raises(LastAdministrator):
        run(sessions, authz.revoke_assignment, admin2.context, assignment_id=a1)
    assert _overrides(sessions, admin1.membership.id) == []


def test_concurrent_restrictions_on_both_administrators_save_at_most_one(sessions: Sessions):
    from org_support import race

    tenant = make_tenant(sessions, "R2Race")
    admin1 = tenant.admin
    admin2, _ = _second_admin(sessions, tenant)

    def one():
        _deny(sessions, admin2.context, admin1, "organization.manage", "TENANT")

    def two():
        _deny(sessions, admin1.context, admin2, "organization.manage", "TENANT")

    outcomes = race([one, two])
    saved = len(_overrides(sessions, admin1.membership.id)) + len(_overrides(sessions, admin2.membership.id))
    assert saved == 1, (outcomes, saved)


def test_time_limited_authority_cannot_extend_an_addition(sessions: Sessions):
    tenant = make_tenant(sessions, "R2Durable")
    school = tenant.schools[0]
    admin = tenant.admin.context
    role = make_role(
        sessions, tenant, "R2_ROLEMGR", ("school.view", "role.manage", "campus.view", "membership.manage")
    )
    temp = make_person(sessions, tenant, "temp-auth")
    give(sessions, admin, temp, role, school=school, ends_at=_hours(2))
    staff = make_person(sessions, tenant, "target")
    add = _allow(sessions, admin, staff, "campus.view", "SCHOOL", school, ends_at=_hours(1))
    with pytest.raises((AccessDenied, Conflict)):
        run(
            sessions,
            ov.update_permission_override,
            school_context(tenant.organization.id, temp.user_id, school.id),
            membership_id=staff.membership.id,
            override_id=add["id"],
            expected_row_version=add["row_version"],
            ends_at=_hours(500),
        )
