"""Trust role, permission, and role-assignment administration services (TRUST-007).

Reuses the existing authz engine (create_role, update_role, set_role_permissions,
assign_role, revoke_assignment) and shared tenant-boundary guards.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.approvals.models import ApprovalPolicyRule
from app.audit.denials import record_refusal
from app.authz import service as authz_service
from app.authz.access import not_suspended, resolve
from app.authz.clock import assignment_in_force, assignment_state, current_marks
from app.authz.overrides import SUPPORTED_RESOURCE_PERMISSIONS
from app.authz.context import ScopeType
from app.authz.models import (
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.authz.permissions import CATALOGUE, SCHOOL_APPLICABLE, describe_permission
from app.db.transaction import authority_operation
from app.entitlements.catalogue import module_for_permission
from app.errors import AccessDenied, InvalidInput, NotFound
from app.organizations._guards import require_active_tenant_user
from app.organizations.models import ACTIVE

_UNSET: Any = object()


def _require_tenant_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    action_code: str,
    correlation_id: str | None = None,
):
    return require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code=action_code,
        platform_message="Platform operators cannot administer tenant roles or permissions.",
        correlation_id=correlation_id,
    )


def _role_payload(
    role: Role,
    permissions: list[str],
    active_assignment_count: int | None = None,
) -> dict[str, Any]:
    return {
        "id": role.id,
        "organization_id": role.organization_id,
        "role_code": role.role_code,
        "display_name": role.display_name,
        "description": role.description,
        "is_system_role": role.is_system_role,
        "scope_type": role.scope_type,
        "school_id": role.school_id,
        "status": role.status,
        "template_code": role.template_code,
        "source_template_version": role.source_template_version,
        "source_role_id": role.source_role_id,
        "active_assignment_count": active_assignment_count,
        "permissions": sorted(permissions),
        "created_at": role.created_at,
        "updated_at": role.updated_at,
        "row_version": role.row_version,
    }


def _saved_role(session: Session, organization_id: int, role_id: int) -> dict[str, Any]:
    """The role a change has just committed, for the caller who was authorized to make it.

    No second authorization: it could refuse (create and copy need role.manage, inspection
    needs role.view) after the change was saved. Only for the role the caller just wrote;
    reading a role otherwise goes through get_role_for_user.
    """
    with session.begin():
        role = session.scalar(
            select(Role)
            .where(Role.organization_id == organization_id, Role.id == role_id)
            .execution_options(populate_existing=True)
        )
        codes = list(
            session.scalars(
                select(Permission.code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.organization_id == organization_id,
                    RolePermission.role_id == role_id,
                    RolePermission.grant_status == ACTIVE,
                )
            )
        )
        return _role_payload(role, codes)


def _active_assignment_counts(
    session: Session, access, organization_id: int, school_id: int | None
) -> dict[int, int]:
    """Assignments granting something now, per role, in one query and within the caller's scope.

    In force by the authorization clock and held by a working member, as the impact preview
    counts "effective" assignments of an active role.
    """
    query = (
        select(RoleAssignment.role_id, func.count(RoleAssignment.id))
        .join(OrganizationMembership, OrganizationMembership.id == RoleAssignment.membership_id)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            RoleAssignment.organization_id == organization_id,
            RoleAssignment.status == ACTIVE,
            *assignment_in_force(current_marks(session)),
            OrganizationMembership.membership_status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
        .group_by(RoleAssignment.role_id)
    )
    if school_id is not None:
        query = query.where(RoleAssignment.school_id == school_id)
    else:
        denied = access.denied_school_ids("role.view")
        if denied:
            query = query.where(
                or_(RoleAssignment.school_id.is_(None), RoleAssignment.school_id.not_in(denied))
            )
    return dict(session.execute(query).all())


def list_permissions_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    """List supported assignable product permissions for an authorized viewer."""
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="permission.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = (
            access.allows("role.view", school_id)
            if school_id is not None
            else access.allows("role.view")
        )
        rows = (
            list(session.scalars(select(Permission).order_by(Permission.code)))
            if allowed
            else []
        )
        governed = frozenset(
            session.scalars(
                select(ApprovalPolicyRule.approve_permission).where(
                    ApprovalPolicyRule.organization_id == organization_id,
                    ApprovalPolicyRule.status == ACTIVE,
                    *(
                        []
                        if school_id is None
                        else [
                            or_(
                                ApprovalPolicyRule.scope_type == ScopeType.TENANT.value,
                                ApprovalPolicyRule.school_id == school_id,
                            )
                        ]
                    ),
                )
            )
        )
    if not allowed:
        record_refusal(session, ctx, "permission.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if school_id is not None:
        rows = [p for p in rows if CATALOGUE.get(p.code, ("", False))[1]]
    return [
        {
            "resource_scopes": sorted(
                scope for scope, codes in SUPPORTED_RESOURCE_PERMISSIONS.items() if p.code in codes
            ),
            "id": p.id,
            "code": p.code,
            "resource": p.resource,
            "action": p.action,
            "description": p.description,
            "module_code": module_for_permission(p.code),
            **describe_permission(p.code, governed),
            "school_applicable": CATALOGUE.get(p.code, ("", False))[1],
        }
        for p in rows
    ]


def _school_role(
    role: Role, permissions: list[str], school_id: int, *, manage: bool = False
) -> bool:
    """``manage``: the viewer holds role.manage at the School, so its own inactive roles
    are shown too. Visibility only; an inactive role is never assignable or effective."""
    return (
        not role.is_system_role
        and (
            role.status == ACTIVE
            or (manage and role.scope_type == ScopeType.SCHOOL.value and role.school_id == school_id)
        )
        and set(permissions) <= SCHOOL_APPLICABLE
        and (role.scope_type == ScopeType.TENANT.value or role.school_id == school_id)
    )


def list_roles_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """List roles in the organization (filtered to school-applicable roles when school_id is set)."""
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="role.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = (
            access.allows("role.view", school_id)
            if school_id is not None
            else access.allows("role.view")
        )
        manage = school_id is not None and access.allows("role.manage", school_id)
        if allowed:
            roles = list(
                session.scalars(
                    select(Role)
                    .where(Role.organization_id == organization_id)
                    .order_by(Role.role_code)
                )
            )
            perm_rows = session.execute(
                select(RolePermission.role_id, Permission.code)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .where(
                    RolePermission.organization_id == organization_id,
                    RolePermission.grant_status == ACTIVE,
                )
            ).all()
            counts = _active_assignment_counts(session, access, organization_id, school_id)
    if not allowed:
        record_refusal(session, ctx, "role.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    by_role: dict[int, list[str]] = {}
    for role_id, code in perm_rows:
        by_role.setdefault(role_id, []).append(code)
    if school_id is not None:
        roles = [
            r
            for r in roles
            if _school_role(r, by_role.get(r.id, []), school_id, manage=manage)
        ]
    total = len(roles)
    page = roles[offset : offset + limit]
    return [_role_payload(r, by_role.get(r.id, []), counts.get(r.id, 0)) for r in page], total


def get_role_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    role_id: int,
    *,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Retrieve a role and its active permissions in the requested scope."""
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="role.get",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = access.allows("role.view", school_id)
        manage = school_id is not None and access.allows("role.manage", school_id)
        role = None
        codes: list[str] = []
        active = 0
        if allowed:
            active = _active_assignment_counts(session, access, organization_id, school_id).get(role_id, 0)
            role = session.scalar(
                select(Role).where(
                    Role.organization_id == organization_id,
                    Role.id == role_id,
                )
            )
            if role is not None:
                codes = list(
                    session.scalars(
                        select(Permission.code)
                        .join(RolePermission, RolePermission.permission_id == Permission.id)
                        .where(
                            RolePermission.organization_id == organization_id,
                            RolePermission.role_id == role.id,
                            RolePermission.grant_status == ACTIVE,
                        )
                    )
                )
    if not allowed:
        record_refusal(session, ctx, "role.get", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if role is None or (
        school_id is not None and not _school_role(role, codes, school_id, manage=manage)
    ):
        raise NotFound("Role not found.")
    return _role_payload(role, codes, active)


def list_role_templates_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    scope_type: str | None = None,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> list[dict[str, Any]]:
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="role_template.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        return authz_service.list_role_templates(
            session, ctx, scope_type=scope_type, school_id=school_id
        )


def get_role_template_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    template_code: str,
    *,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="role_template.get",
        correlation_id=correlation_id,
    )
    with session.begin():
        return authz_service.get_role_template(
            session, ctx, template_code, school_id=school_id
        )


@authority_operation
def copy_role_from_template_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    template_code: str,
    role_code: str,
    display_name: str,
    description: str | None = None,
    scope_type: ScopeType = ScopeType.SCHOOL,
    school_id: int | None = None,
    permissions: list[str] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="role.copy_from_template",
        correlation_id=correlation_id,
    )
    created = authz_service.copy_role_from_template(
        session,
        ctx,
        template_code=template_code,
        role_code=role_code,
        display_name=display_name,
        description=description,
        scope=scope_type,
        school_id=school_id,
        override_permissions=permissions,
    )
    return _saved_role(session, organization_id, created.id)


@authority_operation
def copy_existing_role_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    source_role_id: int,
    role_code: str,
    display_name: str,
    description: str | None = None,
    scope_type: ScopeType = ScopeType.SCHOOL,
    school_id: int | None = None,
    permissions: list[str] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="role.copy",
        correlation_id=correlation_id,
    )
    created = authz_service.copy_existing_role(
        session,
        ctx,
        source_role_id=source_role_id,
        role_code=role_code,
        display_name=display_name,
        description=description,
        scope=scope_type,
        school_id=school_id,
        override_permissions=permissions,
    )
    return _saved_role(session, organization_id, created.id)


def preview_role_change_impact_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    role_id: int,
    *,
    permissions: list[str] | None = None,
    status: str | None = None,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="role.impact_preview",
        correlation_id=correlation_id,
    )
    with session.begin():
        return authz_service.preview_role_change_impact(
            session,
            ctx,
            role_id=role_id,
            proposed_permissions=permissions,
            proposed_status=status,
            school_id=school_id,
        )


@authority_operation
def create_role_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    role_code: str,
    display_name: str,
    permissions: list[str],
    description: str | None = None,
    scope_type: ScopeType = ScopeType.TENANT,
    school_id: int | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Create a custom Trust or School-owned role with delegation-ceiling checks."""
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="role.create",
        correlation_id=correlation_id,
    )
    created = authz_service.create_role(
        session,
        ctx,
        role_code=role_code,
        display_name=display_name,
        description=description,
        permissions=permissions,
        scope=scope_type,
        school_id=school_id,
    )
    return _saved_role(session, organization_id, created.id)


@authority_operation
def update_role_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    role_id: int,
    expected_row_version: int,
    display_name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    permissions: list[str] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Update a custom role's display_name, description, status, and/or permissions."""
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    if display_name is None and description is None and status is None and permissions is None:
        raise InvalidInput(
            "At least one field (display_name, description, status, permissions) is required."
        )
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="role.update",
        correlation_id=correlation_id,
    )
    authz_service.update_role_bundle(
        session,
        ctx,
        role_id=role_id,
        expected_row_version=expected_row_version,
        display_name=display_name,
        description=description,
        status=status,
        permissions=permissions,
    )
    return _saved_role(session, organization_id, role_id)


def list_role_assignments_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    membership_id: int | None = None,
    role_id: int | None = None,
    school_id: int | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[RoleAssignment], int]:
    """List role assignments in the organization (school-filtered when school_id is set)."""
    if status is not None and status not in ("ACTIVE", "REVOKED"):
        raise InvalidInput("status must be ACTIVE or REVOKED.")
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="role_assignment.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        allowed = (
            access.allows("role.view", school_id)
            if school_id is not None
            else access.allows("role.view")
        )
        if allowed:
            query = select(RoleAssignment).where(
                RoleAssignment.organization_id == organization_id
            )
            if school_id is not None:
                query = query.where(
                    RoleAssignment.scope_type == ScopeType.SCHOOL.value,
                    RoleAssignment.school_id == school_id,
                )
            if membership_id is not None:
                query = query.where(RoleAssignment.membership_id == membership_id)
            if role_id is not None:
                query = query.where(RoleAssignment.role_id == role_id)
            if status is not None:
                query = query.where(RoleAssignment.status == status)
            rows = list(session.scalars(query.order_by(RoleAssignment.id)))
            marks = current_marks(session)
            for row in rows:
                row.effective_state = assignment_state(row, marks)
    if not allowed:
        record_refusal(session, ctx, "role_assignment.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    total = len(rows)
    return rows[offset : offset + limit], total


@authority_operation
def assign_role_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    membership_id: int,
    role_id: int,
    scope: ScopeType,
    school_id: int | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    correlation_id: str | None = None,
) -> RoleAssignment:
    """Assign a non-Super-Admin role to an eligible Trust member."""
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="role_assignment.create",
        correlation_id=correlation_id,
    )
    # The protected role is refused inside the service, after the permission check
    # (PRIVACY-LEGAL-001-BE §15): checking it here first told a caller without
    # ``role.assign`` which role id is the Super Administrator role.
    return authz_service.assign_role(
        session,
        ctx,
        membership_id=membership_id,
        role_id=role_id,
        scope=scope,
        school_id=school_id,
        starts_at=starts_at,
        ends_at=ends_at,
        refuse_system_role=True,
        require_current_school_membership=True,
    )


@authority_operation
def revoke_role_assignment_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    assignment_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> RoleAssignment:
    """Revoke a non-Super-Admin role assignment with optimistic concurrency."""
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="role_assignment.revoke",
        correlation_id=correlation_id,
    )
    # Existence and the protected role are disclosed only after ``role.assign`` is
    # checked inside the service (PRIVACY-LEGAL-001-BE §15).
    return authz_service.revoke_assignment(
        session,
        ctx,
        assignment_id=assignment_id,
        expected_row_version=expected_row_version,
        refuse_system_role=True,
        refuse_governing_principal=True,
    )


def list_governing_principals_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    correlation_id: str | None = None,
) -> list[RoleAssignment]:
    ctx = _require_tenant_user(
        session,
        user_id,
        organization_id,
        action_code="governing_principal.list",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        if not (access.allows("role.view", school_id) or access.allows("school_principal.manage")):
            allowed = False
        else:
            allowed = True
            rows = list(
                session.scalars(
                    select(RoleAssignment)
                    .where(
                        RoleAssignment.organization_id == organization_id,
                        RoleAssignment.scope_type == ScopeType.SCHOOL.value,
                        RoleAssignment.school_id == school_id,
                        RoleAssignment.is_governing_principal.is_(True),
                    )
                    .order_by(RoleAssignment.id)
                )
            )
    if not allowed:
        record_refusal(session, ctx, "governing_principal.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    return rows


@authority_operation
def appoint_governing_principal_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    school_id: int,
    membership_id: int,
    role_id: int,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    correlation_id: str | None = None,
) -> RoleAssignment:
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="governing_principal.appoint",
        correlation_id=correlation_id,
    )
    return authz_service.assign_role(
        session,
        ctx,
        membership_id=membership_id,
        role_id=role_id,
        scope=ScopeType.SCHOOL,
        school_id=school_id,
        starts_at=starts_at,
        ends_at=ends_at,
        refuse_system_role=True,
        is_governing_principal=True,
    )


@authority_operation
def revoke_governing_principal_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    school_id: int,
    assignment_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> RoleAssignment:
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="governing_principal.revoke",
        correlation_id=correlation_id,
    )
    with session.begin():
        access = resolve(session, ctx)
        access.require("school_principal.manage")
        found_school = session.scalar(
            select(RoleAssignment.school_id).where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.id == assignment_id,
                RoleAssignment.is_governing_principal.is_(True),
            )
        )
    if found_school is None or found_school != school_id:
        raise NotFound("Governing Principal assignment not found.")
    return authz_service.revoke_assignment(
        session,
        ctx,
        assignment_id=assignment_id,
        expected_row_version=expected_row_version,
        refuse_system_role=True,
        refuse_governing_principal=False,
    )
