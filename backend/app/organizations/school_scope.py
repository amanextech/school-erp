"""The two School ownership guards shared by the School-scoped services (F-47).

``academics.service`` keeps its own ``_require_school``: it locks, checks a permission and
returns the organization and access as well, which is a different contract.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authz.context import AuthContext, ScopeType
from app.errors import AccessDenied, Conflict, NotFound
from app.organizations.models import ACTIVE, School


def enforce_school_context(ctx: AuthContext, school_id: int) -> None:
    """A School workspace may act only on its own School."""
    if ctx.scope is ScopeType.SCHOOL and school_id not in ctx.school_ids:
        raise AccessDenied("Workspace context does not match target school.")


def require_school(
    session: Session, organization_id: int, school_id: int, *, require_active: bool = False
) -> School:
    """The School, only if it belongs to the organization."""
    school = session.scalar(
        select(School).where(School.organization_id == organization_id, School.id == school_id)
    )
    if school is None:
        raise NotFound("School not found.")
    if require_active and school.status != ACTIVE:
        raise Conflict("School is not active.")
    return school
