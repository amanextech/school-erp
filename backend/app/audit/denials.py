"""Records refused requests, and uses of support access that only read.

A refusal is written on its own connection after the refused work has rolled back,
so it survives, and it never commits anything pending in the caller's session. If it
cannot be written the request stays refused. Evidence of a support read is the
opposite: if it cannot be written the data is not returned.

Where a refusal goes:

* the organization's ``security_event`` only if the actor has a connection to that
  organization (a membership, or a support grant naming them);
* otherwise ``platform_security_event``, so outsiders cannot write into, or learn
  anything about, someone else's organization.

Repeats are rate limited per process (see ``RateLimiter``). Audit records of changes
are never rate limited.
"""

from __future__ import annotations

import inspect
import logging
import threading
import time
import uuid
from functools import wraps

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.models import (
    DENIED,
    SUCCESS,
    AuditEvent,
    PlatformSecurityEvent,
    SecurityEvent,
)
from app.authz.context import AuthContext, PlatformContext, SupportContext
from app.authz.models import OrganizationMembership
from app.errors import AccessDenied, LastAdministrator, NotFound
from app.organizations.models import School
from app.platform.models import PlatformOperator, SupportAccessGrant

logger = logging.getLogger("school_erp.security")

REFUSALS = (AccessDenied, NotFound, LastAdministrator)

ESCALATION_REASONS = frozenset(
    {
        "DELEGATION_CEILING",
        "SELF_ASSIGNMENT",
        "SELF_ROLE_WIDENING",
        "ADMINISTRATOR_ROLE",
        "TEMPORARY_AUTHORITY",
    }
)
_ACTOR_TYPES = {
    AuthContext: "USER",
    PlatformContext: "PLATFORM_OPERATOR",
    SupportContext: "SUPPORT",
}


class RateLimiter:
    """Caps refusal records per window: per identical refusal, per actor and in total.

    What is dropped is counted. The count is carried by the next record of the same kind,
    or written as one aggregate record within ``flush_seconds`` if none follows (AUTH-028).
    At most ``flush_rows`` aggregate records are written per flush and at most
    ``max_pending`` actor-level counts are held; beyond that the actor is dropped, not the
    count. Counts are per process and those not yet flushed are lost on a crash.
    """

    flush_seconds, flush_rows, max_pending = 15.0, 100, 10_000

    def __init__(
        self, *, window: float = 60, per_key: int = 10, per_actor: int = 60, total: int = 600
    ):
        self.window, self.per_key, self.per_actor, self.total = window, per_key, per_actor, total
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self.reset()

    def reset(self) -> None:
        self._started = time.monotonic()
        self._counts: dict[object, int] = {}
        self._suppressed: dict[object, int] = {}
        self._writers: dict[object, object] = {}
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def is_limited(self, actor: object, key: object) -> bool:
        """Return True if ``(actor, key)`` has already reached any bucket limit."""
        with self._lock:
            if time.monotonic() - self._started >= self.window:
                self._started = time.monotonic()
                self._counts.clear()
            buckets = (
                ("total", self.total),
                (("actor", actor), self.per_actor),
                (("key", actor, key), self.per_key),
            )
            return any(self._counts.get(name, 0) >= limit for name, limit in buckets)

    def admit(self, actor: object, key: object, write=None) -> int | None:
        """``None`` to drop the record, else how many were dropped before it.

        ``write(suppressed_before, anonymous) -> bool`` persists an aggregate of drops.
        """
        with self._lock:
            if time.monotonic() - self._started >= self.window:
                self._started = time.monotonic()
                self._counts.clear()
            buckets = (
                ("total", self.total),
                (("actor", actor), self.per_actor),
                (("key", actor, key), self.per_key),
            )
            if any(self._counts.get(name, 0) >= limit for name, limit in buckets):
                entry = (actor, key)
                if entry not in self._suppressed and len(self._suppressed) >= self.max_pending:
                    entry = (None, key)
                if entry not in self._suppressed:
                    logger.warning("Repeated refusals are being rate limited.")
                self._suppressed[entry] = self._suppressed.get(entry, 0) + 1
                if write is not None:
                    self._writers[entry] = (write, entry != (actor, key))
                    self._schedule()
                return None
            for name, _ in buckets:
                self._counts[name] = self._counts.get(name, 0) + 1
            self._writers.pop((actor, key), None)
            return self._suppressed.pop((actor, key), 0)

    def _schedule(self) -> None:
        """Arrange one flush (inside the lock)."""
        if self._timer is None:
            self._timer = threading.Timer(self.flush_seconds, self.flush)
            self._timer.daemon = True
            self._timer.start()

    def flush(self, rows: int | None = None) -> int:
        """Write pending drop counts, largest first. Returns the records written."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            due = sorted(self._writers, key=lambda e: self._suppressed.get(e, 0), reverse=True)
            taken = [
                (entry, self._suppressed.pop(entry, 0), self._writers.pop(entry))
                for entry in due[: rows or self.flush_rows]
            ]
        written = 0
        for entry, count, (write, anonymous) in taken:
            if count and write(count - 1, anonymous):
                written += 1
            elif count:  # keep the count for the next attempt
                with self._lock:
                    self._suppressed[entry] = self._suppressed.get(entry, 0) + count
                    self._writers.setdefault(entry, (write, anonymous))
        with self._lock:
            if self._writers:
                self._schedule()
        return written

LIMITER = RateLimiter()


def guarded(action: str, *, read: bool = False, errors: tuple = REFUSALS):
    """Wrap a service or repository function ``(session, context, ...)``."""

    def decorate(function):
        signature = inspect.signature(function)
        names = list(signature.parameters)
        takes_context = len(names) > 1 and names[1] in ("context", "platform")

        @wraps(function)
        def wrapper(session, *args, **kwargs):
            arguments = signature.bind(session, *args, **kwargs).arguments
            context = arguments.get(names[1]) if takes_context else None
            try:
                result = function(session, *args, **kwargs)
            except errors as error:
                record_refusal(
                    session,
                    context,
                    action,
                    error.reason,
                    arguments.get("school_id"),
                    tool=not takes_context,
                )
                raise
            if read and type(context) is SupportContext:
                _record_support_read(session, context, action, arguments)
            return result

        return wrapper

    return decorate


def _isolated(session: Session) -> Session:
    bind = session.get_bind()
    return Session(getattr(bind, "engine", bind))


def record_refusal(
    session: Session,
    context: object,
    action: str,
    reason: str,
    school_id: object = None,
    *,
    tool: bool = False,
) -> None:
    kind = type(context)
    known = kind in _ACTOR_TYPES
    actor_id = context.actor_user_id if known else None
    organization_id = context.organization_id if kind in (AuthContext, SupportContext) else None
    values = {
        "action_code": action,
        "outcome": DENIED,
        "reason_code": reason,
        "actor_type": _ACTOR_TYPES.get(kind, "SYSTEM" if tool else "UNKNOWN"),
        "actor_id": actor_id,
        "support_grant_id": context.grant_id if kind is SupportContext else None,
        "correlation_id": context.correlation_id if known else str(uuid.uuid4()),
    }
    try:
        bind = session.get_bind()
        engine = getattr(bind, "engine", bind)
    except Exception as error:  # as below: recording never replaces the refusal
        logger.error("A security event could not be recorded: %s", type(error).__name__)
        return

    def write(suppressed_before: int, anonymous: bool = False) -> bool:
        row = values | {"suppressed_before": suppressed_before}
        if anonymous and kind is not SupportContext:
            row |= {"actor_id": None, "actor_type": "UNKNOWN"}
        try:
            with Session(engine) as separate, separate.begin():
                connected = _connected(separate, context)
                category = _category(context, action, reason, school_id, connected)
                if connected:
                    separate.add(
                        SecurityEvent(
                            organization_id=organization_id,
                            school_id=_own_school(separate, organization_id, school_id),
                            category=category,
                            **row,
                        )
                    )
                if not connected or kind is SupportContext:
                    separate.add(
                        PlatformSecurityEvent(
                            requested_organization_id=organization_id, category=category, **row
                        )
                    )
        except Exception as error:  # the refusal stands whether or not it is recorded
            logger.error("A security event could not be recorded: %s", type(error).__name__)
            return False
        return True

    suppressed = LIMITER.admit(actor_id, (organization_id, action, reason), write)
    if suppressed is not None:
        write(suppressed)


def _connected(session: Session, context: object) -> bool:
    if type(context) is AuthContext:
        query = select(OrganizationMembership.id).where(
            OrganizationMembership.organization_id == context.organization_id,
            OrganizationMembership.user_id == context.actor_user_id,
        )
    elif type(context) is SupportContext:
        query = (
            select(SupportAccessGrant.id)
            .join(PlatformOperator, PlatformOperator.id == SupportAccessGrant.operator_id)
            .where(
                SupportAccessGrant.organization_id == context.organization_id,
                SupportAccessGrant.id == context.grant_id,
                PlatformOperator.user_id == context.actor_user_id,
            )
        )
    else:
        return False
    return session.scalar(query.limit(1)) is not None


def _own_school(session: Session, organization_id: int, school_id: object) -> int | None:
    """The school named by the request, only if it really is this organization's."""
    if type(school_id) is not int:
        return None
    return session.scalar(
        select(School.id).where(School.organization_id == organization_id, School.id == school_id)
    )


def _category(context, action: str, reason: str, school_id: object, connected: bool) -> str:
    if reason == "LAST_ADMINISTRATOR":
        return "LAST_ADMINISTRATOR"
    if action.startswith("emergency_suspension."):
        return "EMERGENCY_SUSPENSION"
    if action.startswith("platform.bootstrap"):
        return "BOOTSTRAP"
    if type(context) is SupportContext:
        return "SUPPORT_GRANT"
    if type(context) is PlatformContext or action.startswith("platform."):
        return "PLATFORM_ADMINISTRATION"
    if type(context) is AuthContext and not connected:
        return "CROSS_TENANT"
    if reason in ESCALATION_REASONS:
        return "PRIVILEGE_ESCALATION"
    if action.startswith("role_assignment."):
        return "ROLE_ASSIGNMENT"
    if school_id is not None:
        return "SCHOOL_SCOPE"
    return "PERMISSION"


def _record_support_read(
    session: Session, context: SupportContext, action: str, arguments: dict
) -> None:
    for name, kind in (("school_id", "school"), ("campus_id", "campus"), ("role_id", "role")):
        if type(arguments.get(name)) is int:
            subject_kind, subject_id = kind, arguments[name]
            break
    else:
        subject_kind, subject_id = "organization", context.organization_id
    with _isolated(session) as separate, separate.begin():
        separate.add(
            AuditEvent(
                organization_id=context.organization_id,
                school_id=_own_school(
                    separate, context.organization_id, arguments.get("school_id")
                ),
                actor_type="SUPPORT",
                actor_id=context.actor_user_id,
                support_grant_id=context.grant_id,
                action_code=action,
                subject_kind=subject_kind,
                subject_id=subject_id,
                outcome=SUCCESS,
                correlation_id=context.correlation_id,
            )
        )


def record_auth_security_event(
    session: Session,
    *,
    action_code: str,
    outcome: str,
    reason_code: str,
    actor_type: str = "UNKNOWN",
    actor_id: int | None = None,
    category: str = "AUTHENTICATION",
    correlation_id: str | None = None,
) -> None:
    """Record a privacy-safe authentication security event on an isolated connection."""
    if outcome not in (SUCCESS, DENIED):
        raise ValueError("outcome must be SUCCESS or DENIED.")
    try:
        bind = session.get_bind()
        engine = getattr(bind, "engine", bind)
    except Exception as error:  # as below: recording never replaces the refusal
        logger.error("A security event could not be recorded: %s", type(error).__name__)
        return

    def write(suppressed_before: int, anonymous: bool = False) -> bool:
        try:
            with Session(engine) as separate, separate.begin():
                separate.add(
                    PlatformSecurityEvent(
                        category=category,
                        reason_code=reason_code,
                        actor_type="UNKNOWN" if anonymous else actor_type,
                        actor_id=None if anonymous else actor_id,
                        support_grant_id=None,
                        suppressed_before=suppressed_before,
                        requested_organization_id=None,
                        action_code=action_code,
                        outcome=outcome,
                        correlation_id=correlation_id or str(uuid.uuid4()),
                    )
                )
        except Exception as error:
            logger.error("An auth security event could not be recorded: %s", type(error).__name__)
            return False
        return True

    suppressed = 0
    if outcome == DENIED:
        admitted = LIMITER.admit(actor_id, (category, action_code, reason_code), write)
        if admitted is None:
            return
        suppressed = admitted
    write(suppressed)
