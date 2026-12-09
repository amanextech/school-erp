"""Reading the audit history.

An organization's users see their own organization's events, school-level users only
those of their schools. Platform operators see platform events and no tenant events.
Support access cannot read either: ``audit.view`` is not grantable to it.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.models import (
    AuditEvent,
    PlatformAuditEvent,
    PlatformSecurityEvent,
    SecurityEvent,
)
from app.authz.access import resolve
from app.authz.context import AuthContext
from app.errors import AccessDenied, InvalidInput
from app.platform.models import OWNER, SECURITY
from app.platform.service import require_platform_role

MAX_PAGE = 200


def _page(session: Session, query, model, limit: int, offset: int) -> list:
    if not 0 < limit <= MAX_PAGE or offset < 0:
        raise InvalidInput(f"limit must be 1 to {MAX_PAGE} and offset not negative.")
    return list(session.scalars(query.order_by(model.id.desc()).limit(limit).offset(offset)))


def _tenant_events(session: Session, context, model, limit: int, offset: int) -> list:
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can read this history.")
    access = resolve(session, context)
    access.require_somewhere("audit.view")
    query = select(model).where(model.organization_id == context.organization_id)
    schools = access.school_filter("audit.view")
    if schools is not None:
        query = query.where(model.school_id.in_(schools))
    return _page(session, query, model, limit, offset)


@guarded("audit_event.list")
def list_audit_events(
    session: Session, context, *, limit: int = 50, offset: int = 0
) -> list[AuditEvent]:
    return _tenant_events(session, context, AuditEvent, limit, offset)


@guarded("security_event.list")
def list_security_events(
    session: Session, context, *, limit: int = 50, offset: int = 0
) -> list[SecurityEvent]:
    return _tenant_events(session, context, SecurityEvent, limit, offset)


@guarded("platform.audit_event.list")
def list_platform_audit_events(
    session: Session, context, *, limit: int = 50, offset: int = 0
) -> list[PlatformAuditEvent]:
    require_platform_role(session, context, OWNER, SECURITY)
    model = PlatformAuditEvent
    return _page(session, select(model), model, limit, offset)


@guarded("platform.security_event.list")
def list_platform_security_events(
    session: Session, context, *, limit: int = 50, offset: int = 0
) -> list[PlatformSecurityEvent]:
    require_platform_role(session, context, OWNER, SECURITY)
    model = PlatformSecurityEvent
    return _page(session, select(model), model, limit, offset)
