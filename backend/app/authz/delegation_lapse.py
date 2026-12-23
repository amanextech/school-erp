"""PO-20: a continuing delegation never revives after a qualifying loss of authority.

Two layers, both without new schema:

- ``historical_loss`` reads records that cannot be rewritten (assignment and override
  periods, emergency suspensions, the account status audit) and finds a loss that
  happened at any time since the delegation was made. It never writes.
- ``ending_lapsed`` wraps a change that can remove authority and ends, in the same
  transaction, the continuing delegations that change stopped from working.

Temporary delegations and acting authority are not covered (PO-20A). Recipient account
suspension, recipient DENY, School inactivity, a disabled approval rule and an
unverified clock are not losses (PO-20C): they are never consulted here.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.audit.models import PlatformAuditEvent
from app.authz.clock import Marks, TimeUnverified, current_marks
from app.authz.context import ScopeType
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
from app.authz.permissions import SCHOOL_APPLICABLE
from app.db.columns import UTC_NOW
from app.platform.models import EmergencySuspension

ACTIVE, INACTIVE, REVOKED = "ACTIVE", "INACTIVE", "REVOKED"
ADMINISTER = "role.assign"

GRANTOR_MEMBERSHIP = "GRANTOR_MEMBERSHIP"
GRANTOR_ACCOUNT = "GRANTOR_ACCOUNT_SUSPENSION"
GRANTOR_SUSPENSION = "GRANTOR_SUSPENSION"
GRANTOR_ADMINISTRATION = "GRANTOR_ADMINISTRATION"
GRANTOR_PERMISSION = "GRANTOR_PERMISSION"
RECIPIENT_MEMBERSHIP = "RECIPIENT_MEMBERSHIP"
RECIPIENT_SCHOOL = "RECIPIENT_SCHOOL_MEMBERSHIP"

HISTORICAL = "HISTORICAL_LOSS_RECORDED"
CHANGE = "AUTHORITY_CHANGE"


@dataclass(frozen=True)
class _Assignment:
    scope: str
    school_id: int | None
    starts_at: datetime
    created_at: datetime
    ends_at: datetime | None
    status: str
    updated_at: datetime
    role_active: bool
    codes: frozenset[str]

    def covered(self, instant: datetime) -> bool:
        """Was it in force then? It cannot have applied before it existed."""
        return (
            max(self.starts_at, self.created_at) <= instant
            and (self.ends_at is None or instant < self.ends_at)
            and (self.status == ACTIVE or instant < self.updated_at)
        )

    def in_force(self, marks: Marks) -> bool:
        """Is it in force now? An end that is not yet proven passed does not count as loss."""
        return (
            self.status == ACTIVE
            and self.starts_at <= marks.started_through
            and (self.ends_at is None or self.ends_at > marks.ended_through)
        )


def _assignments(session: Session, organization_id: int, membership_id: int) -> list[_Assignment]:
    """A member's own role assignments, past ones included. Derived ones never count."""
    derived = select(DelegationSource.dependent_assignment_id).where(
        DelegationSource.organization_id == organization_id
    )
    rows = session.execute(
        select(RoleAssignment, Role.status)
        .join(Role, (Role.organization_id == RoleAssignment.organization_id)
              & (Role.id == RoleAssignment.role_id))
        .where(
            RoleAssignment.organization_id == organization_id,
            RoleAssignment.membership_id == membership_id,
            RoleAssignment.id.not_in(derived),
        )
    ).all()
    codes: dict[int, set[str]] = {}
    for role_id, code in session.execute(
        select(RolePermission.role_id, Permission.code)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            RolePermission.organization_id == organization_id,
            RolePermission.role_id.in_({a.role_id for a, _ in rows}),
            RolePermission.grant_status == ACTIVE,
        )
    ):
        codes.setdefault(role_id, set()).add(code)
    return [
        _Assignment(a.scope_type, a.school_id, a.starts_at, a.created_at, a.ends_at, a.status,
                    a.updated_at, status == ACTIVE, frozenset(codes.get(a.role_id, ())))
        for a, status in rows
    ]


def _school_of(row: PermissionDelegation) -> int | None:
    return None if row.scope_type == ScopeType.TENANT.value else row.school_id


def _held(assignments: Iterable[_Assignment], school_id: int | None, test) -> frozenset[str]:
    held: set[str] = set()
    for item in assignments:
        if not item.role_active or not test(item):
            continue
        if item.scope == ScopeType.TENANT.value:
            held |= item.codes
        elif school_id is not None and item.school_id == school_id:
            held |= item.codes & SCHOOL_APPLICABLE
    return frozenset(held)


def _short_of(held: frozenset[str], code: str) -> str | None:
    if ADMINISTER not in held:
        return GRANTOR_ADMINISTRATION
    return None if code in held else GRANTOR_PERMISSION


def _denials(session: Session, row: PermissionDelegation, code: str):
    """The grantor's restrictions, of any period, that reach this delegation."""
    model = UserPermissionOverride
    school_id = _school_of(row)
    for item, denied in session.execute(
        select(model, Permission.code)
        .join(Permission, Permission.id == model.permission_id)
        .where(
            model.organization_id == row.organization_id,
            model.membership_id == row.grantor_membership_id,
            model.effect == "DENY",
            Permission.code.in_((ADMINISTER, code)),
        )
    ):
        if item.scope_type == ScopeType.TENANT.value or (
            item.school_id == school_id
            and (item.resource_id is None
                 or (item.scope_type, item.resource_id) == (row.scope_type, row.resource_id))
        ):
            yield item, GRANTOR_ADMINISTRATION if denied == ADMINISTER else GRANTOR_PERMISSION


def _member(session: Session, organization_id: int, membership_id: int) -> tuple[str, str, int]:
    return session.execute(
        select(OrganizationMembership.membership_status, UserAccount.account_status, UserAccount.id)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.id == membership_id,
        )
    ).one()


def _coverage_gap(
    session: Session, row: PermissionDelegation, code: str, until: datetime
) -> str | None:
    """A moment, after the delegation was made, at which a required assignment had run out.

    Roles are rewritten in place, so only moments after the latest role edit are judged
    here; earlier ones were recorded by that edit (``ending_lapsed(role_edit=True)``).
    """
    edited = session.scalars(
        select(Role.updated_at).where(
            Role.organization_id == row.organization_id, Role.row_version > 1
        )
    ).all()
    since = max([row.created_at, *edited])
    school_id = _school_of(row)
    grantor = _assignments(session, row.organization_id, row.grantor_membership_id)
    recipient = (
        [] if school_id is None
        else _assignments(session, row.organization_id, row.recipient_membership_id)
    )
    moments = sorted(
        {a.ends_at for a in (*grantor, *recipient)
         if a.ends_at is not None and since < a.ends_at <= until
         and (a.status == ACTIVE or a.ends_at < a.updated_at)}
    )
    for moment in moments:
        cause = _short_of(_held(grantor, school_id, lambda a: a.covered(moment)), code)
        if cause:
            return cause
        if school_id is not None and not any(
            a.role_active and a.scope == ScopeType.SCHOOL.value and a.school_id == school_id
            and a.covered(moment)
            for a in recipient
        ):
            return RECIPIENT_SCHOOL
    return None


def historical_loss(
    session: Session, row: PermissionDelegation, code: str, marks: Marks
) -> str | None:
    """A loss proven by stored records, whether or not authority has since returned."""
    if marks.started_through is None:
        return None
    user_id = _member(session, row.organization_id, row.grantor_membership_id)[2]
    if session.scalar(
        select(EmergencySuspension.id).where(
            EmergencySuspension.user_id == user_id,
            or_(
                EmergencySuspension.status == ACTIVE,
                EmergencySuspension.released_at > row.created_at,
            ),
        ).limit(1)
    ):
        return GRANTOR_SUSPENSION
    for changes in session.scalars(
        select(PlatformAuditEvent.changes_json).where(
            PlatformAuditEvent.action_code == "user_account.status_changed",
            PlatformAuditEvent.subject_id == user_id,
            PlatformAuditEvent.occurred_at > row.created_at,
        )
    ):
        if changes["account_status"]["to"] == INACTIVE:
            return GRANTOR_ACCOUNT
    for item, cause in _denials(session, row, code):
        began = max(item.starts_at, item.created_at)
        if not row.created_at < began <= marks.started_through:
            continue
        if (item.revoked_at is None or item.revoked_at > began) and (
            item.ends_at is None or item.ends_at > began
        ):
            return cause
    return _coverage_gap(session, row, code, marks.ended_through)


def _current_loss(
    session: Session, row: PermissionDelegation, code: str, marks: Marks
) -> str | None:
    """A qualifying condition that is missing now. Time not yet proven is not a loss."""
    if marks.started_through is None:
        return None
    organization_id, school_id = row.organization_id, _school_of(row)
    membership, account, user_id = _member(session, organization_id, row.grantor_membership_id)
    if membership != ACTIVE:
        return GRANTOR_MEMBERSHIP
    if account != ACTIVE:
        return GRANTOR_ACCOUNT
    if session.scalar(
        select(EmergencySuspension.id).where(
            EmergencySuspension.user_id == user_id, EmergencySuspension.status == ACTIVE
        ).limit(1)
    ):
        return GRANTOR_SUSPENSION
    held = _held(
        _assignments(session, organization_id, row.grantor_membership_id),
        school_id,
        lambda a: a.in_force(marks),
    )
    denied = {
        cause
        for item, cause in _denials(session, row, code)
        if item.status == ACTIVE and item.starts_at <= marks.started_through
        and (item.ends_at is None or item.ends_at > marks.ended_through)
    }
    cause = _short_of(held, code) or next(iter(sorted(denied)), None)
    if cause:
        return cause
    if _member(session, organization_id, row.recipient_membership_id)[0] != ACTIVE:
        return RECIPIENT_MEMBERSHIP
    if school_id is not None and not any(
        a.role_active and a.scope == ScopeType.SCHOOL.value and a.school_id == school_id
        and a.in_force(marks)
        for a in _assignments(session, organization_id, row.recipient_membership_id)
    ):
        return RECIPIENT_SCHOOL
    return None


def _continuing(session: Session, organization_ids: Iterable[int]):
    return session.execute(
        select(PermissionDelegation, Permission.code)
        .join(Permission, Permission.id == PermissionDelegation.permission_id)
        .where(
            PermissionDelegation.organization_id.in_(sorted(organization_ids)),
            PermissionDelegation.is_continuing.is_(True),
            PermissionDelegation.status == ACTIVE,
        )
        .order_by(PermissionDelegation.id)
    ).all()


def _end(session: Session, context: object, row, code: str, cause: str, trigger: str) -> None:
    """Keep the record, mark it ended and say that nobody revoked it by hand."""
    now = session.scalar(select(UTC_NOW))
    row.status = REVOKED
    row.revoked_at = now
    row.revoked_by_user_id = context.actor_user_id
    row.revocation_reason = f"Ended automatically (PO-20, {trigger}): {cause}"
    tenant_event(
        session,
        context,
        f"permission_delegation.{row.delegation_kind.lower()}.lapsed",
        row,
        organization_id=row.organization_id,
        changes={"cause": cause, "trigger": trigger, "automatic": True, "permission_code": code},
    )


@contextmanager
def ending_lapsed(
    session: Session, context: object, organization_ids: Iterable[int], *, role_edit: bool = False
) -> Iterator[None]:
    """End, with this change and in its transaction, what the change takes authority from.

    The caller holds the organization lock. Only delegations that worked before the change
    are ended for it, so an earlier or system-made loss is never pinned on this actor.
    A role edit also records past assignment gaps, because it rewrites what they were
    judged by.
    """
    organization_ids = list(organization_ids)
    marks = current_marks(session)
    rows = _continuing(session, organization_ids)
    failing = {
        row.id
        for row, code in rows
        if historical_loss(session, row, code, marks)
        or _current_loss(session, row, code, marks)
    }
    if role_edit and rows:
        if marks.started_through is None:
            raise TimeUnverified("Roles cannot be changed until the time is verified.")
        # An end inside the clock's margin, or past an unverified mark, is not yet proven.
        now = session.scalar(select(UTC_NOW))
        for row, code in rows:
            cause = _coverage_gap(session, row, code, marks.ended_through)
            if cause:
                _end(session, context, row, code, cause, HISTORICAL)
            elif _coverage_gap(session, row, code, now):
                raise TimeUnverified("Roles cannot be changed until the time is verified.")
        session.flush()
    yield
    session.flush()
    marks = current_marks(session)
    for row, code in _continuing(session, organization_ids):
        if row.id not in failing:
            cause = _current_loss(session, row, code, marks)
            if cause:
                _end(session, context, row, code, cause, CHANGE)
