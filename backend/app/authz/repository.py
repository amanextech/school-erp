"""Reads of members, roles and assignments, limited to the caller's organization
and, for school-level users, their schools. There is no listing of accounts."""

from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.authz.access import resolve
from app.authz.models import (
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.errors import NotFound


@guarded("membership.list", read=True)
def list_members(session: Session, context) -> list[tuple[OrganizationMembership, str | None]]:
    """Memberships with the login email, the only identity detail disclosed."""
    access = resolve(session, context)
    access.require_somewhere("membership.view")
    member = OrganizationMembership
    query = (
        select(member, UserAccount.login_email)
        .join(UserAccount, UserAccount.id == member.user_id)
        .where(member.organization_id == context.organization_id)
        .order_by(member.id)
    )
    schools = access.school_filter("membership.view")
    if schools is not None:
        # Only people who hold a role at one of the caller's schools.
        query = query.where(
            member.id.in_(
                select(RoleAssignment.membership_id).where(
                    RoleAssignment.organization_id == context.organization_id,
                    RoleAssignment.school_id.in_(schools),
                    RoleAssignment.status == "ACTIVE",
                )
            )
        )
    return [(row[0], row[1]) for row in session.execute(query)]


@guarded("role.list", read=True)
def list_roles(session: Session, context) -> list[Role]:
    access = resolve(session, context)
    access.require_somewhere("role.view")
    return list(
        session.scalars(
            select(Role)
            .where(Role.organization_id == context.organization_id)
            .order_by(Role.role_code)
        )
    )


@guarded("role.get_permissions", read=True)
def get_role_permissions(session: Session, context, role_id: int) -> frozenset[str]:
    access = resolve(session, context)
    access.require_somewhere("role.view")
    organization_id = context.organization_id
    if session.scalar(
        select(Role.id).where(Role.organization_id == organization_id, Role.id == role_id)
    ) is None:
        raise NotFound("Role not found.")
    return frozenset(
        session.scalars(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(
                and_(
                    RolePermission.organization_id == organization_id,
                    RolePermission.role_id == role_id,
                    RolePermission.grant_status == "ACTIVE",
                )
            )
        )
    )


@guarded("role_assignment.list", read=True)
def list_role_assignments(session: Session, context) -> list[RoleAssignment]:
    """Full history, including withdrawn and lapsed assignments."""
    access = resolve(session, context)
    access.require_somewhere("role.view")
    query = select(RoleAssignment).where(
        RoleAssignment.organization_id == context.organization_id
    )
    schools = access.school_filter("role.view")
    if schools is not None:
        query = query.where(RoleAssignment.school_id.in_(schools))
    return list(session.scalars(query.order_by(RoleAssignment.id)))
