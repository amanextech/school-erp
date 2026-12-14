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

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.denials import REFUSALS, guarded
from app.audit.events import platform_event, security_change, tenant_event
from app.authn.contracts import EmailDeliveryAdapter
from app.authn.models import AuthSession, UserInvitation
from app.authn.otp import EmailDeliveryError
from app.authn.tokens import generate_token
from app.authz.access import lock_organization
from app.authz.context import PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, Role, RoleAssignment, UserAccount
from app.authz.service import lacks_administrator_without
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE
from app.platform.models import (
    OWNER,
    SECURITY,
    EmergencySuspension,
    NotificationObligation,
    PlatformOperator,
    RecoveryCase,
    SuspensionReview,
)
from app.platform.service import require_platform_role
from app.validation import code_value, email_value, text_value

APPROVED = "APPROVED"
REJECTED = "REJECTED"
EXECUTED = "EXECUTED"
RESTORE_OUTCOME = "RESTORE_ADMINISTRATOR"
REPLACE_OUTCOME = "REPLACE_ADMINISTRATOR"
RECOVERY_EXECUTION_HOURS = 24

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
    outcome: str = RESTORE_OUTCOME,
) -> RecoveryCase:
    """Open a case. It grants nothing, to the requester or anyone else."""
    _platform_only(context)
    if outcome not in (RESTORE_OUTCOME, REPLACE_OUTCOME):
        raise InvalidInput("outcome must be RESTORE_ADMINISTRATOR or REPLACE_ADMINISTRATOR.")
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
            outcome=outcome,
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
        if decision == APPROVED:
            case.execution_expires_at = now + timedelta(hours=RECOVERY_EXECUTION_HOURS)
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


@authority_operation
@guarded("emergency_suspension.recovery_execute", errors=_RECORDED)
def execute_recovery(
    session: Session,
    context: PlatformContext,
    *,
    case_id: int,
    identity_evidence_reference: str,
    reason: str,
    replacement_email: str | None = None,
    email_adapter: EmailDeliveryAdapter | None = None,
) -> RecoveryCase:
    """Execute an approved, unexpired sole-administrator recovery case once with verified identity."""
    _platform_only(context)
    evidence_ref = code_value(identity_evidence_reference, "identity_evidence_reference", 120)
    clean_reason = text_value(reason, "reason", 500)
    clean_replacement = email_value(replacement_email).lower() if replacement_email else None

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
        case = session.scalar(
            select(RecoveryCase)
            .where(RecoveryCase.id == case_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if case is None:
            raise NotFound("Recovery case not found.")
        if case.status != APPROVED:
            raise Conflict("Only an approved recovery case can be executed.")
        now = session.scalar(select(UTC_NOW))
        if case.execution_expires_at is None or case.execution_expires_at <= now:
            raise Conflict("The recovery authorization has expired.")
        if operator_id in (case.requested_by_operator_id, case.suspended_by_operator_id):
            raise AccessDenied(
                "Recovery execution requires an operator who neither requested the case nor suspended the account.",
                reason="SEPARATION_OF_DUTIES",
            )
        suspension = session.scalar(
            select(EmergencySuspension)
            .where(EmergencySuspension.id == case.emergency_suspension_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if suspension is None or suspension.status != ACTIVE:
            raise Conflict("The emergency suspension is no longer active.")
        suspended_membership = _suspended_administrator(session, organization_id, suspension)

        pending_dispatch: tuple[str, str] | None = None
        if case.outcome == RESTORE_OUTCOME:
            account = session.scalar(
                select(UserAccount)
                .where(UserAccount.id == suspension.user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if account is None or account.account_status != ACTIVE or account.verified_email is None:
                raise Conflict("The suspended administrator account does not have an active verified identity.")
            if session.scalar(
                select(PlatformOperator.id).where(PlatformOperator.user_id == account.id).limit(1)
            ):
                raise Conflict("Platform operator accounts cannot be restored as tenant administrators.")
            if operator_id == suspension.suspended_by_operator_id:
                raise AccessDenied("The suspending operator cannot execute restoration release.")
            for sess in session.scalars(
                select(AuthSession)
                .where(AuthSession.user_id == account.id, AuthSession.status == ACTIVE)
                .with_for_update()
            ):
                sess.status = "REVOKED"
                sess.revoked_at = now
                sess.revocation_reason = "RECOVERY_SESSION_RESET"
            review = SuspensionReview(
                emergency_suspension_id=suspension.id,
                suspended_by_operator_id=suspension.suspended_by_operator_id,
                reviewer_operator_id=operator_id,
                outcome="RELEASE",
                reason=f"Recovery {case.case_reference}: {clean_reason}"[:500],
                correlation_id=context.correlation_id,
            )
            session.add(review)
            session.flush()
            suspension.status = "RELEASED"
            suspension.released_at = now
            suspension.released_by_operator_id = operator_id
            suspension.release_review_id = review.id
            suspension.review_note = review.reason
            audit_membership = suspended_membership
        elif case.outcome == REPLACE_OUTCOME:
            if not clean_replacement:
                raise InvalidInput("replacement_email is required for REPLACE_ADMINISTRATOR.")
            if email_adapter is None:
                raise EmailDeliveryError(
                    "Email delivery provider is not configured.",
                    reason="DELIVERY_UNAVAILABLE",
                )
            replacement = session.scalar(
                select(UserAccount)
                .where(func.lower(UserAccount.verified_email) == clean_replacement)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if replacement is None or replacement.account_status != ACTIVE or replacement.verified_email is None:
                raise Conflict("Replacement administrator must hold an active account with a verified email.")
            if replacement.id == suspension.user_id:
                raise Conflict("Replacement administrator must be a different person from the suspended account.")
            if session.scalar(
                select(PlatformOperator.id).where(PlatformOperator.user_id == replacement.id).limit(1)
            ):
                raise Conflict("Platform operators cannot become institutional administrators.")
            existing_mem = session.scalar(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.user_id == replacement.id,
                    OrganizationMembership.membership_status != "REVOKED",
                )
            )
            if existing_mem is not None and existing_mem.membership_status != ACTIVE:
                raise Conflict("Replacement account has a suspended membership in this organization.")
            admin_role = session.scalar(
                select(Role).where(
                    Role.organization_id == organization_id,
                    Role.is_system_role.is_(True),
                    Role.status == ACTIVE,
                )
            )
            if admin_role is None:
                raise Conflict("Organization protected administrator role is not active.")
            plaintext, token_hash = generate_token()
            inv = UserInvitation(
                organization_id=organization_id,
                invited_email=replacement.verified_email.lower(),
                role_id=admin_role.id,
                scope_type=ScopeType.TENANT.value,
                token_hash=token_hash,
                status="PENDING",
                invited_by_user_id=context.actor_user_id,
                expires_at=now + timedelta(hours=RECOVERY_EXECUTION_HOURS),
            )
            session.add(inv)
            session.flush()
            case.replacement_invitation_id = inv.id
            audit_membership = suspended_membership
            pending_dispatch = (replacement.verified_email.lower(), plaintext)
        else:
            raise Conflict("Unsupported recovery case outcome.")

        case.identity_status = "VERIFIED"
        case.identity_evidence_reference = evidence_ref
        case.status = EXECUTED
        case.executed_by_operator_id = operator_id
        case.executed_at = now
        session.flush()
        _record(
            session,
            context,
            case,
            audit_membership,
            "account.recovery_executed",
            "RECOVERY_EXECUTED",
        )
    if pending_dispatch is not None and email_adapter is not None:
        recipient_email, invite_token = pending_dispatch
        result = email_adapter.send_operator_invitation(
            email=recipient_email,
            invitation_token=invite_token,
            expires_in_seconds=RECOVERY_EXECUTION_HOURS * 3600,
        )
        if result.status != "SENT":
            raise EmailDeliveryError(
                "Replacement administrator invitation delivery failed.",
                reason="DELIVERY_FAILED",
            )
    return case


RECOVERY_MAX_PAGE = 100


@guarded("emergency_suspension.recovery_list")
def list_recovery_cases(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[RecoveryCase], int]:
    """List institutional sole-administrator recovery cases for Platform Security/Owner."""
    require_platform_role(session, context, SECURITY, OWNER)
    if not 0 < limit <= RECOVERY_MAX_PAGE or offset < 0:
        raise InvalidInput(f"limit must be 1 to {RECOVERY_MAX_PAGE} and offset not negative.")
    if organization_id is not None and organization_id <= 0:
        raise InvalidInput("organization_id must be positive.")
    if status is not None:
        status = status.strip().upper()
        if status not in ("REQUESTED", APPROVED, REJECTED, EXECUTED):
            raise InvalidInput("status must be REQUESTED, APPROVED, REJECTED, or EXECUTED.")
    conditions = []
    if organization_id is not None:
        conditions.append(RecoveryCase.organization_id == organization_id)
    if status is not None:
        conditions.append(RecoveryCase.status == status)
    count_q = select(func.count()).select_from(RecoveryCase)
    q = select(RecoveryCase).order_by(RecoveryCase.id.desc()).limit(limit).offset(offset)
    if conditions:
        count_q = count_q.where(*conditions)
        q = q.where(*conditions)
    total = int(session.scalar(count_q) or 0)
    return list(session.scalars(q)), total


@guarded("emergency_suspension.recovery_get")
def get_recovery_case(
    session: Session, context: PlatformContext, *, case_id: int
) -> RecoveryCase:
    require_platform_role(session, context, SECURITY, OWNER)
    case = session.get(RecoveryCase, case_id)
    if case is None:
        raise NotFound("Recovery case not found.")
    return case
