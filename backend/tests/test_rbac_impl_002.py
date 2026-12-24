"""Focused integration tests for RBAC-IMPL-002 (RBAC-012..015, 021..024, migration 0045)."""

from __future__ import annotations

from datetime import date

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
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from app.academics.models import AcademicDepartment, AcademicYear
from app.authz import overrides as override_service
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.models import (
    Permission,
    Role,
    RolePermission,
    UserPermissionOverride,
)
from app.authz.permissions import CATALOGUE, SCHOOL_APPLICABLE
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, NotFound
from app.organizations.models import ACTIVE, Campus

pytestmark = pytest.mark.integration


def test_0045_catalogue_seed_and_app_readonly_privileges(sessions: Sessions, app_engine: Engine):
    """AC-012-01 / AC-013-01 / AC-023: migration 0045 seeds access_admin.manage on system roles only."""
    make_tenant(sessions, "Rbac045SeedCheck")
    with sessions() as s, s.begin():
        perm_codes = set(s.scalars(select(Permission.code)).all())
        assert len(perm_codes) == 130  # 0053 added account_recovery.manage
        assert "access_admin.manage" in perm_codes
        assert perm_codes == set(CATALOGUE)
        assert "access_admin.manage" not in SCHOOL_APPLICABLE

        grant_roles = list(
            s.scalars(
                select(Role.is_system_role)
                .join(RolePermission, RolePermission.role_id == Role.id)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .where(
                    Permission.code == "access_admin.manage",
                    RolePermission.grant_status == ACTIVE,
                )
            ).all()
        )
        assert len(grant_roles) >= 1 and all(grant_roles)

    for table in ("user_permission_override", "rbac_sod_rule"):
        with pytest.raises(OperationalError):
            with app_engine.begin() as conn:
                conn.execute(text(f"DELETE FROM {table} WHERE id = -1"))


def test_individual_allow_combines_without_modifying_shared_role(sessions: Sessions):
    """AC-012-01..06, AC-015-03: ALLOW adds to effective permissions without altering shared role."""
    tenant = make_tenant(sessions, "Rbac012Allow")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    role = make_role(sessions, tenant, "R_ALLOW_SHARED", ("school.view",))
    p1 = make_person(sessions, tenant, "allow_p1")
    p2 = make_person(sessions, tenant, "allow_p2")
    give(sessions, admin, p1, role, school=school_a)
    give(sessions, admin, p2, role, school=school_a)

    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, p1.user_id, school_a.id)).allows(
            "campus.view", school_a.id
        )

    ov = run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=p1.membership.id,
        permission_code="campus.view",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Temporary campus lookup duty",
    )
    assert ov["effect"] == "ALLOW"
    assert ov["status"] == ACTIVE
    assert ov["row_version"] == 1

    with sessions() as s, s.begin():
        assert resolve(s, school_context(org_id, p1.user_id, school_a.id)).allows(
            "campus.view", school_a.id
        )
        assert not resolve(s, school_context(org_id, p2.user_id, school_a.id)).allows(
            "campus.view", school_a.id
        )


def test_deny_precedence_school_isolation_and_revocation(sessions: Sessions):
    """AC-013-01..07, 11, 12; AC-015-03: DENY beats role & ALLOW; broader TENANT DENY beats SCHOOL ALLOW."""
    tenant = make_tenant(sessions, "Rbac013Deny")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    role = make_role(sessions, tenant, "R_DENY_BASE", ("school.view", "campus.view"))
    person = make_person(sessions, tenant, "deny_user")
    give(sessions, admin, person, role, school=school_a)
    give(sessions, admin, person, role, school=school_b)

    deny_a = run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="campus.view",
        effect="DENY",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Audit separation at School A",
    )
    with sessions() as s, s.begin():
        acc_a = resolve(s, school_context(org_id, person.user_id, school_a.id))
        acc_b = resolve(s, school_context(org_id, person.user_id, school_b.id))
        assert not acc_a.allows("campus.view", school_a.id)
        assert acc_a.allows("school.view", school_a.id)
        assert acc_b.allows("campus.view", school_b.id)

    # SCHOOL ALLOW on school_a cannot bypass active SCHOOL DENY.
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="campus.view",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Attempted bypass",
    )
    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, person.user_id, school_a.id)).allows(
            "campus.view", school_a.id
        )

    # TENANT-level DENY overrides SCHOOL-level ALLOW at school_b too.
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="campus.view",
        effect="DENY",
        scope_type="TENANT",
        reason="Org-wide hold on campus view",
    )
    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, person.user_id, school_b.id)).allows(
            "campus.view", school_b.id
        )

    with pytest.raises(ConcurrentUpdate):
        run(
            sessions,
            override_service.revoke_permission_override,
            admin,
            membership_id=person.membership.id,
            override_id=deny_a["id"],
            expected_row_version=99,
            reason="Bad version",
        )

    run(
        sessions,
        override_service.revoke_permission_override,
        admin,
        membership_id=person.membership.id,
        override_id=deny_a["id"],
        expected_row_version=deny_a["row_version"],
        reason="School A hold lifted",
    )
    with sessions() as s, s.begin():
        assert not resolve(s, school_context(org_id, person.user_id, school_a.id)).allows(
            "campus.view", school_a.id
        )


def test_resource_scoped_overrides_and_cross_school_rejection(sessions: Sessions):
    """AC-014-04..08, 11: CAMPUS/DEPARTMENT/ACADEMIC_YEAR scopes validated against DB ownership."""
    tenant = make_tenant(sessions, "Rbac014Scope")
    org_id = tenant.organization.id
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context

    campus_a_id = tenant.campuses[0].id
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        from app.organizations.models import SchoolCampusAssignment

        existing_link = s.scalar(
            select(SchoolCampusAssignment.id).where(
                SchoolCampusAssignment.organization_id == org_id,
                SchoolCampusAssignment.school_id == school_a.id,
                SchoolCampusAssignment.campus_id == campus_a_id,
                SchoolCampusAssignment.status == ACTIVE,
            )
        )
        if existing_link is None:
            s.add(
                SchoolCampusAssignment(
                    organization_id=org_id,
                    school_id=school_a.id,
                    campus_id=campus_a_id,
                    starts_on=date(2026, 1, 1),
                    status=ACTIVE,
                )
            )
        dept_a = AcademicDepartment(
            organization_id=org_id, school_id=school_a.id, department_code="SCI", name="Science", status=ACTIVE
        )
        dept_b = AcademicDepartment(
            organization_id=org_id, school_id=school_b.id, department_code="ART", name="Arts", status=ACTIVE
        )
        ay_a = AcademicYear(
            organization_id=org_id,
            school_id=school_a.id,
            year_code="AY26",
            name="2026-27",
            starts_on=date(2026, 6, 1),
            ends_on=date(2027, 4, 30),
            status=ACTIVE,
        )
        s.add_all([dept_a, dept_b, ay_a])
        s.flush()
        dept_a_id, dept_b_id, ay_a_id = dept_a.id, dept_b.id, ay_a.id

    role = make_role(sessions, tenant, "R_SCOPED_BASE", ("school.view",))
    person = make_person(sessions, tenant, "scoped_user")
    give(sessions, admin, person, role, school=school_a)

    with pytest.raises(NotFound):
        run(
            sessions,
            override_service.grant_permission_override,
            admin,
            membership_id=person.membership.id,
            permission_code="academic.view",
            effect="ALLOW",
            scope_type="DEPARTMENT",
            school_id=school_a.id,
            resource_id=dept_b_id,
            reason="Invalid cross-school dept",
        )

    with pytest.raises(Conflict):
        run(
            sessions,
            override_service.grant_permission_override,
            admin,
            membership_id=person.membership.id,
            permission_code="access_admin.manage",
            effect="ALLOW",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Invalid trust-only at school",
        )

    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="academic.view",
        effect="ALLOW",
        scope_type="DEPARTMENT",
        school_id=school_a.id,
        resource_id=dept_a_id,
        reason="Science department view",
    )
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="campus.view",
        effect="ALLOW",
        scope_type="CAMPUS",
        school_id=school_a.id,
        resource_id=campus_a_id,
        reason="Campus A1 view",
    )
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="academic.view",
        effect="ALLOW",
        scope_type="ACADEMIC_YEAR",
        school_id=school_a.id,
        resource_id=ay_a_id,
        reason="AY26 view",
    )
    with sessions() as s, s.begin():
        acc = resolve(s, school_context(org_id, person.user_id, school_a.id))
        assert not acc.allows("campus.view", school_a.id)
        assert acc.allows_resource("academic.view", school_a.id, "DEPARTMENT", dept_a_id)
        assert not acc.allows_resource("academic.view", school_a.id, "DEPARTMENT", dept_b_id)
        assert acc.allows_resource("campus.view", school_a.id, "CAMPUS", campus_a_id)
        assert acc.allows_resource("academic.view", school_a.id, "ACADEMIC_YEAR", ay_a_id)


def test_self_override_last_admin_deny_and_access_admin_guard(sessions: Sessions):
    """AC-013-09, 10; AC-023: self-override refused, last-admin DENY refused, access_admin.manage enforced."""
    tenant = make_tenant(sessions, "Rbac023Guard")
    org_id = tenant.organization.id
    school_a = tenant.schools[0]
    admin = tenant.admin.context
    admin_mid = tenant.admin.membership.id

    with pytest.raises(AccessDenied):
        run(
            sessions,
            override_service.grant_permission_override,
            admin,
            membership_id=admin_mid,
            permission_code="campus.view",
            effect="ALLOW",
            scope_type="TENANT",
            reason="Self grant attempt",
        )

    del_role = make_role(
        sessions,
        tenant,
        "R_DEL_MGR",
        ("school.view", "role.view", "role.manage", "role.assign", "campus.view"),
    )
    del_user = make_person(sessions, tenant, "del_mgr")
    give(sessions, admin, del_user, del_role, school=school_a)
    del_ctx = school_context(org_id, del_user.user_id, school_a.id)

    base_role = make_role(sessions, tenant, "R_ORDINARY", ("school.view",))
    target = make_person(sessions, tenant, "ordinary")
    give(sessions, admin, target, base_role, school=school_a)

    # Allowed ordinary grant
    run(
        sessions,
        override_service.grant_permission_override,
        del_ctx,
        membership_id=target.membership.id,
        permission_code="campus.view",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Ordinary grant by SchoolAccessMgr",
    )

    # Blocked: granting role.manage without access_admin.manage
    with pytest.raises(AccessDenied):
        run(
            sessions,
            override_service.grant_permission_override,
            del_ctx,
            membership_id=target.membership.id,
            permission_code="role.manage",
            effect="ALLOW",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Escalation attempt",
        )

    # Blocked: creating a custom role with role.manage without access_admin.manage
    with pytest.raises(AccessDenied):
        run(
            sessions,
            authz_service.create_role,
            del_ctx,
            role_code="R_ESCALATE",
            display_name="Escalated Role",
            permissions=["role.manage"],
        )

    # Another non-system Trust user with access_admin.manage cannot DENY recovery perm on sole TENANT_SUPER_ADMIN.
    other_super = make_person(sessions, tenant, "other_access_mgr")
    super_role = make_role(
        sessions,
        tenant,
        "R_ACCESS_MGR_T",
        ("role.view", "role.manage", "role.assign", "organization.view"),
    )
    sql(
        sessions,
        "INSERT INTO role_permission (organization_id, role_id, permission_id, grant_status, row_version, created_at, updated_at) "
        "SELECT :o, :r, id, 'ACTIVE', 1, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6) FROM permission WHERE code = 'access_admin.manage'",
        o=org_id,
        r=super_role.id,
    )
    give(sessions, admin, other_super, super_role)
    with pytest.raises(Conflict):
        run(
            sessions,
            override_service.grant_permission_override,
            tenant_context(org_id, other_super.user_id),
            membership_id=admin_mid,
            permission_code="role.manage",
            effect="DENY",
            scope_type="TENANT",
            reason="Would strip last super admin",
        )

    with sessions() as s, s.begin():
        rows = list(
            s.scalars(
                select(UserPermissionOverride).where(
                    UserPermissionOverride.organization_id == org_id,
                    UserPermissionOverride.membership_id == admin_mid,
                )
            ).all()
        )
        assert rows == []


def test_explain_effective_access_and_configurable_sod(sessions: Sessions):
    """AC-015-07..10; AC-024: explain matches resolve(); MANDATORY SoD blocks, ADVISORY warns."""
    tenant = make_tenant(sessions, "Rbac015Sod")
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    mandatory = run(
        sessions,
        override_service.create_sod_rule,
        admin,
        rule_code="SOD_CAMPUS_VIEW_MGR",
        display_name="View vs Manage Campus",
        description="Separation of campus view and management",
        permission_a_code="school.view",
        permission_b_code="campus.manage",
        severity="MANDATORY",
    )
    assert mandatory["severity"] == "MANDATORY"

    run(
        sessions,
        override_service.create_sod_rule,
        admin,
        rule_code="SOD_CAMPUS_ADVISORY",
        display_name="Advisory Campus",
        description="Advisory separation",
        permission_a_code="school.view",
        permission_b_code="campus.view",
        severity="ADVISORY",
    )

    role = make_role(sessions, tenant, "R_SOD_USER", ("school.view",))
    person = make_person(sessions, tenant, "sod_user")
    give(sessions, admin, person, role, school=school_a)

    with pytest.raises(Conflict):
        run(
            sessions,
            override_service.grant_permission_override,
            admin,
            membership_id=person.membership.id,
            permission_code="campus.manage",
            effect="ALLOW",
            scope_type="SCHOOL",
            school_id=school_a.id,
            reason="Blocked by MANDATORY SoD",
        )

    granted = run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="campus.view",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Allowed with ADVISORY warning",
    )
    assert any(w["rule_code"] == "SOD_CAMPUS_ADVISORY" for w in granted["advisory_sod_warnings"])

    with sessions() as s, s.begin():
        exp = override_service.explain_effective_access(
            s, admin, membership_id=person.membership.id, permission_code="campus.view", school_id=school_a.id
        )
        assert exp["decision"] == "ALLOW"
        assert exp["allowed"] is True
        assert len(exp["allow_overrides"]) == 1
        assert exp["deny_overrides"] == []
        assert exp["blocked_reasons"] == []

    retired = run(
        sessions,
        override_service.retire_sod_rule,
        admin,
        rule_id=mandatory["id"],
        expected_row_version=mandatory["row_version"],
    )
    assert retired["status"] == "RETIRED"
    run(
        sessions,
        override_service.grant_permission_override,
        admin,
        membership_id=person.membership.id,
        permission_code="campus.manage",
        effect="ALLOW",
        scope_type="SCHOOL",
        school_id=school_a.id,
        reason="Rule retired",
    )
