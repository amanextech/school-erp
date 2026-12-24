"""Focused integration tests for RBAC-IMPL-001 (RBAC-004 through RBAC-011, migration 0044).

Covers product-provided role templates, fine-grained permission splits
(membership.remove_school, school_lifecycle.manage), update_role_bundle optimistic
concurrency fix, role copying with provenance, read-only impact preview, and
multiple role assignments.
"""

from __future__ import annotations

import pytest
from org_support import (
    Sessions,
    give,
    make_person,
    make_role,
    make_tenant,
    run,
    school_context,
)
from sqlalchemy import select

from app.authz import service
from app.authz.access import resolve
from app.authz.context import ScopeType
from app.authz.models import Permission, Role, RoleTemplate, RoleTemplatePermission
from app.authz.permissions import CATALOGUE, DEFAULT_PRINCIPAL_PERMISSIONS, SCHOOL_APPLICABLE
from app.authz.templates import DEFAULT_ROLE_TEMPLATES, TEMPLATES_BY_CODE
from app.errors import AccessDenied, ConcurrentUpdate, Conflict
from app.organizations import service as organization_service
from tests.test_residual_002_governance_documents import _client, _ws

pytestmark = pytest.mark.integration


def test_0044_templates_seeded_and_valid(sessions: Sessions):
    with sessions() as s, s.begin():
        rows = list(s.scalars(select(RoleTemplate).order_by(RoleTemplate.template_code)))
        assert len(rows) == len(DEFAULT_ROLE_TEMPLATES) == 8
        assert {r.template_code for r in rows} == set(TEMPLATES_BY_CODE)
        for row in rows:
            assert row.is_product_template is True
            assert row.status == "ACTIVE"
            assert row.version == (2 if row.template_code == "SCHOOL_PRINCIPAL" else 1)
            perm_codes = set(
                s.scalars(
                    select(Permission.code)
                    .join(
                        RoleTemplatePermission,
                        RoleTemplatePermission.permission_id == Permission.id,
                    )
                    .where(RoleTemplatePermission.template_id == row.id)
                ).all()
            )
            spec = TEMPLATES_BY_CODE[row.template_code]
            assert perm_codes == spec.permissions
            assert perm_codes <= set(CATALOGUE)
            if row.scope_type == "SCHOOL":
                assert perm_codes <= SCHOOL_APPLICABLE


def test_principal_template_matches_approved_deferred_decisions():
    perms = TEMPLATES_BY_CODE["SCHOOL_PRINCIPAL"].permissions
    assert perms == DEFAULT_PRINCIPAL_PERMISSIONS
    assert len(perms) == 98
    assert "academic_capacity.approve" in perms
    assert "role.manage" in perms
    assert "role.assign" in perms
    assert "school.administer" in perms
    assert "membership.remove_school" in perms
    assert "student_sensitive.view" in perms
    # SCH-014 (Product Owner, 24 December 2026): own-School approval rules.
    assert "approval_policy.manage" in perms
    assert "student_government_id.reveal" not in perms
    assert "student_privacy.approve" not in perms
    assert "membership.manage" not in perms
    assert "school_lifecycle.manage" not in perms
    # Four permissions explicitly excluded from default Principal template in RBAC-IMPL-001-R2
    assert "student_sensitive.manage" not in perms
    assert "student_consent.configure" not in perms
    assert "student_retention.approve" not in perms
    assert "student_exchange.use" not in perms
    # All four remain available in global catalogue
    for code in (
        "student_sensitive.manage",
        "student_consent.configure",
        "student_retention.approve",
        "student_exchange.use",
    ):
        assert code in CATALOGUE


def test_update_role_bundle_advances_row_version_on_permission_only_edit(sessions: Sessions):
    """AC-008-08 / AC-008-09: permission-only edits bump row_version; no-ops do not."""
    tenant = make_tenant(sessions, "Rbac008")
    school_a = tenant.schools[0]
    admin = tenant.admin.context
    created = run(
        sessions,
        service.create_role,
        admin,
        role_code="CUSTOM_OPS",
        display_name="Custom Ops",
        description="Initial desc",
        permissions=["school.view", "campus.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    assert created.row_version == 1
    assert created.description == "Initial desc"

    # Genuine no-op: same permissions, no metadata change -> row_version MUST NOT advance
    noop = run(
        sessions,
        service.update_role_bundle,
        admin,
        role_id=created.id,
        expected_row_version=1,
        permissions=["school.view", "campus.view"],
    )
    assert noop.row_version == 1

    # Permission-only edit -> row_version MUST advance from 1 to 2
    updated = run(
        sessions,
        service.update_role_bundle,
        admin,
        role_id=created.id,
        expected_row_version=1,
        permissions=["school.view", "campus.view", "branding.view"],
    )
    assert updated.row_version == 2

    # Stale concurrent update with version 1 MUST be rejected
    with pytest.raises(ConcurrentUpdate):
        run(
            sessions,
            service.update_role_bundle,
            admin,
            role_id=created.id,
            expected_row_version=1,
            permissions=["school.view"],
        )


def test_copy_from_template_and_existing_role_with_provenance(sessions: Sessions):
    """AC-009-01..08: independent copy with provenance; cross-scope & system copy refused."""
    tenant = make_tenant(sessions, "Rbac009")
    school_a = tenant.schools[0]
    admin = tenant.admin.context

    with sessions() as s, s.begin():
        templates = service.list_role_templates(s, admin, school_id=school_a.id)
        assert all(t["scope_type"] == "SCHOOL" for t in templates)
        principal_tmpl = service.get_role_template(
            s, admin, "SCHOOL_PRINCIPAL", school_id=school_a.id
        )
        assert principal_tmpl["template_code"] == "SCHOOL_PRINCIPAL"

    copied = run(
        sessions,
        service.copy_role_from_template,
        admin,
        template_code="SCHOOL_PRINCIPAL",
        role_code="SCH_A_PRINCIPAL",
        display_name="School A Principal",
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    assert copied.template_code == "SCHOOL_PRINCIPAL"
    assert copied.source_template_version == 2
    assert copied.source_role_id is None
    assert copied.scope_type == "SCHOOL"
    assert copied.school_id == school_a.id

    cloned = run(
        sessions,
        service.copy_existing_role,
        admin,
        source_role_id=copied.id,
        role_code="SCH_A_DEPUTY",
        display_name="School A Deputy",
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    assert cloned.source_role_id == copied.id
    assert cloned.template_code == "SCHOOL_PRINCIPAL"

    with pytest.raises(Conflict):
        run(
            sessions,
            service.copy_role_from_template,
            admin,
            template_code="TRUST_COMPLIANCE_GOVERNANCE",
            role_code="BAD_SCHOOL_TRUST",
            display_name="Bad Role",
            scope=ScopeType.SCHOOL,
            school_id=school_a.id,
        )

    with sessions() as s, s.begin():
        sys_role = s.scalar(
            select(Role).where(
                Role.organization_id == tenant.organization.id,
                Role.is_system_role.is_(True),
            )
        )
    with pytest.raises(Conflict):
        run(
            sessions,
            service.copy_existing_role,
            admin,
            source_role_id=sys_role.id,
            role_code="FAKE_SYS",
            display_name="Fake Sys",
            scope=ScopeType.TENANT,
        )


def test_role_impact_preview_is_read_only(sessions: Sessions):
    """AC-010-06: impact preview reports added/removed/assignments/issues without writes."""
    tenant = make_tenant(sessions, "Rbac010")
    school_a = tenant.schools[0]
    admin = tenant.admin.context
    staff = make_person(sessions, tenant, "staff010")
    role = run(
        sessions,
        service.create_role,
        admin,
        role_code="SHARED_ROLE",
        display_name="Shared Role",
        permissions=["school.view", "campus.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    give(sessions, admin, staff, role, school_a)

    with sessions() as s, s.begin():
        preview = service.preview_role_change_impact(
            s,
            admin,
            role_id=role.id,
            proposed_permissions=["school.view", "branding.view"],
            school_id=school_a.id,
        )
    assert preview["added_permissions"] == ["branding.view"]
    assert preview["removed_permissions"] == ["campus.view"]
    assert preview["affected_assignment_count"] == 1
    assert preview["affected_school_ids"] == [school_a.id]
    assert preview["can_apply"] is True


def test_split_permissions_school_staff_removal_and_school_lifecycle_isolation(sessions: Sessions):
    """RBAC-007: membership.remove_school works without Trust-wide membership.manage;
    school_lifecycle.manage blocks School-scoped Principal from deactivating own School."""
    tenant = make_tenant(sessions, "Rbac007")
    school_a, school_b = tenant.schools[0], tenant.schools[1]
    admin = tenant.admin.context
    principal = make_person(sessions, tenant, "principal007")
    staff = make_person(sessions, tenant, "staff007")

    principal_role = run(
        sessions,
        service.copy_role_from_template,
        admin,
        template_code="SCHOOL_PRINCIPAL",
        role_code="PRINCIPAL_A",
        display_name="Principal A",
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    staff_role = run(
        sessions,
        service.create_role,
        admin,
        role_code="VIEWER_A",
        display_name="Viewer A",
        permissions=["school.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    give(sessions, admin, principal, principal_role, school_a)
    give(sessions, admin, staff, staff_role, school_a)

    p_ctx = school_context(tenant.organization.id, principal.user_id, school_a.id)

    removed = run(
        sessions,
        service.remove_school_staff,
        p_ctx,
        school_id=school_a.id,
        membership_id=staff.membership.id,
    )
    assert len(removed) == 1

    with pytest.raises(AccessDenied):
        run(
            sessions,
            organization_service.transition_school_lifecycle,
            p_ctx,
            school_a.id,
            target_status="INACTIVE",
            reason="Unauthorized self-deactivation attempt",
            expected_row_version=school_a.row_version,
        )

    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.copy_role_from_template,
            p_ctx,
            template_code="SCHOOL_OPERATIONAL_ADMIN",
            role_code="OPS_B",
            display_name="Ops B",
            scope=ScopeType.SCHOOL,
            school_id=school_b.id,
        )


def test_multiple_role_assignments_overlap_and_partial_revocation(sessions: Sessions):
    """AC-011-01..05: overlapping permissions survive revoking one role."""
    tenant = make_tenant(sessions, "Rbac011")
    school_a = tenant.schools[0]
    admin = tenant.admin.context
    person = make_person(sessions, tenant, "multi011")
    r1 = run(
        sessions,
        service.create_role,
        admin,
        role_code="MULTI_1",
        display_name="Multi 1",
        permissions=["school.view", "campus.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    r2 = run(
        sessions,
        service.create_role,
        admin,
        role_code="MULTI_2",
        display_name="Multi 2",
        permissions=["school.view", "branding.view"],
        scope=ScopeType.SCHOOL,
        school_id=school_a.id,
    )
    a1 = give(sessions, admin, person, r1, school_a)
    give(sessions, admin, person, r2, school_a)

    run(sessions, service.revoke_assignment, admin, assignment_id=a1.id)
    u_ctx = school_context(tenant.organization.id, person.user_id, school_a.id)
    with sessions() as s, s.begin():
        acc = resolve(s, u_ctx)
    assert acc.allows("school.view", school_a.id) is True
    assert acc.allows("branding.view", school_a.id) is True
    assert acc.allows("campus.view", school_a.id) is False


# --- RBAC-RESUME-001 F-2: a successful create or copy returns the saved role ---


def _role_count(sessions: Sessions, organization_id: int) -> int:
    with sessions() as s, s.begin():
        return len(s.scalars(select(Role.id).where(Role.organization_id == organization_id)).all())


@pytest.mark.parametrize("scope", ["SCHOOL", "TENANT"])
def test_role_create_and_copy_answer_a_manager_without_role_view(sessions: Sessions, scope: str):
    tenant = make_tenant(sessions, f"F2{scope}")
    org_id, school = tenant.organization.id, tenant.schools[0]
    at = school if scope == "SCHOOL" else None
    manager = make_person(sessions, tenant, "f2manager")
    managing = make_role(sessions, tenant, "F2MANAGER", ("role.manage", "school.view"))
    give(sessions, tenant.admin.context, manager, managing, school=at)
    source = make_role(sessions, tenant, "F2SOURCE", ("school.view",))
    client = _client(sessions, manager.user_id, "f2-manager")
    headers = _ws(client, org_id, None if at is None else at.id)
    url = f"/api/v1/organizations/{org_id}"
    target = {"scope_type": scope, "school_id": None if at is None else at.id}

    requests = {
        "F2_CREATED": (f"{url}/roles", {"permissions": ["school.view"]}),
        "F2_FROM_TEMPLATE": (f"{url}/role-templates/SCHOOL_PRINCIPAL/copy", {"permissions": ["school.view"]}),
        "F2_COPIED": (f"{url}/roles/{source.id}/copy", {}),
    }
    for code, (address, extra) in requests.items():
        body = {"role_code": code, "display_name": code, **target, **extra}
        answer = client.post(address, headers=headers, json=body)
        assert answer.status_code == 201, (code, answer.text)
        saved = answer.json()
        assert (saved["role_code"], saved["permissions"], saved["school_id"], saved["row_version"]) == (
            code, ["school.view"], target["school_id"], 1,
        )

    # Listing and inspecting still need role.view, including for the role just made.
    query = {} if at is None else {"school_id": at.id}
    assert client.get(f"{url}/roles", headers=headers, params=query).status_code == 403
    assert client.get(f"{url}/roles/{saved['id']}", headers=headers, params=query).status_code == 403


def test_role_create_and_copy_refusals_save_nothing(sessions: Sessions):
    tenant = make_tenant(sessions, "F2No")
    org_id = tenant.organization.id
    mine, other = tenant.schools
    manager = make_person(sessions, tenant, "f2nmanager")
    managing = make_role(sessions, tenant, "F2NMANAGER", ("role.manage", "school.view"))
    give(sessions, tenant.admin.context, manager, managing, school=mine)
    viewer = make_person(sessions, tenant, "f2nviewer")
    viewing = make_role(sessions, tenant, "F2NVIEWER", ("role.view", "school.view"))
    give(sessions, tenant.admin.context, viewer, viewing, school=mine)
    small = make_role(sessions, tenant, "F2NSMALL", ("school.view",))
    wide = make_role(sessions, tenant, "F2NWIDE", ("campus.manage",))
    url = f"/api/v1/organizations/{org_id}"

    def attempts(school_id: int, permission: str, source_id: int) -> dict[str, dict]:
        scope = {"display_name": "No", "scope_type": "SCHOOL", "school_id": school_id}
        return {
            f"{url}/roles": {**scope, "role_code": "F2N_A", "permissions": [permission]},
            f"{url}/role-templates/SCHOOL_PRINCIPAL/copy": {**scope, "role_code": "F2N_B", "permissions": [permission]},
            f"{url}/roles/{source_id}/copy": {**scope, "role_code": "F2N_C"},
        }

    before = _role_count(sessions, org_id)
    cases = (
        (viewer, attempts(mine.id, "school.view", small.id)),  # no role.manage
        (manager, attempts(mine.id, "campus.manage", wide.id)),  # above the manager's own authority
        (manager, attempts(other.id, "school.view", small.id)),  # another School
    )
    for index, (person, requests) in enumerate(cases):
        client = _client(sessions, person.user_id, f"f2n-{index}")
        headers = _ws(client, org_id, mine.id)
        for address, body in requests.items():
            answer = client.post(address, headers=headers, json=body)
            assert answer.status_code in (403, 404), (index, address, answer.status_code, answer.text)
    assert _role_count(sessions, org_id) == before
