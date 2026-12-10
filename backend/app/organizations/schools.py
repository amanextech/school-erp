"""School reads and creation for an authenticated tenant user (HTTP-facing).

Thin wrappers over the approved repository/service functions: they resolve the caller's
tenant context from their membership (platform operators are refused here; they use a
support grant), then let ``app.organizations.repository`` and ``service`` apply the
school-scoped permissions. A user only ever sees schools they hold ``school.view`` for.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.authz.context import AuthContext
from app.errors import NotFound
from app.organizations import repository, service
from app.organizations._guards import require_active_tenant_user
from app.organizations.models import School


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
