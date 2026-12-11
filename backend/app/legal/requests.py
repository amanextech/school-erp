"""Data-rights and grievance requests (PRIVACY-001 §11).

A signed-in account submits a request about its **own** data, addressed either to
AMANEX for the platform account (``PLATFORM_ACCOUNT``) or to an institution it belongs
or belonged to (``INSTITUTIONAL``). Each request has a reference, a status and an
append-only history that the requester can read in full.

Handling:

* institutional requests by members holding ``privacy_request.view`` / ``.manage`` in
  that organization (existing role checks; platform operators are refused);
* platform-account requests by operators holding ``PLATFORM_PRIVACY``, who see only the
  request and the requester's account identifiers, never institutional records.

Nobody handles their own request. Nothing here exports data automatically or deletes
anything: a resolved erasure request records the decision, and the deletion itself is
a separate, reviewed operation. A ``NOMINATION`` request records the wish; it does not
by itself complete a statutory nomination.
"""

from __future__ import annotations

import re
import secrets
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.denials import record_refusal
from app.audit.events import platform_event, tenant_event
from app.authz.access import resolve
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.legal.models import (
    AWAITING_REQUESTER,
    CLOSED_STATUSES,
    IN_REVIEW,
    INSTITUTIONAL,
    OPEN_STATUSES,
    PLATFORM_ACCOUNT,
    REJECTED,
    REQUEST_CATEGORIES,
    REQUEST_CONTEXTS,
    REQUEST_STATUSES,
    REQUEST_WITHDRAWN,
    RESOLVED,
    SUBMITTED,
    PrivacyRequest,
    PrivacyRequestEvent,
)
from app.organizations._guards import require_active_tenant_user
from app.platform.models import PRIVACY
from app.platform.service import require_platform_role

MAX_OPEN_PER_ACCOUNT = 10
MAX_TEXT = 2000
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

# Handler transitions. The requester may only withdraw, or reply while asked to.
HANDLER_MOVES = {
    SUBMITTED: {IN_REVIEW, AWAITING_REQUESTER, RESOLVED, REJECTED},
    IN_REVIEW: {AWAITING_REQUESTER, RESOLVED, REJECTED},
    AWAITING_REQUESTER: {IN_REVIEW, RESOLVED, REJECTED},
}


def _text(value: object, field: str, *, required: bool) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise InvalidInput(f"{field} must be text.")
    clean = value.replace("\r\n", "\n").strip()
    if not clean:
        if required:
            raise InvalidInput(f"{field} is required.")
        return None
    if len(clean) > MAX_TEXT:
        raise InvalidInput(f"{field} is limited to {MAX_TEXT} characters.")
    if _CONTROL.search(clean):
        raise InvalidInput(f"{field} contains control characters.")
    return clean


def _new_reference() -> str:
    return "PR" + "".join(secrets.choice(_ALPHABET) for _ in range(10))


def _event(
    session: Session,
    request: PrivacyRequest,
    *,
    actor_type: str,
    actor_user_id: int,
    to_status: str,
    from_status: str | None,
    note: str | None,
    correlation_id: str,
) -> None:
    session.add(
        PrivacyRequestEvent(
            request_id=request.id,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            from_status=from_status,
            to_status=to_status,
            note=note,
            correlation_id=correlation_id,
        )
    )


def _set_status(session: Session, request: PrivacyRequest, status: str) -> None:
    # Read the clock first: the query would otherwise autoflush the new status without
    # its closing time and trip ck_privacy_request_closed.
    closed_at = session.scalar(select(UTC_NOW)) if status in CLOSED_STATUSES else None
    request.status = status
    request.closed_at = closed_at


def events_of(session: Session, request_id: int) -> list[PrivacyRequestEvent]:
    return list(
        session.scalars(
            select(PrivacyRequestEvent)
            .where(PrivacyRequestEvent.request_id == request_id)
            .order_by(PrivacyRequestEvent.id)
        )
    )


# --- Requester ------------------------------------------------------------------------


@authority_operation
def submit(
    session: Session,
    user_id: int,
    *,
    category: str,
    processing_context: str,
    details: str,
    organization_id: int | None = None,
    request_key: str | None = None,
    correlation_id: str | None = None,
) -> PrivacyRequest:
    if category not in REQUEST_CATEGORIES:
        raise InvalidInput(f"category must be one of {list(REQUEST_CATEGORIES)}.")
    if processing_context not in REQUEST_CONTEXTS:
        raise InvalidInput(f"processing_context must be one of {list(REQUEST_CONTEXTS)}.")
    if (processing_context == INSTITUTIONAL) != (organization_id is not None):
        raise InvalidInput("organization_id is required for, and only for, INSTITUTIONAL requests.")
    if request_key is not None and (not isinstance(request_key, str) or not _UUID.match(request_key)):
        raise InvalidInput("request_key must be a lowercase UUID.")
    clean = _text(details, "details", required=True)
    correlation_id = correlation_id or str(uuid.uuid4())
    with service_transaction(session):
        if organization_id is not None:
            # Any membership, current or past, relates the person to the institution.
            # Otherwise the organization does not exist for them.
            related = session.scalar(
                select(OrganizationMembership.id)
                .where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.user_id == user_id,
                )
                .limit(1)
            )
            if related is None:
                raise NotFound("Organization not found.")
        session.execute(select(UserAccount.id).where(UserAccount.id == user_id).with_for_update())
        if request_key is not None:
            earlier = session.scalar(
                select(PrivacyRequest).where(
                    PrivacyRequest.user_id == user_id, PrivacyRequest.request_key == request_key
                )
            )
            if earlier is not None:
                same = (
                    earlier.category == category
                    and earlier.processing_context == processing_context
                    and earlier.organization_id == organization_id
                    and earlier.details == clean
                )
                if not same:
                    raise Conflict("request_key was already used for a different request.")
                return earlier
        open_count = session.scalar(
            select(func.count())
            .select_from(PrivacyRequest)
            .where(PrivacyRequest.user_id == user_id, PrivacyRequest.status.in_(OPEN_STATUSES))
        )
        if open_count >= MAX_OPEN_PER_ACCOUNT:
            raise Conflict("Too many open requests; wait for one to be resolved.")
        request = PrivacyRequest(
            reference=_new_reference(),
            user_id=user_id,
            category=category,
            processing_context=processing_context,
            organization_id=organization_id,
            details=clean,
            status=SUBMITTED,
            request_key=request_key,
        )
        session.add(request)
        session.flush()
        _event(
            session,
            request,
            actor_type="REQUESTER",
            actor_user_id=user_id,
            from_status=None,
            to_status=SUBMITTED,
            note=None,
            correlation_id=correlation_id,
        )
        if organization_id is not None:
            context = AuthContext(
                actor_user_id=user_id,
                organization_id=organization_id,
                scope=ScopeType.TENANT,
                correlation_id=correlation_id,
            )
            tenant_event(
                session, context, "privacy_request.submitted", request,
                changes={"category": category},
            )
        else:
            platform_event(
                session, None, "privacy_request.submitted", request,
                changes={"category": category}, correlation_id=correlation_id,
            )
    return request


def list_own(session: Session, user_id: int) -> list[PrivacyRequest]:
    with session.begin():
        return list(
            session.scalars(
                select(PrivacyRequest)
                .where(PrivacyRequest.user_id == user_id)
                .order_by(PrivacyRequest.id.desc())
            )
        )


def get_own(
    session: Session, user_id: int, request_id: int
) -> tuple[PrivacyRequest, list[PrivacyRequestEvent]]:
    with session.begin():
        request = session.get(PrivacyRequest, request_id)
        # Another account's request does not exist for this one.
        if request is None or request.user_id != user_id:
            raise NotFound("Request not found.")
        return request, events_of(session, request.id)


def _own_locked(session: Session, user_id: int, request_id: int, expected: int) -> PrivacyRequest:
    if not isinstance(expected, int) or isinstance(expected, bool) or expected < 1:
        raise InvalidInput("expected_row_version must be a positive integer.")
    request = session.scalar(
        select(PrivacyRequest).where(PrivacyRequest.id == request_id).with_for_update()
    )
    if request is None or request.user_id != user_id:
        raise NotFound("Request not found.")
    if request.row_version != expected:
        raise Conflict("The request was changed; reload it.")
    return request


@authority_operation
def withdraw_own(
    session: Session, user_id: int, request_id: int, *, expected_row_version: int,
    correlation_id: str | None = None,
) -> PrivacyRequest:
    correlation_id = correlation_id or str(uuid.uuid4())
    with service_transaction(session):
        request = _own_locked(session, user_id, request_id, expected_row_version)
        if request.status not in OPEN_STATUSES:
            raise Conflict("The request is already closed.")
        before = request.status
        _set_status(session, request, REQUEST_WITHDRAWN)
        _event(session, request, actor_type="REQUESTER", actor_user_id=user_id,
               from_status=before, to_status=REQUEST_WITHDRAWN, note=None,
               correlation_id=correlation_id)
    return request


@authority_operation
def reply_own(
    session: Session, user_id: int, request_id: int, *, note: str, expected_row_version: int,
    correlation_id: str | None = None,
) -> PrivacyRequest:
    """The requester answers a request for information; it returns to review."""
    clean = _text(note, "note", required=True)
    correlation_id = correlation_id or str(uuid.uuid4())
    with service_transaction(session):
        request = _own_locked(session, user_id, request_id, expected_row_version)
        if request.status != AWAITING_REQUESTER:
            raise Conflict("No reply is awaited on this request.")
        _set_status(session, request, IN_REVIEW)
        _event(session, request, actor_type="REQUESTER", actor_user_id=user_id,
               from_status=AWAITING_REQUESTER, to_status=IN_REVIEW, note=clean,
               correlation_id=correlation_id)
    return request


# --- Institutional handling -----------------------------------------------------------


def _requester(session: Session, user_id: int) -> dict[str, Any]:
    account = session.get(UserAccount, user_id)
    return {
        "user_id": account.id,
        "first_name": account.first_name,
        "last_name": account.last_name,
        "login_email": account.login_email,
    }


def _tenant(session: Session, actor_user_id: int, organization_id: int, action: str, permission: str,
            correlation_id: str | None) -> AuthContext:
    ctx = require_active_tenant_user(
        session,
        actor_user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators cannot handle institutional privacy requests.",
        correlation_id=correlation_id,
    )
    with session.begin():
        allowed = resolve(session, ctx).allows(permission)
    if not allowed:
        record_refusal(session, ctx, action, "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    return ctx


def tenant_list(
    session: Session, *, actor_user_id: int, organization_id: int, status: str | None = None,
    limit: int = 50, offset: int = 0,
) -> tuple[list[PrivacyRequest], int]:
    if status is not None and status not in REQUEST_STATUSES:
        raise InvalidInput("Unknown status.")
    _tenant(session, actor_user_id, organization_id, "privacy_request.list",
            "privacy_request.view", None)
    with session.begin():
        query = select(PrivacyRequest).where(PrivacyRequest.organization_id == organization_id)
        if status is not None:
            query = query.where(PrivacyRequest.status == status)
        rows = list(session.scalars(query.order_by(PrivacyRequest.id.desc())))
    return rows[offset : offset + limit], len(rows)


def tenant_get(
    session: Session, *, actor_user_id: int, organization_id: int, request_id: int,
) -> tuple[PrivacyRequest, list[PrivacyRequestEvent], dict[str, Any]]:
    _tenant(session, actor_user_id, organization_id, "privacy_request.view",
            "privacy_request.view", None)
    with session.begin():
        request = session.get(PrivacyRequest, request_id)
        if request is None or request.organization_id != organization_id:
            raise NotFound("Request not found.")
        return request, events_of(session, request.id), _requester(session, request.user_id)


def _move(
    session: Session, request: PrivacyRequest, *, actor_type: str, actor_user_id: int,
    to_status: str, note: str | None, expected: int, correlation_id: str,
) -> str:
    if request.row_version != expected:
        raise Conflict("The request was changed; reload it.")
    if request.user_id == actor_user_id:
        raise AccessDenied("You cannot handle your own request.", reason="SELF_HANDLING")
    allowed = HANDLER_MOVES.get(request.status, set())
    if to_status not in allowed:
        raise Conflict(f"A {request.status} request cannot become {to_status}.")
    if to_status in (RESOLVED, REJECTED, AWAITING_REQUESTER) and note is None:
        raise InvalidInput("A note for the requester is required.")
    before = request.status
    _set_status(session, request, to_status)
    _event(session, request, actor_type=actor_type, actor_user_id=actor_user_id,
           from_status=before, to_status=to_status, note=note, correlation_id=correlation_id)
    return before


def _check_expected(expected: object) -> int:
    if not isinstance(expected, int) or isinstance(expected, bool) or expected < 1:
        raise InvalidInput("expected_row_version must be a positive integer.")
    return expected


@authority_operation
def tenant_transition(
    session: Session, *, actor_user_id: int, organization_id: int, request_id: int,
    to_status: str, note: str | None, expected_row_version: int,
    correlation_id: str | None = None,
) -> PrivacyRequest:
    expected = _check_expected(expected_row_version)
    clean = _text(note, "note", required=False)
    ctx = _tenant(session, actor_user_id, organization_id, "privacy_request.transition",
                  "privacy_request.manage", correlation_id)
    with service_transaction(session):
        # Re-checked inside the transaction that changes the request.
        if not resolve(session, ctx).allows("privacy_request.manage"):
            raise AccessDenied("Not permitted.")
        request = session.scalar(
            select(PrivacyRequest).where(PrivacyRequest.id == request_id).with_for_update()
        )
        if request is None or request.organization_id != organization_id:
            raise NotFound("Request not found.")
        before = _move(session, request, actor_type="TENANT_USER", actor_user_id=actor_user_id,
                       to_status=to_status, note=clean, expected=expected,
                       correlation_id=ctx.correlation_id)
        tenant_event(session, ctx, "privacy_request.transitioned", request,
                     changes={"status": {"from": before, "to": to_status}})
    return request


# --- Platform-account handling --------------------------------------------------------


def platform_list(
    session: Session, context: PlatformContext, *, status: str | None = None,
    limit: int = 50, offset: int = 0,
) -> tuple[list[PrivacyRequest], int]:
    if status is not None and status not in REQUEST_STATUSES:
        raise InvalidInput("Unknown status.")
    with session.begin():
        require_platform_role(session, context, PRIVACY)
        query = select(PrivacyRequest).where(PrivacyRequest.processing_context == PLATFORM_ACCOUNT)
        if status is not None:
            query = query.where(PrivacyRequest.status == status)
        rows = list(session.scalars(query.order_by(PrivacyRequest.id.desc())))
    return rows[offset : offset + limit], len(rows)


def platform_get(
    session: Session, context: PlatformContext, request_id: int
) -> tuple[PrivacyRequest, list[PrivacyRequestEvent], dict[str, Any]]:
    with session.begin():
        require_platform_role(session, context, PRIVACY)
        request = session.get(PrivacyRequest, request_id)
        # Institutional requests do not exist for platform operators.
        if request is None or request.processing_context != PLATFORM_ACCOUNT:
            raise NotFound("Request not found.")
        return request, events_of(session, request.id), _requester(session, request.user_id)


@authority_operation
def platform_transition(
    session: Session, context: PlatformContext, *, request_id: int, to_status: str,
    note: str | None, expected_row_version: int,
) -> PrivacyRequest:
    expected = _check_expected(expected_row_version)
    clean = _text(note, "note", required=False)
    with service_transaction(session):
        require_platform_role(session, context, PRIVACY)
        request = session.scalar(
            select(PrivacyRequest).where(PrivacyRequest.id == request_id).with_for_update()
        )
        if request is None or request.processing_context != PLATFORM_ACCOUNT:
            raise NotFound("Request not found.")
        before = _move(session, request, actor_type="PLATFORM_OPERATOR",
                       actor_user_id=context.actor_user_id, to_status=to_status, note=clean,
                       expected=expected, correlation_id=context.correlation_id)
        platform_event(session, context, "privacy_request.transitioned", request,
                       changes={"status": {"from": before, "to": to_status}})
    return request
