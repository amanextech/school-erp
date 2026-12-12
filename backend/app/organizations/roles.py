"""Trust role, permission, and role-assignment administration services (TRUST-007).

Reuses the existing authz engine (create_role, update_role, set_role_permissions,
assign_role, revoke_assignment) and shared tenant-boundary guards.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import record_refusal
from app.authz import service as authz_service
from app.authz.access import resolve
from app.authz.context import ScopeType
from app.authz.models import Permission, Role, RoleAssignment, RolePermission
from app.authz.permissions import CATALOGUE, SCHOOL_APPLICABLE
from app.db.transaction import authority_operation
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


def _role_payload(role: Role, permissions: list[str]) -> dict[str, Any]:
    return {
        "id": role.id,
        "organization_id": role.organization_id,
        "role_code": role.role_code,
        "display_name": role.display_name,
        "is_system_role": role.is_system_role,
        "status": role.status,
        "template_code": role.template_code,
        "permissions": sorted(permissions),
        "created_at": role.created_at,
        "updated_at": role.updated_at,
        "row_version": role.row_version,
    }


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
    if not allowed:
        record_refusal(session, ctx, "permission.list", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if school_id is not None:
        rows = [p for p in rows if CATALOGUE.get(p.code, ("", False))[1]]
    return [
        {
            "id": p.id,
            "code": p.code,
            "resource": p.resource,
            "action": p.action,
            "description": p.description,
            "school_applicable": CATALOGUE.get(p.code, ("", False))[1],
        }
        for p in rows
    ]


def _school_role(role: Role, permissions: list[str]) -> bool:
    return not role.is_system_role and role.status == ACTIVE and set(permissions) <= SCHOOL_APPLICABLE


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
            if _school_role(r, by_role.get(r.id, []))
        ]
    total = len(roles)
    page = roles[offset : offset + limit]
    return [_role_payload(r, by_role.get(r.id, [])) for r in page], total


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
        role = None
        codes: list[str] = []
        if allowed:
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
    if role is None or (school_id is not None and not _school_role(role, codes)):
        raise NotFound("Role not found.")
    return _role_payload(role, codes)


@authority_operation
def create_role_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    role_code: str,
    display_name: str,
    permissions: list[str],
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Create a custom Trust role with delegation-ceiling and durable-authority checks."""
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
        permissions=permissions,
    )
    return get_role_for_user(
        session,
        actor_user_id,
        organization_id,
        created.id,
        correlation_id=correlation_id,
    )


@authority_operation
def update_role_for_user(
    session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    role_id: int,
    expected_row_version: int,
    display_name: str | None = None,
    status: str | None = None,
    permissions: list[str] | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Update a custom role's display_name, status, and/or permissions."""
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    if display_name is None and status is None and permissions is None:
        raise InvalidInput("At least one field (display_name, status, permissions) is required.")
    ctx = _require_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code="role.update",
        correlation_id=correlation_id,
    )
    current_version = expected_row_version
    if permissions is not None:
        updated_role = authz_service.set_role_permissions(
            session,
            ctx,
            role_id=role_id,
            permissions=permissions,
            expected_row_version=current_version,
        )
        current_version = updated_role.row_version
    if display_name is not None or status is not None:
        authz_service.update_role(
            session,
            ctx,
            role_id=role_id,
            expected_row_version=current_version,
            display_name=display_name,
            status=status,
        )
    return get_role_for_user(
        session,
        actor_user_id,
        organization_id,
        role_id,
        correlation_id=correlation_id,
    )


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
    )
