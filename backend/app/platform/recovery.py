"""Recovery of an organization whose only administrator is suspended (M1A-CLOSE-02).

What exists now: an operator records a case, and a second operator, who neither asked
for it nor suspended the account, approves or rejects it. Both steps are audited for
the platform and the organization, and each leaves a notice owed.

What does **not** exist: identity verification and execution. No decision here changes
the suspension, any membership or any role, and there is no way to name a replacement
administrator. They wait for Milestone 1B, which must first authenticate operators,
verify the person's identity by someone other than the requester, and deliver notices
to a contact that does not depend on the suspended account.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import REFUSALS, guarded
from app.audit.events import platform_event, security_change, tenant_event
from app.authz.access import lock_organization
from app.authz.context import PlatformContext
from app.authz.models import OrganizationMembership
from app.authz.service import lacks_administrator_without
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE
from app.platform.models import (
    SECURITY,
    EmergencySuspension,
    NotificationObligation,
    RecoveryCase,
)
from app.platform.service import require_platform_role
from app.validation import code_value, text_value

APPROVED = "APPROVED"
REJECTED = "REJECTED"

_RECORDED = (*REFUSALS, InvalidInput)


def _platform_only(context: object) -> None:
    if type(context) is not PlatformContext:
        raise AccessDenied("A platform context is required.")


def _suspended_administrator(
    session: Session, organization_id: int, suspension: EmergencySuspension
) -> OrganizationMembership:
    """Refuses unless recovery is really needed: never for ordinary account work."""
    if suspension.status != ACTIVE or not lacks_administrator_without(
        session, organization_id, suspension.user_id
    ):
        raise Conflict("Recovery is only for a suspended only administrator.")
    return session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == suspension.user_id,
            OrganizationMembership.membership_status == ACTIVE,
        )
    )


def _record(
    session: Session,
    context: PlatformContext,
    case: RecoveryCase,
    membership: OrganizationMembership,
    action: str,
    event_type: str,
) -> None:
    changes = {
        "recovery_case_id": case.id,
        "case_reference": case.case_reference,
        "status": case.status,
    }
    tenant_event(
        session,
        context,
        action,
        membership,
        organization_id=case.organization_id,
        changes=changes,
    )
    security_change(
        session,
        context,
        case.organization_id,
        "ACCOUNT_RECOVERY",
        action,
        reason=event_type,
    )
    platform_event(
        session,
        context,
        action,
        case,
        organization_id=case.organization_id,
        changes=changes,
    )
    session.add(
        NotificationObligation(
            organization_id=case.organization_id,
            emergency_suspension_id=case.emergency_suspension_id,
            event_type=event_type,
            recovery_case_id=case.id,
        )
    )


@authority_operation
@guarded("emergency_suspension.recovery_request", errors=_RECORDED)
def request_recovery(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int,
    suspension_id: int,
    case_reference: str,
    justification: str,
) -> RecoveryCase:
    """Open a case. It grants nothing, to the requester or anyone else."""
    _platform_only(context)
    case_reference = code_value(case_reference, "case_reference", 80)
    justification = text_value(justification, "justification", 500)
    with service_transaction(session):
        lock_organization(session, organization_id, exclusive=True)
        operator_id = require_platform_role(session, context, SECURITY)
        suspension = session.get(EmergencySuspension, suspension_id, populate_existing=True)
        # Only an organization the suspension told can be recovered through it.
        if suspension is None or not session.scalar(
            select(NotificationObligation.id)
            .where(
                NotificationObligation.organization_id == organization_id,
                NotificationObligation.emergency_suspension_id == suspension_id,
            )
            .limit(1)
        ):
            raise NotFound("Suspension not found.")
        membership = _suspended_administrator(session, organization_id, suspension)
        if session.scalar(
            select(RecoveryCase.id).where(
                RecoveryCase.organization_id == organization_id,
                (RecoveryCase.case_reference == case_reference)
                | (
                    (RecoveryCase.emergency_suspension_id == suspension_id)
                    & (RecoveryCase.status != REJECTED)
                ),
            )
        ):
            raise Conflict("A case is already open, or the reference was used before.")
        case = RecoveryCase(
            organization_id=organization_id,
            emergency_suspension_id=suspension.id,
            suspended_by_operator_id=suspension.suspended_by_operator_id,
            membership_id=membership.id,
            case_reference=case_reference,
            justification=justification,
            requested_by_operator_id=operator_id,
        )
        session.add(case)
        session.flush()
        _record(
            session,
            context,
            case,
            membership,
            "account.recovery_requested",
            "RECOVERY_REQUESTED",
        )
    return case


@authority_operation
@guarded("emergency_suspension.recovery_decide", errors=_RECORDED)
def decide_recovery(
    session: Session,
    context: PlatformContext,
    *,
    case_id: int,
    decision: str,
    reason: str,
) -> RecoveryCase:
    """Approve or reject, once. Approval does not release the suspension."""
    _platform_only(context)
    if decision not in (APPROVED, REJECTED):
        raise InvalidInput("decision must be APPROVED or REJECTED.")
    reason = text_value(reason, "reason", 500)
    if session.in_transaction():
        raise RuntimeError("Service changes need a session with no open transaction.")
    with session.begin():
        require_platform_role(session, context, SECURITY)
        organization_id = session.scalar(
            select(RecoveryCase.organization_id).where(RecoveryCase.id == case_id)
        )
    if organization_id is None:
        raise NotFound("Recovery case not found.")

    with service_transaction(session):
        lock_organization(session, organization_id, exclusive=True)
        operator_id = require_platform_role(session, context, SECURITY)
        case = session.get(RecoveryCase, case_id, populate_existing=True)
        if case.status != "REQUESTED":
            raise Conflict("The case is already decided.")
        if operator_id in (case.requested_by_operator_id, case.suspended_by_operator_id):
            raise AccessDenied(
                "A case is decided by someone who neither asked for it nor suspended the"
                " account.",
                reason="SEPARATION_OF_DUTIES",
            )
        suspension = session.get(
            EmergencySuspension, case.emergency_suspension_id, populate_existing=True
        )
        if decision == APPROVED:
            membership = _suspended_administrator(session, organization_id, suspension)
        else:
            membership = session.get(
                OrganizationMembership, case.membership_id, populate_existing=True
            )
        now = session.scalar(select(UTC_NOW))
        case.status = decision
        case.decided_by_operator_id = operator_id
        case.decided_at = now
        case.decision_reason = reason
        session.flush()
        _record(
            session,
            context,
            case,
            membership,
            f"account.recovery_{decision.lower()}",
            f"RECOVERY_{decision}",
        )
    return case
