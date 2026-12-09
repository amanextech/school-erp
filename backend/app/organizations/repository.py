"""Reads. Every function checks the actor's view permission and filters in SQL by
their organization and schools."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import guarded, record_refusal
from app.authz.access import Access, not_suspended, resolve
from app.authz.context import AuthContext, ScopeType, SupportContext
from app.authz.models import OrganizationMembership, UserAccount
from app.db.columns import UTC_NOW
from app.errors import AccessDenied, NotFound
from app.organizations.models import (
    ACTIVE,
    Campus,
    Organization,
    School,
    SchoolCampusAssignment,
)
from app.platform.models import PlatformOperator, SupportAccessGrant


def _access(session: Session, context: object, permission: str) -> Access:
    access = resolve(session, context)
    access.require_somewhere(permission)
    return access


def _schools(access: Access, organization_id: int):
    query = select(School).where(School.organization_id == organization_id)
    schools = access.school_filter("school.view")
    if schools is not None:
        query = query.where(School.id.in_(schools))
    return query


def _campuses(access: Access, organization_id: int):
    query = select(Campus).where(Campus.organization_id == organization_id)
    schools = access.school_filter("campus.view")
    if schools is not None:
        # Only campuses that one of the permitted schools uses or has used.
        query = query.where(
            Campus.id.in_(
                select(SchoolCampusAssignment.campus_id).where(
                    SchoolCampusAssignment.organization_id == organization_id,
                    SchoolCampusAssignment.school_id.in_(schools),
                    SchoolCampusAssignment.status == ACTIVE,
                )
            )
        )
    return query


@guarded("organization.get", read=True)
def get_organization(session: Session, context) -> Organization:
    """The caller's own organization. There is no way to name another."""
    _access(session, context, "organization.view")
    found = session.get(Organization, context.organization_id)
    if found is None:
        raise NotFound("Organization not found.")
    return found


def list_authorized_organizations(
    session: Session,
    user_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Organization], int]:
    """List only organizations the authenticated user is authorized to view."""
    eligible = session.scalar(
        select(UserAccount.id).where(
            UserAccount.id == user_id,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
    )
    if eligible is None:
        return [], 0

    is_operator = (
        session.scalar(select(PlatformOperator.id).where(PlatformOperator.user_id == user_id))
        is not None
    )
    authorized: list[Organization] = []
    if is_operator:
        now = session.scalar(select(UTC_NOW))
        rows = session.execute(
            select(Organization, SupportAccessGrant.id)
            .join(SupportAccessGrant, SupportAccessGrant.organization_id == Organization.id)
            .join(PlatformOperator, PlatformOperator.id == SupportAccessGrant.operator_id)
            .where(
                PlatformOperator.user_id == user_id,
                PlatformOperator.status == ACTIVE,
                SupportAccessGrant.status == ACTIVE,
                SupportAccessGrant.starts_at <= now,
                SupportAccessGrant.expires_at > now,
                Organization.status == ACTIVE,
            )
            .order_by(Organization.id, SupportAccessGrant.id)
        ).all()
        seen_orgs: set[int] = set()
        for org, grant_id in rows:
            if org.id in seen_orgs:
                continue
            ctx = SupportContext(actor_user_id=user_id, organization_id=org.id, grant_id=grant_id)
            if resolve(session, ctx).school_filter("organization.view") != frozenset():
                seen_orgs.add(org.id)
                authorized.append(org)
    else:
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
        for org in orgs:
            ctx = AuthContext(
                actor_user_id=user_id, organization_id=org.id, scope=ScopeType.TENANT
            )
            if resolve(session, ctx).school_filter("organization.view") != frozenset():
                authorized.append(org)

    total = len(authorized)
    return authorized[offset : offset + limit], total


def get_organization_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    support_grant_id: int | None = None,
    correlation_id: str | None = None,
) -> Organization:
    """Resolve authorized context for ``organization_id`` and return the organization."""
    is_operator = (
        session.scalar(select(PlatformOperator.id).where(PlatformOperator.user_id == user_id))
        is not None
    )
    if is_operator:
        if support_grant_id is None:
            record_refusal(session, None, "organization.get", "SUPPORT_GRANT_REQUIRED")
            raise AccessDenied("Platform operators require an authorized support grant.")
        from app.authn.service import select_support_context

        # Validate grant & build SupportContext using a minimal valid session-like check
        now = session.scalar(select(UTC_NOW))
        grant = session.scalar(
            select(SupportAccessGrant.id)
            .join(PlatformOperator, PlatformOperator.id == SupportAccessGrant.operator_id)
            .where(
                SupportAccessGrant.id == support_grant_id,
                SupportAccessGrant.organization_id == organization_id,
                SupportAccessGrant.status == ACTIVE,
                SupportAccessGrant.starts_at <= now,
                SupportAccessGrant.expires_at > now,
                PlatformOperator.user_id == user_id,
                PlatformOperator.status == ACTIVE,
            )
        )
        if grant is None:
            record_refusal(session, None, "organization.get", "INVALID_SUPPORT_GRANT")
            raise AccessDenied("Not permitted.")
        ctx_kwargs: dict = {
            "actor_user_id": user_id,
            "organization_id": organization_id,
            "grant_id": support_grant_id,
        }
        if correlation_id:
            ctx_kwargs["correlation_id"] = correlation_id
        ctx = SupportContext(**ctx_kwargs)
        return get_organization(session, ctx)

    if support_grant_id is not None:
        raise AccessDenied("Not permitted.")

    org_row = session.execute(
        select(OrganizationMembership.id, Organization.status)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.membership_status == ACTIVE,
        )
        .limit(1)
    ).one_or_none()
    ctx_kwargs = {
        "actor_user_id": user_id,
        "organization_id": organization_id,
        "scope": ScopeType.TENANT,
    }
    if correlation_id:
        ctx_kwargs["correlation_id"] = correlation_id
    ctx = AuthContext(**ctx_kwargs)
    if org_row is None:
        record_refusal(session, ctx, "organization.get", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if org_row[1] != ACTIVE:
        record_refusal(session, ctx, "organization.get", "ORGANIZATION_INACTIVE")
        raise AccessDenied("Organization is not active.")

    return get_organization(session, ctx)


@guarded("school.list", read=True)
def list_schools(session: Session, context) -> list[School]:
    access = _access(session, context, "school.view")
    query = _schools(access, context.organization_id)
    return list(session.scalars(query.order_by(School.school_code)))


@guarded("school.get", read=True)
def get_school(session: Session, context, school_id: int) -> School:
    access = _access(session, context, "school.view")
    query = _schools(access, context.organization_id).where(School.id == school_id)
    found = session.scalar(query)
    if found is None:
        raise NotFound("School not found.")
    return found


@guarded("campus.list", read=True)
def list_campuses(session: Session, context) -> list[Campus]:
    access = _access(session, context, "campus.view")
    query = _campuses(access, context.organization_id)
    return list(session.scalars(query.order_by(Campus.name, Campus.id)))


@guarded("campus.get", read=True)
def get_campus(session: Session, context, campus_id: int) -> Campus:
    access = _access(session, context, "campus.view")
    query = _campuses(access, context.organization_id).where(Campus.id == campus_id)
    found = session.scalar(query)
    if found is None:
        raise NotFound("Campus not found.")
    return found


@guarded("school_campus_assignment.list", read=True)
def list_assignments(
    session: Session,
    context,
    *,
    school_id: int | None = None,
    campus_id: int | None = None,
) -> list[SchoolCampusAssignment]:
    """Full history, including ended and cancelled rows."""
    access = _access(session, context, "campus.view")
    model = SchoolCampusAssignment
    query = select(model).where(model.organization_id == context.organization_id)
    schools = access.school_filter("campus.view")
    if schools is not None:
        query = query.where(model.school_id.in_(schools))
    if school_id is not None:
        query = query.where(model.school_id == school_id)
    if campus_id is not None:
        query = query.where(model.campus_id == campus_id)
    return list(session.scalars(query.order_by(model.starts_on, model.id)))
