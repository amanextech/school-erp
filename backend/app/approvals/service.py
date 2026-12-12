"""Shared approval authority and separation-of-duties service (TRUST-013)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import security_change, tenant_event
from app.approvals.policy import get_policy
from app.approvals.models import (
    APPROVED,
    APPROVAL_STATUSES,
    CANCELLED,
    EXECUTED,
    EXPIRED,
    PENDING,
    REJECTED,
    ApprovalDecision,
    ApprovalRequest,
)
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.db.columns import UTC_NOW
from app.db.transaction import service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE, School
from app.validation import instant_value, text_value


def _tenant_user(context: object) -> AuthContext:
    if type(context) is not AuthContext:
        raise AccessDenied("An authenticated tenant user context is required.")
    return context


def _uuid_str(value: str | None) -> str:
    if value is None:
        return str(uuid.uuid4())
    try:
        return str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError) as error:
        raise InvalidInput("correlation_id must be a UUID.") from error


def _require_active(org) -> None:
    if org.status != ACTIVE:
        raise Conflict("The organization is not active.")


@guarded("approval.request.create")
def create_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_type: str,
    target_kind: str,
    requested_action: str,
    reason: str,
    scope: ScopeType,
    school_id: int | None = None,
    target_id: int | None = None,
    payload: dict[str, Any] | None = None,
    expires_at: datetime | None = None,
    correlation_id: str | None = None,
) -> ApprovalRequest:
    """Create a scoped, idempotent approval request under a registered server policy.

    The approver permission, creator permission, scopes and maximum lifetime come from the
    policy for ``request_type``; the requester cannot supply or change them.
    """
    context = _tenant_user(context)
    if not isinstance(scope, ScopeType) or (scope is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL scope requires school_id; TENANT scope takes none.")
    clean_type = text_value(request_type, "request_type", 64)
    policy = get_policy(clean_type)
    clean_kind = text_value(target_kind, "target_kind", 64)
    clean_action = text_value(requested_action, "requested_action", 64)
    if clean_kind not in policy.target_kinds or clean_action not in policy.actions:
        raise InvalidInput("target_kind or requested_action is not allowed for this request_type.")
    if scope not in policy.scopes:
        raise InvalidInput("This request_type is not available at the requested scope.")
    clean_reason = text_value(reason, "reason", 500)
    corr_id = _uuid_str(correlation_id or context.correlation_id)
    clean_expires = None if expires_at is None else instant_value(expires_at, "expires_at")
    if payload is not None and not isinstance(payload, dict):
        raise InvalidInput("payload must be an object.")

    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        access = resolve(session, context)
        if org is None:
            raise AccessDenied("Not permitted.")
        access.require(policy.create_permission, school_id)
        _require_active(org)
        if school_id is not None:
            school = session.scalar(
                select(School).where(
                    School.organization_id == org.id,
                    School.id == school_id,
                )
            )
            if school is None:
                raise NotFound("School not found.")
            if school.status != ACTIVE:
                raise Conflict("The school is not active.")

        prior = session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.organization_id == org.id,
                ApprovalRequest.correlation_id == corr_id,
            )
        )
        if prior is not None:
            if (
                prior.requested_by_user_id != context.actor_user_id
                or prior.request_type != clean_type
                or prior.target_kind != clean_kind
                or prior.requested_action != clean_action
                or prior.scope_type != scope.value
                or prior.school_id != school_id
            ):
                raise Conflict("correlation_id was already used for a different approval request.")
            return prior

        now = session.scalar(select(UTC_NOW))
        if clean_expires is None:
            clean_expires = now + policy.default_validity
        elif clean_expires <= now:
            raise InvalidInput("expires_at must be in the future.")
        elif clean_expires > now + policy.max_validity:
            raise InvalidInput(
                f"expires_at is later than the {policy.max_validity.days} days this request allows."
            )

        req = ApprovalRequest(
            organization_id=org.id,
            scope_type=scope.value,
            school_id=school_id,
            request_type=clean_type,
            target_kind=clean_kind,
            target_id=target_id,
            requested_action=clean_action,
            payload_json=payload,
            reason=clean_reason,
            required_permission=policy.approve_permission,
            requested_by_user_id=context.actor_user_id,
            status=PENDING,
            expires_at=clean_expires,
            correlation_id=corr_id,
        )
        session.add(req)
        session.flush()
        tenant_event(
            session,
            context,
            "approval_request.created",
            req,
            changes={
                "request_type": clean_type,
                "target_kind": clean_kind,
                "requested_action": clean_action,
                "required_permission": policy.approve_permission,
                "scope_type": scope.value,
                "school_id": school_id,
            },
        )
        return req


def _expire(session: Session, context: AuthContext, req: ApprovalRequest) -> None:
    """Record, once, that a PENDING request ran out of time before any decision."""
    req.status = EXPIRED
    session.add(
        ApprovalDecision(
            organization_id=req.organization_id,
            approval_request_id=req.id,
            actor_user_id=context.actor_user_id,
            decision=EXPIRED,
            remarks="Expired before decision.",
        )
    )
    tenant_event(session, context, "approval_request.expired", req, changes={"status": EXPIRED})


@guarded("approval.request.decide")
def decide_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
    decision: str,
    remarks: str | None = None,
) -> ApprovalRequest:
    """Approve or reject a PENDING approval request with separation of duties."""
    context = _tenant_user(context)
    if decision not in (APPROVED, REJECTED):
        raise InvalidInput("decision must be APPROVED or REJECTED.")
    clean_remarks = None if remarks is None else text_value(remarks, "remarks", 500)

    expired_conflict = False
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == context.organization_id,
                ApprovalRequest.id == request_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        access = resolve(session, context)
        if org is None or not (access.tenant or access.schools):
            raise AccessDenied("Not permitted.")
        if req is None:
            raise NotFound("Approval request not found.")
        _require_active(org)
        if req.requested_by_user_id == context.actor_user_id:
            raise AccessDenied(
                "Requester cannot approve or reject their own request.",
                reason="SELF_APPROVAL_FORBIDDEN",
            )
        access.require(req.required_permission, req.school_id)
        if req.status != PENDING:
            raise Conflict(f"Approval request is already {req.status}.")

        now = session.scalar(select(UTC_NOW))
        if req.expires_at is not None and req.expires_at <= now:
            _expire(session, context, req)
            expired_conflict = True
        else:
            req.status = decision
            req.decided_at = now
            req.decided_by_user_id = context.actor_user_id
            req.decision_remarks = clean_remarks
            session.add(
                ApprovalDecision(
                    organization_id=req.organization_id,
                    approval_request_id=req.id,
                    actor_user_id=context.actor_user_id,
                    decision=decision,
                    remarks=clean_remarks,
                )
            )
            tenant_event(
                session,
                context,
                f"approval_request.{decision.lower()}",
                req,
                changes={"status": decision, "remarks": clean_remarks},
            )
            security_change(
                session,
                context,
                req.organization_id,
                "APPROVAL",
                f"approval_request.{decision.lower()}",
                reason=decision,
                school_id=req.school_id,
            )
    if expired_conflict:
        raise Conflict("Approval request has expired.")
    return req


@guarded("approval.request.cancel")
def cancel_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
    remarks: str | None = None,
) -> ApprovalRequest:
    """Cancel a PENDING approval request (by requester or authorized approver)."""
    context = _tenant_user(context)
    clean_remarks = None if remarks is None else text_value(remarks, "remarks", 500)

    expired_conflict = False
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == context.organization_id,
                ApprovalRequest.id == request_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        access = resolve(session, context)
        if org is None or not (access.tenant or access.schools):
            raise AccessDenied("Not permitted.")
        if req is None:
            raise NotFound("Approval request not found.")
        _require_active(org)
        if req.requested_by_user_id != context.actor_user_id:
            access.require(req.required_permission, req.school_id)
        if req.status != PENDING:
            raise Conflict(f"Approval request is already {req.status}.")
        now = session.scalar(select(UTC_NOW))
        if req.expires_at is not None and req.expires_at <= now:
            _expire(session, context, req)
            expired_conflict = True
        else:
            req.status = CANCELLED
            session.add(
                ApprovalDecision(
                    organization_id=req.organization_id,
                    approval_request_id=req.id,
                    actor_user_id=context.actor_user_id,
                    decision=CANCELLED,
                    remarks=clean_remarks,
                )
            )
            tenant_event(
                session,
                context,
                "approval_request.cancelled",
                req,
                changes={"status": CANCELLED, "remarks": clean_remarks},
            )
    if expired_conflict:
        raise Conflict("Approval request has expired.")
    return req


@guarded("approval.request.execute")
def mark_approval_executed(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
) -> ApprovalRequest:
    """Mark an APPROVED, unexpired request as executed exactly once.

    A rejected, cancelled, expired or pending request, an already executed one, and one
    whose approval has lapsed (``expires_at``) can never be executed. The consuming module
    calls this in the same step that performs the approved action.
    """
    context = _tenant_user(context)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == context.organization_id,
                ApprovalRequest.id == request_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        access = resolve(session, context)
        if org is None or not (access.tenant or access.schools):
            raise AccessDenied("Not permitted.")
        if req is None:
            raise NotFound("Approval request not found.")
        _require_active(org)
        if req.requested_by_user_id != context.actor_user_id:
            access.require(req.required_permission, req.school_id)
        if req.status != APPROVED:
            raise Conflict(f"Only APPROVED requests can be executed (current: {req.status}).")
        if req.executed_at is not None:
            raise Conflict("Approval request has already been executed.")
        now = session.scalar(select(UTC_NOW))
        if req.expires_at is not None and req.expires_at <= now:
            raise Conflict("The approval has expired and can no longer be executed.")
        req.executed_at = now
        req.executed_by_user_id = context.actor_user_id
        session.add(
            ApprovalDecision(
                organization_id=req.organization_id,
                approval_request_id=req.id,
                actor_user_id=context.actor_user_id,
                decision=EXECUTED,
                remarks=None,
            )
        )
        tenant_event(session, context, "approval_request.executed", req, changes={"executed": True})
        return req


def effective_status(req: ApprovalRequest, now: datetime) -> str:
    """What the request is *now*: a PENDING request past its deadline is EXPIRED."""
    if req.status == PENDING and req.expires_at is not None and req.expires_at <= now:
        return EXPIRED
    return req.status


def _visible_to(access, context: AuthContext):
    """SQL for "the caller may see this": their own requests, or ones they may approve."""
    conditions = [ApprovalRequest.requested_by_user_id == context.actor_user_id]
    if access.tenant:
        conditions.append(ApprovalRequest.required_permission.in_(sorted(access.tenant)))
    for school, held in access.schools.items():
        if held:
            conditions.append(
                and_(
                    ApprovalRequest.school_id == school,
                    ApprovalRequest.required_permission.in_(sorted(held)),
                )
            )
    return or_(*conditions)


def list_approval_requests(
    session: Session,
    context: AuthContext,
    *,
    status: str | None = None,
    school_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ApprovalRequest], int]:
    """List approval requests visible to ``context`` (Operations Inbox).

    Visibility, the status filter, ordering, paging and the total are all computed in SQL,
    so the total never counts a request the caller may not see. A PENDING request past its
    deadline is reported (and filtered) as EXPIRED; each row carries ``effective_status``.
    """
    context = _tenant_user(context)
    if status is not None and status not in APPROVAL_STATUSES:
        raise InvalidInput(f"status must be one of {sorted(APPROVAL_STATUSES)}.")
    if not isinstance(limit, int) or not isinstance(offset, int) or limit < 1 or offset < 0:
        raise InvalidInput("limit must be at least 1 and offset at least 0.")
    access = resolve(session, context)
    if not (access.tenant or access.schools):
        raise AccessDenied("Not permitted.")

    now = session.scalar(select(UTC_NOW))
    overdue = and_(
        ApprovalRequest.status == PENDING,
        ApprovalRequest.expires_at.is_not(None),
        ApprovalRequest.expires_at <= now,
    )
    where = [
        ApprovalRequest.organization_id == context.organization_id,
        _visible_to(access, context),
    ]
    if status == PENDING:
        where.append(ApprovalRequest.status == PENDING)
        where.append(~overdue)
    elif status == EXPIRED:
        where.append(or_(ApprovalRequest.status == EXPIRED, overdue))
    elif status is not None:
        where.append(ApprovalRequest.status == status)
    if school_id is not None:
        where.append(ApprovalRequest.school_id == school_id)

    total = session.scalar(select(func.count(ApprovalRequest.id)).where(*where)) or 0
    rows = list(
        session.scalars(
            select(ApprovalRequest)
            .where(*where)
            .order_by(ApprovalRequest.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    for row in rows:
        row.effective_status = effective_status(row, now)
    return rows, total


def get_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
    school_id: int | None = None,
) -> tuple[ApprovalRequest, list[ApprovalDecision]]:
    """Return one approval request and its decision history if authorized."""
    context = _tenant_user(context)
    access = resolve(session, context)
    if not (access.tenant or access.schools):
        raise AccessDenied("Not permitted.")
    query = select(ApprovalRequest).where(
        ApprovalRequest.organization_id == context.organization_id,
        ApprovalRequest.id == request_id,
    )
    if school_id is not None:
        query = query.where(ApprovalRequest.school_id == school_id)
    req = session.scalar(query)
    if req is None:
        raise NotFound("Approval request not found.")
    if req.requested_by_user_id != context.actor_user_id and not access.allows(
        req.required_permission, req.school_id
    ):
        raise AccessDenied("Not permitted.")
    req.effective_status = effective_status(req, session.scalar(select(UTC_NOW)))
    history = list(
        session.scalars(
            select(ApprovalDecision)
            .where(
                ApprovalDecision.organization_id == req.organization_id,
                ApprovalDecision.approval_request_id == req.id,
            )
            .order_by(ApprovalDecision.id.asc())
        ).all()
    )
    return req, history
