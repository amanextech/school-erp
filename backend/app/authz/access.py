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

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.authz.clock import Marks, assignment_in_force, current_marks
from app.authz.context import AuthContext, ScopeType, SupportContext
from app.authz.models import (
    DelegationSource,
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
    UserPermissionOverride,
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
    """Permissions held across the organization, plus extra ones per school and resource.

    Explicit ``DENY`` overrides always beat role grants and individual ``ALLOW`` additions
    at the same or narrower scope (DEC-RBAC-004 / RBAC-013 / RBAC-015).
    """

    tenant: frozenset[str] = frozenset()
    schools: Mapping[int, frozenset[str]] = field(default_factory=dict)
    independent_tenant: frozenset[str] = frozenset()
    independent_schools: Mapping[int, frozenset[str]] = field(default_factory=dict)
    denied_tenant: frozenset[str] = frozenset()
    denied_schools: Mapping[int, frozenset[str]] = field(default_factory=dict)
    resource_allows: Mapping[tuple[str, int, int], frozenset[str]] = field(default_factory=dict)
    resource_denies: Mapping[tuple[str, int, int], frozenset[str]] = field(default_factory=dict)

    def allows(self, permission: str, school_id: int | None = None) -> bool:
        if permission in self.denied_tenant:
            return False
        if school_id is not None and permission in self.denied_schools.get(school_id, ()):
            return False
        if permission in self.tenant:
            return True
        return school_id is not None and permission in self.schools.get(school_id, ())

    def independent_allows(self, permission: str, school_id: int | None = None) -> bool:
        """True only if ``permission`` is held via an independent (non-delegated) source.

        Excludes ``GENERAL_PERMISSION``, ``ACTING_AUTHORITY``, ``APPROVAL_AUTHORITY`` and
        derived ``RoleAssignment.delegation_source`` assignments (RBAC-IMPL-003-R2).
        Respects explicit ``DENY`` overrides.
        """
        if permission in self.denied_tenant:
            return False
        if school_id is not None and permission in self.denied_schools.get(school_id, ()):
            return False
        if permission in self.independent_tenant:
            return True
        return school_id is not None and permission in self.independent_schools.get(school_id, ())

    def independent_require(self, permission: str, school_id: int | None = None) -> None:
        if not self.independent_allows(permission, school_id):
            raise AccessDenied(f"Not permitted: {permission}.")

    def allows_resource(
        self,
        permission: str,
        school_id: int | None,
        scope_type: str | None = None,
        resource_id: int | None = None,
    ) -> bool:
        """Check permission against a specific resource scope (fails closed when unresolved)."""
        if permission in self.denied_tenant:
            return False
        if school_id is None:
            return permission in self.tenant
        if permission in self.denied_schools.get(school_id, ()):
            return False
        if scope_type is not None and resource_id is not None:
            key = (scope_type, school_id, resource_id)
            if permission in self.resource_denies.get(key, ()):
                return False
            if permission in self.resource_allows.get(key, ()):
                return True
        # Fall back to broader TENANT or SCHOOL grant (if not denied above).
        return self.allows(permission, school_id)

    def require_resource(
        self,
        permission: str,
        school_id: int | None,
        scope_type: str | None = None,
        resource_id: int | None = None,
    ) -> None:
        if not self.allows_resource(permission, school_id, scope_type, resource_id):
            raise AccessDenied(f"Not permitted: {permission}.")

    # -- R2: resource-restriction helpers (RBAC-IMPL-002-R2 section B) -----------------------

    def resource_denied_ids(
        self, permission: str, scope_type: str, school_id: int | None = None
    ) -> frozenset[int]:
        """Resource ids carrying an explicit DENY for ``permission`` (optionally in one School)."""
        return frozenset(
            key[2]
            for key, codes in self.resource_denies.items()
            if key[0] == scope_type
            and permission in codes
            and (school_id is None or key[1] == school_id)
        )

    def resource_denied_anywhere(self, permission: str, scope_type: str, resource_id: int) -> bool:
        """True if any School-keyed DENY restricts this resource. Used by resource-keyed routes
        that carry no School context, where the restriction fails closed."""
        return resource_id in self.resource_denied_ids(permission, scope_type)

    def has_resource_restriction(
        self, permission: str, scope_types: Iterable[str], school_id: int | None = None
    ) -> bool:
        wanted = frozenset(scope_types)
        return any(
            key[0] in wanted and permission in codes and (school_id is None or key[1] == school_id)
            for key, codes in self.resource_denies.items()
        )

    def require_unconfined(
        self, permission: str, scope_types: Iterable[str], school_id: int | None = None
    ) -> None:
        """Fail closed for an operation that touches resources of these scope types but cannot be
        confined to one resource (bulk import, template adoption, rollover). Refused while any
        resource-level DENY of ``permission`` is in force, so a restriction is never bypassed."""
        if self.has_resource_restriction(permission, scope_types, school_id):
            raise AccessDenied(
                f"Not permitted: {permission} is restricted on specific resources and this "
                "operation cannot be confined to unrestricted resources.",
                reason="RESOURCE_RESTRICTION_FAIL_CLOSED",
            )

    def denied_school_ids(self, permission: str) -> frozenset[int]:
        """Schools where this permission has an explicit SCHOOL-level DENY."""
        return frozenset(i for i, codes in self.denied_schools.items() if permission in codes)

    def school_filter(self, permission: str) -> frozenset[int] | None:
        """The schools a listing may include; ``None`` means every school.

        Callers treat a non-None result as a positive allow-list, so when a
        ``TENANT`` grant meets an explicit ``SCHOOL``-level ``DENY`` this fails
        closed (``frozenset()``) rather than leaking the denied school.
        Callers that support safe exclusion should use ``apply_school_filter``.
        """
        if permission in self.denied_tenant:
            return frozenset()
        if permission in self.tenant:
            return None if not self.denied_school_ids(permission) else frozenset()
        return frozenset(
            i
            for i, held in self.schools.items()
            if permission in held and permission not in self.denied_schools.get(i, ())
        )

    def apply_school_filter(self, query, school_id_column, permission: str):
        """Apply school-level filtering with safe exclusion for TENANT+SCHOOL DENY.

        Preserves access to non-denied schools when a ``TENANT`` grant is combined
        with one or more explicit ``SCHOOL``-level ``DENY`` overrides.
        """
        if permission in self.denied_tenant:
            return query.where(school_id_column.in_(frozenset()))
        if permission in self.tenant:
            denied = self.denied_school_ids(permission)
            return query.where(school_id_column.not_in(denied)) if denied else query
        allowed = self.school_filter(permission)
        return query.where(school_id_column.in_(allowed)) if allowed is not None else query

    def require(self, permission: str, school_id: int | None = None) -> None:
        if not self.allows(permission, school_id):
            raise AccessDenied(f"Not permitted: {permission}.")

    def require_somewhere(self, permission: str) -> None:
        if permission in self.denied_tenant:
            raise AccessDenied(f"Not permitted: {permission}.")
        if permission in self.tenant:
            return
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
    marks = current_marks(session)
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
            *assignment_in_force(marks),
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


def _override_in_force(marks: Marks) -> tuple:
    """Clock-checked validity for UserPermissionOverride (mirrors assignment_in_force)."""
    from sqlalchemy import false, or_

    if marks.started_through is None:
        return (false(),)
    if marks.verified:
        return (
            UserPermissionOverride.starts_at <= marks.started_through,
            or_(
                UserPermissionOverride.ends_at.is_(None),
                UserPermissionOverride.ends_at > marks.ended_through,
            ),
        )
    # Without verified time, open-ended overrides that started before last verified mark stand;
    # time-limited overrides fail closed.
    return (
        UserPermissionOverride.starts_at <= marks.started_through,
        UserPermissionOverride.ends_at.is_(None),
    )


@dataclass(frozen=True)
class EffectiveOverride:
    override_id: int
    code: str
    effect: str
    scope_type: str
    school_id: int | None
    resource_id: int | None
    ends_at: datetime | None
    reason: str


def effective_overrides(
    session: Session, organization_id: int, user_id: int
) -> list[EffectiveOverride]:
    """Active, clock-valid individual ALLOW/DENY overrides for an active, non-suspended member."""
    marks = current_marks(session)
    rows = session.execute(
        select(
            UserPermissionOverride.id,
            Permission.code,
            UserPermissionOverride.effect,
            UserPermissionOverride.scope_type,
            UserPermissionOverride.school_id,
            UserPermissionOverride.resource_id,
            UserPermissionOverride.ends_at,
            UserPermissionOverride.reason,
            School.status,
        )
        .select_from(OrganizationMembership)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .join(
            UserPermissionOverride,
            and_(
                UserPermissionOverride.organization_id == OrganizationMembership.organization_id,
                UserPermissionOverride.membership_id == OrganizationMembership.id,
            ),
        )
        .join(Permission, Permission.id == UserPermissionOverride.permission_id)
        .outerjoin(
            School,
            and_(
                School.organization_id == UserPermissionOverride.organization_id,
                School.id == UserPermissionOverride.school_id,
            ),
        )
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.membership_status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
            UserPermissionOverride.status == ACTIVE,
            *_override_in_force(marks),
        )
    ).all()
    out: list[EffectiveOverride] = []
    for ov_id, code, effect, scope_type, school_id, resource_id, ends_at, reason, school_status in rows:
        if scope_type != ScopeType.TENANT.value:
            if code not in SCHOOL_APPLICABLE:
                continue
            if effect == "ALLOW" and school_status != ACTIVE and not is_inactive_school_readable(code):
                continue
        out.append(
            EffectiveOverride(ov_id, code, effect, scope_type, school_id, resource_id, ends_at, reason)
        )
    return out


def _access_from(
    context: AuthContext,
    held: Iterable[Held],
    *,
    overrides: Iterable[EffectiveOverride] = (),
    delegations: Iterable[tuple[int, str, str, int | None, int | None, str, datetime | None]] = (),
    delegated_assignment_ids: frozenset[int] = frozenset(),
    inactive_schools: frozenset[int] = frozenset(),
) -> Access:
    tenant: set[str] = set()
    schools: dict[int, set[str]] = {}
    ind_tenant: set[str] = set()
    ind_schools: dict[int, set[str]] = {}
    for item in held:
        is_ind = item.assignment_id not in delegated_assignment_ids
        if item.scope == ScopeType.TENANT.value:
            tenant |= item.codes
            if is_ind:
                ind_tenant |= item.codes
        else:
            schools.setdefault(item.school_id, set()).update(item.codes)
            if is_ind:
                ind_schools.setdefault(item.school_id, set()).update(item.codes)

    denied_tenant: set[str] = set()
    denied_schools: dict[int, set[str]] = {}
    resource_allows: dict[tuple[str, int, int], set[str]] = {}
    resource_denies: dict[tuple[str, int, int], set[str]] = {}

    for _did, code, scope_type, school_id, resource_id, _kind, _ends_at in delegations:
        if scope_type == ScopeType.TENANT.value:
            tenant.add(code)
        elif scope_type == ScopeType.SCHOOL.value and school_id is not None:
            schools.setdefault(school_id, set()).add(code)
        elif school_id is not None and resource_id is not None:
            resource_allows.setdefault((scope_type, school_id, resource_id), set()).add(code)

    for ov in overrides:
        if ov.scope_type == ScopeType.TENANT.value:
            if ov.effect == "DENY":
                denied_tenant.add(ov.code)
            else:
                tenant.add(ov.code)
                ind_tenant.add(ov.code)
        elif ov.scope_type == ScopeType.SCHOOL.value and ov.school_id is not None:
            if ov.effect == "DENY":
                denied_schools.setdefault(ov.school_id, set()).add(ov.code)
            else:
                schools.setdefault(ov.school_id, set()).add(ov.code)
                ind_schools.setdefault(ov.school_id, set()).add(ov.code)
        elif ov.school_id is not None and ov.resource_id is not None:
            key = (ov.scope_type, ov.school_id, ov.resource_id)
            if ov.effect == "DENY":
                resource_denies.setdefault(key, set()).add(ov.code)
            else:
                resource_allows.setdefault(key, set()).add(ov.code)

    # Apply DENY precedence against TENANT and SCHOOL allows (DEC-RBAC-004).
    tenant -= denied_tenant
    ind_tenant -= denied_tenant
    for sid in list(schools):
        schools[sid] -= denied_tenant
        schools[sid] -= denied_schools.get(sid, set())
    for sid in list(ind_schools):
        ind_schools[sid] -= denied_tenant
        ind_schools[sid] -= denied_schools.get(sid, set())

    if context.scope is ScopeType.SCHOOL:
        inherited = tenant & SCHOOL_APPLICABLE
        view_only = frozenset(p for p in inherited if is_inactive_school_readable(p))
        schools = {
            i: ((view_only if i in inactive_schools else inherited) | schools.get(i, set()))
            - denied_tenant
            - denied_schools.get(i, set())
            for i in context.school_ids
        }
        ind_inherited = ind_tenant & SCHOOL_APPLICABLE
        ind_view_only = frozenset(p for p in ind_inherited if is_inactive_school_readable(p))
        ind_schools = {
            i: ((ind_view_only if i in inactive_schools else ind_inherited) | ind_schools.get(i, set()))
            - denied_tenant
            - denied_schools.get(i, set())
            for i in context.school_ids
        }
        resource_allows = {
            k: v - denied_tenant - denied_schools.get(k[1], set()) - resource_denies.get(k, set())
            for k, v in resource_allows.items()
            if k[1] in context.school_ids
        }
        resource_denies = {k: v for k, v in resource_denies.items() if k[1] in context.school_ids}
        denied_schools = {k: v for k, v in denied_schools.items() if k in context.school_ids}
        tenant = set()
        ind_tenant = set()
    elif context.tenant_only:
        schools = {}
        ind_schools = {}
        resource_allows = {}
        resource_denies = {}
        denied_schools = {}

    # Strip explicitly denied resource allows
    cleaned_res_allows = {
        k: frozenset(v - denied_tenant - denied_schools.get(k[1], set()) - resource_denies.get(k, set()))
        for k, v in resource_allows.items()
        if v
    }
    return Access(
        tenant=frozenset(tenant),
        schools={i: frozenset(codes) for i, codes in schools.items() if codes},
        independent_tenant=frozenset(ind_tenant),
        independent_schools={i: frozenset(codes) for i, codes in ind_schools.items() if codes},
        denied_tenant=frozenset(denied_tenant),
        denied_schools={i: frozenset(codes) for i, codes in denied_schools.items() if codes},
        resource_allows={k: v for k, v in cleaned_res_allows.items() if v},
        resource_denies={k: frozenset(v) for k, v in resource_denies.items() if v},
    )


def durable_access(session: Session, context: AuthContext) -> Access:
    """Only what the actor holds without an end date: what lasting changes may use."""
    durable_overrides = [
        ov
        for ov in effective_overrides(session, context.organization_id, context.actor_user_id)
        if ov.ends_at is None
    ]
    return _access_from(
        context,
        [h for h in _held_by(session, context) if h.ends_at is None],
        overrides=durable_overrides,
        inactive_schools=_inactive_school_ids(session, context),
    )


def current_school_memberships(marks: Marks, organization_id: int, school_id: int):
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
            *assignment_in_force(marks),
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
        from app.authz.delegations import effective_delegations

        held = _held_by(session, context)
        delegated_ids: frozenset[int] = frozenset()
        if held:
            delegated_ids = frozenset(
                session.scalars(
                    select(DelegationSource.dependent_assignment_id).where(
                        DelegationSource.organization_id == context.organization_id,
                        DelegationSource.dependent_assignment_id.in_([h.assignment_id for h in held]),
                    )
                ).all()
            )
        return _access_from(
            context,
            held,
            overrides=effective_overrides(session, context.organization_id, context.actor_user_id),
            delegations=effective_delegations(session, context.organization_id, context.actor_user_id),
            delegated_assignment_ids=delegated_ids,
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
