"""Reading the audit history.

An organization's users see their own organization's events, school-level users only
those of their schools. Platform operators see platform events and no tenant events.
Support access cannot read either: ``audit.view`` is not grantable to it.
"""

from __future__ import annotations

from datetime import timedelta

from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.models import (
    DENIED,
    AuditEvent,
    PlatformAuditEvent,
    PlatformSecurityEvent,
    SecurityEvent,
)
from app.authz.access import resolve
from app.authz.context import AuthContext
from app.db.columns import UTC_NOW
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
_FREE_TEXT_KEYS = frozenset(
    {"reason", "justification", "decision_remarks", "notes", "note", "description", "summary", "message"}
)
_SAFE_SUMMARY_KEYS = frozenset(
    {
        "role_code",
        "roles",
        "status",
        "outcome",
        "operator_id",
        "user_id",
        "organization_id",
        "count",
        "replaced_invitation_id",
        "recovery_case_id",
        "case_reference",
        "incident_reference",
        "confidential",
        "affected_organization_ids",
        "revoked_sessions",
        "expires_at",
        "review_id",
    }
)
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


# --- PLAT-032: Platform security-event feed --------------------------------------------

SECURITY_FEED_MAX_PAGE = 100
_SECURITY_AUDIT_PREFIXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "AUTHENTICATION",
        (
            "auth_session.",
            "password_credential.",
            "password_recovery.",
            "email_otp.",
            "mobile_otp.",
            "contact_link.",
            "user_account.",
            "email_registration.",
            "mobile_registration.",
        ),
    ),
    ("OPERATORS", ("platform.", "platform_operator_invitation.")),
    ("SUPPORT", ("support_grant.",)),
    ("EMERGENCY", ("account.emergency_", "emergency_suspension.")),
    ("ACCOUNT_SAFETY", ("account.",)),
)


def _safe_summary_value(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, dict):
        return "{...}"
    if isinstance(value, list):
        return f"[{len(value)} items]"
    text = str(value)
    return text[:60] + "..." if len(text) > 60 else text


def _security_event_summary(
    *,
    source: str,
    event_type: str,
    outcome: str,
    reason_code: str | None,
    suppressed_before: int,
    changes_json: dict | None,
) -> str:
    if source == "SECURITY_EVENT":
        base = f"{event_type} ({outcome})"
        if reason_code:
            base = f"{base}: {reason_code}"
        if suppressed_before:
            base = f"{base} [+{suppressed_before} suppressed]"
        return base
    redacted = redact_changes(changes_json) if isinstance(changes_json, dict) else None
    if not redacted:
        return f"{event_type} ({outcome})"
    safe_items = [
        (k, _REDACTED if str(k).lower() in _FREE_TEXT_KEYS else v)
        for k, v in sorted(redacted.items())
        if str(k) in _SAFE_SUMMARY_KEYS
    ]
    if not safe_items:
        return f"{event_type} ({outcome})"
    parts = [f"{k}={_safe_summary_value(v)}" for k, v in safe_items[:4]]
    return f"{event_type} ({outcome}): " + ", ".join(parts)


@guarded("platform.security_event.feed")
def search_platform_security_feed(
    session: Session,
    context,
    *,
    category: str | None = None,
    event_type: str | None = None,
    outcome: str | None = None,
    organization_id: int | None = None,
    occurred_from=None,
    occurred_before=None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """Owner-only unified feed over ``platform_security_event`` and security-relevant
    ``platform_audit_event`` rows. Never queries tenant-only ``audit_event`` or
    ``security_event`` tables."""
    from sqlalchemy import String, case, cast, func, literal, or_, union_all

    require_platform_role(session, context, OWNER)
    if not 0 < limit <= SECURITY_FEED_MAX_PAGE or offset < 0:
        raise InvalidInput(
            f"limit must be 1 to {SECURITY_FEED_MAX_PAGE} and offset not negative."
        )
    if outcome is not None:
        outcome = outcome.strip().upper()
        if outcome not in ("SUCCESS", "DENIED"):
            raise InvalidInput("outcome must be SUCCESS or DENIED.")
    if category is not None:
        category = category.strip().upper()
        if not category or len(category) > 40:
            raise InvalidInput("category must be 1 to 40 characters.")
    if event_type is not None:
        event_type = event_type.strip()
        if not event_type or len(event_type) > 100:
            raise InvalidInput("event_type must be 1 to 100 characters.")
    if organization_id is not None and organization_id <= 0:
        raise InvalidInput("organization_id must be positive.")
    if occurred_from is not None and occurred_before is not None and occurred_from >= occurred_before:
        raise InvalidInput("occurred_before must be after occurred_from.")

    all_prefixes = [p for _, prefs in _SECURITY_AUDIT_PREFIXES for p in prefs]
    audit_category_expr = case(
        *(
            (
                or_(*(PlatformAuditEvent.action_code.like(prefix_pattern(p)) for p in prefs)),
                literal(cat_name),
            )
            for cat_name, prefs in _SECURITY_AUDIT_PREFIXES
        ),
        else_=literal("OTHER"),
    )

    q_sec = select(
        literal("SECURITY_EVENT").label("source"),
        PlatformSecurityEvent.id.label("id"),
        cast(PlatformSecurityEvent.category, String(40)).label("event_category"),
        PlatformSecurityEvent.action_code.label("event_type"),
        PlatformSecurityEvent.occurred_at.label("occurred_at"),
        PlatformSecurityEvent.outcome.label("outcome"),
        PlatformSecurityEvent.actor_type.label("actor_type"),
        PlatformSecurityEvent.actor_id.label("actor_id"),
        cast(literal(None), String(50)).label("subject_kind"),
        literal(None).label("subject_id"),
        PlatformSecurityEvent.requested_organization_id.label("organization_id"),
        cast(PlatformSecurityEvent.reason_code, String(40)).label("reason_code"),
        PlatformSecurityEvent.correlation_id.label("correlation_id"),
        PlatformSecurityEvent.suppressed_before.label("suppressed_before"),
    )
    q_audit = select(
        literal("AUDIT_EVENT").label("source"),
        PlatformAuditEvent.id.label("id"),
        cast(audit_category_expr, String(40)).label("event_category"),
        PlatformAuditEvent.action_code.label("event_type"),
        PlatformAuditEvent.occurred_at.label("occurred_at"),
        PlatformAuditEvent.outcome.label("outcome"),
        PlatformAuditEvent.actor_type.label("actor_type"),
        PlatformAuditEvent.actor_id.label("actor_id"),
        PlatformAuditEvent.subject_kind.label("subject_kind"),
        PlatformAuditEvent.subject_id.label("subject_id"),
        PlatformAuditEvent.organization_id.label("organization_id"),
        cast(literal(None), String(40)).label("reason_code"),
        PlatformAuditEvent.correlation_id.label("correlation_id"),
        literal(0).label("suppressed_before"),
    ).where(or_(*(PlatformAuditEvent.action_code.like(prefix_pattern(p)) for p in all_prefixes)))

    feed = union_all(q_sec, q_audit).subquery("sec_feed")
    conditions = []
    if category is not None:
        conditions.append(feed.c.event_category == category)
    if event_type is not None:
        conditions.append(feed.c.event_type == event_type)
    if outcome is not None:
        conditions.append(feed.c.outcome == outcome)
    if organization_id is not None:
        conditions.append(feed.c.organization_id == organization_id)
    if occurred_from is not None:
        conditions.append(feed.c.occurred_at >= occurred_from)
    if occurred_before is not None:
        conditions.append(feed.c.occurred_at < occurred_before)

    base = select(feed)
    if conditions:
        base = base.where(*conditions)
    total = int(session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = session.execute(
        base.order_by(feed.c.occurred_at.desc(), feed.c.source.desc(), feed.c.id.desc())
        .limit(limit)
        .offset(offset)
    ).mappings().all()

    audit_ids = [r["id"] for r in rows if r["source"] == "AUDIT_EVENT"]
    changes_by_id: dict[int, dict | None] = {}
    if audit_ids:
        for aid, cjson in session.execute(
            select(PlatformAuditEvent.id, PlatformAuditEvent.changes_json).where(
                PlatformAuditEvent.id.in_(audit_ids)
            )
        ).all():
            changes_by_id[aid] = cjson

    items = []
    for r in rows:
        cjson = changes_by_id.get(r["id"]) if r["source"] == "AUDIT_EVENT" else None
        items.append(
            {
                "event_id": f"{r['source']}:{r['id']}",
                "source": r["source"],
                "raw_id": r["id"],
                "category": r["event_category"],
                "event_type": r["event_type"],
                "occurred_at": r["occurred_at"],
                "outcome": r["outcome"],
                "actor_type": r["actor_type"],
                "actor_id": r["actor_id"],
                "subject_kind": r["subject_kind"],
                "subject_id": r["subject_id"],
                "organization_id": r["organization_id"],
                "reason_code": r["reason_code"],
                "correlation_id": r["correlation_id"],
                "summary": _security_event_summary(
                    source=r["source"],
                    event_type=r["event_type"],
                    outcome=r["outcome"],
                    reason_code=r["reason_code"],
                    suppressed_before=int(r["suppressed_before"] or 0),
                    changes_json=cjson,
                ),
            }
        )
    return items, total


# --- AUTH-028 / AUTH-029: authentication alerts and maintenance runs -------------------

MAINTENANCE_ACTION = "auth.maintenance.run"


@dataclass(frozen=True)
class AlertRule:
    code: str
    action_like: tuple[str, ...]
    threshold: int
    window_minutes: int
    per_account: bool


# Operational defaults approved in AUTH-BATCH-002-R1 (docs/AUTHENTICATION-OPERATIONS.md).
ALERT_RULES: tuple[AlertRule, ...] = (
    AlertRule(
        "SIGN_IN_FAILURES",
        ("auth.login.%", "auth.register.%", "auth.password.reset"),
        50,
        15,
        False,
    ),
    AlertRule("RATE_LIMIT_BURST", ("auth.rate_limited.%",), 20, 15, False),
    AlertRule("RECOVERY_ABUSE", ("auth.rate_limited.password/%",), 5, 60, False),
    AlertRule("STEP_UP_REFUSALS", ("auth.step_up", "auth.reauthenticate"), 5, 15, True),
    AlertRule("CONTACT_VERIFY_FAILURES", ("auth.contacts.%",), 5, 15, True),
    AlertRule("PASSWORD_CHANGE_FAILURES", ("auth.password.change",), 5, 15, True),
)


@guarded("platform.security_alert.list")
def list_authentication_alerts(session: Session, context) -> list[dict]:
    """Thresholds crossed in each rule's window, computed from recorded refusals.

    Refusal records are rate limited, so each row also carries how many it stands for.
    """
    require_platform_role(session, context, OWNER, SECURITY)
    return crossed_alerts(session)


def crossed_alerts(session: Session) -> list[dict]:
    """The computation alone, for the server's own notification of authorized operators."""
    model = PlatformSecurityEvent
    now = session.scalar(select(UTC_NOW))
    count = func.count(model.id) + func.coalesce(func.sum(model.suppressed_before), 0)
    alerts: list[dict] = []
    for rule in ALERT_RULES:
        columns = [count, func.min(model.occurred_at), func.max(model.occurred_at)]
        query = select(*([model.actor_id] if rule.per_account else []), *columns).where(
            model.outcome == DENIED,
            model.occurred_at > now - timedelta(minutes=rule.window_minutes),
            or_(*(model.action_code.like(pattern) for pattern in rule.action_like)),
        )
        if rule.per_account:
            query = query.where(model.actor_id.is_not(None)).group_by(model.actor_id)
        for row in session.execute(query.having(count >= rule.threshold)):
            values = list(row)
            actor_id = values.pop(0) if rule.per_account else None
            total, first, last = values
            alerts.append(
                {
                    "alert": rule.code,
                    "user_id": actor_id,
                    "count": int(total),
                    "threshold": rule.threshold,
                    "window_minutes": rule.window_minutes,
                    "first_at": first,
                    "last_at": last,
                }
            )
    return alerts


@guarded("platform.auth_maintenance.list")
def list_maintenance_runs(session: Session, context, *, limit: int = 20) -> list[PlatformSecurityEvent]:
    require_platform_role(session, context, OWNER, SECURITY)
    model = PlatformSecurityEvent
    return _page(session, select(model).where(model.action_code == MAINTENANCE_ACTION), model, limit, 0)
