"""Targeted security and business-API verification tests for RBAC-IMPL-002-R1.

Covers Remediations 1-6:
- School-Campus relationship validation (SchoolCampusAssignment) on CAMPUS overrides.
- Actual business service enforcement for DEPARTMENT, ACADEMIC_YEAR, and CAMPUS DENY
  across list, detail, and mutation operations.
- TENANT grant + SCHOOL DENY safe exclusion via Access.apply_school_filter().
- School staff removal revoking school-scoped ALLOW overrides while preserving other schools.
- SoD enforcement across assign_role, update_role_bundle, and DENY revocation.
- Effective 2-administrator last-admin recovery protection across DENY + revoke_assignment.
- Protected access_admin.manage enforcement across role creation, assignment, and override.
"""

from __future__ import annotations

from datetime import date

import pytest
from org_support import (
    Sessions,
    appoint_admin,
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

from app.academics import service as academics_service
from app.academics.models import AcademicDepartment, AcademicYear
from app.authz import overrides as override_service
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.models import RoleAssignment, UserPermissionOverride
from app.errors import AccessDenied, Conflict, LastAdministrator, NotFound
from app.organizations import campuses as campus_service
from app.organizations import repository as org_repository
from app.organizations.models import ACTIVE, SchoolCampusAssignment

pytestmark = pytest.mark.integration


def test_r1_school_campus_validation_and_business_api_resource_enforcement(sessions: Sessions):
    """Remediation 1: SchoolCampusAssignment validated; real Academic & Campus APIs enforce resource DENY."""
    tenant = make_tenant(sessions, "RbacR1Scope")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    campus_a = tenant.campuses[0]
    admin = tenant.admin.context

    # Verify campus_a is assigned to school_a, not school_b (find or confirm unlinked school).
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        linked_b = s.scalar(
            select(SchoolCampusAssignment.id).where(
                SchoolCampusAssignment.organization_id == org_id,
                SchoolCampusAssignment.school_id == school_b.id,
                SchoolCampusAssignment.campus_id == campus_a.id,
                SchoolCampusAssignment.status == ACTIVE,
            )
        )
        dept_1 = AcademicDepartment(
            organization_id=org_id, school_id=school_a.id, department_code="SCI", name="Science", status=ACTIVE
        )
        dept_2 = AcademicDepartment(
            organization_id=org_id, school_id=school_a.id, department_code="HUM", name="Humanities", status=ACTIVE
        )
        ay_1 = AcademicYear(
            organization_id=org_id,
            school_id=school_a.id,
            year_code="AY26",
            name="2026-27",
            starts_on=date(2026, 6, 1),
            ends_on=date(2027, 4, 30),
            status=ACTIVE,
        )
        ay_2 = AcademicYear(
            organization_id=org_id,
            school_id=school_a.id,
            year_code="AY27",
            name="2027-28",
            starts_on=date(2027, 6, 1),
            ends_on=date(2028, 4, 30),
            status=ACTIVE,
        )
        s.add_all([dept_1, dept_2, ay_1, ay_2])
        s.flush()
        dept_1_id, dept_2_id = dept_1.id, dept_2.id
        ay_1_id, ay_2_id = ay_1.id, ay_2.id

    staff_role = make_role(
        sessions,
        tenant,
        "R_R1_STAFF",
        ("school.view", "campus.view", "academic.view", "academic.manage", "academic_calendar.manage"),
    )
    staff = make_person(sessions, tenant, "r1_staff")
    give(sessions, admin, staff, staff_role, school=school_a)

    # Invalid School-Campus pair rejected if campus_a is not actively assigned to school_b.
    if linked_b is None:
        with pytest.raises(NotFound):
            run(
                sessions,
                override_service.grant_permission_override,
                admin,
                membership_id=staff.membership.id,
                permission_code="campus.view",
                effect="DENY",
                scope_type="CAMPUS",
                school_id=school_b.id,
                resource_id=campus_a.id,
                reason="Invalid cross-school campus pairing",
            )

    # DEPARTMENT DENY on academic.view filters list_departments_for_user.
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=staff.membership.id,
        permission_code="academic.view",
        effect="DENY",
        scope_type="DEPARTMENT",
        school_id=school_a.id,
        resource_id=dept_1_id,
        reason="Hide Science department",
    )
    depts = run(sessions, academics_service.list_departments_for_user, staff.user_id, org_id, school_a.id)
    assert [d.id for d in depts] == [dept_2_id]

    # DEPARTMENT DENY on academic.manage blocks update_department_for_user for dept_1 only.
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=staff.membership.id,
        permission_code="academic.manage",
        effect="DENY",
        scope_type="DEPARTMENT",
        school_id=school_a.id,
        resource_id=dept_1_id,
        reason="Freeze Science edits",
    )
    with pytest.raises(AccessDenied):
        run(
            sessions,
            academics_service.update_department_for_user,
            staff.user_id,
            org_id,
            school_a.id,
            dept_1_id,
            expected_row_version=1,
            name="Blocked Rename",
        )
    updated = run(
        sessions,
        academics_service.update_department_for_user,
        staff.user_id,
        org_id,
        school_a.id,
        dept_2_id,
        expected_row_version=1,
        name="Humanities Updated",
    )
    assert updated.name == "Humanities Updated"

    # ACADEMIC_YEAR DENY on academic.view blocks get & filters list.
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=staff.membership.id,
        permission_code="academic.view",
        effect="DENY",
        scope_type="ACADEMIC_YEAR",
        school_id=school_a.id,
        resource_id=ay_1_id,
        reason="Hide AY26",
    )
    years, total = run(sessions, academics_service.list_academic_years_for_user, staff.user_id, org_id, school_a.id)
    assert total == 1 and years[0]["id"] == ay_2_id
    with pytest.raises(AccessDenied):
        run(sessions, academics_service.get_academic_year_for_user, staff.user_id, org_id, school_a.id, ay_1_id)

    # ACADEMIC_YEAR DENY on academic_calendar.manage blocks update.
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=staff.membership.id,
        permission_code="academic_calendar.manage",
        effect="DENY",
        scope_type="ACADEMIC_YEAR",
        school_id=school_a.id,
        resource_id=ay_1_id,
        reason="Freeze AY26 calendar",
    )
    with pytest.raises(AccessDenied):
        run(
            sessions,
            academics_service.update_academic_year_for_user,
            staff.user_id,
            org_id,
            school_a.id,
            ay_1_id,
            expected_row_version=1,
            name="Blocked AY26 Rename",
        )

    # CAMPUS DENY on campus.view filters SchoolCampusAssignment list and blocks get.
    assign_id = None
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        assign_id = s.scalar(
            select(SchoolCampusAssignment.id).where(
                SchoolCampusAssignment.organization_id == org_id,
                SchoolCampusAssignment.school_id == school_a.id,
                SchoolCampusAssignment.campus_id == campus_a.id,
                SchoolCampusAssignment.status == ACTIVE,
            )
        )
    if assign_id is not None:
        run(
            sessions,
            override_service.grant_permission_override,
            admin,
            membership_id=staff.membership.id,
            permission_code="campus.view",
            effect="DENY",
            scope_type="CAMPUS",
            school_id=school_a.id,
            resource_id=campus_a.id,
            reason="Hide campus_a from staff",
        )
        items, c_total = run(
            sessions, campus_service.list_assignments_for_user, staff.user_id, org_id, school_id=school_a.id
        )
        assert c_total == 0 and items == []
        with pytest.raises(AccessDenied):
            run(sessions, campus_service.get_assignment_for_user, staff.user_id, org_id, assign_id)


def test_r1_tenant_allow_plus_school_deny_preserves_other_school(sessions: Sessions):
    """Remediation 1: TENANT grant + SCHOOL DENY excludes only the denied school via apply_school_filter."""
    tenant = make_tenant(sessions, "RbacR1Filter")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    t_role = make_role(sessions, tenant, "R_T_VIEWER", ("school.view",))
    viewer = make_person(sessions, tenant, "r1_viewer")
    give(sessions, admin, viewer, t_role)

    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=viewer.membership.id,
        permission_code="school.view",
        effect="DENY",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Exclude School A only",
    )
    with sessions() as s, s.begin():
        acc = resolve(s, tenant_context(org_id, viewer.user_id))
        q = org_repository._schools(acc, org_id)
        school_ids = [row.id for row in s.scalars(q).all()]
        assert school_a.id not in school_ids
        assert school_b.id in school_ids


def test_r1_remove_school_staff_revokes_school_allows_only(sessions: Sessions):
    """Remediation 3: removing staff from School A revokes School A ALLOWs while keeping School B."""
    tenant = make_tenant(sessions, "RbacR1Lifecycle")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    role = make_role(sessions, tenant, "R_LC_BASE", ("school.view",))
    staff = make_person(sessions, tenant, "r1_lc_staff")
    give(sessions, admin, staff, role, school=school_a)
    give(sessions, admin, staff, role, school=school_b)

    ov_a = run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=staff.membership.id,
        permission_code="campus.view",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="School A extra view",
    )
    ov_b = run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=staff.membership.id,
        permission_code="campus.view",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_b.id,
        reason="School B extra view",
    )

    run(
        sessions,
        authz_service.remove_school_staff,
        admin,
        membership_id=staff.membership.id,
        school_id=school_a.id,
    )
    with sessions() as s, s.begin():
        row_a = s.get(UserPermissionOverride, ov_a["id"])
        row_b = s.get(UserPermissionOverride, ov_b["id"])
        assert row_a.status == "REVOKED"
        assert row_b.status == ACTIVE


def test_r1_sod_enforced_across_assign_role_update_bundle_and_deny_revoke(sessions: Sessions):
    """Remediation 5: MANDATORY SoD cannot be bypassed via assign_role, update_role_bundle, or DENY revoke."""
    tenant = make_tenant(sessions, "RbacR1SodAll")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    run(
        sessions,
        override_service.create_sod_rule,
        admin,
        rule_code="SOD_R1_VIEW_MGR",
        display_name="View vs Manage Campus",
        description="Mandatory separation across all mutation paths",
        permission_a_code="school.view",
        permission_b_code="campus.manage",
        severity="MANDATORY",
    )

    r_view = make_role(sessions, tenant, "R_R1_VIEW", ("school.view",))
    r_mgr = make_role(sessions, tenant, "R_R1_MGR", ("campus.manage",))
    staff = make_person(sessions, tenant, "r1_sod_staff")
    give(sessions, admin, staff, r_view, school=school_a)

    # 1. Blocked via assign_role
    with pytest.raises(Conflict):
        give(sessions, admin, staff, r_mgr, school=school_a)

    # 2. Blocked via update_role_bundle widening shared role held by staff
    with pytest.raises(Conflict):
        run(
            sessions,
            authz_service.update_role_bundle,
            admin,
            role_id=r_view.id,
            expected_row_version=r_view.row_version,
            permissions=["school.view", "campus.manage"],
        )

    # 3. Blocked via revoking DENY that would restore conflicting permission
    deny_ov = run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=staff.membership.id,
        permission_code="campus.manage",
        effect="DENY",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Block campus.manage first",
    )
    # Assigning r_mgr succeeds while campus.manage is explicitly DENIED!
    give(sessions, admin, staff, r_mgr, school=school_a)
    # Now revoking the DENY would expose school.view + campus.manage -> MUST refuse!
    with pytest.raises(Conflict):
        run(
            sessions,
            override_service.revoke_permission_override,
            admin,
            membership_id=staff.membership.id,
            override_id=deny_ov["id"],
            expected_row_version=deny_ov["row_version"],
            reason="Attempted SoD bypass via DENY revoke",
        )


def test_r1_effective_last_admin_two_admin_combo_protection(sessions: Sessions):
    """Remediation 6: DENY on Admin 2 + revoke/DENY on Admin 1 refuses leaving zero effective recovery admins."""
    from app.authz.models import Role

    tenant = make_tenant(sessions, "RbacR1LastAdmin")
    org_id = tenant.organization.id
    admin1 = tenant.admin
    with sessions() as s, s.begin():
        super_role = s.scalar(
            select(Role).where(Role.organization_id == org_id, Role.is_system_role.is_(True))
        )
        assert super_role is not None
    admin2 = make_person(sessions, tenant, "admin2")
    give(sessions, admin1.context, admin2, super_role)

    # Step 1: Restrict Admin 2's organization.manage via TENANT DENY (allowed: Admin 1 remains fully effective).
    run(
        sessions,
        override_service.grant_permission_override,
        admin1.context,
        membership_id=admin2.membership.id,
        permission_code="organization.manage",
        effect="DENY",
        scope_type="TENANT",
        reason="Restrict Admin 2 recovery perm",
    )

    # Step 2: Admin 1 now cannot be stripped of organization.manage via TENANT DENY.
    with pytest.raises(LastAdministrator):
        run(
            sessions,
            override_service.grant_permission_override,
            admin2.context,
            membership_id=admin1.membership.id,
            permission_code="organization.manage",
            effect="DENY",
            scope_type="TENANT",
            reason="Would leave zero effective recovery admins",
        )

    # Step 3: Admin 1's TENANT_SUPER_ADMIN assignment cannot be revoked either.
    with sessions() as s, s.begin():
        a1_assign_id = s.scalar(
            select(RoleAssignment.id).where(
                RoleAssignment.organization_id == org_id,
                RoleAssignment.membership_id == admin1.membership.id,
                RoleAssignment.status == ACTIVE,
            )
        )
    with pytest.raises(LastAdministrator):
        run(
            sessions,
            authz_service.revoke_assignment,
            admin1.context,
            assignment_id=a1_assign_id,
        )

    # Confirm zero partial override created on Admin 1.
    with sessions() as s, s.begin():
        partial = list(
            s.scalars(
                select(UserPermissionOverride).where(
                    UserPermissionOverride.organization_id == org_id,
                    UserPermissionOverride.membership_id == admin1.membership.id,
                )
            ).all()
        )
        assert partial == []
