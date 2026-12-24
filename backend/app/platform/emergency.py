"""Emergency security suspension of a customer's user account.

The only way the platform can stop a customer account, and only for a security
emergency. It needs the ``PLATFORM_SECURITY`` role (an owner does not have it by
being an owner), an incident reference and a reason. It gives the operator no access
to any organization and changes nothing the customer owns: the account, memberships
and role assignments stay, and simply do not work until release.

In one transaction: the suspension, platform audit and security events, and for each
affected organization an audit event, a security event and a notification obligation.
If any of them cannot be written, nothing happens.

Review and release (M1A-CLOSE-01): a different operator reviews, within 24 hours, and
decides to continue or to release. Only that decision releases. A missed deadline
shows as overdue and releases nothing. If the suspension leaves an organization with
no administrator, release is refused: that is a recovery (``app.platform.recovery``),
which needs identity verification and is not possible before Milestone 1B.

It is deliberately not blocked by the last-administrator rule: a compromised sole
administrator must still be stoppable. Nothing is delivered to the customer yet, and
nothing here is reachable without authentication, which is Milestone 1B.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.audit.denials import REFUSALS, guarded
from app.audit.events import platform_event, security_change, tenant_event
from app.authn.account_security import end_sessions, supersede_recovery_tokens
from app.authz.access import lock_organization, resolve
from app.authz.delegation_lapse import ending_lapsed
from app.authz.context import AuthContext, PlatformContext
from app.authz.models import OrganizationMembership, UserAccount
from app.authz.service import lacks_administrator_without
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.platform.models import (
    OWNER,
    REVIEW_HOURS,
    SECURITY,
    EmergencySuspension,
    NotificationObligation,
    PlatformOperator,
    SuspensionReview,
)
from app.platform.service import require_platform_role
from app.validation import code_value, text_value

SUSPENDED_EVENT = "EMERGENCY_SUSPENSION"
RELEASED_EVENT = "EMERGENCY_RELEASE"
CONTINUE = "CONTINUE"
RELEASE = "RELEASE"

# Missing justification is a refusal worth recording here.
_RECORDED = (*REFUSALS, InvalidInput)


def _read_first(session: Session, context: object, query) -> list[int]:
    """Which organizations to lock, read in its own transaction after authorizing."""
    if session.in_transaction():
        raise RuntimeError("Service changes need a session with no open transaction.")
    with session.begin():
        require_platform_role(session, context, SECURITY)
        return sorted(set(session.scalars(query)))


def _lock(session: Session, organization_ids: list[int], user_id: int) -> UserAccount:
    for organization_id in organization_ids:
        lock_organization(session, organization_id, exclusive=True)
    account = session.scalar(
        select(UserAccount)
        .where(UserAccount.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if account is None:
        raise NotFound("User not found.")
    return account


def _tell_organizations(
    session: Session,
    context: PlatformContext,
    suspension: EmergencySuspension,
    organization_ids: list[int],
    event_type: str,
    action: str,
    *,
    notify: bool = True,
    details: dict | None = None,
) -> None:
    """Both histories for every affected organization, and by default a notice owed."""
    details = details or {}
    for organization_id in organization_ids:
        membership = session.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == suspension.user_id,
            )
            .order_by(OrganizationMembership.id.desc())
            .limit(1)
        )
        tenant_event(
            session,
            context,
            action,
            membership,
            organization_id=organization_id,
            changes={"incident_reference": suspension.incident_reference, **details},
        )
        security_change(
            session,
            context,
            organization_id,
            "ACCOUNT_SUSPENSION",
            action,
            reason=event_type,
        )
        if notify:
            session.add(
                NotificationObligation(
                    organization_id=organization_id,
                    emergency_suspension_id=suspension.id,
                    event_type=event_type,
                )
            )
    platform_event(
        session,
        context,
        action,
        suspension,
        organization_id=suspension.organization_id,
        changes={
            "incident_reference": suspension.incident_reference,
            "user_id": suspension.user_id,
            "affected_organization_ids": organization_ids,
            "confidential": suspension.confidential,
            **details,
        },
    )


def _void_credentials(session: Session, user_id: int, reason: str, now) -> None:
    end_sessions(session, user_id=user_id, reason=reason, now=now)
    supersede_recovery_tokens(session, user_id=user_id)


@authority_operation
@guarded("emergency_suspension.create", errors=_RECORDED)
def suspend(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int,
    user_id: int,
    incident_reference: str,
    reason: str,
    confidential: bool = False,
) -> EmergencySuspension:
    if type(context) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    incident_reference = code_value(incident_reference, "incident_reference", 80)
    reason = text_value(reason, "reason", 500)
    memberships = select(OrganizationMembership.organization_id).where(
        OrganizationMembership.user_id == user_id,
        OrganizationMembership.membership_status != "REVOKED",
    )
    expected = _read_first(session, context, memberships)

    with service_transaction(session):
        _lock(session, expected, user_id)
        operator_id = require_platform_role(session, context, SECURITY)
        if sorted(set(session.scalars(memberships))) != expected:
            raise ConcurrentUpdate("The user's memberships changed; try again.")
        if session.scalar(select(PlatformOperator.id).where(PlatformOperator.user_id == user_id)):
            raise Conflict("Platform operators are managed by administrative tooling.")
        if organization_id not in expected:
            raise NotFound("That organization has no such member.")
        if session.scalar(
            select(EmergencySuspension.id).where(
                EmergencySuspension.user_id == user_id, EmergencySuspension.status == "ACTIVE"
            )
        ):
            raise Conflict("The account is already suspended.")
        now = session.scalar(select(UTC_NOW))
        suspension = EmergencySuspension(
            created_at=now,
            review_due_at=now + timedelta(hours=REVIEW_HOURS),
            organization_id=organization_id,
            user_id=user_id,
            incident_reference=incident_reference,
            reason=reason,
            confidential=bool(confidential),
            suspended_by_operator_id=operator_id,
        )
        with ending_lapsed(session, context, expected):
            session.add(suspension)
            session.flush()
        _void_credentials(session, user_id, "EMERGENCY_SUSPENSION", now)
        _tell_organizations(
            session,
            context,
            suspension,
            expected,
            SUSPENDED_EVENT,
            "account.emergency_suspended",
        )
    return suspension


@authority_operation
@guarded("emergency_suspension.review", errors=_RECORDED)
def review(
    session: Session,
    context: PlatformContext,
    *,
    suspension_id: int,
    outcome: str,
    reason: str,
) -> SuspensionReview:
    """Record an independent decision. ``RELEASE`` ends the suspension; the customer's
    grants then apply as they are by that time."""
    if type(context) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    if outcome not in (CONTINUE, RELEASE):
        raise InvalidInput("outcome must be CONTINUE or RELEASE.")
    reason = text_value(reason, "reason", 500)
    # A review reaches exactly the organizations the suspension told.
    told = select(NotificationObligation.organization_id).where(
        NotificationObligation.emergency_suspension_id == suspension_id
    )
    organization_ids = _read_first(session, context, told)
    with session.begin():
        user_id = session.scalar(
            select(EmergencySuspension.user_id).where(EmergencySuspension.id == suspension_id)
        )

    with service_transaction(session):
        if user_id is None:
            require_platform_role(session, context, SECURITY)
            raise NotFound("Suspension not found.")
        _lock(session, organization_ids, user_id)
        operator_id = require_platform_role(session, context, SECURITY)
        suspension = session.scalar(
            select(EmergencySuspension)
            .where(EmergencySuspension.id == suspension_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if suspension.status != "ACTIVE":
            raise Conflict("The suspension is already released.")
        if operator_id == suspension.suspended_by_operator_id:
            raise AccessDenied(
                "The operator who suspended the account cannot review it.",
                reason="SEPARATION_OF_DUTIES",
            )
        if outcome == RELEASE and any(
            lacks_administrator_without(session, organization_id, user_id)
            for organization_id in organization_ids
        ):
            raise AccessDenied(
                "This is an organization's only administrator. Release needs a recovery"
                " with verified identity, which is not available yet.",
                reason="RECOVERY_REQUIRED",
            )
        now = session.scalar(select(UTC_NOW))
        decision = SuspensionReview(
            emergency_suspension_id=suspension.id,
            suspended_by_operator_id=suspension.suspended_by_operator_id,
            reviewer_operator_id=operator_id,
            outcome=outcome,
            reason=reason,
            correlation_id=context.correlation_id,
        )
        session.add(decision)
        session.flush()
        released = outcome == RELEASE
        if released:
            suspension.status = "RELEASED"
            suspension.released_at = now
            suspension.released_by_operator_id = operator_id
            suspension.review_note = reason
            suspension.release_review_id = decision.id
            session.flush()
            # Lifting restores eligibility to sign in, never an earlier session or link.
            _void_credentials(session, user_id, "EMERGENCY_RELEASE", now)
        _tell_organizations(
            session,
            context,
            suspension,
            organization_ids,
            RELEASED_EVENT,
            "account.emergency_released" if released else "account.emergency_reviewed",
            notify=released,
            details={
                "outcome": outcome,
                "review_id": decision.id,
                "overdue": now > suspension.review_due_at,
            },
        )
    return decision


def review_state(due_at: datetime | None, first_review_at: datetime | None, now: datetime) -> str:
    """Derived when asked, so a missed deadline shows without any scheduler."""
    if first_review_at is not None:
        late = due_at is not None and first_review_at > due_at
        return "REVIEWED_LATE" if late else "REVIEWED"
    if due_at is None:
        return "NOT_REQUIRED"  # released before reviews existed
    return "OVERDUE" if now > due_at else "PENDING"


def _first_review_at():
    return (
        select(func.min(SuspensionReview.reviewed_at))
        .where(SuspensionReview.emergency_suspension_id == EmergencySuspension.id)
        .scalar_subquery()
    )


@dataclass(frozen=True)
class Overdue:
    """Enough for the platform to chase a review. No reason and no tenant data."""

    suspension_id: int
    organization_id: int
    incident_reference: str
    review_due_at: datetime


@guarded("emergency_suspension.list_overdue")
def list_overdue(
    session: Session,
    context: PlatformContext,
    *,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Overdue], int]:
    """Active suspensions nobody has reviewed in time: bounded, deterministic escalation queue.
    A Platform Owner may see it, but not act without ``PLATFORM_SECURITY``."""
    require_platform_role(session, context, SECURITY, OWNER)
    if not isinstance(limit, int) or not isinstance(offset, int) or not 0 < limit <= 100 or offset < 0:
        raise InvalidInput("limit must be 1 to 100 and offset not negative.")
    item = EmergencySuspension
    unreviewed = ~exists(
        select(SuspensionReview.id).where(SuspensionReview.emergency_suspension_id == item.id)
    )
    where = (item.status == "ACTIVE", item.review_due_at < UTC_NOW, unreviewed)
    total = int(session.scalar(select(func.count()).select_from(item).where(*where)) or 0)
    rows = session.execute(
        select(item.id, item.organization_id, item.incident_reference, item.review_due_at)
        .where(*where)
        .order_by(item.review_due_at, item.id)
        .limit(limit)
        .offset(offset)
    )
    return [Overdue(*row) for row in rows], total


@dataclass(frozen=True)
class CustomerView:
    """What an affected organization sees. Never other organizations."""

    suspension_id: int
    user_id: int
    incident_reference: str
    status: str
    suspended_at: datetime
    released_at: datetime | None
    # Only for the organization whose incident it is, unless marked confidential.
    reason: str | None
    notification_status: str
    review_due_at: datetime | None
    review_state: str


@guarded("emergency_suspension.list")
def list_for_organization(session: Session, context: AuthContext) -> list[CustomerView]:
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can see this.")
    resolve(session, context).require("audit.view")
    rows = session.execute(
        select(
            EmergencySuspension,
            NotificationObligation.status,
            _first_review_at(),
            UTC_NOW,
        )
        .join(
            NotificationObligation,
            NotificationObligation.emergency_suspension_id == EmergencySuspension.id,
        )
        .where(
            NotificationObligation.organization_id == context.organization_id,
            NotificationObligation.event_type == SUSPENDED_EVENT,
        )
        .order_by(EmergencySuspension.id)
        .execution_options(populate_existing=True)
    )
    return [
        CustomerView(
            suspension_id=item.id,
            user_id=item.user_id,
            incident_reference=item.incident_reference,
            status=item.status,
            suspended_at=item.created_at,
            released_at=item.released_at,
            reason=item.reason
            if item.organization_id == context.organization_id and not item.confidential
            else None,
            notification_status=delivery,
            review_due_at=item.review_due_at,
            review_state=review_state(item.review_due_at, reviewed_at, now),
        )
        for item, delivery, reviewed_at, now in rows
    ]


EMERGENCY_MAX_PAGE = 100


def _suspension_dict(
    item: EmergencySuspension, reviewed_at: datetime | None, now: datetime
) -> dict:
    return {
        "id": item.id,
        "organization_id": item.organization_id,
        "user_id": item.user_id,
        "incident_reference": item.incident_reference,
        "reason": item.reason,
        "confidential": bool(item.confidential),
        "status": item.status,
        "suspended_by_operator_id": item.suspended_by_operator_id,
        "created_at": item.created_at,
        "review_due_at": item.review_due_at,
        "review_state": review_state(item.review_due_at, reviewed_at, now),
        "released_at": item.released_at,
        "released_by_operator_id": item.released_by_operator_id,
        "review_note": item.review_note,
        "release_review_id": item.release_review_id,
    }


@guarded("emergency_suspension.platform_list")
def list_suspensions(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """Paginated emergency suspension status list for authorized Platform Security/Owner."""
    require_platform_role(session, context, SECURITY, OWNER)
    if not 0 < limit <= EMERGENCY_MAX_PAGE or offset < 0:
        raise InvalidInput(f"limit must be 1 to {EMERGENCY_MAX_PAGE} and offset not negative.")
    if organization_id is not None and organization_id <= 0:
        raise InvalidInput("organization_id must be positive.")
    if status is not None:
        status = status.strip().upper()
        if status not in ("ACTIVE", "RELEASED"):
            raise InvalidInput("status must be ACTIVE or RELEASED.")

    conditions = []
    if organization_id is not None:
        conditions.append(EmergencySuspension.organization_id == organization_id)
    if status is not None:
        conditions.append(EmergencySuspension.status == status)

    count_q = select(func.count()).select_from(EmergencySuspension)
    if conditions:
        count_q = count_q.where(*conditions)
    total = int(session.scalar(count_q) or 0)

    q = (
        select(EmergencySuspension, _first_review_at(), UTC_NOW)
        .order_by(EmergencySuspension.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if conditions:
        q = q.where(*conditions)
    rows = session.execute(q).all()
    return [_suspension_dict(item, reviewed_at, now) for item, reviewed_at, now in rows], total


@guarded("emergency_suspension.platform_get")
def get_suspension_detail(
    session: Session, context: PlatformContext, *, suspension_id: int
) -> tuple[dict, list[SuspensionReview]]:
    """Retrieve current status and full review history for an emergency suspension."""
    require_platform_role(session, context, SECURITY, OWNER)
    row = session.execute(
        select(EmergencySuspension, _first_review_at(), UTC_NOW).where(
            EmergencySuspension.id == suspension_id
        )
    ).first()
    if row is None:
        raise NotFound("Suspension not found.")
    item, reviewed_at, now = row
    reviews = list(
        session.scalars(
            select(SuspensionReview)
            .where(SuspensionReview.emergency_suspension_id == suspension_id)
            .order_by(SuspensionReview.id.asc())
        )
    )
    return _suspension_dict(item, reviewed_at, now), reviews
