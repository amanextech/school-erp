"""Server-issued, session-bound institutional workspace contexts."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.authn.models import AuthSession
from app.authz.access import not_suspended, resolve
from app.authz.clock import assignment_in_force, current_marks
from app.authz.context import AuthContext, ScopeType
from app.authz.models import (
    OrganizationMembership,
    Role,
    RoleAssignment,
    UserAccount,
    WorkspaceContext,
)
from app.authz.permissions import SCHOOL_APPLICABLE, is_inactive_school_readable
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, InvalidInput, NotFound
from app.organizations.models import ACTIVE, Organization, School
from app.platform.models import PlatformOperator


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def list_user_workspaces(session: Session, user_id: int) -> dict[str, Any]:
    """Return authorized Trust and School workspaces for the authenticated user."""
    user = session.scalar(
        select(UserAccount).where(
            UserAccount.id == user_id,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
    )
    if user is None:
        return {"workspaces": [], "recommended_entry": "EMPTY"}

    is_operator = (
        session.scalar(
            select(PlatformOperator.id).where(
                PlatformOperator.user_id == user_id,
                PlatformOperator.status == ACTIVE,
            )
        )
        is not None
    )
    if is_operator:
        return {"workspaces": [], "recommended_entry": "PLATFORM"}

    orgs = list(
        session.scalars(
            select(Organization)
            .join(
                OrganizationMembership,
                OrganizationMembership.organization_id == Organization.id,
            )
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.membership_status == ACTIVE,
                Organization.status == ACTIVE,
            )
            .order_by(Organization.id)
        )
    )

    workspaces: list[dict[str, Any]] = []
    for org in orgs:
        ctx = AuthContext(actor_user_id=user_id, organization_id=org.id, scope=ScopeType.TENANT)
        access = resolve(session, ctx)
        if access.tenant:
            workspaces.append(
                {
                    "organization_id": org.id,
                    "organization_name": org.display_name,
                    "organization_type": org.organization_type,
                    "workspace_type": "TRUST",
                    "school_id": None,
                    "school_name": None,
                    "school_code": None,
                    "permissions": sorted(access.tenant),
                }
            )
        # RBAC-014-R2: a teacher view needs a School workspace even without role permissions.
        from app.teaching.access import teaching_school_ids

        teaching = teaching_school_ids(session, ctx)
        if access.schools or teaching:
            schools = {
                s.id: s
                for s in session.scalars(
                    select(School)
                    .where(School.organization_id == org.id, School.id.in_(set(access.schools) | teaching))
                    .order_by(School.school_code, School.id)
                )
            }
            for school_id, school in schools.items():
                perms = access.schools.get(school_id, frozenset())
                if not perms and school_id not in teaching:
                    continue
                workspaces.append(
                    {
                        "organization_id": org.id,
                        "organization_name": org.display_name,
                        "organization_type": org.organization_type,
                        "workspace_type": "SCHOOL",
                        "school_id": school.id,
                        "school_name": school.display_name,
                        "school_code": school.school_code,
                        "permissions": sorted(perms),
                    }
                )

    school_count = sum(1 for w in workspaces if w["workspace_type"] == "SCHOOL")
    trust_count = sum(1 for w in workspaces if w["workspace_type"] == "TRUST")
    if school_count == 0 and trust_count == 0:
        entry = "EMPTY"
    elif school_count == 1 and trust_count == 0:
        entry = "DIRECT_SCHOOL"
    elif school_count > 1 and trust_count == 0:
        entry = "SCHOOL_PICKER"
    elif school_count == 0 and trust_count >= 1:
        entry = "TRUST"
    else:
        entry = "CHOICE"

    return {"workspaces": workspaces, "recommended_entry": entry}


@authority_operation
def select_workspace_context(
    authority_session: Session,
    *,
    auth_session: AuthSession,
    organization_id: int,
    scope_type: ScopeType,
    school_id: int | None = None,
) -> tuple[WorkspaceContext, str, list[str]]:
    """Validate authority and issue a new server-side WorkspaceContext bound to auth_session."""
    if (scope_type is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL workspace requires school_id; TENANT workspace takes none.")

    with service_transaction(authority_session):
        # Sign-out locks the session row and then its context rows. Taking the session row
        # first here keeps the same order, so the two wait for each other instead of
        # deadlocking (RISK-011), and no context is issued for a session already revoked.
        live = authority_session.scalar(
            select(AuthSession.id)
            .where(AuthSession.id == auth_session.id, AuthSession.status == ACTIVE)
            .with_for_update()
        )
        if live is None:
            raise AccessDenied("Not permitted.")

        is_operator = (
            authority_session.scalar(
                select(PlatformOperator.id).where(PlatformOperator.user_id == auth_session.user_id)
            )
            is not None
        )
        if is_operator:
            raise AccessDenied("Platform operators do not use institutional workspaces.")

        org = authority_session.scalar(
            select(Organization).where(Organization.id == organization_id, Organization.status == ACTIVE)
        )
        if org is None:
            raise AccessDenied("Organization is not active or not accessible.")

        member = authority_session.scalar(
            select(OrganizationMembership.id).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == auth_session.user_id,
                OrganizationMembership.membership_status == ACTIVE,
            )
        )
        if member is None:
            raise AccessDenied("Not permitted.")

        ctx = AuthContext(
            actor_user_id=auth_session.user_id,
            organization_id=organization_id,
            scope=ScopeType.TENANT,
        )
        access = resolve(authority_session, ctx)

        if scope_type is ScopeType.SCHOOL:
            school = authority_session.scalar(
                select(School).where(School.organization_id == organization_id, School.id == school_id)
            )
            if school is None:
                raise NotFound("School not found.")
            tenant_school_perms = access.tenant & SCHOOL_APPLICABLE
            if school.status != ACTIVE:
                tenant_school_perms = {p for p in tenant_school_perms if is_inactive_school_readable(p)}
            effective = sorted(tenant_school_perms | access.schools.get(school_id, frozenset()))
            if not effective:
                from app.teaching.access import teaching_school_ids

                if school.id not in teaching_school_ids(authority_session, ctx):
                    raise AccessDenied("Not permitted for this school workspace.")
        else:
            effective = sorted(access.tenant)
            if not effective:
                raise AccessDenied("Not permitted for organization-wide workspace.")

        raw_token = secrets.token_urlsafe(32)
        now = authority_session.scalar(select(UTC_NOW))
        existing_active = list(
            authority_session.scalars(
                select(WorkspaceContext)
                .where(
                    WorkspaceContext.session_id == auth_session.id,
                    WorkspaceContext.status == ACTIVE,
                )
                .order_by(WorkspaceContext.id)
                .with_for_update()
            )
        )
        max_contexts = 32
        if len(existing_active) >= max_contexts:
            for stale in existing_active[: len(existing_active) - max_contexts + 1]:
                stale.status = "REVOKED"
                stale.revoked_at = now
        record = WorkspaceContext(
            context_token_hash=_hash_token(raw_token),
            session_id=auth_session.id,
            user_id=auth_session.user_id,
            organization_id=organization_id,
            scope_type=scope_type.value,
            school_id=school_id,
            status=ACTIVE,
            expires_at=auth_session.expires_at,
        )
        authority_session.add(record)
        authority_session.flush()
        return record, raw_token, effective


def resolve_workspace_context(
    session: Session,
    *,
    token: str,
    session_id: int,
    user_id: int,
    organization_id: int,
    correlation_id: str | None = None,
) -> AuthContext:
    """Validate a WorkspaceContext token against session, user, organization, and expiry."""
    if not token or not token.strip():
        raise AccessDenied("Workspace context is invalid.", reason="WORKSPACE_CONTEXT_INVALID")
    now = session.scalar(select(UTC_NOW))
    row = session.scalar(
        select(WorkspaceContext)
        .join(AuthSession, AuthSession.id == WorkspaceContext.session_id)
        .where(
            WorkspaceContext.context_token_hash == _hash_token(token.strip()),
            WorkspaceContext.session_id == session_id,
            WorkspaceContext.user_id == user_id,
            WorkspaceContext.organization_id == organization_id,
            WorkspaceContext.status == ACTIVE,
            WorkspaceContext.expires_at > now,
            AuthSession.status == ACTIVE,
            AuthSession.expires_at > now,
        )
    )
    if row is None:
        raise AccessDenied(
            "Workspace context is invalid, expired, or revoked.",
            reason="WORKSPACE_CONTEXT_INVALID",
        )
    kwargs: dict[str, Any] = {
        "actor_user_id": user_id,
        "organization_id": organization_id,
        "scope": ScopeType(row.scope_type),
        "school_ids": frozenset({row.school_id}) if row.school_id is not None else frozenset(),
        "tenant_only": row.scope_type == ScopeType.TENANT.value,
    }
    if correlation_id:
        kwargs["correlation_id"] = correlation_id
    return AuthContext(**kwargs)


def has_ambiguous_multi_school_scope(
    session: Session, *, user_id: int, organization_id: int
) -> bool:
    """True when explicit X-Workspace-Context selection is required: the user holds >=2 active
    SCHOOL scopes (regardless of TENANT roles), or holds >=1 active SCHOOL scope alongside >=1
    active TENANT scope (CHOICE workspace).
    """
    rows = session.execute(
        select(RoleAssignment.scope_type, RoleAssignment.school_id)
        .join(
            OrganizationMembership,
            and_(
                OrganizationMembership.organization_id == RoleAssignment.organization_id,
                OrganizationMembership.id == RoleAssignment.membership_id,
            ),
        )
        .join(
            Role,
            and_(
                Role.organization_id == RoleAssignment.organization_id,
                Role.id == RoleAssignment.role_id,
            ),
        )
        .where(
            RoleAssignment.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.membership_status == ACTIVE,
            Role.status == ACTIVE,
            RoleAssignment.status == ACTIVE,
            *assignment_in_force(current_marks(session)),
        )
    ).all()
    school_ids = {sid for scope, sid in rows if scope == ScopeType.SCHOOL.value and sid is not None}
    has_tenant = any(scope == ScopeType.TENANT.value for scope, _ in rows)
    return len(school_ids) > 1 or (len(school_ids) >= 1 and has_tenant)


def cleanup_expired_workspace_contexts(session: Session, *, batch_size: int = 500) -> int:
    """Bounded, idempotent cleanup of expired ACTIVE workspace_context rows."""
    now = session.scalar(select(UTC_NOW))
    stale = list(
        session.scalars(
            select(WorkspaceContext)
            .where(WorkspaceContext.status == ACTIVE, WorkspaceContext.expires_at <= now)
            .order_by(WorkspaceContext.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
    )
    for row in stale:
        row.status = "REVOKED"
        row.revoked_at = now
    return len(stale)


def revoke_session_workspace_contexts(session: Session, *, session_id: int) -> None:
    """Revoke all active workspace contexts belonging to a session (inside caller tx)."""
    now = session.scalar(select(UTC_NOW))
    rows = session.scalars(
        select(WorkspaceContext).where(
            WorkspaceContext.session_id == session_id,
            WorkspaceContext.status == ACTIVE,
        )
    ).all()
    for row in rows:
        row.status = "REVOKED"
        row.revoked_at = now
