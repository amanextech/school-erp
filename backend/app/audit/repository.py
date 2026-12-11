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
from app.db.patterns import contains_pattern, prefix_pattern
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


# --- GROUP-C-PLATFORM-OPERATIONS-001: the Audit Logs screen --------------------------
#
# Platform audit events only (``platform_audit_event``): tenant audit and security
# history stays with the tenant. Read-only; values are redacted again on the way out,
# whatever was written, so a secret can never reach the screen through this API.

PLATFORM_AUDIT_CATEGORIES: dict[str, tuple[str, ...]] = {
    "AUTHENTICATION": (
        "auth_session.",
        "contact_link.",
        "user_account.",
        "password_credential.",
        "password_recovery.",
        "email_otp.",
        "mobile_otp.",
        "email_registration.",
        "mobile_registration.",
    ),
    "OPERATORS": ("platform.",),
    "ORGANIZATIONS": ("organization.",),
    "LEGAL": ("legal_document_version.", "legal."),
    "SUPPORT": ("support_grant.",),
    "PRIVACY": ("privacy_request.",),
    "ACCOUNT_SAFETY": ("account.",),
}

_SECRET_MARKERS = ("password", "secret", "token", "hash", "otp", "credential", "cookie", "key")
_REDACTED = "[redacted]"


def audit_category(action_code: str) -> str:
    for name, prefixes in PLATFORM_AUDIT_CATEGORIES.items():
        if action_code.startswith(prefixes):
            return name
    return "OTHER"


def redact_changes(value):
    """A copy of ``changes_json`` without secrets or contact values (recursive)."""
    from app.audit.events import REDACTED_FIELDS

    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in REDACTED_FIELDS or any(marker in lowered for marker in _SECRET_MARKERS):
                out[key] = _REDACTED
            else:
                out[key] = redact_changes(item)
        return out
    if isinstance(value, list):
        return [redact_changes(item) for item in value]
    return value


@guarded("platform.audit_event.search")
def search_platform_audit_events(
    session: Session,
    context,
    *,
    category: str | None = None,
    search: str | None = None,
    occurred_from=None,
    occurred_before=None,
    limit: int = 50,
    offset: int = 0,
):
    """(events with their actor account, total) for the Audit Logs screen."""
    from sqlalchemy import func, or_

    from app.authz.models import UserAccount

    require_platform_role(session, context, OWNER, SECURITY)
    if not 0 < limit <= MAX_PAGE or offset < 0:
        raise InvalidInput(f"limit must be 1 to {MAX_PAGE} and offset not negative.")
    model = PlatformAuditEvent
    conditions = []
    if category:
        category = category.upper()
        if category not in PLATFORM_AUDIT_CATEGORIES and category != "OTHER":
            raise InvalidInput(f"category must be one of {sorted(PLATFORM_AUDIT_CATEGORIES) + ['OTHER']}.")
        if category == "OTHER":
            every = [p for prefixes in PLATFORM_AUDIT_CATEGORIES.values() for p in prefixes]
            conditions.extend(~model.action_code.like(prefix_pattern(p)) for p in every)
        else:
            conditions.append(
                or_(*(model.action_code.like(prefix_pattern(p)) for p in PLATFORM_AUDIT_CATEGORIES[category]))
            )
    if search is not None:
        search = " ".join(search.split())
        if len(search) > 100:
            raise InvalidInput("search is longer than 100 characters.")
    if search:
        pattern = contains_pattern(search)
        matches = [
            model.action_code.like(pattern),
            model.subject_kind.like(pattern),
            model.correlation_id == search,
            UserAccount.username.like(pattern),
        ]
        if search.isdigit() and len(search) <= 18:
            matches.extend([model.id == int(search), model.subject_id == int(search), model.organization_id == int(search)])
        conditions.append(or_(*matches))
    if occurred_from is not None:
        conditions.append(model.occurred_at >= occurred_from)
    if occurred_before is not None:
        conditions.append(model.occurred_at < occurred_before)
    base = select(model, UserAccount).outerjoin(UserAccount, UserAccount.id == model.actor_id)
    if conditions:
        base = base.where(*conditions)
    total = session.scalar(select(func.count()).select_from(base.subquery()))
    rows = session.execute(base.order_by(model.id.desc()).limit(limit).offset(offset)).all()
    return [(event, account) for event, account in rows], total


@guarded("platform.audit_event.get")
def get_platform_audit_event(session: Session, context, event_id: int):
    from app.authz.models import UserAccount
    from app.errors import NotFound

    require_platform_role(session, context, OWNER, SECURITY)
    row = session.execute(
        select(PlatformAuditEvent, UserAccount)
        .outerjoin(UserAccount, UserAccount.id == PlatformAuditEvent.actor_id)
        .where(PlatformAuditEvent.id == event_id)
    ).first()
    if row is None:
        raise NotFound("Audit event not found.")
    return row[0], row[1]


@guarded("platform.audit_event.summary")
def platform_audit_summary(session: Session, context) -> dict[str, int]:
    """Totals for the Audit Logs cards: platform audit events, platform security events,
    and operator administration events (``platform.*``)."""
    from sqlalchemy import func

    require_platform_role(session, context, OWNER, SECURITY)
    return {
        "audit_events": session.scalar(select(func.count()).select_from(PlatformAuditEvent)),
        "security_events": session.scalar(select(func.count()).select_from(PlatformSecurityEvent)),
        "operator_changes": session.scalar(
            select(func.count())
            .select_from(PlatformAuditEvent)
            .where(PlatformAuditEvent.action_code.like(prefix_pattern("platform.")))
        ),
    }
