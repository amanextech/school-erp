"""School reads and creation for an authenticated tenant user (HTTP-facing).

Thin wrappers over the approved repository/service functions: they resolve the caller's
tenant context from their membership (platform operators are refused here; they use a
support grant), then let ``app.organizations.repository`` and ``service`` apply the
school-scoped permissions. A user only ever sees schools they hold ``school.view`` for.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.authz.context import AuthContext
from app.errors import AccessDenied, NotFound
from app.organizations import repository, service
from app.organizations._guards import require_active_tenant_user
from app.organizations.models import ACTIVE, Campus, Organization, School, SchoolCampusAssignment
from app.organizations.timezones import local_date_for_timezone


def _context(session: Session, user_id: int, organization_id: int, action: str, correlation_id):
    return require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not school administration.",
        correlation_id=correlation_id,
    )


@guarded("school.list", read=True)
def page_schools(
    session: Session, context: AuthContext, *, limit: int, offset: int
) -> tuple[list[School], int]:
    """A stable page of the schools the caller may view, and the total they may view."""
    access = repository._access(session, context, "school.view")
    visible = repository._schools(access, context.organization_id)
    total = session.scalar(select(func.count()).select_from(visible.subquery())) or 0
    rows = session.scalars(
        visible.order_by(School.school_code, School.id).limit(limit).offset(offset)
    ).all()
    return list(rows), total


def list_schools_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[School], int]:
    ctx = _context(session, user_id, organization_id, "school.list", correlation_id)
    return page_schools(session, ctx, limit=limit, offset=offset)


def get_school_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    correlation_id: str | None = None,
) -> School:
    ctx = _context(session, user_id, organization_id, "school.get", correlation_id)
    found = repository.get_school(session, ctx, school_id)
    if found is None:  # pragma: no cover - get_school raises NotFound
        raise NotFound("School not found.")
    return found


def create_school_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_code: str,
    legal_name: str,
    display_name: str,
    correlation_id: str | None = None,
) -> School:
    ctx = _context(session, user_id, organization_id, "school.create", correlation_id)
    if session.in_transaction():
        session.rollback()
    return service.create_school(
        session,
        ctx,
        school_code=school_code,
        legal_name=legal_name,
        display_name=display_name,
    )


def update_school_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    expected_row_version: int,
    school_code: str | None = None,
    legal_name: str | None = None,
    display_name: str | None = None,
    timezone: str | None = None,
    status: str | None = None,
    contact_email: str | None = None,
    contact_phone: str | None = None,
    contact_address: str | None = None,
    fields_set: set[str] | None = None,
    correlation_id: str | None = None,
) -> School:
    ctx = _context(session, user_id, organization_id, "school.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    provided = fields_set or set()
    kwargs: dict[str, object] = {"expected_row_version": expected_row_version}
    if "school_code" in provided and school_code is not None:
        kwargs["school_code"] = school_code
    if "legal_name" in provided and legal_name is not None:
        kwargs["legal_name"] = legal_name
    if "display_name" in provided and display_name is not None:
        kwargs["display_name"] = display_name
    if "timezone" in provided:
        kwargs["timezone"] = timezone
    if "status" in provided and status is not None:
        kwargs["status"] = status
    if "contact_email" in provided:
        kwargs["contact_email"] = contact_email
    if "contact_phone" in provided:
        kwargs["contact_phone"] = contact_phone
    if "contact_address" in provided:
        kwargs["contact_address"] = contact_address
    return service.update_school(session, ctx, school_id, **kwargs)  # type: ignore[arg-type]


def _current_campus_ids(organization_id: int, school_id: int, *, today: date):
    assignment = SchoolCampusAssignment
    return select(assignment.campus_id).where(
        assignment.organization_id == organization_id,
        assignment.school_id == school_id,
        assignment.status == ACTIVE,
        assignment.starts_on <= today,
        (assignment.ends_on.is_(None) | (assignment.ends_on > today)),
    )


def list_school_campuses_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[Campus], int]:
    ctx = _context(session, user_id, organization_id, "campus.list", correlation_id)
    with session.begin():
        access = repository._access(session, ctx, "campus.view")
        if not access.allows("campus.view", school_id):
            raise AccessDenied("Not permitted.")
        school_row = session.execute(
            select(School.id, School.timezone).where(
                School.organization_id == organization_id, School.id == school_id
            )
        ).one_or_none()
        if school_row is None:
            raise NotFound("School not found.")
        org_tz = session.scalar(
            select(Organization.timezone).where(Organization.id == organization_id)
        )
        effective_tz = school_row[1] or org_tz
        today = local_date_for_timezone(effective_tz) if effective_tz else func.utc_date()
        query = select(Campus).where(
            Campus.organization_id == organization_id,
            Campus.id.in_(_current_campus_ids(organization_id, school_id, today=today)),
        )
        # R2: School-keyed CAMPUS DENY removes that campus from this School's campus list.
        hidden = access.resource_denied_ids("campus.view", "CAMPUS", school_id)
        if hidden:
            query = query.where(Campus.id.not_in(hidden))
        total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = session.scalars(
            query.order_by(Campus.name, Campus.id).limit(limit).offset(offset)
        ).all()
        return list(rows), total


def get_school_campus_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    school_id: int,
    campus_id: int,
    *,
    correlation_id: str | None = None,
) -> Campus:
    ctx = _context(session, user_id, organization_id, "campus.get", correlation_id)
    with session.begin():
        access = repository._access(session, ctx, "campus.view")
        if not access.allows("campus.view", school_id):
            raise AccessDenied("Not permitted.")
        school_tz = session.scalar(
            select(School.timezone).where(
                School.organization_id == organization_id, School.id == school_id
            )
        )
        org_tz = session.scalar(
            select(Organization.timezone).where(Organization.id == organization_id)
        )
        effective_tz = school_tz or org_tz
        today = local_date_for_timezone(effective_tz) if effective_tz else func.utc_date()
        # R2: a CAMPUS DENY keyed to this School blocks the School-keyed detail route too.
        access.require_resource("campus.view", school_id, "CAMPUS", campus_id)
        found = session.scalar(
            select(Campus).where(
                Campus.organization_id == organization_id,
                Campus.id == campus_id,
                Campus.id.in_(_current_campus_ids(organization_id, school_id, today=today)),
            )
        )
        if found is None:
            raise NotFound("Campus not found.")
        return found
