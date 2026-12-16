"""What an actor may do, read from the database for each operation.

Effective permission = active account, active membership, an unrevoked role
assignment inside its validity period, an active role, an active permission grant.
Remove any link and the permission is gone from the next operation. An account under
emergency suspension holds nothing.

Delegated authority (``delegation_source``) also needs every assignment it was
derived from to be effective, and never exceeds what those sources still grant. A
source that is suspended pauses it, and it resumes if everything is still in place
(M1A-CLOSE-04). What was removed in between does not come back: a permission counts
for delegated authority only if its grant, on the source's role and on the
delegate's, has not changed since the delegation was made.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.authz.context import AuthContext, ScopeType, SupportContext
from app.authz.models import (
    DelegationSource,
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.authz.permissions import SCHOOL_APPLICABLE, is_inactive_school_readable, SUPPORT_GRANTABLE
from app.db.columns import UTC_NOW
from app.errors import AccessDenied
from app.organizations.models import ACTIVE, Organization, School
from app.platform.models import (
    EmergencySuspension,
    PlatformOperator,
    PlatformRoleAssignment,
    SupportAccessGrant,
    SupportAccessGrantAction,
)


@dataclass(frozen=True)
class Access:
    """Permissions held across the organization, plus extra ones per school."""

    tenant: frozenset[str] = frozenset()
    schools: Mapping[int, frozenset[str]] = field(default_factory=dict)

    def allows(self, permission: str, school_id: int | None = None) -> bool:
        if permission in self.tenant:
            return True
        return school_id is not None and permission in self.schools.get(school_id, ())

    def school_filter(self, permission: str) -> frozenset[int] | None:
        """The schools a listing may include; ``None`` means every school."""
        if permission in self.tenant:
            return None
        return frozenset(i for i, held in self.schools.items() if permission in held)

    def require(self, permission: str, school_id: int | None = None) -> None:
        if not self.allows(permission, school_id):
            raise AccessDenied(f"Not permitted: {permission}.")

    def require_somewhere(self, permission: str) -> None:
        if self.school_filter(permission) == frozenset():
            raise AccessDenied(f"Not permitted: {permission}.")


NOTHING = Access()


def lock_organization(
    session: Session, organization_id: int, *, exclusive: bool
) -> Organization | None:
    """Take the organization's row lock; call before any ordinary read.

    Changes to who may do what take it exclusively. Every other tenant change takes
    it shared, so a revocation waits for work already running and everything after it
    sees the revocation.
    """
    query = select(Organization).where(Organization.id == organization_id)
    query = query.with_for_update(read=not exclusive)
    return session.scalar(query.execution_options(populate_existing=True))


def not_suspended(user_id):
    """SQL condition: no emergency suspension is in force for this user."""
    return ~(
        select(EmergencySuspension.id)
        .where(EmergencySuspension.user_id == user_id, EmergencySuspension.status == ACTIVE)
        .exists()
    )


def assignment_started(now=UTC_NOW):
    """SQL condition: a role assignment's start has arrived.

    A start that is not later than the moment the assignment was recorded was granted with
    immediate effect. It stays in force even if the database clock is later read as earlier than
    that moment, as happens when a host or hypervisor corrects its clock. A start later than
    its record is scheduled, and waits for the clock.
    """
    return or_(
        RoleAssignment.starts_at <= now,
        RoleAssignment.starts_at <= RoleAssignment.created_at,
    )


@dataclass(frozen=True)
class Held:
    """One role assignment that currently works, and what it grants."""

    assignment_id: int
    scope: str
    school_id: int | None
    ends_at: datetime | None
    codes: frozenset[str]
    # When each of those role permissions was last granted or changed.
    changed: Mapping[str, datetime] = field(default_factory=dict)

    def unchanged_since(self, moment: datetime) -> frozenset[str]:
        return frozenset(code for code in self.codes if self.changed[code] <= moment)


def effective_assignments(
    session: Session, organization_id: int, condition, *, _seen: frozenset[int] = frozenset()
) -> list[Held]:
    rows = session.execute(
        select(
            RoleAssignment.id,
            RoleAssignment.scope_type,
            RoleAssignment.school_id,
            RoleAssignment.ends_at,
            School.status,
            Permission.code,
            RolePermission.updated_at,
        )
        .select_from(OrganizationMembership)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .join(
            RoleAssignment,
            and_(
                RoleAssignment.organization_id == OrganizationMembership.organization_id,
                RoleAssignment.membership_id == OrganizationMembership.id,
            ),
        )
        .join(
            Role,
            and_(
                Role.organization_id == RoleAssignment.organization_id,
                Role.id == RoleAssignment.role_id,
            ),
        )
        .join(
            RolePermission,
            and_(
                RolePermission.organization_id == Role.organization_id,
                RolePermission.role_id == Role.id,
            ),
        )
        .join(Permission, Permission.id == RolePermission.permission_id)
        .outerjoin(
            School,
            and_(
                School.organization_id == RoleAssignment.organization_id,
                School.id == RoleAssignment.school_id,
            ),
        )
        .where(
            OrganizationMembership.organization_id == organization_id,
            condition,
            OrganizationMembership.membership_status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
            RoleAssignment.status == ACTIVE,
            assignment_started(),
            or_(RoleAssignment.ends_at.is_(None), RoleAssignment.ends_at > UTC_NOW),
            Role.status == ACTIVE,
            RolePermission.grant_status == ACTIVE,
        )
    )
    found: dict[int, tuple[str, int | None, datetime | None, dict[str, datetime]]] = {}
    for assignment_id, scope, school_id, ends_at, school_status, code, changed in rows:
        if scope == ScopeType.SCHOOL.value:
            if code not in SCHOOL_APPLICABLE:
                continue
            # A school-level role on an inactive school can still look, not act.
            if school_status != ACTIVE and not is_inactive_school_readable(code):
                continue
        found.setdefault(assignment_id, (scope, school_id, ends_at, {}))[3][code] = changed
    if not found:
        return []

    sources: dict[int, set[int]] = {}
    delegated_at: dict[int, datetime] = {}
    for dependent, source, created_at in session.execute(
        select(
            DelegationSource.dependent_assignment_id,
            DelegationSource.source_assignment_id,
            DelegationSource.created_at,
        ).where(
            DelegationSource.organization_id == organization_id,
            DelegationSource.dependent_assignment_id.in_(found),
        )
    ):
        sources.setdefault(dependent, set()).add(source)
        delegated_at[dependent] = min(created_at, delegated_at.get(dependent, created_at))
    for dependent, needed in sources.items():
        granted = (
            None
            if dependent in _seen
            else source_codes(
                session,
                organization_id,
                needed,
                delegated_at[dependent],
                _seen=_seen | {dependent},
            )
        )
        # Without the right to delegate, nothing that was delegated stands.
        if granted is None or "role.assign" not in granted:
            del found[dependent]
            continue
        codes = found[dependent][3]
        for code in list(codes):
            if code not in granted or codes[code] > delegated_at[dependent]:
                del codes[code]
    return [
        Held(assignment_id, scope, school_id, ends_at, frozenset(codes), codes)
        for assignment_id, (scope, school_id, ends_at, codes) in found.items()
    ]


def source_codes(
    session: Session,
    organization_id: int,
    assignment_ids: set[int],
    delegated_at: datetime | None,
    *,
    _seen: frozenset[int] = frozenset(),
) -> frozenset[str] | None:
    """What the source assignments still grant of what they granted when the authority
    was delegated; ``None`` if any of them has stopped working."""
    if not assignment_ids:
        return None
    held = effective_assignments(
        session, organization_id, RoleAssignment.id.in_(assignment_ids), _seen=_seen
    )
    if len(held) != len(assignment_ids):
        return None
    return frozenset().union(*(item.unchanged_since(delegated_at) for item in held))


def _held_by(session: Session, context: AuthContext) -> list[Held]:
    return effective_assignments(
        session, context.organization_id, OrganizationMembership.user_id == context.actor_user_id
    )


def _inactive_school_ids(session: Session, context: AuthContext) -> frozenset[int]:
    if context.scope is not ScopeType.SCHOOL or not context.school_ids:
        return frozenset()
    return frozenset(
        session.scalars(
            select(School.id).where(
                School.organization_id == context.organization_id,
                School.id.in_(context.school_ids),
                School.status != ACTIVE,
            )
        ).all()
    )


def _access_from(
    context: AuthContext,
    held: Iterable[Held],
    *,
    inactive_schools: frozenset[int] = frozenset(),
) -> Access:
    tenant: set[str] = set()
    schools: dict[int, set[str]] = {}
    for item in held:
        if item.scope == ScopeType.TENANT.value:
            tenant |= item.codes
        else:
            schools.setdefault(item.school_id, set()).update(item.codes)

    if context.scope is ScopeType.SCHOOL:
        inherited = tenant & SCHOOL_APPLICABLE
        view_only = frozenset(p for p in inherited if is_inactive_school_readable(p))
        schools = {
            i: (view_only if i in inactive_schools else inherited) | schools.get(i, set())
            for i in context.school_ids
        }
        tenant = set()
    elif context.tenant_only:
        schools = {}
    return Access(
        frozenset(tenant), {i: frozenset(codes) for i, codes in schools.items() if codes}
    )


def durable_access(session: Session, context: AuthContext) -> Access:
    """Only what the actor holds without an end date: what lasting changes may use."""
    return _access_from(
        context,
        [h for h in _held_by(session, context) if h.ends_at is None],
        inactive_schools=_inactive_school_ids(session, context),
    )


def current_school_memberships(organization_id: int, school_id: int):
    """Membership IDs with an enabled, currently effective link to the school."""
    return (
        select(RoleAssignment.membership_id)
        .join(Role, and_(
            Role.organization_id == RoleAssignment.organization_id,
            Role.id == RoleAssignment.role_id,
        ))
        .where(
            RoleAssignment.organization_id == organization_id,
            RoleAssignment.scope_type == ScopeType.SCHOOL.value,
            RoleAssignment.school_id == school_id,
            RoleAssignment.status == ACTIVE,
            Role.status == ACTIVE,
            assignment_started(),
            or_(RoleAssignment.ends_at.is_(None), RoleAssignment.ends_at > UTC_NOW),
        )
    )


def delegation_sources(
    session: Session, context: AuthContext, needed: Iterable[str], school_id: int | None
) -> tuple[set[int], datetime | None]:
    """The actor's assignments that supply ``needed``, preferring the longest lasting,
    and the earliest end among them (``None`` when none of them ends)."""
    held = _held_by(session, context)
    chosen: dict[int, datetime | None] = {}
    for code in sorted(needed):
        providers = [
            h
            for h in held
            if code in h.codes
            and (h.scope == ScopeType.TENANT.value or h.school_id == school_id)
        ]
        if not providers:
            raise AccessDenied(f"Not permitted: {code}.")
        best = max(providers, key=lambda h: (h.ends_at is None, h.ends_at or datetime.min))
        chosen[best.assignment_id] = best.ends_at
    ends = [end for end in chosen.values() if end is not None]
    return set(chosen), min(ends, default=None)


def resolve(session: Session, context: object) -> Access:
    """The actor's access for this request. Unknown context types are refused."""
    if type(context) is AuthContext:
        return _access_from(
            context,
            _held_by(session, context),
            inactive_schools=_inactive_school_ids(session, context),
        )
    if type(context) is SupportContext:
        return _support_access(session, context)
    raise AccessDenied("A tenant authorization context is required.")


def _support_access(session: Session, context: SupportContext) -> Access:
    """Exactly the granted actions, only while every link in the grant still holds."""
    grant = SupportAccessGrant
    found = session.execute(
        select(grant.scope_type, grant.school_id)
        .join(Organization, Organization.id == grant.organization_id)
        .join(PlatformOperator, PlatformOperator.id == grant.operator_id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .where(
            grant.id == context.grant_id,
            grant.organization_id == context.organization_id,
            grant.status == ACTIVE,
            grant.starts_at <= UTC_NOW,
            grant.expires_at > UTC_NOW,
            Organization.status == ACTIVE,
            PlatformOperator.user_id == context.actor_user_id,
            PlatformOperator.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            select(PlatformRoleAssignment.id)
            .where(
                PlatformRoleAssignment.operator_id == PlatformOperator.id,
                PlatformRoleAssignment.status == ACTIVE,
            )
            .exists(),
        )
    ).one_or_none()
    if found is None:
        return NOTHING
    # An operator whose sign-in identity is not yet activated holds no support authority.
    from app.platform.service import operator_identity_pending

    if operator_identity_pending(session, context.actor_user_id):
        return NOTHING
    scope, school_id = found

    # Every assignment the customer authorized the grant with must still work, so
    # withdrawn authority does not revive the grant by being given again.
    sources = session.execute(
        select(DelegationSource.source_assignment_id, DelegationSource.created_at).where(
            DelegationSource.organization_id == context.organization_id,
            DelegationSource.dependent_grant_id == context.grant_id,
        )
    ).all()
    granted = source_codes(
        session,
        context.organization_id,
        {source for source, _ in sources},
        min((created_at for _, created_at in sources), default=None),
    )
    if granted is None or "support_grant.authorize" not in granted:
        return NOTHING

    actions = set(
        session.scalars(
            select(Permission.code)
            .join(SupportAccessGrantAction, SupportAccessGrantAction.permission_id == Permission.id)
            .where(
                SupportAccessGrantAction.organization_id == context.organization_id,
                SupportAccessGrantAction.grant_id == context.grant_id,
            )
        )
    )
    held = frozenset(actions & SUPPORT_GRANTABLE & granted)
    if scope == ScopeType.TENANT.value:
        return Access(tenant=held)
    return Access(schools={school_id: held & SCHOOL_APPLICABLE})
