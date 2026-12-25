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

from collections.abc import Callable, Iterable, Iterator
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
from app.authz.clock import (
    Marks,
    TimeUnverified,
    assignment_in_force,
    assignment_lapsed,
    assignment_not_ended,
    assignment_overlaps,
    assignment_started,
    current_marks,
)
from app.authz.delegation_lapse import ending_lapsed
from app.authz.context import AuthContext, ScopeType
from app.authz.models import (
    DelegationSource,
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    RoleTemplate,
    UserPermissionOverride,
    RoleTemplatePermission,
    UserAccount,
)
from app.authz.permissions import (
    ACCESS_ADMIN_PERMISSIONS,
    ALL,
    RESERVED_GOVERNANCE,
    SCHOOL_APPLICABLE,
    SUPER_ADMIN_ROLE_CODE,
)
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import (
    AccessDenied,
    ConcurrentUpdate,
    Conflict,
    InvalidInput,
    LastAdministrator,
    NotFound,
    ServiceError,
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


def _administrator_marks(session: Session) -> Marks:
    """The marks, or a refusal. Unknown marks must never read as "no administrators"."""
    marks = current_marks(session)
    if marks.started_through is None:
        raise TimeUnverified("Administrators cannot be checked right now.")
    return marks


def count_administrators(session: Session, organization_id: int) -> int:
    """People who currently hold the protected role and can actually use it."""
    return _count_administrators(
        session, organization_id, assignment_in_force(_administrator_marks(session))
    )


def _may_be_administered(session: Session, organization_id: int) -> bool:
    """Without a verified time: someone holds the role who may or may not still be in date."""
    marks = _administrator_marks(session)
    return not marks.verified and bool(
        _count_administrators(
            session, organization_id, (assignment_started(marks), assignment_not_ended(marks))
        )
    )


def _count_administrators(session: Session, organization_id: int, conditions: tuple) -> int:
    # Exclude administrators stripped of essential governance/recovery permissions
    # by an active TENANT-scope explicit DENY override (DEC-RBAC-005 / RBAC-013 / RBAC-023).
    from app.authz.overrides import RECOVERY_PROTECTED_PERMISSIONS

    marks = current_marks(session)
    denied_admin_memberships = select(UserPermissionOverride.membership_id).join(
        Permission, Permission.id == UserPermissionOverride.permission_id
    ).where(
        UserPermissionOverride.organization_id == organization_id,
        UserPermissionOverride.effect == "DENY",
        UserPermissionOverride.scope_type == ScopeType.TENANT.value,
        UserPermissionOverride.status == ACTIVE,
        Permission.code.in_(RECOVERY_PROTECTED_PERMISSIONS),
    )
    if marks.started_through is not None:
        # R2 (AC-022-07): a restriction counts from the moment it is recorded, not only once its start
        # date arrives, so a future-dated or expiring DENY can never be the change that silently
        # strips the last administrator when the authorization clock reaches it. Only a restriction
        # whose end has already passed stops counting.
        denied_admin_memberships = denied_admin_memberships.where(
            (
                UserPermissionOverride.ends_at.is_(None)
                | (UserPermissionOverride.ends_at > marks.ended_through)
            ),
        )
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
            *conditions,
            OrganizationMembership.membership_status == ACTIVE,
            OrganizationMembership.id.not_in(denied_admin_memberships),
            UserAccount.account_status == ACTIVE,
            not_suspended(UserAccount.id),
        )
    )


@contextmanager
def keeping_an_administrator(session: Session, organization_ids: Iterable[int]) -> Iterator[None]:
    """Roll back a change that removes an organization's last administrator.

    The caller already holds each organization's exclusive lock. A state that cannot be
    judged refuses the change.
    """
    covered = []
    for organization_id in organization_ids:
        if count_administrators(session, organization_id):
            covered.append(organization_id)
        elif _may_be_administered(session, organization_id):
            raise TimeUnverified(
                "The time is not verified, so it cannot be told who administers this organization."
            )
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
                *assignment_in_force(current_marks(session)),
            )
            .limit(1)
        )
        is not None
    )


def lacks_administrator_without(session: Session, organization_id: int, user_id: int) -> bool:
    """Whether this person's suspension leaves the organization with no administrator."""
    if count_administrators(session, organization_id):
        return False
    if _may_be_administered(session, organization_id):
        raise TimeUnverified(
            "The time is not verified, so it cannot be told who administers this organization."
        )
    return holds_administrator_role(session, organization_id, user_id, even_if_suspended=True)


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


def _require_governing_permission_grantable(
    session: Session, context: AuthContext, codes: Iterable[str]
) -> None:
    if set(codes) & RESERVED_GOVERNANCE:
        raise AccessDenied(
            "Reserved governance permissions cannot be granted through custom roles.",
            reason="RESERVED_GOVERNANCE",
        )
    if set(codes) & ACCESS_ADMIN_PERMISSIONS:
        if not resolve(session, context).allows("access_admin.manage"):
            raise AccessDenied(
                "Granting role.manage or role.assign requires access_admin.manage authority.",
                reason="ACCESS_ADMIN_APPOINTMENT_REQUIRED",
            )


def _require_no_other_principal(
    session: Session,
    organization_id: int,
    school_id: int,
    membership_id: int,
    starts_at: datetime,
    ends_at: datetime | None,
) -> None:
    """PO-17: no two people's appointments may overlap. The caller holds the organization's
    exclusive lock, so concurrent appointments are serialised."""
    clash = select(RoleAssignment.id).where(
        RoleAssignment.organization_id == organization_id,
        RoleAssignment.school_id == school_id,
        RoleAssignment.is_governing_principal.is_(True),
        RoleAssignment.status == ACTIVE,
        RoleAssignment.membership_id != membership_id,
        *assignment_overlaps(starts_at, ends_at),
    )
    if session.scalar(clash.limit(1)) is not None:
        raise Conflict(
            "Another person is appointed governing Principal of this school for some of this"
            " period. End or revoke that appointment first."
        )


def _has_governing_principal_assignment(
    session: Session,
    organization_id: int,
    *,
    role_id: int | None = None,
    membership_id: int | None = None,
) -> bool:
    query = select(RoleAssignment.id).where(
        RoleAssignment.organization_id == organization_id,
        RoleAssignment.is_governing_principal.is_(True),
        RoleAssignment.status == ACTIVE,
    )
    if role_id is not None:
        query = query.where(RoleAssignment.role_id == role_id)
    if membership_id is not None:
        query = query.where(RoleAssignment.membership_id == membership_id)
    return session.scalar(query.limit(1)) is not None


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
def _allow_overrides_to_end(
    session: Session, organization_id: int, membership_id: int, school_id: int | None
) -> list:
    query = select(UserPermissionOverride).where(
        UserPermissionOverride.organization_id == organization_id,
        UserPermissionOverride.membership_id == membership_id,
        UserPermissionOverride.effect == "ALLOW",
        UserPermissionOverride.status == ACTIVE,
    )
    if school_id is not None:
        query = query.where(UserPermissionOverride.school_id == school_id)
    return list(session.scalars(query).all())


def _revoke_allow_overrides(
    session: Session,
    context: AuthContext,
    membership_id: int,
    *,
    school_id: int | None = None,
    reason: str,
) -> list[int]:
    """Permanently withdraw a member's ACTIVE individual ALLOW additions (R2 section C).

    ``school_id`` limits it to additions bound to that School (SCHOOL, CAMPUS, DEPARTMENT and
    ACADEMIC_YEAR scopes all carry the School), including those whose start is still in the future.
    DENY restrictions and every historical row are kept: a restriction is never lifted by a lifecycle
    event, and a REVOKED row can never be revived (status is terminal).
    """
    rows = _allow_overrides_to_end(session, context.organization_id, membership_id, school_id)
    if not rows:
        return []
    now_utc = session.scalar(select(UTC_NOW))
    for ov in rows:
        ov.status = REVOKED
        ov.revoked_at = now_utc
        ov.revoked_by_user_id = context.actor_user_id
        ov.revocation_reason = reason
    session.flush()
    for ov in rows:
        tenant_event(
            session,
            context,
            "permission_override.revoked",
            ov,
            changes={"reason": reason, "scope_type": ov.scope_type, "school_id": ov.school_id},
        )
    return [ov.id for ov in rows]


def _carry_forward_restrictions(
    session: Session, context: AuthContext, old_membership_id: int, new_membership_id: int
) -> list[int]:
    """Re-impose a removed member's still-live DENY restrictions on their new membership (R2 section C).

    Removing and reinstating a person must not shed a restriction placed on them. Only restrictions
    that are ACTIVE and not yet past their end carry over, each as a new row (with its original
    schedule and a reason noting where it came from); the old rows are kept as history.
    """
    now_utc = session.scalar(select(UTC_NOW))
    rows = list(
        session.scalars(
            select(UserPermissionOverride).where(
                UserPermissionOverride.organization_id == context.organization_id,
                UserPermissionOverride.membership_id == old_membership_id,
                UserPermissionOverride.effect == "DENY",
                UserPermissionOverride.status == ACTIVE,
                or_(UserPermissionOverride.ends_at.is_(None), UserPermissionOverride.ends_at > now_utc),
            )
        ).all()
    )
    created: list[UserPermissionOverride] = []
    for ov in rows:
        copy = UserPermissionOverride(
            organization_id=ov.organization_id,
            membership_id=new_membership_id,
            permission_id=ov.permission_id,
            effect="DENY",
            scope_type=ov.scope_type,
            school_id=ov.school_id,
            resource_id=ov.resource_id,
            starts_at=ov.starts_at,
            ends_at=ov.ends_at,
            reason=f"Carried forward on reinstatement from membership {old_membership_id}: {ov.reason}"[:500],
            granted_by_user_id=context.actor_user_id,
        )
        session.add(copy)
        created.append(copy)
    session.flush()
    for copy in created:
        tenant_event(
            session,
            context,
            "permission_override.carried_forward",
            copy,
            changes={"scope_type": copy.scope_type, "school_id": copy.school_id},
        )
    return [c.id for c in created]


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
        _carry_forward_restrictions(session, context, old.id, membership.id)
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
        if status != ACTIVE and _has_governing_principal_assignment(
            session, organization.id, membership_id=membership.id
        ):
            if not access.allows("school_principal.manage"):
                raise AccessDenied(
                    "Cannot suspend or remove a governing Principal without school_principal.manage.",
                    reason="GOVERNING_PRINCIPAL",
                )
        # Suspending or restoring someone changes what they can do, so the actor
        # needs everything that person holds, and lastingly so to restore it.
        restoring = status == ACTIVE and membership.membership_status != ACTIVE
        if restoring:
            _durably(session, context, {"membership.manage"})
            # Restoring a suspended member revives everything held in suspension: mandatory SoD must
            # still hold (R2 section D).
            from app.authz.overrides import check_sod_for_user_all_scopes

            check_sod_for_user_all_scopes(
                session, organization.id, membership.user_id, context_label="restoring this member"
            )
        for item in assignments:
            role = session.get(Role, item.role_id, populate_existing=True)
            _require_may_handle(session, context, access, role, item.school_id)
            if restoring:
                codes = _role_codes(session, organization.id, role.id)
                _durably(session, context, codes, item.school_id)

        # Read the time first: a query would flush a half-updated row.
        now = session.scalar(select(UTC_NOW))
        changes = changes_between(membership, {"membership_status": status})
        with ending_lapsed(session, context, [organization.id]), keeping_an_administrator(
            session, [organization.id]
        ):
            membership.membership_status = status
            if status == REVOKED:
                membership.revoked_at = now
                for item in assignments:
                    item.status = REVOKED
        if status == REVOKED:
            # Removal is terminal: individual ALLOW additions end with the membership instead of
            # lingering as obsolete authority (R2 section C). DENY restrictions and history stay.
            _revoke_allow_overrides(
                session, context, membership.id, reason="Membership removed"
            )
            _revoke_delegations(
                session, context, membership.id, reason="Membership removed"
            )
            # Teaching responsibility ends with the membership; the rows remain as history.
            from app.teaching.service import end_for_departure

            end_for_departure(session, context, organization.id, membership.id)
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


@authority_operation
@guarded("school_staff.remove")
def remove_school_staff(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    membership_id: int,
) -> list[RoleAssignment]:
    """Revoke a member's active role assignments at one school without touching other schools."""
    _user_context(context)
    with _change(session, context) as (organization, access):
        if not (
            access.allows("membership.remove_school", school_id)
            or access.allows("membership.manage", school_id)
        ):
            raise AccessDenied("Not permitted: membership.remove_school.")
        access.require("role.assign", school_id)
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        _owned(session, School, organization.id, school_id)
        membership = _owned(session, OrganizationMembership, organization.id, membership_id)
        assignments = list(
            session.scalars(
                select(RoleAssignment).where(
                    RoleAssignment.organization_id == organization.id,
                    RoleAssignment.membership_id == membership.id,
                    RoleAssignment.scope_type == ScopeType.SCHOOL.value,
                    RoleAssignment.school_id == school_id,
                    RoleAssignment.status == ACTIVE,
                )
            )
        )
        if not assignments:
            raise NotFound("School staff assignment not found.")
        for item in assignments:
            if item.is_governing_principal and not access.allows("school_principal.manage"):
                raise AccessDenied(
                    "Cannot remove a governing Principal without school_principal.manage.",
                    reason="GOVERNING_PRINCIPAL",
                )
            role = session.get(Role, item.role_id, populate_existing=True)
            _require_may_handle(session, context, access, role, school_id)
        with ending_lapsed(session, context, [organization.id]):
            for item in assignments:
                item.status = REVOKED
                tenant_event(
                    session,
                    context,
                    "school_staff.removed",
                    item,
                    changes={"membership_id": membership.id, "school_id": school_id, "role_id": item.role_id},
                )
        # Withdraw every School-bound individual ALLOW addition for the removed School (SCHOOL, CAMPUS,
        # DEPARTMENT, ACADEMIC_YEAR; effective or still scheduled) so none survives the removal or can
        # activate later (RBAC-021; R2 section C). Other Schools, Trust access and DENYs are untouched.
        _revoke_allow_overrides(
            session,
            context,
            membership.id,
            school_id=school_id,
            reason="School staff removed",
        )
        _revoke_delegations(
            session,
            context,
            membership.id,
            school_id=school_id,
            reason="School staff removed",
        )
        from app.teaching.service import end_for_departure

        end_for_departure(session, context, organization.id, membership.id, school_id=school_id)
    return assignments


def _delegations_to_end(
    session: Session, organization_id: int, membership_id: int, school_id: int | None
) -> list:
    from app.authz.models import PermissionDelegation

    stmt = select(PermissionDelegation).where(
        PermissionDelegation.organization_id == organization_id,
        PermissionDelegation.status == ACTIVE,
        or_(
            PermissionDelegation.recipient_membership_id == membership_id,
            and_(
                PermissionDelegation.grantor_membership_id == membership_id,
                PermissionDelegation.is_continuing.is_(False),
            ),
        ),
    )
    if school_id is not None:
        stmt = stmt.where(PermissionDelegation.school_id == school_id)
    return list(session.scalars(stmt).all())


def _revoke_delegations(
    session: Session,
    context: AuthContext,
    membership_id: int,
    *,
    school_id: int | None = None,
    reason: str,
) -> None:
    """Soft-revoke active PermissionDelegation rows bound to a removed membership or School."""
    rows = _delegations_to_end(session, context.organization_id, membership_id, school_id)
    if not rows:
        return
    now_utc = session.scalar(select(UTC_NOW))
    for row in rows:
        row.status = REVOKED
        row.revoked_at = now_utc
        row.revoked_by_user_id = context.actor_user_id
        row.revocation_reason = reason
        tenant_event(
            session,
            context,
            f"permission_delegation.{row.delegation_kind.lower()}.revoked",
            row,
            changes={"reason": reason, "school_id": school_id},
        )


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
    codes = _role_codes(session, role.organization_id, role.id)
    if (codes & ACCESS_ADMIN_PERMISSIONS) and not access.allows("access_admin.manage"):
        raise AccessDenied(
            "Assigning or removing a role holding role.manage or role.assign requires "
            "access_admin.manage authority.",
            reason="ACCESS_ADMIN_APPOINTMENT_REQUIRED",
        )
    _within_ceiling(access, codes, school_id)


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
    scope: ScopeType = ScopeType.TENANT,
    school_id: int | None = None,
    description: str | None = None,
    template_code: str | None = None,
    source_template_version: int | None = None,
    source_role_id: int | None = None,
) -> Role:
    _user_context(context)
    if not isinstance(scope, ScopeType) or (scope is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL role requires school_id; TENANT role takes none.")
    role_code = code_value(role_code, "role_code", 64)
    display_name = text_value(display_name, "display_name", 120)
    clean_desc = (
        text_value(description, "description", 500)
        if description is not None and description.strip()
        else None
    )
    codes = _codes(permissions)
    with _change(session, context) as (organization, access):
        if scope is ScopeType.SCHOOL:
            access.require("role.manage", school_id)
            if _owned(session, School, organization.id, school_id).status != ACTIVE:
                raise Conflict("The school is not active.")
            if codes - SCHOOL_APPLICABLE:
                raise Conflict("School-owned roles may only contain school-applicable permissions.")
        else:
            access.require("role.manage")
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        _require_governing_permission_grantable(session, context, codes)
        _within_ceiling(access, codes, school_id)
        _durably(session, context, codes | {"role.manage"}, school_id)
        role = Role(
            organization_id=organization.id,
            role_code=role_code,
            display_name=display_name,
            description=clean_desc,
            scope_type=scope.value,
            school_id=school_id,
            template_code=template_code,
            source_template_version=source_template_version,
            source_role_id=source_role_id,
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
        access.require_somewhere("role.manage")
        role = _editable_role(session, organization.id, role_id, expected_row_version)
        if not access.allows("role.manage", role.school_id):
            raise AccessDenied("Not permitted: role.manage.")
        wanted = {"display_name": display_name, "status": status}
        wanted = {name: value for name, value in wanted.items() if value is not None}
        changes = changes_between(role, wanted)
        if "status" in changes:
            # Switching a role on or off changes its holders' permissions.
            codes = _role_codes(session, organization.id, role.id)
            _within_ceiling(access, codes, role.school_id)
            if status == INACTIVE and _has_governing_principal_assignment(
                session, organization.id, role_id=role.id
            ) and not access.allows("school_principal.manage"):
                raise AccessDenied(
                    "Cannot deactivate a role held by a governing Principal.",
                    reason="GOVERNING_PRINCIPAL",
                )
            if status == ACTIVE:
                _not_own_role(session, context, role)
                _durably(session, context, codes | {"role.manage"}, role.school_id)
                # Role reinstatement must not revive a mandatory SoD conflict (R2 section D).
                from app.authz.overrides import check_sod_for_role_holders

                check_sod_for_role_holders(
                    session, organization.id, role.id, frozenset(), reactivating=True
                )
        for name, value in wanted.items():
            setattr(role, name, value)
        if changes:
            tenant_event(session, context, "role.updated", role, changes=changes)
    return role




def _protect_principal_role(
    session: Session, access: Access, role: Role, message: str
) -> None:
    if _has_governing_principal_assignment(
        session, role.organization_id, role_id=role.id
    ) and not access.allows("school_principal.manage"):
        raise AccessDenied(message, reason="GOVERNING_PRINCIPAL")


def _require_school_applicable(
    session: Session, role: Role, wanted: frozenset[str]
) -> None:
    if (wanted - SCHOOL_APPLICABLE) and (
        role.scope_type == ScopeType.SCHOOL.value or _has_school_assignments(session, role)
    ):
        raise Conflict(
            "This role is school-scoped, so it cannot gain organization-wide"
            f" permissions: {sorted(wanted - SCHOOL_APPLICABLE)}."
        )


def _require_no_sod_conflict(
    session: Session, role: Role, added: frozenset[str], *, reactivating: bool = False
) -> None:
    # Across every holder, including suspended holders and scheduled assignments (RBAC-024).
    from app.authz.overrides import check_sod_for_role_holders

    check_sod_for_role_holders(
        session, role.organization_id, role.id, added, reactivating=reactivating
    )


def _permission_change_checks(
    session: Session,
    context: AuthContext,
    access: Access,
    role: Role,
    current: frozenset[str],
    wanted: frozenset[str],
) -> Iterator[tuple[str | None, Callable[[], None]]]:
    """The rules for changing a role's permissions, in the order amendment applies them.
    Amendment stops at the first refusal; the impact preview reports each."""
    added = wanted - current
    yield None, lambda: _require_governing_permission_grantable(session, context, added)
    yield None, lambda: _within_ceiling(access, wanted ^ current, role.school_id)
    if added:
        yield None, lambda: _not_own_role(session, context, role)
        yield None, lambda: _durably(session, context, added | {"role.manage"}, role.school_id)
        yield None, lambda: _require_no_sod_conflict(session, role, added)
    if current - wanted:
        yield "GOVERNING_PRINCIPAL_PROTECTED", lambda: _protect_principal_role(
            session, access, role, "Cannot remove permissions from a role held by a governing Principal."
        )
    yield "OUT_OF_SCOPE_PERMISSIONS", lambda: _require_school_applicable(session, role, wanted)


def _status_change_checks(
    session: Session,
    context: AuthContext,
    access: Access,
    role: Role,
    status: str,
    codes: frozenset[str],
) -> Iterator[tuple[str | None, Callable[[], None]]]:
    yield None, lambda: _within_ceiling(access, codes, role.school_id)
    if status == INACTIVE:
        yield "GOVERNING_PRINCIPAL_PROTECTED", lambda: _protect_principal_role(
            session, access, role, "Cannot deactivate a role held by a governing Principal."
        )
    if status == ACTIVE:
        yield None, lambda: _not_own_role(session, context, role)
        yield None, lambda: _durably(session, context, codes | {"role.manage"}, role.school_id)
        # Role reinstatement must not revive a mandatory SoD conflict (R2 section D).
        yield None, lambda: _require_no_sod_conflict(session, role, frozenset(), reactivating=True)


@authority_operation
@guarded("role.update")
def update_role_bundle(
    session: Session,
    context: AuthContext,
    *,
    role_id: int,
    expected_row_version: int,
    display_name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    permissions: Iterable[str] | None = None,
) -> Role:
    """Atomically update a role's permissions, display_name, description, and/or status."""
    _user_context(context)
    if display_name is not None:
        display_name = text_value(display_name, "display_name", 120)
    if description is not None:
        description = text_value(description, "description", 500) if description.strip() else None
    if status not in (None, ACTIVE, INACTIVE):
        raise InvalidInput("status must be ACTIVE or INACTIVE.")
    wanted_perms = _codes(permissions) if permissions is not None else None

    with _change(session, context) as (organization, access), ending_lapsed(
        session, context, [organization.id], role_edit=True
    ):
        access.require_somewhere("role.manage")
        role = _editable_role(session, organization.id, role_id, expected_row_version)
        if not access.allows("role.manage", role.school_id):
            raise AccessDenied("Not permitted: role.manage.")

        perms_changed = False
        if wanted_perms is not None:
            current = _role_codes(session, organization.id, role.id)
            for _issue, check in _permission_change_checks(
                session, context, access, role, current, wanted_perms
            ):
                check()
            ids = _permission_ids(session, wanted_perms | current)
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
                grant_status = ACTIVE if code in wanted_perms else REVOKED
                if permission_id in existing:
                    existing[permission_id].grant_status = grant_status
                else:
                    session.add(
                        RolePermission(
                            organization_id=organization.id,
                            role_id=role.id,
                            permission_id=permission_id,
                            grant_status=grant_status,
                            created_by_user_id=context.actor_user_id,
                        )
                    )
            if wanted_perms != current:
                perms_changed = True
                tenant_event(
                    session,
                    context,
                    "role.permissions_updated",
                    role,
                    changes={"permissions": {"from": sorted(current), "to": sorted(wanted_perms)}},
                )

        wanted_meta = {"display_name": display_name, "description": description, "status": status}
        wanted_meta = {name: value for name, value in wanted_meta.items() if value is not None}
        changes = changes_between(role, wanted_meta)
        if "status" in changes:
            effective_codes = wanted_perms if wanted_perms is not None else _role_codes(
                session, organization.id, role.id
            )
            for _issue, check in _status_change_checks(
                session, context, access, role, status, effective_codes
            ):
                check()
        for name, value in wanted_meta.items():
            setattr(role, name, value)
        # Advance updated_at (and therefore row_version via SQLAlchemy version_id_col) on
        # effective permission-only changes so concurrent stale writes are refused (RBAC-008).
        # Genuine no-ops do NOT advance row_version.
        if perms_changed and not changes:
            role.updated_at = session.scalar(select(UTC_NOW))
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
    with _change(session, context) as (organization, access), ending_lapsed(
        session, context, [organization.id], role_edit=True
    ):
        access.require_somewhere("role.manage")
        role = _editable_role(session, organization.id, role_id, expected_row_version)
        if not access.allows("role.manage", role.school_id):
            raise AccessDenied("Not permitted: role.manage.")
        current = _role_codes(session, organization.id, role.id)
        _require_governing_permission_grantable(session, context, wanted - current)
        _within_ceiling(access, wanted ^ current, role.school_id)
        if wanted - current:
            _not_own_role(session, context, role)
            _durably(session, context, (wanted - current) | {"role.manage"}, role.school_id)
            # Widening a shared role reaches every holder: mandatory SoD applies to each (R2 section D).
            from app.authz.overrides import check_sod_for_role_holders

            check_sod_for_role_holders(session, organization.id, role.id, wanted - current)
        if (current - wanted) and _has_governing_principal_assignment(
            session, organization.id, role_id=role.id
        ) and not access.allows("school_principal.manage"):
            raise AccessDenied(
                "Cannot remove permissions from a role held by a governing Principal.",
                reason="GOVERNING_PRINCIPAL",
            )
        if (wanted - SCHOOL_APPLICABLE) and (
            role.scope_type == ScopeType.SCHOOL.value or _has_school_assignments(session, role)
        ):
            raise Conflict(
                "This role is school-scoped, so it cannot gain organization-wide"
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
    is_governing_principal: bool = False,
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
        if is_governing_principal:
            if scope is not ScopeType.SCHOOL or school_id is None:
                raise InvalidInput("A governing Principal appointment must be scoped to a school.")
            access.require("school_principal.manage")
        else:
            access.require("role.assign", school_id)
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        member = _owned(session, OrganizationMembership, organization.id, membership_id)
        if require_current_school_membership and school_id is not None and not access.allows("role.assign") and not is_governing_principal:
            eligible = current_school_memberships(current_marks(session), organization.id, school_id).where(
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
        if role.scope_type == ScopeType.SCHOOL.value and (
            scope is not ScopeType.SCHOOL or school_id != role.school_id
        ):
            raise Conflict("A school-owned role can only be assigned to its owning school.")
        if school_id is not None:
            if _owned(session, School, organization.id, school_id).status != ACTIVE:
                raise Conflict("The school is not active.")
            if _role_codes(session, organization.id, role.id) - SCHOOL_APPLICABLE:
                raise Conflict("This role has organization-wide permissions.")
        _require_may_handle(session, context, access, role, school_id)
        # SoD check for the target member combining existing effective permissions + new role (RBAC-024).
        from app.authz.overrides import check_sod_for_role_change

        check_sod_for_role_change(
            session,
            organization.id,
            member.user_id,
            school_id,
            _role_codes(session, organization.id, role.id),
        )

        marks = current_marks(session)
        if marks.started_through is None or (
            not marks.verified
            and (ends_at is not None or (starts_at is not None and starts_at > marks.started_through))
        ):
            raise TimeUnverified(
                "The time cannot be verified, so a time-limited or scheduled assignment"
                " cannot be made."
            )
        if role.is_system_role and (starts_at is not None or ends_at is not None):
            # A dated administrator could silently leave the organization with none.
            raise InvalidInput("The administrator role is held without a start or end date.")
        if ends_at is not None and ends_at <= max(marks.ended_through, starts_at or marks.started_through):
            raise InvalidInput("ends_at must be in the future and after starts_at.")
        if is_governing_principal:
            _require_no_other_principal(
                session, organization.id, school_id, member.id, starts_at or marks.started_through, ends_at
            )
        needed_for_delegation = _role_codes(session, organization.id, role.id) | (
            {"school_principal.manage"} if is_governing_principal else {"role.assign"}
        )
        sources, cap = delegation_sources(
            session,
            context,
            needed_for_delegation,
            None if is_governing_principal else school_id,
        )
        # DEC-RBAC-006 / AC-023-08: prohibit onward re-delegation from derived/delegated sources.
        if sources:
            derived = session.scalar(
                select(DelegationSource.id)
                .where(
                    DelegationSource.organization_id == organization.id,
                    DelegationSource.dependent_assignment_id.in_(sources),
                )
                .limit(1)
            )
            if derived is not None:
                raise AccessDenied(
                    "Onward re-delegation from delegated authority is prohibited.",
                    reason="REDELEGATION_FORBIDDEN",
                )
        if cap is not None and (ends_at is None or ends_at > cap):
            raise AccessDenied(
                f"Your authority for this ends at {cap:%Y-%m-%d %H:%M:%S} UTC; the assignment"
                " must end no later.",
                reason="TEMPORARY_AUTHORITY",
            )

        _close_lapsed(session, context, member.id, role.id, school_id, marks.ended_through)
        assignment = RoleAssignment(
            organization_id=organization.id,
            membership_id=member.id,
            role_id=role.id,
            scope_type=scope.value,
            school_id=school_id,
            is_governing_principal=is_governing_principal,
            # Immediate grants take the verified lower mark, so they work at once everywhere.
            starts_at=starts_at or marks.started_through,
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


def _close_lapsed(session, context, membership_id, role_id, school_id, ended_through) -> None:
    """An assignment whose end has passed no longer blocks granting the role again."""
    model = RoleAssignment
    lapsed = session.scalars(
        select(model).where(
            model.organization_id == context.organization_id,
            model.membership_id == membership_id,
            model.role_id == role_id,
            model.school_id == school_id,
            model.status == ACTIVE,
            assignment_lapsed(ended_through),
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
    refuse_governing_principal: bool = False,
) -> RoleAssignment:
    """Withdraw an assignment. Existence and kind are disclosed only after the
    caller's ``role.assign`` authority has been checked."""
    with _change(session, context) as (organization, access), ending_lapsed(
        session, context, [organization.id]
    ):
        if refuse_governing_principal:
            access.require_somewhere("role.assign")
        else:
            if not (
                access.allows("school_principal.manage")
                or access.school_filter("role.assign") != frozenset()
            ):
                raise AccessDenied("Not permitted: role.assign.")
        assignment = _owned(session, RoleAssignment, organization.id, assignment_id)
        # Outside the actor's schools it does not exist for them.
        if assignment.is_governing_principal:
            if not access.allows("school_principal.manage") and not access.allows("role.assign", assignment.school_id):
                raise NotFound("RoleAssignment not found.")
            if refuse_governing_principal:
                raise Conflict(
                    "Governing Principal revocations must use the governing-principals endpoint."
                )
            access.require("school_principal.manage")
        elif not access.allows("role.assign", assignment.school_id):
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


# --- Role Templates, Copying & Impact Preview (RBAC-006 / RBAC-009 / RBAC-010) ---


def _template_permission_codes(session: Session, template_id: int) -> frozenset[str]:
    return frozenset(
        session.scalars(
            select(Permission.code)
            .join(
                RoleTemplatePermission,
                RoleTemplatePermission.permission_id == Permission.id,
            )
            .where(RoleTemplatePermission.template_id == template_id)
        ).all()
    )


def list_role_templates(
    session: Session,
    context: AuthContext,
    *,
    scope_type: str | None = None,
    school_id: int | None = None,
) -> list[dict]:
    """List active product-provided role templates visible to an authorized role viewer."""
    _user_context(context)
    access = resolve(session, context)
    if not access.allows("role.view", school_id):
        raise AccessDenied("Not permitted: role.view.")
    stmt = select(RoleTemplate).where(RoleTemplate.status == ACTIVE)
    if school_id is not None:
        stmt = stmt.where(RoleTemplate.scope_type == ScopeType.SCHOOL.value)
    elif scope_type is not None:
        if scope_type not in (ScopeType.TENANT.value, ScopeType.SCHOOL.value):
            raise InvalidInput("scope_type must be TENANT or SCHOOL.")
        stmt = stmt.where(RoleTemplate.scope_type == scope_type)
    templates = list(session.scalars(stmt.order_by(RoleTemplate.scope_type, RoleTemplate.template_code)))
    return [
        {
            "template_code": t.template_code,
            "display_name": t.display_name,
            "description": t.description,
            "scope_type": t.scope_type,
            "version": t.version,
            "status": t.status,
            "is_product_template": bool(t.is_product_template),
            "permissions": sorted(_template_permission_codes(session, t.id)),
        }
        for t in templates
    ]


def get_role_template(
    session: Session,
    context: AuthContext,
    template_code: str,
    *,
    school_id: int | None = None,
) -> dict:
    """Retrieve a single product-provided role template."""
    _user_context(context)
    access = resolve(session, context)
    if not access.allows("role.view", school_id):
        raise AccessDenied("Not permitted: role.view.")
    tmpl = session.scalar(
        select(RoleTemplate).where(
            RoleTemplate.template_code == template_code,
            RoleTemplate.status == ACTIVE,
        )
    )
    if tmpl is None or (school_id is not None and tmpl.scope_type != ScopeType.SCHOOL.value):
        raise NotFound("RoleTemplate not found.")
    return {
        "template_code": tmpl.template_code,
        "display_name": tmpl.display_name,
        "description": tmpl.description,
        "scope_type": tmpl.scope_type,
        "version": tmpl.version,
        "status": tmpl.status,
        "is_product_template": bool(tmpl.is_product_template),
        "permissions": sorted(_template_permission_codes(session, tmpl.id)),
    }


@authority_operation
@guarded("role.copy_from_template")
def copy_role_from_template(
    session: Session,
    context: AuthContext,
    *,
    template_code: str,
    role_code: str,
    display_name: str,
    description: str | None = None,
    scope: ScopeType = ScopeType.SCHOOL,
    school_id: int | None = None,
    override_permissions: Iterable[str] | None = None,
) -> Role:
    """Create an independent custom role copied from an active product role template."""
    _user_context(context)
    if not isinstance(scope, ScopeType) or (scope is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL role requires school_id; TENANT role takes none.")
    role_code = code_value(role_code, "role_code", 64)
    display_name = text_value(display_name, "display_name", 120)
    clean_desc = (
        text_value(description, "description", 500)
        if description is not None and description.strip()
        else None
    )
    with _change(session, context) as (organization, access):
        if scope is ScopeType.SCHOOL:
            access.require("role.manage", school_id)
            if _owned(session, School, organization.id, school_id).status != ACTIVE:
                raise Conflict("The school is not active.")
        else:
            access.require("role.manage")
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        tmpl = session.scalar(
            select(RoleTemplate).where(
                RoleTemplate.template_code == template_code,
                RoleTemplate.status == ACTIVE,
            )
        )
        if tmpl is None:
            raise NotFound("RoleTemplate not found.")
        if scope is ScopeType.SCHOOL and tmpl.scope_type != ScopeType.SCHOOL.value:
            raise Conflict("Cannot copy a TENANT template into a SCHOOL-owned role.")
        codes = (
            _codes(override_permissions)
            if override_permissions is not None
            else _template_permission_codes(session, tmpl.id)
        )
        if scope is ScopeType.SCHOOL and (codes - SCHOOL_APPLICABLE):
            raise Conflict("School-owned roles may only contain school-applicable permissions.")
        _require_governing_permission_grantable(session, context, codes)
        _within_ceiling(access, codes, school_id)
        _durably(session, context, codes | {"role.manage"}, school_id)
        role = Role(
            organization_id=organization.id,
            role_code=role_code,
            display_name=display_name,
            description=clean_desc if clean_desc is not None else tmpl.description,
            scope_type=scope.value,
            school_id=school_id,
            template_code=tmpl.template_code,
            source_template_version=tmpl.version,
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
            "role.copied_from_template",
            role,
            changes={
                "template_code": tmpl.template_code,
                "source_template_version": tmpl.version,
                "role_code": role_code,
                "scope_type": scope.value,
                "school_id": school_id,
                "permissions": sorted(codes),
            },
        )
    return role


@authority_operation
@guarded("role.copy")
def copy_existing_role(
    session: Session,
    context: AuthContext,
    *,
    source_role_id: int,
    role_code: str,
    display_name: str,
    description: str | None = None,
    scope: ScopeType = ScopeType.SCHOOL,
    school_id: int | None = None,
    override_permissions: Iterable[str] | None = None,
) -> Role:
    """Create an independent custom role copied from a permitted existing role."""
    _user_context(context)
    if not isinstance(scope, ScopeType) or (scope is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL role requires school_id; TENANT role takes none.")
    role_code = code_value(role_code, "role_code", 64)
    display_name = text_value(display_name, "display_name", 120)
    clean_desc = (
        text_value(description, "description", 500)
        if description is not None and description.strip()
        else None
    )
    with _change(session, context) as (organization, access):
        if scope is ScopeType.SCHOOL:
            access.require("role.manage", school_id)
            if _owned(session, School, organization.id, school_id).status != ACTIVE:
                raise Conflict("The school is not active.")
        else:
            access.require("role.manage")
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        source = _owned(session, Role, organization.id, source_role_id)
        if source.is_system_role:
            raise Conflict("Protected system roles cannot be copied directly.")
        if source.scope_type == ScopeType.SCHOOL.value and (
            scope is not ScopeType.SCHOOL or school_id != source.school_id
        ):
            if not access.allows("role.manage"):
                raise NotFound("Role not found.")
        codes = (
            _codes(override_permissions)
            if override_permissions is not None
            else frozenset(_role_codes(session, organization.id, source.id))
        )
        if scope is ScopeType.SCHOOL and (codes - SCHOOL_APPLICABLE):
            raise Conflict("Source role contains organization-wide permissions invalid for SCHOOL scope.")
        _require_governing_permission_grantable(session, context, codes)
        _within_ceiling(access, codes, school_id)
        _durably(session, context, codes | {"role.manage"}, school_id)
        role = Role(
            organization_id=organization.id,
            role_code=role_code,
            display_name=display_name,
            description=clean_desc if clean_desc is not None else source.description,
            scope_type=scope.value,
            school_id=school_id,
            template_code=source.template_code,
            source_template_version=source.source_template_version,
            source_role_id=source.id,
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
            "role.copied",
            role,
            changes={
                "source_role_id": source.id,
                "role_code": role_code,
                "scope_type": scope.value,
                "school_id": school_id,
                "permissions": sorted(codes),
            },
        )
    return role


def preview_role_change_impact(
    session: Session,
    context: AuthContext,
    *,
    role_id: int,
    proposed_permissions: Iterable[str] | None = None,
    proposed_status: str | None = None,
    school_id: int | None = None,
) -> dict:
    """Strictly read-only impact preview of modifying a shared role's permissions or status."""
    _user_context(context)
    access = resolve(session, context)
    if not access.allows("role.view", school_id):
        raise AccessDenied("Not permitted: role.view.")
    role = _owned(session, Role, context.organization_id, role_id)
    if not access.allows("role.view"):
        if role.scope_type != ScopeType.SCHOOL.value or (
            school_id is not None and role.school_id != school_id
        ) or not access.allows("role.view", role.school_id):
            raise NotFound("Role not found.")
    elif school_id is not None and role.scope_type == ScopeType.SCHOOL.value and role.school_id != school_id:
        raise NotFound("Role not found.")
    current = frozenset(_role_codes(session, context.organization_id, role.id))
    wanted = _codes(proposed_permissions) if proposed_permissions is not None else current
    added = sorted(wanted - current)
    removed = sorted(current - wanted)

    active_assignments = list(
        session.scalars(
            select(RoleAssignment).where(
                RoleAssignment.organization_id == context.organization_id,
                RoleAssignment.role_id == role.id,
                RoleAssignment.status == ACTIVE,
            )
        ).all()
    )
    marks = current_marks(session)
    working = set(
        session.scalars(
            select(OrganizationMembership.id)
            .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == context.organization_id,
                OrganizationMembership.membership_status == ACTIVE,
                UserAccount.account_status == ACTIVE,
                not_suspended(UserAccount.id),
            )
        )
    )
    in_force = set(
        session.scalars(
            select(RoleAssignment.id).where(
                RoleAssignment.organization_id == context.organization_id,
                RoleAssignment.role_id == role.id,
                RoleAssignment.status == ACTIVE,
                *assignment_in_force(marks),
            )
        )
    )
    counts = {"effective": 0, "scheduled": 0, "inactive": 0, "lapsed": 0}
    live = []
    for item in active_assignments:
        if marks.ended_through is not None and item.ends_at is not None and item.ends_at <= marks.ended_through:
            counts["lapsed"] += 1
            continue
        live.append(item)
        if marks.started_through is not None and item.starts_at > marks.started_through:
            counts["scheduled"] += 1
        elif item.id in in_force and item.membership_id in working and role.status == ACTIVE:
            counts["effective"] += 1
        else:
            counts["inactive"] += 1
    affected_schools = sorted({a.school_id for a in live if a.school_id is not None})
    has_tenant_assignments = any(a.scope_type == ScopeType.TENANT.value for a in live)
    has_governing = any(a.is_governing_principal for a in live)

    issues: list[str] = []

    def probe(issue: str | None, check: Callable[[], None]) -> None:
        try:
            check()
        except ServiceError as refusal:
            message = f"{issue or refusal.reason}: {refusal}"
            if message not in issues:
                issues.append(message)

    if role.is_system_role:
        issues.append("PROTECTED_SYSTEM_ROLE: System roles cannot be modified through ordinary management.")
    probe(None, lambda: access.require("role.manage", role.school_id))
    if proposed_status not in (None, ACTIVE, INACTIVE):
        issues.append("INVALID_STATUS: Status must be ACTIVE or INACTIVE.")
    if proposed_permissions is not None and not role.is_system_role:
        for issue, check in _permission_change_checks(session, context, access, role, current, wanted):
            probe(issue, check)
    if proposed_status in (ACTIVE, INACTIVE) and proposed_status != role.status and not role.is_system_role:
        for issue, check in _status_change_checks(
            session, context, access, role, proposed_status, wanted
        ):
            probe(issue, check)

    return {
        "role_id": role.id,
        "role_code": role.role_code,
        "current_row_version": role.row_version,
        "current_status": role.status,
        "proposed_status": proposed_status or role.status,
        "current_permissions": sorted(current),
        "added_permissions": added,
        "removed_permissions": removed,
        "affected_assignment_count": len(live),
        "effective_assignment_count": counts["effective"],
        "scheduled_assignment_count": counts["scheduled"],
        "inactive_assignment_count": counts["inactive"],
        "lapsed_assignment_count": counts["lapsed"],
        "affected_school_ids": affected_schools,
        "has_tenant_assignments": has_tenant_assignments,
        "has_governing_principal_assignment": has_governing,
        "prohibited_or_protected_issues": issues,
        "can_apply": len(issues) == 0,
    }


def preview_membership_removal(
    session: Session, context: AuthContext, *, membership_id: int, school_id: int | None = None
) -> dict:
    """Read-only: what removing a member (or removing them from one School) would end now.

    Selects rows as the removal does and runs its authority checks. The last-administrator
    safeguard is decided only when the removal is made.
    """
    _user_context(context)
    access = resolve(session, context)
    if school_id is None:
        access.require("membership.manage")
    else:
        if not (
            access.allows("membership.remove_school", school_id)
            or access.allows("membership.manage", school_id)
        ):
            raise AccessDenied("Not permitted: membership.remove_school.")
        access.require("role.assign", school_id)
        _owned(session, School, context.organization_id, school_id)
    organization_id = context.organization_id
    membership = _owned(session, OrganizationMembership, organization_id, membership_id)
    query = select(RoleAssignment).where(
        RoleAssignment.organization_id == organization_id,
        RoleAssignment.membership_id == membership.id,
        RoleAssignment.status == ACTIVE,
    )
    if school_id is not None:
        query = query.where(
            RoleAssignment.scope_type == ScopeType.SCHOOL.value,
            RoleAssignment.school_id == school_id,
        )
    assignments = list(session.scalars(query))
    blockers: list[str] = []

    def blocked(message: str) -> None:
        if message not in blockers:
            blockers.append(message)

    if membership.membership_status == REVOKED:
        blocked("This membership has already been removed.")
    if school_id is not None and not assignments:
        blocked("This person holds no role at this School.")
    for item in assignments:
        role = session.get(Role, item.role_id, populate_existing=True)
        if school_id is None and role.is_system_role:
            blocked("Revoke the Super Administrator role first.")
        if item.is_governing_principal and not access.allows("school_principal.manage"):
            blocked("Only someone who manages Principal appointments can remove a governing Principal.")
        try:
            _require_may_handle(session, context, access, role, item.school_id)
        except ServiceError:
            blocked(f"You may not withdraw the role \u201c{role.display_name}\u201d.")
    from app.teaching.service import assignments_ending_on_departure

    return {
        "membership_id": membership.id,
        "school_id": school_id,
        "role_assignments": len(assignments),
        "personal_additions": len(
            _allow_overrides_to_end(session, organization_id, membership.id, school_id)
        ),
        "delegations": len(_delegations_to_end(session, organization_id, membership.id, school_id)),
        "teaching_assignments": len(
            assignments_ending_on_departure(session, organization_id, membership.id, school_id)
        ),
        "blockers": blockers,
    }
