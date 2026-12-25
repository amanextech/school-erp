"""Unified permission-level delegation service (RBAC-016..020, SCH-014, RBAC-026, AC-023-08).

Single foundation for three delegation kinds stored in ``permission_delegation``:
- ``GENERAL_PERMISSION``: temporary or continuing operational permission delegation.
- ``ACTING_AUTHORITY``: School-scoped temporary acting authority (explicit operational
  permissions only; never transfers governing Principal, system roles, or access_admin.manage).
- ``APPROVAL_AUTHORITY``: delegated approval authority governed by an ``ApprovalPolicyRule``
  with ``allow_delegation = 1``. Never enters the ordinary operational permission union.

Enforces DEC-RBAC-006 / AC-023-08: onward re-delegation from delegated authority is refused.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import Session

from app.approvals.models import ApprovalPolicyRule
from app.audit.denials import guarded
from app.audit.events import tenant_event
from app.audit.models import AuditEvent
from app.authz.access import (
    _held_by,
    current_school_memberships,
    effective_assignments,
    effective_overrides,
    lock_organization,
    not_suspended,
    resolve,
)
from app.authz.clock import Marks, TimeUnverified, assignment_in_force, current_marks
from app.authz.context import AuthContext, ScopeType
from app.authz.delegation_lapse import historical_loss
from app.authz.models import (
    DelegationSource,
    OrganizationMembership,
    Permission,
    PermissionDelegation,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
    UserPermissionOverride,
)
from app.authz.overrides import (
    _evaluate_sod_for_member,
    _validate_scope_and_resource,
)
from app.authz.permissions import (
    ACCESS_ADMIN_PERMISSIONS,
    CATALOGUE,
    GOVERNED_APPROVAL_PERMISSIONS,
    INDEPENDENT_ONLY_PERMISSIONS,
    RESERVED_GOVERNANCE,
    SCHOOL_APPLICABLE,
    is_inactive_school_readable,
)
from app.authz.service import (
    _check_version,
    _owned,
    _require_governing_permission_grantable,
    _user_context,
    _within_ceiling,
)
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE, Organization, School
from app.validation import instant_value, text_value

GENERAL_PERMISSION = "GENERAL_PERMISSION"
ACTING_AUTHORITY = "ACTING_AUTHORITY"
APPROVAL_AUTHORITY = "APPROVAL_AUTHORITY"
VALID_KINDS = frozenset({GENERAL_PERMISSION, ACTING_AUTHORITY, APPROVAL_AUTHORITY})
REVOKED = "REVOKED"


def _delegation_in_force(marks: Marks) -> tuple:
    """Clock-checked validity for PermissionDelegation (monotonic authorization_clock)."""
    if marks.started_through is None:
        return (false(),)
    if marks.verified:
        return (
            PermissionDelegation.starts_at <= marks.started_through,
            or_(
                PermissionDelegation.ends_at.is_(None),
                PermissionDelegation.ends_at > marks.ended_through,
            ),
        )
    return (
        PermissionDelegation.starts_at <= marks.started_through,
        PermissionDelegation.ends_at.is_(None),
    )


def _lifecycle_state(row: PermissionDelegation, marks: Marks) -> str:
    if row.status == REVOKED:
        return "REVOKED"
    if marks.started_through is None:
        return "UNVERIFIED_TIME"
    if row.starts_at > marks.started_through:
        return "SCHEDULED"
    if row.ends_at is not None:
        if marks.ended_through is not None and row.ends_at <= marks.ended_through:
            return "EXPIRED"
        if not marks.verified:
            return "UNVERIFIED_TIME"
    return "ACTIVE"


def _independent_codes(
    session: Session,
    organization_id: int,
    membership_id: int,
    school_id: int | None,
    *,
    resource: tuple[str, int] | None = None,
) -> frozenset[str]:
    """What a member holds now, in their own right, at this scope (``None`` is Trust-wide).

    Derived (delegated) role assignments and delegations never count, and an individual
    DENY removes the permission. It does not call ``resolve``, so it cannot recurse
    through the delegations it is used to judge.
    """
    held = effective_assignments(session, organization_id, OrganizationMembership.id == membership_id)
    if not held:
        return frozenset()
    derived = set(
        session.scalars(
            select(DelegationSource.dependent_assignment_id).where(
                DelegationSource.organization_id == organization_id,
                DelegationSource.dependent_assignment_id.in_([h.assignment_id for h in held]),
            )
        )
    )
    codes: set[str] = set()
    for item in held:
        if item.assignment_id not in derived and (
            item.scope == ScopeType.TENANT.value
            or (school_id is not None and item.school_id == school_id)
        ):
            codes |= item.codes
    user_id = session.scalar(
        select(OrganizationMembership.user_id).where(OrganizationMembership.id == membership_id)
    )
    for override in effective_overrides(session, organization_id, user_id):
        if override.effect != "DENY":
            continue
        if override.scope_type == ScopeType.TENANT.value:
            codes.discard(override.code)
        elif override.school_id == school_id and (
            override.resource_id is None
            or (override.scope_type, override.resource_id) == resource
        ):
            codes.discard(override.code)
    return frozenset(codes)


def _is_school_member(
    session: Session, organization_id: int, school_id: int, membership_id: int, marks: Marks
) -> bool:
    """PO-15: an in-force role at this School. Trust-wide roles alone do not count."""
    linked = current_school_memberships(marks, organization_id, school_id).where(
        RoleAssignment.membership_id == membership_id
    )
    return bool(session.scalar(select(linked.exists())))


def _is_working_member(session: Session, organization_id: int, membership_id: int) -> bool:
    return (
        session.scalar(
            select(OrganizationMembership.id)
            .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.id == membership_id,
                OrganizationMembership.membership_status == ACTIVE,
                UserAccount.account_status == ACTIVE,
                not_suspended(UserAccount.id),
            )
        )
        is not None
    )


def _principal_refusal(
    session: Session,
    organization_id: int,
    school_id: int,
    membership_id: int,
    permission_code: str,
    marks: Marks,
    resource: tuple[str, int] | None,
) -> str | None:
    """PO-13, PO-17, PO-18: why this member cannot be acted for at this School, or None."""
    appointed = set(
        session.scalars(
            select(RoleAssignment.membership_id).where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.school_id == school_id,
                RoleAssignment.is_governing_principal.is_(True),
                RoleAssignment.status == ACTIVE,
                *assignment_in_force(marks),
            )
        )
    )
    if len(appointed) > 1:
        return "PRINCIPAL_AMBIGUOUS"
    if appointed != {membership_id} or not _is_working_member(session, organization_id, membership_id):
        return "PRINCIPAL_NOT_APPOINTED"
    if permission_code not in _independent_codes(
        session, organization_id, membership_id, school_id, resource=resource
    ):
        return "PRINCIPAL_AUTHORITY_LOST"
    return None


def _ineffective_reason(
    session: Session, row: PermissionDelegation, permission_code: str, marks: Marks
) -> str | None:
    """Why an unrevoked, in-date delegation gives nothing now, or ``None`` if it works.

    The one test used both to resolve access and to report a delegation's state.
    Codes name a condition only, never another person's or School's details.
    """
    # PO-20: a continuing delegation that ever lost what it stands on stays lost.
    if row.is_continuing and historical_loss(session, row, permission_code, marks):
        return "AUTHORITY_LAPSED"
    organization_id = row.organization_id
    school_id = None if row.scope_type == ScopeType.TENANT.value else row.school_id
    resource = None if row.resource_id is None else (row.scope_type, row.resource_id)
    if not _is_working_member(session, organization_id, row.recipient_membership_id):
        return "RECIPIENT_INACTIVE"
    inactive_school = False
    if school_id is not None:
        status = session.scalar(
            select(School.status).where(
                School.organization_id == organization_id, School.id == school_id
            )
        )
        inactive_school = status != ACTIVE
        if inactive_school and not is_inactive_school_readable(permission_code):
            return "SCHOOL_INACTIVE"
        if not _is_school_member(
            session, organization_id, school_id, row.recipient_membership_id, marks
        ):
            return "RECIPIENT_NOT_IN_SCHOOL"
    # PO-19, AC-24: the grantor must still be able to make this grant.
    if not _source_still_valid(
        session,
        organization_id,
        row.source_assignment_id,
        permission_code,
        row.source_permission_changed_at,
        row.is_continuing,
    ) or not {"role.assign", permission_code} <= _independent_codes(
        session, organization_id, row.grantor_membership_id, school_id, resource=resource
    ):
        # At an inactive School a School-level grantor keeps view access only: name the cause.
        return "SCHOOL_INACTIVE" if inactive_school else "GRANTOR_AUTHORITY_LOST"
    if row.delegation_kind == ACTING_AUTHORITY:
        return _principal_refusal(
            session,
            organization_id,
            row.school_id,
            row.acting_for_membership_id,
            permission_code,
            marks,
            resource,
        )
    if row.delegation_kind == APPROVAL_AUTHORITY:
        rule = session.get(ApprovalPolicyRule, row.approval_policy_rule_id)
        if rule is None or rule.status != ACTIVE or not rule.allow_delegation:
            return "APPROVAL_RULE_UNAVAILABLE"
        # A School's rule is delegable only at that School, and only while it is in force.
        if rule.scope_type == ScopeType.SCHOOL.value and school_id != rule.school_id:
            return "APPROVAL_RULE_UNAVAILABLE"
        if not _rule_in_force(session, rule, school_id or rule.school_id):
            return "APPROVAL_RULE_UNAVAILABLE"
    return None


def _rule_in_force(session: Session, rule: ApprovalPolicyRule, school_id: int | None) -> bool:
    from app.approvals.service import rule_applies_on
    from app.policies.service import _resolve_local_today

    return rule_applies_on(rule, _resolve_local_today(session, rule.organization_id, school_id))


def _rule_displaced_at(session: Session, rule_id: int, school_id: int | None) -> bool:
    from app.approvals.service import rule_is_displaced
    from app.policies.service import _resolve_local_today

    rule = session.get(ApprovalPolicyRule, rule_id)
    on = _resolve_local_today(session, rule.organization_id, school_id)
    return rule_is_displaced(session, rule, school_id, on)


def _independent_source_assignment(
    session: Session,
    context: AuthContext,
    permission_code: str,
    school_id: int | None,
    *,
    require_durable: bool = False,
) -> tuple[int, datetime | None, datetime]:
    """Find an *independent* (non-delegated) RoleAssignment held by the grantor for ``permission_code``.

    Implements DEC-RBAC-006 / AC-023-08: assignments that have a ``delegation_source`` row
    are derived authority and cannot be used to delegate permissions onward.
    Returns ``(assignment_id, ends_at, source_permission_changed_at)``.
    """
    held = _held_by(session, context)
    if not held:
        raise AccessDenied(f"Not permitted: {permission_code}.")

    delegated_ids = set(
        session.scalars(
            select(DelegationSource.dependent_assignment_id).where(
                DelegationSource.organization_id == context.organization_id,
                DelegationSource.dependent_assignment_id.in_([h.assignment_id for h in held]),
            )
        ).all()
    )

    matching = [
        h
        for h in held
        if permission_code in h.codes
        and (h.scope == ScopeType.TENANT.value or (school_id is not None and h.school_id == school_id))
    ]
    if not matching:
        raise AccessDenied(f"Not permitted: {permission_code}.")

    independent = [h for h in matching if h.assignment_id not in delegated_ids]
    if not independent:
        raise AccessDenied(
            "Onward re-delegation from delegated authority is prohibited.",
            reason="REDELEGATION_FORBIDDEN",
        )
    if require_durable:
        durable = [h for h in independent if h.ends_at is None]
        if not durable:
            raise AccessDenied(
                "Continuing delegation requires durable (non-expiring) independent authority.",
                reason="TEMPORARY_AUTHORITY",
            )
        independent = durable

    best = max(independent, key=lambda h: (h.ends_at is None, h.ends_at or datetime.min))
    return best.assignment_id, best.ends_at, best.changed[permission_code]


def _recipient_denied(session: Session, row: PermissionDelegation, perm_code: str) -> bool:
    user_id = session.scalar(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.id == row.recipient_membership_id
        )
    )
    return any(
        o.effect == "DENY"
        and o.code == perm_code
        and (
            o.scope_type == ScopeType.TENANT.value
            or (
                o.school_id == row.school_id
                and (o.resource_id is None or o.resource_id == row.resource_id)
            )
        )
        for o in effective_overrides(session, row.organization_id, user_id)
    )


def _serialize(
    session: Session,
    row: PermissionDelegation,
    perm_code: str,
    marks: Marks,
    viewing_school_id: int | None = None,
) -> dict[str, Any]:
    state = _lifecycle_state(row, marks)
    ineffective = None
    if state == "ACTIVE":
        ineffective = _ineffective_reason(session, row, perm_code, marks) or (
            "RECIPIENT_RESTRICTED" if _recipient_denied(session, row, perm_code) else None
        )
        if (
            ineffective is None
            and row.delegation_kind == APPROVAL_AUTHORITY
            and _rule_displaced_at(
                session, row.approval_policy_rule_id, row.school_id or viewing_school_id
            )
        ):
            ineffective = "APPROVAL_RULE_UNAVAILABLE"
        if ineffective is not None:
            state = "INEFFECTIVE"
    return {
        "id": row.id,
        "organization_id": row.organization_id,
        "delegation_kind": row.delegation_kind,
        "grantor_membership_id": row.grantor_membership_id,
        "recipient_membership_id": row.recipient_membership_id,
        "permission_code": perm_code,
        "scope_type": row.scope_type,
        "school_id": row.school_id,
        "resource_id": row.resource_id,
        "acting_for_membership_id": row.acting_for_membership_id,
        "approval_policy_rule_id": row.approval_policy_rule_id,
        "approval_target_kind": row.approval_target_kind,
        "approval_action_code": row.approval_action_code,
        "is_continuing": row.is_continuing,
        "source_assignment_id": row.source_assignment_id,
        "starts_at": row.starts_at,
        "ends_at": row.ends_at,
        "reason": row.reason,
        "status": row.status,
        "effective_state": state,
        "ineffective_reason": ineffective,
        "granted_by_user_id": row.granted_by_user_id,
        "revoked_at": row.revoked_at,
        "revoked_by_user_id": row.revoked_by_user_id,
        "revocation_reason": row.revocation_reason,
        "row_version": row.row_version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _source_still_valid(
    session: Session,
    organization_id: int,
    source_assignment_id: int | None,
    perm_code: str,
    source_changed_at: datetime | None,
    is_continuing: bool,
) -> bool:
    """A temporary delegation is tied to the assignment it came from; a continuing one is not.

    The grantor's present standing is checked separately in ``_ineffective_reason`` (PO-19,
    which supersedes AC-017-07).
    """
    if is_continuing or source_assignment_id is None:
        return True
    held = effective_assignments(session, organization_id, RoleAssignment.id == source_assignment_id)
    if not held:
        return False
    h = held[0]
    if perm_code not in h.codes:
        return False
    if source_changed_at is not None and h.changed.get(perm_code) and h.changed[perm_code] > source_changed_at:
        return False
    return True


def effective_delegations(
    session: Session,
    organization_id: int,
    user_id: int,
    *,
    kinds: frozenset[str] = frozenset({GENERAL_PERMISSION, ACTING_AUTHORITY}),
) -> list[tuple[int, str, str, int | None, int | None, str, datetime | None]]:
    """Return active, clock-valid, source-validated delegation tuples for ordinary access.

    By default EXCLUDES ``APPROVAL_AUTHORITY`` so delegated approval never confers
    ordinary operational permissions (AC-SCH-014-08).
    """
    marks = current_marks(session)
    rows = session.execute(
        select(PermissionDelegation, Permission.code)
        .select_from(OrganizationMembership)
        .join(
            PermissionDelegation,
            and_(
                PermissionDelegation.organization_id == OrganizationMembership.organization_id,
                PermissionDelegation.recipient_membership_id == OrganizationMembership.id,
            ),
        )
        .join(Permission, Permission.id == PermissionDelegation.permission_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            PermissionDelegation.status == ACTIVE,
            PermissionDelegation.delegation_kind.in_(kinds),
            *_delegation_in_force(marks),
        )
    ).all()
    out = []
    for row, code in rows:
        if row.scope_type != ScopeType.TENANT.value and code not in SCHOOL_APPLICABLE:
            continue
        if _ineffective_reason(session, row, code, marks) is not None:
            continue
        out.append(
            (
                row.id,
                code,
                row.scope_type,
                row.school_id,
                row.resource_id,
                row.delegation_kind,
                row.ends_at,
            )
        )
    return out


def find_valid_approval_delegation(
    session: Session,
    organization_id: int,
    user_id: int,
    *,
    rule: ApprovalPolicyRule,
    school_id: int | None,
    requester_user_id: int,
) -> int | None:
    """Return a valid ``permission_delegation.id`` authorizing ``user_id`` to decide under ``rule``."""
    if not rule.allow_delegation:
        return None
    marks = current_marks(session)
    grantor_member = OrganizationMembership.__table__.alias("grantor_m")
    rows = session.execute(
        select(PermissionDelegation, Permission.code, grantor_member.c.user_id)
        .select_from(OrganizationMembership)
        .join(
            PermissionDelegation,
            and_(
                PermissionDelegation.organization_id == OrganizationMembership.organization_id,
                PermissionDelegation.recipient_membership_id == OrganizationMembership.id,
            ),
        )
        .join(Permission, Permission.id == PermissionDelegation.permission_id)
        .join(
            grantor_member,
            and_(
                grantor_member.c.organization_id == PermissionDelegation.organization_id,
                grantor_member.c.id == PermissionDelegation.grantor_membership_id,
            ),
        )
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            PermissionDelegation.status == ACTIVE,
            PermissionDelegation.delegation_kind == APPROVAL_AUTHORITY,
            PermissionDelegation.approval_policy_rule_id == rule.id,
            PermissionDelegation.approval_target_kind == rule.target_kind.upper(),
            PermissionDelegation.approval_action_code == rule.action_code.upper(),
            Permission.code == rule.approve_permission,
            *_delegation_in_force(marks),
        )
    ).all()
    for row, code, grantor_uid in rows:
        if grantor_uid == requester_user_id:
            # Requester's own delegation cannot be used to approve their own request.
            continue
        if row.scope_type == ScopeType.SCHOOL.value and row.school_id != school_id:
            continue
        if (
            row.scope_type == ScopeType.TENANT.value
            and rule.scope_type == ScopeType.SCHOOL.value
            and row.school_id is not None
        ):
            continue
        if _ineffective_reason(session, row, code, marks) is not None:
            continue
        did = row.id
        # Respect explicit DENY on recipient for the approve_permission
        recipient_ctx = AuthContext(
            actor_user_id=user_id,
            organization_id=organization_id,
            scope=ScopeType.SCHOOL if school_id is not None else ScopeType.TENANT,
            school_ids=frozenset({school_id}) if school_id is not None else frozenset(),
        )
        acc = resolve(session, recipient_ctx)
        if code in acc.denied_tenant or (school_id is not None and code in acc.denied_schools.get(school_id, ())):
            continue
        return did
    return None


def _is_governed_approval_permission(
    session: Session, organization_id: int, permission_code: str, school_id: int | None = None
) -> bool:
    """True if ``permission_code`` is a governed approval/decision permission.

    Checks both the centralized ``GOVERNED_APPROVAL_PERMISSIONS`` set and any ACTIVE
    ``ApprovalPolicyRule.approve_permission`` configured in this organization
    (RBAC-IMPL-003-R2, AC-R2-01..08).
    """
    if permission_code in GOVERNED_APPROVAL_PERMISSIONS:
        return True
    hit = session.scalar(
        select(ApprovalPolicyRule.id)
        .where(
            ApprovalPolicyRule.organization_id == organization_id,
            ApprovalPolicyRule.status == ACTIVE,
            ApprovalPolicyRule.approve_permission == permission_code,
            # One School's own rule never restricts delegation at another School.
            *(
                []
                if school_id is None
                else [
                    or_(
                        ApprovalPolicyRule.scope_type == ScopeType.TENANT.value,
                        ApprovalPolicyRule.school_id == school_id,
                    )
                ]
            ),
        )
        .limit(1)
    )
    return hit is not None


@authority_operation
@guarded("permission_delegation.grant")
def grant_delegation(
    session: Session,
    context: AuthContext,
    *,
    recipient_membership_id: int,
    permission_code: str,
    scope_type: str,
    school_id: int | None = None,
    resource_id: int | None = None,
    reason: str,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    is_continuing: bool = False,
    delegation_kind: str = GENERAL_PERMISSION,
    acting_for_membership_id: int | None = None,
    approval_policy_rule_id: int | None = None,
) -> dict[str, Any]:
    """Create a GENERAL_PERMISSION, ACTING_AUTHORITY, or APPROVAL_AUTHORITY delegation."""
    _user_context(context)
    if delegation_kind not in VALID_KINDS:
        raise InvalidInput(f"Unsupported delegation_kind: {delegation_kind!r}.")
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Not permitted.")

        grantor_member = session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == org.id,
                OrganizationMembership.user_id == context.actor_user_id,
                OrganizationMembership.membership_status == ACTIVE,
            )
        )
        if grantor_member is None:
            raise AccessDenied("Not permitted.")

        recipient_member = _owned(session, OrganizationMembership, org.id, recipient_membership_id)
        if recipient_member.membership_status != ACTIVE:
            raise Conflict("The recipient member is not active.")
        if recipient_member.id == grantor_member.id:
            raise AccessDenied("Self-delegation is prohibited.", reason="SELF_DELEGATION")

        if permission_code not in CATALOGUE:
            raise InvalidInput(f"Unknown permission code: {permission_code!r}.")
        clean_reason = text_value(reason, "reason", 500)

        target_school = None if scope_type == ScopeType.TENANT.value else school_id
        _validate_scope_and_resource(
            session, org.id, scope_type, school_id, resource_id, permission_code
        )
        # PO-1, PO-16: only an access administrator, in their own right, may delegate.
        access = resolve(session, context)
        access.require("role.assign", target_school)
        _admin_id, admin_ends_at, _ = _independent_source_assignment(
            session, context, "role.assign", target_school, require_durable=is_continuing
        )
        marks = current_marks(session)
        if target_school is not None:
            if _owned(session, School, org.id, target_school).status != ACTIVE:
                raise Conflict("The school is not active.")
            if not _is_school_member(session, org.id, target_school, recipient_member.id, marks):
                raise Conflict("The recipient is not a current member of the school.")

        # Protected governance, approval-authority separation & permission-admin guards
        if delegation_kind in (GENERAL_PERMISSION, ACTING_AUTHORITY) and _is_governed_approval_permission(
            session, org.id, permission_code, target_school
        ):
            raise AccessDenied(
                "Approval-governed permissions cannot be delegated via GENERAL_PERMISSION or "
                "ACTING_AUTHORITY; use APPROVAL_AUTHORITY with an active delegation-enabled "
                "approval policy rule.",
                reason="APPROVAL_AUTHORITY_REQUIRED",
            )
        if permission_code in INDEPENDENT_ONLY_PERMISSIONS:
            raise AccessDenied(
                "This permission is used only from a person's own roles and cannot be delegated.",
                reason="RESERVED_GOVERNANCE",
            )
        if delegation_kind == ACTING_AUTHORITY:
            if is_continuing or ends_at is None:
                raise InvalidInput("Acting authority must be temporary with an explicit ends_at.")
            if acting_for_membership_id is None:
                raise InvalidInput("acting_for_membership_id is required for acting authority.")
            _owned(session, OrganizationMembership, org.id, acting_for_membership_id)
            if scope_type == ScopeType.TENANT.value:
                raise InvalidInput("Acting authority must be School- or resource-scoped.")
            if permission_code in RESERVED_GOVERNANCE or permission_code in ACCESS_ADMIN_PERMISSIONS:
                raise AccessDenied(
                    "Acting authority cannot confer reserved governance or permission-administration authority.",
                    reason="RESERVED_GOVERNANCE",
                )
        else:
            _require_governing_permission_grantable(session, context, {permission_code})

        if delegation_kind == ACTING_AUTHORITY:
            refusal = _principal_refusal(
                session,
                org.id,
                target_school,
                acting_for_membership_id,
                permission_code,
                marks,
                None if resource_id is None else (scope_type, resource_id),
            )
            if refusal == "PRINCIPAL_AUTHORITY_LOST":
                raise AccessDenied(
                    "The Principal does not hold this permission.", reason="PRINCIPAL_AUTHORITY"
                )
            if refusal == "PRINCIPAL_AMBIGUOUS":
                raise Conflict("The school has more than one governing Principal in force.")
            if refusal is not None:
                raise Conflict("Acting authority must be for the school's appointed governing Principal.")

        rule: ApprovalPolicyRule | None = None
        if delegation_kind == APPROVAL_AUTHORITY:
            if approval_policy_rule_id is None:
                raise InvalidInput("approval_policy_rule_id is required for approval delegation.")
            rule = _owned(session, ApprovalPolicyRule, org.id, approval_policy_rule_id)
            if rule.status != ACTIVE:
                raise Conflict("Approval policy rule is not ACTIVE.")
            if not rule.allow_delegation:
                raise Conflict("The governing approval policy rule does not permit delegation.")
            if rule.scope_type == ScopeType.SCHOOL.value and (
                scope_type != ScopeType.SCHOOL.value or target_school != rule.school_id
            ):
                raise Conflict("A School approval rule can only be delegated at its own School.")
            from app.policies.service import _resolve_local_today

            if rule.effective_to is not None and rule.effective_to <= _resolve_local_today(
                session, org.id, target_school
            ):
                raise Conflict("Approval policy rule is no longer in force.")
            if rule.approve_permission != permission_code:
                raise InvalidInput(
                    f"permission_code must match the rule's approve_permission ({rule.approve_permission!r})."
                )
            if rule.scope_type == ScopeType.TENANT.value and scope_type != ScopeType.TENANT.value:
                # Mandatory Trust approval rules cannot be weakened at School scope.
                if rule.is_mandatory:
                    raise AccessDenied(
                        "School-level delegation cannot override a mandatory Trust approval policy.",
                        reason="MANDATORY_TRUST_POLICY",
                    )

        # Verify independent non-delegated authority (DEC-RBAC-006 / AC-023-08)
        src_assign_id, src_ends_at, src_changed_at = _independent_source_assignment(
            session,
            context,
            permission_code,
            target_school,
            require_durable=is_continuing,
        )
        _within_ceiling(access, {permission_code}, target_school)

        marks = current_marks(session)
        if marks.started_through is None:
            raise TimeUnverified("Time cannot be verified for permission delegation.")
        starts_at = None if starts_at is None else instant_value(starts_at, "starts_at")
        ends_at = None if ends_at is None else instant_value(ends_at, "ends_at")
        eff_start = starts_at or marks.started_through
        if is_continuing:
            if ends_at is not None:
                raise InvalidInput("Continuing delegation must not specify ends_at.")
        else:
            if ends_at is None:
                raise InvalidInput("Temporary delegation requires ends_at.")
            if not marks.verified:
                raise TimeUnverified("Time cannot be verified for temporary delegation.")
            if ends_at <= max(marks.ended_through, eff_start):
                raise InvalidInput("ends_at must be in the future and after starts_at.")
            if admin_ends_at is not None and ends_at > admin_ends_at:
                raise AccessDenied(
                    f"Your authority to delegate ends at {admin_ends_at:%Y-%m-%d %H:%M:%S} UTC;"
                    " delegation must end no later.",
                    reason="TEMPORARY_AUTHORITY",
                )
            if src_ends_at is not None and ends_at > src_ends_at:
                raise AccessDenied(
                    f"Your authority ends at {src_ends_at:%Y-%m-%d %H:%M:%S} UTC; delegation must end no later.",
                    reason="TEMPORARY_AUTHORITY",
                )

        # SoD check for ordinary/acting delegations (never grants operational perms for APPROVAL_AUTHORITY)
        advisory_sod: list[dict[str, Any]] = []
        if delegation_kind in (GENERAL_PERMISSION, ACTING_AUTHORITY):
            mandatory_sod, advisory_sod = _evaluate_sod_for_member(
                session, org.id, recipient_member.user_id, target_school, extra_allow=permission_code
            )
            if mandatory_sod:
                raise Conflict(
                    f"Mandatory separation-of-duties conflict: {mandatory_sod[0]['rule_code']}."
                )

        perm_id = session.scalar(select(Permission.id).where(Permission.code == permission_code))
        row = PermissionDelegation(
            organization_id=org.id,
            delegation_kind=delegation_kind,
            grantor_membership_id=grantor_member.id,
            recipient_membership_id=recipient_member.id,
            permission_id=perm_id,
            scope_type=scope_type,
            school_id=school_id,
            resource_id=resource_id,
            acting_for_membership_id=acting_for_membership_id if delegation_kind == ACTING_AUTHORITY else None,
            approval_policy_rule_id=rule.id if rule is not None else None,
            approval_target_kind=rule.target_kind.upper() if rule is not None else None,
            approval_action_code=rule.action_code.upper() if rule is not None else None,
            is_continuing=is_continuing,
            source_assignment_id=src_assign_id,
            source_permission_changed_at=src_changed_at,
            starts_at=eff_start,
            ends_at=ends_at,
            reason=clean_reason,
            status=ACTIVE,
            granted_by_user_id=context.actor_user_id,
        )
        session.add(row)
        session.flush()
        tenant_event(
            session,
            context,
            f"permission_delegation.{delegation_kind.lower()}.granted",
            row,
            changes={
                "delegation_kind": delegation_kind,
                "grantor_membership_id": grantor_member.id,
                "recipient_membership_id": recipient_member.id,
                "permission_code": permission_code,
                "scope_type": scope_type,
                "school_id": school_id,
                "resource_id": resource_id,
                "is_continuing": is_continuing,
                "ends_at": ends_at,
                "reason": clean_reason,
            },
        )
        result = _serialize(session, row, permission_code, marks)
        result["advisory_sod_warnings"] = advisory_sod
        return result


def _revocation_rule(session: Session, context: AuthContext):
    """PO-6, PO-14, PO-19: the original grantor while still associated, or an access
    administrator at the scope. A delegation made on Trust authority needs Trust authority.

    Returns ``may(row, source_scope)``, answering each distinct scope once."""
    organization_id = context.organization_id
    actor = session.scalar(
        select(OrganizationMembership.id).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == context.actor_user_id,
            OrganizationMembership.membership_status == ACTIVE,
        )
    )
    cache: dict[tuple, bool] = {}

    def decide(mine: bool, trust_level: bool, target_school: int | None) -> bool:
        if mine:
            if trust_level:
                held = effective_assignments(session, organization_id, OrganizationMembership.id == actor)
                if any(item.scope == ScopeType.TENANT.value for item in held):
                    return True
            elif _is_school_member(session, organization_id, target_school, actor, current_marks(session)):
                return True
        return resolve(session, context).allows("role.assign", target_school) and (
            "role.assign" in _independent_codes(session, organization_id, actor, target_school)
        )

    def may(row: PermissionDelegation, source_scope: str | None) -> bool:
        if actor is None:
            return False
        trust_level = ScopeType.TENANT.value in (row.scope_type, source_scope)
        key = (actor == row.grantor_membership_id, trust_level, None if trust_level else row.school_id)
        if key not in cache:
            cache[key] = decide(*key)
        return cache[key]

    return may


def _source_scopes(session: Session, organization_id: int, rows) -> dict[int, str]:
    ids = {row.source_assignment_id for row in rows if row.source_assignment_id is not None}
    if not ids:
        return {}
    return dict(
        session.execute(
            select(RoleAssignment.id, RoleAssignment.scope_type).where(
                RoleAssignment.organization_id == organization_id, RoleAssignment.id.in_(ids)
            )
        ).all()
    )


def _require_may_revoke(
    session: Session, context: AuthContext, row: PermissionDelegation
) -> None:
    scopes = _source_scopes(session, context.organization_id, [row])
    if not _revocation_rule(session, context)(row, scopes.get(row.source_assignment_id)):
        raise AccessDenied("Not permitted.")


@authority_operation
@guarded("permission_delegation.revoke")
def revoke_delegation(
    session: Session,
    context: AuthContext,
    *,
    delegation_id: int,
    expected_row_version: int,
    reason: str,
    delegation_kind: str | None = None,
    school_id: int | None = None,
) -> dict[str, Any]:
    """``delegation_kind`` and ``school_id`` bind a route: a row that does not match them
    is reported as not found."""
    _user_context(context)
    clean_reason = text_value(reason, "reason", 500)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Not permitted.")
        row = _owned(session, PermissionDelegation, org.id, delegation_id)
        if (delegation_kind is not None and row.delegation_kind != delegation_kind) or (
            school_id is not None and row.school_id != school_id
        ):
            raise NotFound("PermissionDelegation not found.")
        perm_code = session.scalar(select(Permission.code).where(Permission.id == row.permission_id))
        _require_may_revoke(session, context, row)
        _check_version(row, expected_row_version)
        if row.status != ACTIVE:
            raise Conflict("Delegation is already revoked.")
        now = session.scalar(select(UTC_NOW))
        row.status = REVOKED
        row.revoked_at = now
        row.revoked_by_user_id = context.actor_user_id
        row.revocation_reason = clean_reason
        session.flush()
        tenant_event(
            session,
            context,
            f"permission_delegation.{row.delegation_kind.lower()}.revoked",
            row,
            changes={"permission_code": perm_code, "reason": clean_reason},
        )
        return _serialize(session, row, perm_code, current_marks(session))


def list_delegations(
    session: Session,
    context: AuthContext,
    *,
    delegation_kind: str | None = None,
    recipient_membership_id: int | None = None,
    school_id: int | None = None,
    include_revoked: bool = False,
) -> list[dict[str, Any]]:
    _user_context(context)
    access = resolve(session, context)
    if not access.allows("role.view", school_id):
        raise AccessDenied("Not permitted: role.view.")
    marks = current_marks(session)
    stmt = (
        select(PermissionDelegation, Permission.code)
        .join(Permission, Permission.id == PermissionDelegation.permission_id)
        .where(PermissionDelegation.organization_id == context.organization_id)
    )
    if delegation_kind is not None:
        stmt = stmt.where(PermissionDelegation.delegation_kind == delegation_kind)
    if recipient_membership_id is not None:
        stmt = stmt.where(PermissionDelegation.recipient_membership_id == recipient_membership_id)
    if school_id is not None:
        at_school = PermissionDelegation.school_id == school_id
        if delegation_kind == APPROVAL_AUTHORITY:
            # Unrevoked Trust-wide approval delegations reach this School too (filtered below).
            at_school = or_(
                at_school,
                and_(
                    PermissionDelegation.scope_type == ScopeType.TENANT.value,
                    PermissionDelegation.status == ACTIVE,
                ),
            )
        stmt = stmt.where(at_school)
    if not include_revoked:
        stmt = stmt.where(PermissionDelegation.status == ACTIVE)
    rows = session.execute(stmt.order_by(PermissionDelegation.id.desc())).all()
    may_revoke = _revocation_rule(session, context)
    scopes = _source_scopes(session, context.organization_id, [r for r, _ in rows])
    out = []
    for r, code in rows:
        item = _serialize(session, r, code, marks, viewing_school_id=school_id)
        item["can_revoke"] = r.status == ACTIVE and may_revoke(r, scopes.get(r.source_assignment_id))
        if school_id is not None and r.school_id is None:
            rule = session.get(ApprovalPolicyRule, r.approval_policy_rule_id)
            applies = rule is not None and rule.scope_type == ScopeType.TENANT.value
            if not applies or item["effective_state"] not in ("ACTIVE", "SCHEDULED"):
                continue
        out.append(item)
    return out


def list_authorization_audit(
    session: Session,
    context: AuthContext,
    *,
    school_id: int | None = None,
    subject_type: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Scoped authorization audit history for RBAC-026."""
    return search_authorization_audit(
        session, context, school_id=school_id, subject_type=subject_type, limit=limit
    )[0]


def search_authorization_audit(
    session: Session,
    context: AuthContext,
    *,
    school_id: int | None = None,
    subject_type: str | None = None,
    subject_id: int | None = None,
    membership_id: int | None = None,
    role_id: int | None = None,
    actor_user_id: int | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """One page, newest first, and the number of events matching within the caller's scope.

    Member and role filters follow recorded rows (the assignment, override or delegation an
    event is about), never text inside an event.
    """
    _user_context(context)
    if subject_id is not None and subject_type is None:
        raise InvalidInput("subject_id needs subject_type.")
    if from_date is not None and to_date is not None and to_date < from_date:
        raise InvalidInput("to_date must not be before from_date.")
    for value in (from_date, to_date):
        if value is not None and not 2000 <= value.year <= 2999:
            raise InvalidInput("Dates must be between the years 2000 and 2999.")
    access = resolve(session, context)
    if school_id is not None and not access.allows("audit.view", school_id):
        raise AccessDenied("Not permitted: audit.view.")
    trust_wide = school_id is None and access.allows("audit.view")
    allowed_schools = (
        []
        if trust_wide or school_id is not None
        else [sid for sid in access.schools if access.allows("audit.view", sid)]
    )
    if school_id is None and not trust_wide and not allowed_schools:
        raise AccessDenied("Not permitted: audit.view.")
    authz_subjects = (
        "role",
        "role_assignment",
        "user_permission_override",
        "rbac_sod_rule",
        "permission_delegation",
        "approval_request",
        "approval_policy_rule",
        "organization_membership",
        "school",
        "user_invitation",
        "support_access_grant",
        "campus_administrator",
    )
    organization_id = context.organization_id
    conditions = [
        AuditEvent.organization_id == organization_id,
        AuditEvent.subject_kind.in_(authz_subjects),
    ]
    if school_id is not None:
        conditions.append(AuditEvent.school_id == school_id)
    elif not trust_wide:
        conditions.append(AuditEvent.school_id.in_(allowed_schools))
    else:
        denied = access.denied_school_ids("audit.view")
        if denied:
            conditions.append(or_(AuditEvent.school_id.is_(None), AuditEvent.school_id.not_in(denied)))
    if subject_type is not None:
        conditions.append(AuditEvent.subject_kind == subject_type)
    if subject_id is not None:
        conditions.append(AuditEvent.subject_id == subject_id)
    if actor_user_id is not None:
        conditions.append(AuditEvent.actor_id == actor_user_id)
    if from_date is not None or to_date is not None:
        # Calendar dates are the institution's; audit timestamps are UTC.
        zone = None
        if school_id is not None:
            zone = session.scalar(
                select(School.timezone).where(
                    School.organization_id == organization_id, School.id == school_id
                )
            )
        zone = ZoneInfo(
            zone
            or session.scalar(select(Organization.timezone).where(Organization.id == organization_id))
        )

        def starting(day: date) -> datetime:
            return datetime.combine(day, time.min, zone).astimezone(UTC).replace(tzinfo=None)

        if from_date is not None:
            conditions.append(AuditEvent.occurred_at >= starting(from_date))
        if to_date is not None:
            conditions.append(AuditEvent.occurred_at < starting(to_date + timedelta(days=1)))

    def about(kind: str, model, *where):
        ids = select(model.id).where(model.organization_id == organization_id, *where)
        return and_(AuditEvent.subject_kind == kind, AuditEvent.subject_id.in_(ids))

    if membership_id is not None:
        conditions.append(
            or_(
                and_(
                    AuditEvent.subject_kind == "organization_membership",
                    AuditEvent.subject_id == membership_id,
                ),
                about("role_assignment", RoleAssignment, RoleAssignment.membership_id == membership_id),
                about(
                    "user_permission_override",
                    UserPermissionOverride,
                    UserPermissionOverride.membership_id == membership_id,
                ),
                about(
                    "permission_delegation",
                    PermissionDelegation,
                    or_(
                        PermissionDelegation.recipient_membership_id == membership_id,
                        PermissionDelegation.grantor_membership_id == membership_id,
                        PermissionDelegation.acting_for_membership_id == membership_id,
                    ),
                ),
            )
        )
    if role_id is not None:
        conditions.append(
            or_(
                and_(AuditEvent.subject_kind == "role", AuditEvent.subject_id == role_id),
                about("role_assignment", RoleAssignment, RoleAssignment.role_id == role_id),
            )
        )
    total = session.scalar(select(func.count()).select_from(AuditEvent).where(*conditions))
    rows = session.scalars(
        select(AuditEvent)
        .where(*conditions)
        .order_by(AuditEvent.id.desc())
        .limit(min(limit, 500))
        .offset(offset)
    ).all()
    return [
        {
            "id": r.id,
            "occurred_at": r.occurred_at,
            "actor_user_id": r.actor_id,
            "action_code": r.action_code,
            "outcome": r.outcome,
            "school_id": r.school_id,
            "subject_type": r.subject_kind,
            "subject_id": r.subject_id,
            "changes_json": r.changes_json,
        }
        for r in rows
    ], total
