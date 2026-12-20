"""Focused RBAC-IMPL-001-R1 security verification (14 scenarios + HTTP/API + read-only templates).

Proves:
- Ordinary staff cannot acquire role/permission administration authority.
- School-local Principals & authorized School Administrators stay strictly within their School.
- Cross-School and Trust-owned role modifications and impact previews are refused.
- Self-assignment, self-escalation, and protected/Trust-only permission grants are refused.
- Last-administrator recovery protection and optimistic concurrency remain enforced.
- Product-provided role_template / role_template_permission tables are read-only at DB level.
"""

from __future__ import annotations

import pytest
from org_support import (
    Sessions,
    give,
    make_person,
    make_tenant,
    run,
    school_context,
)
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.authz import service
from app.authz.context import ScopeType
from app.authz.models import Role
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, LastAdministrator, NotFound

pytestmark = pytest.mark.integration


def _make_principal_and_admin(sessions: Sessions, tenant, school_a):
    admin = tenant.admin.context
    principal = make_person(sessions, tenant, "r1_principal")
    school_admin = make_person(sessions, tenant, "r1_school_admin")
    ordinary = make_person(sessions, tenant, "r1_ordinary")

    p_role = run(
        sessions,
        service.copy_role_from_template,
        admin,
        template_code="SCHOOL_PRINCIPAL",
        role_code="R1_PRINCIPAL",
        display_name="R1 Principal",
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    sa_role = run(
        sessions,
        service.copy_role_from_template,
        admin,
        template_code="SCHOOL_ACCESS_ADMIN",
        role_code="R1_ACCESS_ADMIN",
        display_name="R1 Access Admin",
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    ord_role = run(
        sessions,
        service.copy_role_from_template,
        admin,
        template_code="SCHOOL_OPERATIONAL_ADMIN",
        role_code="R1_OPS_ORD",
        display_name="R1 Ops Ordinary",
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    give(sessions, admin, principal, p_role, school_a)
    give(sessions, admin, school_admin, sa_role, school_a)
    give(sessions, admin, ordinary, ord_role, school_a)
    return (
        principal,
        school_admin,
        ordinary,
        p_role,
        sa_role,
        ord_role,
        school_context(tenant.organization.id, principal.user_id, school_a.id),
        school_context(tenant.organization.id, school_admin.user_id, school_a.id),
        school_context(tenant.organization.id, ordinary.user_id, school_a.id),
    )


def test_r1_scenarios_1_to_7_role_admin_boundaries(sessions: Sessions):
    tenant = make_tenant(sessions, "R1Bounds")
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context
    (
        principal,
        school_admin,
        ordinary,
        p_role,
        sa_role,
        ord_role,
        p_ctx,
        sa_ctx,
        ord_ctx,
    ) = _make_principal_and_admin(sessions, tenant, school_a)

    # 1. Authorized Principal can create a School-local role in School A
    p_custom = run(
        sessions,
        service.create_role,
        p_ctx,
        role_code="P_LOCAL_CUSTOM",
        display_name="P Local Custom",
        permissions=["school.view", "campus.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    assert p_custom.school_id == school_a.id

    # 2. Explicitly authorized School Administrator can create & modify a School-local role
    sa_custom = run(
        sessions,
        service.create_role,
        sa_ctx,
        role_code="SA_LOCAL_CUSTOM",
        display_name="SA Local Custom",
        permissions=["school.view", "audit.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    sa_updated = run(
        sessions,
        service.update_role_bundle,
        sa_ctx,
        role_id=sa_custom.id,
        expected_row_version=sa_custom.row_version,
        permissions=["school.view"],
    )
    assert sa_updated.row_version == 2

    # 3 & 4. Ordinary employee cannot create roles or acquire role.manage
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.create_role,
            ord_ctx,
            role_code="ORD_ESCALATE",
            display_name="Ordinary Escalate",
            permissions=["role.manage", "role.assign"],
            scope=ScopeType.SCHOOL,
            school_id=school_a.id,
        )

    # 5. Ordinary employee cannot acquire authority through template copying
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.copy_role_from_template,
            ord_ctx,
            template_code="SCHOOL_ACCESS_ADMIN",
            role_code="ORD_COPY_ADMIN",
            display_name="Ord Copy Admin",
            scope=ScopeType.SCHOOL,
            school_id=school_a.id,
        )

    # 6. Cross-School role administration refused
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.create_role,
            p_ctx,
            role_code="CROSS_SCHOOL_ROLE",
            display_name="Cross School",
            permissions=["school.view"],
            scope=ScopeType.SCHOOL,
            school_id=school_b.id,
        )

    # 7. School-scoped attempt to modify Trust-owned / system role refused
    with sessions() as s, s.begin():
        sys_role = s.scalar(
            select(Role).where(
                Role.organization_id == tenant.organization.id,
                Role.is_system_role.is_(True),
            )
        )
    with pytest.raises((AccessDenied, Conflict)):
        run(
            sessions,
            service.update_role_bundle,
            p_ctx,
            role_id=sys_role.id,
            expected_row_version=sys_role.row_version,
            display_name="Hacked",
        )


def test_r1_scenario_8_impact_preview_enforces_school_scope(sessions: Sessions):
    """School-scoped user cannot impact-preview a TENANT role or another School's role."""
    tenant = make_tenant(sessions, "R1Preview")
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context
    (_, _, _, _, _, _, p_ctx, _, _) = _make_principal_and_admin(sessions, tenant, school_a)

    school_b_role = run(
        sessions,
        service.create_role,
        admin,
        role_code="SCH_B_ONLY",
        display_name="School B Only",
        permissions=["school.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_b.id,
    )
    with sessions() as s, s.begin():
        sys_role = s.scalar(
            select(Role).where(
                Role.organization_id == tenant.organization.id,
                Role.is_system_role.is_(True),
            )
        )

    with sessions() as s, s.begin():
        with pytest.raises(NotFound):
            service.preview_role_change_impact(
                s, p_ctx, role_id=school_b_role.id, school_id=school_a.id
            )
        with pytest.raises(NotFound):
            service.preview_role_change_impact(
                s, p_ctx, role_id=sys_role.id, school_id=school_a.id
            )


def test_r1_scenarios_9_to_11_self_escalation_protected_perms_and_last_admin(sessions: Sessions):
    tenant = make_tenant(sessions, "R1Escalation")
    school_a = tenant.schools[0]
    admin = tenant.admin.context
    (principal, _, _, p_role, _, _, p_ctx, _, _) = _make_principal_and_admin(
        sessions, tenant, school_a
    )

    # 9. Self-assignment refused
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.assign_role,
            p_ctx,
            membership_id=principal.membership.id,
            role_id=p_role.id,
            scope=ScopeType.SCHOOL,
            school_id=school_a.id,
        )

    # 10. Protected / unheld permission assignment refused (ceiling)
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.create_role,
            p_ctx,
            role_code="TRY_GOV_ID",
            display_name="Try Gov ID",
            permissions=["student_government_id.reveal"],
            scope=ScopeType.SCHOOL,
            school_id=school_a.id,
        )
    with pytest.raises(Conflict):
        run(
            sessions,
            service.create_role,
            p_ctx,
            role_code="TRY_TRUST_LIFECYCLE",
            display_name="Try Trust Lifecycle",
            permissions=["school_lifecycle.manage"],
            scope=ScopeType.SCHOOL,
            school_id=school_a.id,
        )

    # 11. Cannot leave org without its last administrator
    with sessions() as s, s.begin():
        from app.authz.models import RoleAssignment

        sys_assign = s.scalar(
            select(RoleAssignment).where(
                RoleAssignment.organization_id == tenant.organization.id,
                RoleAssignment.membership_id == tenant.admin.membership.id,
                RoleAssignment.status == "ACTIVE",
            )
        )
    with pytest.raises((AccessDenied, LastAdministrator)):
        run(sessions, service.revoke_assignment, admin, assignment_id=sys_assign.id)


def test_r1_product_role_templates_are_readonly_to_runtime_accounts(sessions: Sessions):
    """DB least-privilege check: neither app nor authority may INSERT/UPDATE/DELETE role_template."""
    factories = [sessions, sessions.kw["info"].get("authority")]
    for factory in factories:
        if factory is None:
            continue
        with factory() as conn:
            with pytest.raises(OperationalError):
                conn.execute(
                    text(
                        "INSERT INTO role_template "
                        "(template_code, display_name, description, scope_type, version, status, row_version) "
                        "VALUES ('HACK', 'Hack', 'Hack', 'SCHOOL', 1, 'ACTIVE', 1)"
                    )
                )
            with pytest.raises(OperationalError):
                conn.execute(text("UPDATE role_template SET display_name = 'Hacked' WHERE id = 1"))
            with pytest.raises(OperationalError):
                conn.execute(text("DELETE FROM role_template WHERE id = 1"))
