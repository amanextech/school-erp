"""Members, roles and role assignments, administered by the tenant's own users.

Rules that hold for every function here:

* Authorization is read inside the transaction, after the organization lock.
* Nobody hands out more than they hold (the delegation ceiling), assigns a role to
  themselves, or widens a role they hold.
* The protected administrator role can only be given or withdrawn by someone who
  holds it, and an organization that has an administrator keeps at least one.
* Support access cannot be used here at all.
* Time-limited authority never produces anything that outlasts it: adding members,
  restoring them and widening roles need authority held without an end date, and an
  assignment made on time-limited authority ends no later than that authority.
* Every change is audited in its own transaction, and refusals are recorded. These
  functions write authority data, so they need the authority database identity.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import changes_between, security_change, tenant_event
from app.authz.access import (
    Access,
    current_school_memberships,
    delegation_sources,
    durable_access,
    lock_organization,
    not_suspended,
    resolve,
)
from app.authz.context import AuthContext, ScopeType
from app.authz.models import (
    DelegationSource,
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.authz.permissions import ALL, SCHOOL_APPLICABLE, SUPER_ADMIN_ROLE_CODE
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import (
    AccessDenied,
    ConcurrentUpdate,
    Conflict,
    InvalidInput,
    LastAdministrator,
    NotFound,
)
from app.organizations.models import ACTIVE, INACTIVE, Organization, School
from app.platform.models import EmergencySuspension
from app.validation import code_value, email_value, instant_value, text_value

SUSPENDED = "SUSPENDED"
REVOKED = "REVOKED"


# --- Shared checks (also used by platform and organization provisioning) ---


def _user_context(context: object) -> AuthContext:
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can administer access.")
    return context


@contextmanager
def _change(session: Session, context: object) -> Iterator[tuple[Organization, Access]]:
    """Exclusive access to the organization's authorization data, plus the actor's own."""
    context = _user_context(context)
    with service_transaction(session):
        organization = lock_organization(session, context.organization_id, exclusive=True)
        access = resolve(session, context)
        if organization is None:
            raise AccessDenied("Not permitted.")
        yield organization, access


def count_administrators(session: Session, organization_id: int) -> int:
    """People who currently hold the protected role and can actually use it."""
    return session.scalar(
        select(func.count(func.distinct(OrganizationMembership.user_id)))
        .select_from(RoleAssignment)
        .join(
            Role,
            and_(
                Role.organization_id == RoleAssignment.organization_id,
                Role.id == RoleAssignment.role_id,
            ),
        )
        .join(
            OrganizationMembership,
            and_(
                OrganizationMembership.organization_id == RoleAssignment.organization_id,
                OrganizationMembership.id == RoleAssignment.membership_id,
            ),
        )
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            RoleAssignment.organization_id == organization_id,
            Role.is_system_role,
            RoleAssignment.scope_type == ScopeType.TENANT.value,
            RoleAssignment.status == ACTIVE,
            RoleAssignment.starts_at <= UTC_NOW,
            or_(RoleAssignment.ends_at.is_(None), RoleAssignment.ends_at > UTC_NOW),
            OrganizationMembership.membership_status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
    )


@contextmanager
def keeping_an_administrator(session: Session, organization_ids: Iterable[int]) -> Iterator[None]:
    """Roll back a change that removes an organization's last administrator.

    The caller already holds each organization's exclusive lock.
    """
    covered = [i for i in organization_ids if count_administrators(session, i)]
    yield
    session.flush()
    for organization_id in covered:
        if not count_administrators(session, organization_id):
            raise LastAdministrator("The organization would be left without an administrator.")


def holds_administrator_role(
    session: Session, organization_id: int, user_id: int, *, even_if_suspended: bool = False
) -> bool:
    """``even_if_suspended`` answers whom an emergency suspension has stopped."""
    return (
        session.scalar(
            select(RoleAssignment.id)
            .join(
                Role,
                and_(
                    Role.organization_id == RoleAssignment.organization_id,
                    Role.id == RoleAssignment.role_id,
                ),
            )
            .join(
                OrganizationMembership,
                and_(
                    OrganizationMembership.organization_id == RoleAssignment.organization_id,
                    OrganizationMembership.id == RoleAssignment.membership_id,
                ),
            )
            .where(
                RoleAssignment.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.membership_status == ACTIVE,
                true() if even_if_suspended else not_suspended(OrganizationMembership.user_id),
                Role.is_system_role,
                RoleAssignment.scope_type == ScopeType.TENANT.value,
                RoleAssignment.status == ACTIVE,
                RoleAssignment.starts_at <= UTC_NOW,
                or_(RoleAssignment.ends_at.is_(None), RoleAssignment.ends_at > UTC_NOW),
            )
            .limit(1)
        )
        is not None
    )


def lacks_administrator_without(session: Session, organization_id: int, user_id: int) -> bool:
    """Whether this person's suspension leaves the organization with no administrator."""
    return holds_administrator_role(
        session, organization_id, user_id, even_if_suspended=True
    ) and not count_administrators(session, organization_id)


def _permission_ids(session: Session, codes: Iterable[str]) -> dict[str, int]:
    rows = session.execute(
        select(Permission.code, Permission.id).where(Permission.code.in_(set(codes)))
    )
    return dict(rows.all())


def create_system_role(session: Session, organization_id: int) -> Role:
    """The protected administrator role, inside the caller's transaction."""
    role = Role(
        organization_id=organization_id,
        role_code=SUPER_ADMIN_ROLE_CODE,
        display_name="Tenant Super Admin",
        is_system_role=True,
        template_code=SUPER_ADMIN_ROLE_CODE,
    )
    session.add(role)
    session.flush()
    ids = _permission_ids(session, ALL)
    if set(ids) != ALL:
        raise RuntimeError("The permission catalogue is not seeded; run the migrations.")
    session.add_all(
        RolePermission(organization_id=organization_id, role_id=role.id, permission_id=i)
        for i in ids.values()
    )
    return role


def _role_codes(session: Session, organization_id: int, role_id: int) -> set[str]:
    return set(
        session.scalars(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(
                RolePermission.organization_id == organization_id,
                RolePermission.role_id == role_id,
                RolePermission.grant_status == ACTIVE,
            )
        )
    )


def _within_ceiling(access: Access, codes: Iterable[str], school_id: int | None = None) -> None:
    beyond = sorted(code for code in codes if not access.allows(code, school_id))
    if beyond:
        raise AccessDenied(
            f"You cannot hand out permissions you do not hold: {beyond}.",
            reason="DELEGATION_CEILING",
        )


def _durably(
    session: Session, context: AuthContext, codes: Iterable[str], school_id: int | None = None
) -> None:
    """A lasting change may not rest on authority that ends."""
    access = durable_access(session, context)
    lacking = sorted(code for code in codes if not access.allows(code, school_id))
    if lacking:
        raise AccessDenied(
            f"Your authority for {lacking} is time-limited, so it cannot make a lasting"
            " change.",
            reason="TEMPORARY_AUTHORITY",
        )


def _owned(session: Session, model, organization_id: int, record_id: int):
    found = session.scalar(
        select(model)
        .where(model.organization_id == organization_id, model.id == record_id)
        .execution_options(populate_existing=True)
    )
    if found is None:
        raise NotFound(f"{model.__name__} not found.")
    return found


def _check_version(record, expected: int) -> None:
    if record.row_version != expected:
        raise ConcurrentUpdate("The record was changed by someone else.")


def _codes(values: object) -> frozenset[str]:
    if isinstance(values, str) or not isinstance(values, Iterable):
        raise InvalidInput("permissions must be a collection of permission codes.")
    codes = frozenset(values)
    unknown = sorted(str(code) for code in codes - ALL)
    if unknown:
        raise InvalidInput(f"Unknown permissions: {unknown}.")
    return codes


# --- Members ---


def new_member(
    session: Session, organization_id: int, login_email: str, creator_user_id: int | None
) -> OrganizationMembership:
    """A new, unverified account and its membership, inside the caller's transaction.

    An existing account is never found by email and attached: linking a person's
    account to another organization needs their consent (Milestone 1B).
    """
    duplicate = session.scalar(
        select(OrganizationMembership.id)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status != REVOKED,
            UserAccount.login_email == login_email,
        )
        .limit(1)
    )
    if duplicate is not None:
        raise Conflict("A member with this email already exists.")
    account = UserAccount(login_email=login_email)
    session.add(account)
    session.flush()
    membership = OrganizationMembership(
        organization_id=organization_id,
        user_id=account.id,
        joined_at=session.scalar(select(UTC_NOW)),
        created_by_user_id=creator_user_id,
    )
    session.add(membership)
    return membership


@authority_operation
@guarded("membership.create")
def add_member(session: Session, context: AuthContext, *, login_email: str):
    _user_context(context)
    login_email = email_value(login_email)
    with _change(session, context) as (organization, access):
        access.require("membership.manage")
        _durably(session, context, {"membership.manage"})
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        membership = new_member(session, organization.id, login_email, context.actor_user_id)
        tenant_event(session, context, "membership.created", membership)
    return membership


@authority_operation
@guarded("membership.reinstate")
def reinstate_member(session: Session, context: AuthContext, *, membership_id: int):
    """Give a removed member a fresh membership, with no roles. The old row stays."""
    with _change(session, context) as (organization, access):
        access.require("membership.manage")
        _durably(session, context, {"membership.manage"})
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        old = _owned(session, OrganizationMembership, organization.id, membership_id)
        if old.membership_status != REVOKED:
            raise Conflict("Only a removed member can be reinstated.")
        from app.platform.models import PlatformOperator

        session.scalar(
            select(UserAccount.id)
            .where(UserAccount.id == old.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if session.scalar(
            select(PlatformOperator.id).where(PlatformOperator.user_id == old.user_id).limit(1)
        ):
            raise AccessDenied("Platform operator accounts cannot join tenant organizations.")
        membership = OrganizationMembership(
            organization_id=organization.id,
            user_id=old.user_id,
            joined_at=session.scalar(select(UTC_NOW)),
            created_by_user_id=context.actor_user_id,
        )
        session.add(membership)
        tenant_event(
            session,
            context,
            "membership.reinstated",
            membership,
            changes={"previous_membership_id": old.id},
        )
    return membership


@authority_operation
@guarded("membership.set_status")
def set_membership_status(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    status: str,
    expected_row_version: int,
):
    """Suspend, restore or remove a member. Removal also withdraws their roles."""
    _user_context(context)
    if status not in (ACTIVE, SUSPENDED, REVOKED):
        raise InvalidInput("status must be ACTIVE, SUSPENDED or REVOKED.")
    with _change(session, context) as (organization, access):
        access.require("membership.manage")
        membership = _owned(session, OrganizationMembership, organization.id, membership_id)
        _check_version(membership, expected_row_version)
        if membership.membership_status == REVOKED:
            raise Conflict("A removed membership cannot change.")
        if status == ACTIVE and organization.status != ACTIVE:
            raise Conflict("The organization is not active.")

        assignments = list(
            session.scalars(
                select(RoleAssignment).where(
                    RoleAssignment.organization_id == organization.id,
                    RoleAssignment.membership_id == membership.id,
                    RoleAssignment.status == ACTIVE,
                )
            )
        )
        # Suspending or restoring someone changes what they can do, so the actor
        # needs everything that person holds, and lastingly so to restore it.
        restoring = status == ACTIVE and membership.membership_status != ACTIVE
        if restoring:
            _durably(session, context, {"membership.manage"})
        for item in assignments:
            role = session.get(Role, item.role_id, populate_existing=True)
            _require_may_handle(session, context, access, role, item.school_id)
            if restoring:
                codes = _role_codes(session, organization.id, role.id)
                _durably(session, context, codes, item.school_id)

        # Read the time first: a query would flush a half-updated row.
        now = session.scalar(select(UTC_NOW))
        changes = changes_between(membership, {"membership_status": status})
        with keeping_an_administrator(session, [organization.id]):
            membership.membership_status = status
            if status == REVOKED:
                membership.revoked_at = now
                for item in assignments:
                    item.status = REVOKED
        if changes:
            if status == REVOKED:
                changes["withdrawn_assignment_ids"] = sorted(item.id for item in assignments)
            tenant_event(
                session, context, "membership.status_changed", membership, changes=changes
            )
            security_change(
                session,
                context,
                organization.id,
                "MEMBERSHIP",
                "membership.set_status",
                reason=status,
            )
    return membership


def _require_may_handle(
    session: Session, context: AuthContext, access: Access, role: Role, school_id: int | None
) -> None:
    """Whether the actor may give or take this role at this scope."""
    if role.is_system_role and not holds_administrator_role(
        session, context.organization_id, context.actor_user_id
    ):
        raise AccessDenied(
            "Only an administrator can handle the administrator role.",
            reason="ADMINISTRATOR_ROLE",
        )
    _within_ceiling(access, _role_codes(session, role.organization_id, role.id), school_id)


# --- Roles ---


@authority_operation
@guarded("role.create")
def create_role(
    session: Session,
    context: AuthContext,
    *,
    role_code: str,
    display_name: str,
    permissions: Iterable[str],
) -> Role:
    _user_context(context)
    role_code = code_value(role_code, "role_code", 64)
    display_name = text_value(display_name, "display_name", 120)
    codes = _codes(permissions)
    with _change(session, context) as (organization, access):
        access.require("role.manage")
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        _within_ceiling(access, codes)
        _durably(session, context, codes | {"role.manage"})
        role = Role(
            organization_id=organization.id,
            role_code=role_code,
            display_name=display_name,
            created_by_user_id=context.actor_user_id,
        )
        session.add(role)
        session.flush()
        ids = _permission_ids(session, codes)
        session.add_all(
            RolePermission(
                organization_id=organization.id,
                role_id=role.id,
                permission_id=i,
                created_by_user_id=context.actor_user_id,
            )
            for i in ids.values()
        )
        tenant_event(
            session,
            context,
            "role.created",
            role,
            changes={"role_code": role_code, "display_name": display_name, "permissions": codes},
        )
    return role


def _not_own_role(session: Session, context: AuthContext, role: Role) -> None:
    """Nobody widens a role they hold themselves.

    The ceiling alone would let a temporary permission be copied into a role the
    actor keeps.
    """
    held = session.scalar(
        select(RoleAssignment.id)
        .join(
            OrganizationMembership,
            and_(
                OrganizationMembership.organization_id == RoleAssignment.organization_id,
                OrganizationMembership.id == RoleAssignment.membership_id,
            ),
        )
        .where(
            RoleAssignment.organization_id == role.organization_id,
            RoleAssignment.role_id == role.id,
            RoleAssignment.status == ACTIVE,
            OrganizationMembership.user_id == context.actor_user_id,
        )
        .limit(1)
    )
    if held is not None:
        raise AccessDenied("You cannot widen a role that you hold.", reason="SELF_ROLE_WIDENING")


def _editable_role(session: Session, organization_id: int, role_id: int, expected: int) -> Role:
    role = _owned(session, Role, organization_id, role_id)
    if role.is_system_role:
        raise Conflict("The administrator role is protected and cannot be changed.")
    _check_version(role, expected)
    return role


@authority_operation
@guarded("role.update")
def update_role(
    session: Session,
    context: AuthContext,
    *,
    role_id: int,
    expected_row_version: int,
    display_name: str | None = None,
    status: str | None = None,
) -> Role:
    """Rename, or deactivate and reactivate (roles are never deleted)."""
    _user_context(context)
    if display_name is not None:
        display_name = text_value(display_name, "display_name", 120)
    if status not in (None, ACTIVE, INACTIVE):
        raise InvalidInput("status must be ACTIVE or INACTIVE.")
    with _change(session, context) as (organization, access):
        access.require("role.manage")
        role = _editable_role(session, organization.id, role_id, expected_row_version)
        wanted = {"display_name": display_name, "status": status}
        wanted = {name: value for name, value in wanted.items() if value is not None}
        changes = changes_between(role, wanted)
        if "status" in changes:
            # Switching a role on or off changes its holders' permissions.
            codes = _role_codes(session, organization.id, role.id)
            _within_ceiling(access, codes)
            if status == ACTIVE:
                _not_own_role(session, context, role)
                _durably(session, context, codes | {"role.manage"})
        for name, value in wanted.items():
            setattr(role, name, value)
        if changes:
            tenant_event(session, context, "role.updated", role, changes=changes)
    return role


@authority_operation
@guarded("role.set_permissions")
def set_role_permissions(
    session: Session,
    context: AuthContext,
    *,
    role_id: int,
    permissions: Iterable[str],
    expected_row_version: int,
) -> Role:
    """Replace what a role grants. Applies to everyone holding it, immediately."""
    _user_context(context)
    wanted = _codes(permissions)
    with _change(session, context) as (organization, access):
        access.require("role.manage")
        role = _editable_role(session, organization.id, role_id, expected_row_version)
        current = _role_codes(session, organization.id, role.id)
        _within_ceiling(access, wanted ^ current)
        if wanted - current:
            _not_own_role(session, context, role)
            _durably(session, context, (wanted - current) | {"role.manage"})
        if wanted - SCHOOL_APPLICABLE and _has_school_assignments(session, role):
            raise Conflict(
                "This role is held at school level, so it cannot gain organization-wide"
                f" permissions: {sorted(wanted - SCHOOL_APPLICABLE)}."
            )

        ids = _permission_ids(session, wanted | current)
        existing = {
            row.permission_id: row
            for row in session.scalars(
                select(RolePermission).where(
                    RolePermission.organization_id == organization.id,
                    RolePermission.role_id == role.id,
                )
            )
        }
        for code, permission_id in ids.items():
            status = ACTIVE if code in wanted else REVOKED
            if permission_id in existing:
                existing[permission_id].grant_status = status
            else:
                session.add(
                    RolePermission(
                        organization_id=organization.id,
                        role_id=role.id,
                        permission_id=permission_id,
                        grant_status=status,
                        created_by_user_id=context.actor_user_id,
                    )
                )
        # Advances the version, so a second editor working from the old list is refused.
        role.updated_at = session.scalar(select(UTC_NOW))
        if wanted != current:
            tenant_event(
                session,
                context,
                "role.permissions_changed",
                role,
                changes={"added": wanted - current, "removed": current - wanted},
            )
    return role


def _has_school_assignments(session: Session, role: Role) -> bool:
    return (
        session.scalar(
            select(RoleAssignment.id)
            .where(
                RoleAssignment.organization_id == role.organization_id,
                RoleAssignment.role_id == role.id,
                RoleAssignment.scope_type == ScopeType.SCHOOL.value,
                RoleAssignment.status == ACTIVE,
            )
            .limit(1)
        )
        is not None
    )


# --- Role assignments ---


@authority_operation
@guarded("role_assignment.create")
def assign_role(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    role_id: int,
    scope: ScopeType,
    school_id: int | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    refuse_system_role: bool = False,
    require_current_school_membership: bool = False,
) -> RoleAssignment:
    """Give a member a role, organization-wide or at one school.

    The scope is always stated: leaving out the school never widens a grant.
    ``refuse_system_role`` (the ordinary role-assignment route) refuses the protected
    administrator role, but only after ``role.assign`` has been checked, so a caller
    without that permission cannot learn which role is the protected one.
    """
    _user_context(context)
    if not isinstance(scope, ScopeType) or (scope is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL scope needs a school; TENANT scope takes none.")
    starts_at = None if starts_at is None else instant_value(starts_at, "starts_at")
    ends_at = None if ends_at is None else instant_value(ends_at, "ends_at")

    with _change(session, context) as (organization, access):
        access.require("role.assign", school_id)
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        member = _owned(session, OrganizationMembership, organization.id, membership_id)
        if require_current_school_membership and school_id is not None and not access.allows("role.assign"):
            eligible = current_school_memberships(organization.id, school_id).where(
                RoleAssignment.membership_id == membership_id,
            )
            if not session.scalar(select(eligible.exists())):
                raise NotFound("OrganizationMembership not found.")
        if member.user_id == context.actor_user_id:
            raise AccessDenied("You cannot assign a role to yourself.", reason="SELF_ASSIGNMENT")
        account = session.get(UserAccount, member.user_id, populate_existing=True)
        if member.membership_status != ACTIVE or account.account_status != ACTIVE:
            raise Conflict("The member is not active.")
        if session.scalar(
            select(EmergencySuspension.id).where(
                EmergencySuspension.user_id == member.user_id,
                EmergencySuspension.status == ACTIVE,
            )
        ):
            raise Conflict("The member's account is under emergency suspension.")
        role = _owned(session, Role, organization.id, role_id)
        if refuse_system_role and role.is_system_role:
            raise Conflict("Super Administrator assignments must use the super-admins workflow.")
        if role.status != ACTIVE:
            raise Conflict("The role is not active.")
        if school_id is not None:
            if _owned(session, School, organization.id, school_id).status != ACTIVE:
                raise Conflict("The school is not active.")
            if _role_codes(session, organization.id, role.id) - SCHOOL_APPLICABLE:
                raise Conflict("This role has organization-wide permissions.")
        _require_may_handle(session, context, access, role, school_id)

        now = session.scalar(select(UTC_NOW))
        if role.is_system_role and (starts_at is not None or ends_at is not None):
            # A dated administrator could silently leave the organization with none.
            raise InvalidInput("The administrator role is held without a start or end date.")
        if ends_at is not None and ends_at <= max(now, starts_at or now):
            raise InvalidInput("ends_at must be in the future and after starts_at.")
        sources, cap = delegation_sources(
            session,
            context,
            _role_codes(session, organization.id, role.id) | {"role.assign"},
            school_id,
        )
        if cap is not None and (ends_at is None or ends_at > cap):
            raise AccessDenied(
                f"Your authority for this ends at {cap:%Y-%m-%d %H:%M:%S} UTC; the assignment"
                " must end no later.",
                reason="TEMPORARY_AUTHORITY",
            )

        _close_lapsed(session, context, member.id, role.id, school_id, now)
        assignment = RoleAssignment(
            organization_id=organization.id,
            membership_id=member.id,
            role_id=role.id,
            scope_type=scope.value,
            school_id=school_id,
            starts_at=starts_at or now,
            ends_at=ends_at,
            created_by_user_id=context.actor_user_id,
        )
        session.add(assignment)
        session.flush()
        # Only authority that ends needs to be traced: permanent appointments are the
        # organization's own and survive the appointer.
        if cap is not None:
            session.add_all(
                DelegationSource(
                    organization_id=organization.id,
                    source_assignment_id=source,
                    dependent_assignment_id=assignment.id,
                )
                for source in sources
            )
        details = {
            "membership_id": member.id,
            "role_id": role.id,
            "scope_type": scope.value,
            "ends_at": assignment.ends_at,
        }
        if cap is not None:
            details["delegated_from_assignment_ids"] = sources
        tenant_event(session, context, "role_assignment.created", assignment, changes=details)
    return assignment


def _close_lapsed(session, context, membership_id, role_id, school_id, now) -> None:
    """An assignment whose end has passed no longer blocks granting the role again."""
    model = RoleAssignment
    lapsed = session.scalars(
        select(model).where(
            model.organization_id == context.organization_id,
            model.membership_id == membership_id,
            model.role_id == role_id,
            model.school_id == school_id,
            model.status == ACTIVE,
            model.ends_at <= now,
        )
    )
    for item in lapsed.all():
        item.status = REVOKED
        tenant_event(session, context, "role_assignment.lapsed_closed", item)
    session.flush()


@authority_operation
@guarded("role_assignment.revoke")
def revoke_assignment(
    session: Session,
    context: AuthContext,
    *,
    assignment_id: int,
    expected_row_version: int | None = None,
    refuse_system_role: bool = False,
) -> RoleAssignment:
    """Withdraw an assignment. Existence and kind are disclosed only after the
    caller's ``role.assign`` authority has been checked."""
    with _change(session, context) as (organization, access):
        access.require_somewhere("role.assign")
        assignment = _owned(session, RoleAssignment, organization.id, assignment_id)
        # Outside the actor's schools it does not exist for them.
        if not access.allows("role.assign", assignment.school_id):
            raise NotFound("RoleAssignment not found.")
        if refuse_system_role and _owned(
            session, Role, organization.id, assignment.role_id
        ).is_system_role:
            raise Conflict("Super Administrator revocations must use the super-admins endpoint.")
        if expected_row_version is not None:
            _check_version(assignment, expected_row_version)
        if assignment.status != ACTIVE:
            raise Conflict("The assignment is already withdrawn.")
        role = _owned(session, Role, organization.id, assignment.role_id)
        _require_may_handle(session, context, access, role, assignment.school_id)
        with keeping_an_administrator(session, [organization.id]):
            assignment.status = REVOKED
        tenant_event(
            session,
            context,
            "role_assignment.revoked",
            assignment,
            changes={"membership_id": assignment.membership_id, "role_id": assignment.role_id},
        )
    return assignment
