"""Individual permission overrides (ALLOW/DENY), resource-scope validation, effective-access
explainability, and configurable Separation-of-Duties (RBAC-012..015, 021..024).

Reuses app.authz.access (single authoritative resolver), app.authz.clock (monotonic marks),
app.authz.service locking/ceiling/durability/last-admin safeguards, and app.audit.events.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import tenant_event
from app.authz.access import (
    Access,
    _held_by,
    current_school_memberships,
    durable_access,
    effective_overrides,
    lock_organization,
    resolve,
)
from app.authz.clock import Marks, TimeUnverified, current_marks
from app.authz.delegation_lapse import ending_lapsed
from app.authz.context import AuthContext, ScopeType
from app.authz.models import (
    OrganizationMembership,
    Permission,
    RbacSodRule,
    Role,
    RoleAssignment,
    UserPermissionOverride,
)
from app.authz.permissions import (
    ACCESS_ADMIN_PERMISSIONS,
    CATALOGUE,
    RESERVED_GOVERNANCE,
    SCHOOL_APPLICABLE,
)
from app.authz.service import (
    _check_version,
    _durably,
    _owned,
    _require_governing_permission_grantable,
    _user_context,
    _within_ceiling,
    holds_administrator_role,
    keeping_an_administrator,
)
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.entitlements.catalogue import STUDENT_MANAGEMENT, module_for_permission
from app.entitlements.service import operational_entitlement
from app.organizations.models import (
    ACTIVE,
    CampusAdministrator,
    Organization,
    School,
    SchoolCampusAssignment,
)
from app.validation import code_value, instant_value, text_value

VALID_OVERRIDE_SCOPES = frozenset({"TENANT", "SCHOOL", "CAMPUS", "DEPARTMENT", "ACADEMIC_YEAR"})
RESOURCE_SCOPES = frozenset({"CAMPUS", "DEPARTMENT", "ACADEMIC_YEAR"})
REVOKED = "REVOKED"
RETIRED = "RETIRED"

# R2 (RBAC-IMPL-002-R2 section B): the only (resource scope -> permission) combinations whose business
# operations were traced in the accepted API inventory and enforce the restriction (see the
# scope-enforcement matrix). Any other combination is rejected when an override is created, so an
# override never appears to restrict access while being silently ignored by relevant operations.
SUPPORTED_RESOURCE_PERMISSIONS: dict[str, frozenset[str]] = {
    "CAMPUS": frozenset({"campus.view", "campus.manage"}),
    "DEPARTMENT": frozenset({"academic.view", "academic.manage"}),
    "ACADEMIC_YEAR": frozenset({"academic.view", "academic_calendar.manage"}),
}

# Protected permissions that may never be stripped from the last effective administrator
# via an individual DENY override (DEC-RBAC-005 / AC-013-09).
RECOVERY_PROTECTED_PERMISSIONS = frozenset(
    {
        "organization.view",
        "organization.manage",
        "membership.view",
        "membership.manage",
        "role.view",
        "role.manage",
        "role.assign",
        "access_admin.manage",
        "school_principal.manage",
        "audit.view",
    }
)


def _validate_scope_and_resource(
    session: Session,
    organization_id: int,
    scope_type: str,
    school_id: int | None,
    resource_id: int | None,
    permission_code: str,
) -> None:
    if scope_type not in VALID_OVERRIDE_SCOPES:
        raise InvalidInput(f"Unsupported scope_type: {scope_type!r}.")
    if scope_type == "TENANT":
        if school_id is not None or resource_id is not None:
            raise InvalidInput("TENANT scope accepts neither school_id nor resource_id.")
        return
    if scope_type == "SCHOOL":
        if school_id is None or resource_id is not None:
            raise InvalidInput("SCHOOL scope requires school_id and takes no resource_id.")
        if permission_code not in SCHOOL_APPLICABLE:
            raise Conflict(f"Permission {permission_code!r} is Trust-only and cannot be School-scoped.")
        _owned(session, School, organization_id, school_id)
        return
    # Resource-level scope (CAMPUS, DEPARTMENT, ACADEMIC_YEAR): school_id AND resource_id mandatory
    if school_id is None or resource_id is None:
        raise InvalidInput(f"{scope_type} scope requires both school_id and resource_id.")
    if permission_code not in SCHOOL_APPLICABLE:
        raise Conflict(f"Permission {permission_code!r} cannot be resource-scoped.")
    if permission_code not in SUPPORTED_RESOURCE_PERMISSIONS[scope_type]:
        raise Conflict(
            f"Permission {permission_code!r} is not enforced on {scope_type} resources by any business "
            "operation; the combination is rejected so it cannot be silently ignored. Supported: "
            + ", ".join(sorted(SUPPORTED_RESOURCE_PERMISSIONS[scope_type]))
            + "."
        )
    _owned(session, School, organization_id, school_id)
    if scope_type == "CAMPUS":
        from app.organizations.models import Campus, SchoolCampusAssignment

        campus = session.scalar(
            select(Campus.id).where(
                Campus.organization_id == organization_id, Campus.id == resource_id
            )
        )
        if campus is None:
            raise NotFound("Campus not found.")
        linked = session.scalar(
            select(SchoolCampusAssignment.id).where(
                SchoolCampusAssignment.organization_id == organization_id,
                SchoolCampusAssignment.school_id == school_id,
                SchoolCampusAssignment.campus_id == resource_id,
                SchoolCampusAssignment.status == ACTIVE,
            )
        )
        if linked is None:
            raise NotFound("Campus is not actively assigned to this School.")
    elif scope_type == "DEPARTMENT":
        from app.academics.models import AcademicDepartment

        dept = session.scalar(
            select(AcademicDepartment.id).where(
                AcademicDepartment.organization_id == organization_id,
                AcademicDepartment.school_id == school_id,
                AcademicDepartment.id == resource_id,
            )
        )
        if dept is None:
            raise NotFound("AcademicDepartment not found.")
    elif scope_type == "ACADEMIC_YEAR":
        from app.academics.models import AcademicYear

        ay = session.scalar(
            select(AcademicYear.id).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.id == resource_id,
            )
        )
        if ay is None:
            raise NotFound("AcademicYear not found.")


def _override_state(row: UserPermissionOverride, marks: Marks) -> str:
    """Lifecycle only, on the authorization clock (as ``_override_in_force``). Whether the
    person can use the permission is what effective access answers."""
    if row.status != ACTIVE:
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


def _serialize_override(row: UserPermissionOverride, code: str, marks: Marks) -> dict[str, Any]:
    return {
        "effective_state": _override_state(row, marks),
        "id": row.id,
        "organization_id": row.organization_id,
        "membership_id": row.membership_id,
        "permission_code": code,
        "effect": row.effect,
        "scope_type": row.scope_type,
        "school_id": row.school_id,
        "resource_id": row.resource_id,
        "status": row.status,
        "starts_at": row.starts_at,
        "ends_at": row.ends_at,
        "reason": row.reason,
        "granted_by_user_id": row.granted_by_user_id,
        "granted_by_source_assignment_id": row.granted_by_source_assignment_id,
        "revoked_at": row.revoked_at,
        "revoked_by_user_id": row.revoked_by_user_id,
        "revocation_reason": row.revocation_reason,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "row_version": row.row_version,
    }


def list_permission_overrides(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    school_id: int | None = None,
    include_revoked: bool = False,
) -> list[dict[str, Any]]:
    _user_context(context)
    access = resolve(session, context)
    if not access.allows("role.view", school_id):
        raise AccessDenied("Not permitted: role.view.")
    member = _owned(session, OrganizationMembership, context.organization_id, membership_id)
    trust_view = _require_visible_member(session, access, context, member.id, school_id)
    stmt = (
        select(UserPermissionOverride, Permission.code)
        .join(Permission, Permission.id == UserPermissionOverride.permission_id)
        .where(
            UserPermissionOverride.organization_id == context.organization_id,
            UserPermissionOverride.membership_id == member.id,
        )
    )
    if not include_revoked:
        stmt = stmt.where(UserPermissionOverride.status == ACTIVE)
    if school_id is not None:
        stmt = stmt.where(
            (UserPermissionOverride.school_id == school_id)
            | (UserPermissionOverride.scope_type == "TENANT")
        )
    rows = session.execute(stmt.order_by(UserPermissionOverride.id)).all()
    marks = current_marks(session)
    items = [_serialize_override(ov, code, marks) for ov, code in rows]
    if not trust_view:
        for item in items:
            if item["scope_type"] == ScopeType.TENANT.value:
                item["reason"] = item["revocation_reason"] = None
    return items


def _require_visible_member(
    session: Session,
    access: Access,
    context: AuthContext,
    membership_id: int,
    school_id: int | None,
) -> bool:
    """PO-8: True for a Trust-wide viewer. A School viewer may look only at a current member
    of that School; anyone else is reported as not found."""
    if access.allows("role.view"):
        return True
    linked = current_school_memberships(current_marks(session), context.organization_id, school_id)
    if not session.scalar(
        select(linked.where(RoleAssignment.membership_id == membership_id).exists())
    ):
        raise NotFound("OrganizationMembership not found.")
    return False


def _potential_permissions(
    session: Session,
    organization_id: int,
    user_id: int,
    school_id: int | None,
    *,
    include_role_ids: frozenset[int] = frozenset(),
    ignore_deny_id: int | None = None,
    extra_allows: frozenset[str] | set[str] | None = None,
) -> set[str]:
    """Every permission the member could hold at this scope at any moment from now on (R2, AC-022-07).

    Mandatory separation of duties must hold across authorization-clock transitions, so this is the
    *worst case over time*, not the instantaneous effective set:

    * role assignments and ALLOW overrides count while they are ACTIVE and not yet ended, even if their
      start date is still in the future (scheduled activation);
    * a membership that is suspended still counts (it can be restored);
    * a DENY only masks when it is permanent (no end date) and already in force, so a DENY that
      expires, or one that has not started, never hides a conflict that its expiry would reveal;
    * ``include_role_ids`` treats inactive roles as active (role reactivation).
    """
    from sqlalchemy import or_, true

    from app.authz.models import RolePermission

    marks = current_marks(session)
    verified_time = marks.started_through is not None

    def _not_ended(column):
        return or_(column.is_(None), column > marks.ended_through) if verified_time else true()

    granted: set[str] = set()
    role_rows = session.execute(
        select(RoleAssignment.scope_type, RoleAssignment.school_id, Permission.code)
        .select_from(OrganizationMembership)
        .join(
            RoleAssignment,
            and_(
                RoleAssignment.organization_id == OrganizationMembership.organization_id,
                RoleAssignment.membership_id == OrganizationMembership.id,
            ),
        )
        .join(
            Role,
            and_(Role.organization_id == RoleAssignment.organization_id, Role.id == RoleAssignment.role_id),
        )
        .join(
            RolePermission,
            and_(RolePermission.organization_id == Role.organization_id, RolePermission.role_id == Role.id),
        )
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.membership_status != REVOKED,
            RoleAssignment.status == ACTIVE,
            _not_ended(RoleAssignment.ends_at),
            or_(Role.status == ACTIVE, Role.id.in_(include_role_ids)) if include_role_ids else Role.status == ACTIVE,
            RolePermission.grant_status == ACTIVE,
        )
    ).all()
    for scope_type, row_school, code in role_rows:
        if scope_type == "TENANT":
            if school_id is None or code in SCHOOL_APPLICABLE:
                granted.add(code)
        elif school_id is not None and row_school == school_id and code in SCHOOL_APPLICABLE:
            granted.add(code)

    denied: set[str] = set()
    ov_rows = session.execute(
        select(
            UserPermissionOverride.id,
            Permission.code,
            UserPermissionOverride.effect,
            UserPermissionOverride.scope_type,
            UserPermissionOverride.school_id,
            UserPermissionOverride.starts_at,
            UserPermissionOverride.ends_at,
        )
        .select_from(OrganizationMembership)
        .join(
            UserPermissionOverride,
            and_(
                UserPermissionOverride.organization_id == OrganizationMembership.organization_id,
                UserPermissionOverride.membership_id == OrganizationMembership.id,
            ),
        )
        .join(Permission, Permission.id == UserPermissionOverride.permission_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.membership_status != REVOKED,
            UserPermissionOverride.status == ACTIVE,
            _not_ended(UserPermissionOverride.ends_at),
        )
    ).all()
    for ov_id, code, effect, scope_type, row_school, starts_at, ends_at in ov_rows:
        applies = scope_type == "TENANT" or (
            scope_type == "SCHOOL" and school_id is not None and row_school == school_id
        )
        if not applies:
            continue
        if scope_type == "TENANT" and school_id is not None and code not in SCHOOL_APPLICABLE:
            continue
        if effect == "ALLOW":
            granted.add(code)
        elif (
            ov_id != ignore_deny_id
            and ends_at is None
            and verified_time
            and starts_at <= marks.started_through
        ):
            denied.add(code)
    if extra_allows:
        granted |= set(extra_allows)
    # Include active/scheduled GENERAL_PERMISSION and ACTING_AUTHORITY delegations (never
    # APPROVAL_AUTHORITY) so mandatory SoD cannot be bypassed via delegation (RBAC-016..020 / 024).
    from app.authz.models import PermissionDelegation

    del_rows = session.execute(
        select(
            Permission.code,
            PermissionDelegation.scope_type,
            PermissionDelegation.school_id,
        )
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
            OrganizationMembership.membership_status != REVOKED,
            PermissionDelegation.status == ACTIVE,
            PermissionDelegation.delegation_kind.in_(("GENERAL_PERMISSION", "ACTING_AUTHORITY")),
            _not_ended(PermissionDelegation.ends_at),
        )
    ).all()
    for code, scope_type, row_school in del_rows:
        if scope_type == "TENANT":
            if school_id is None or code in SCHOOL_APPLICABLE:
                granted.add(code)
        elif school_id is not None and row_school == school_id and code in SCHOOL_APPLICABLE:
            granted.add(code)
    return granted - denied


def _evaluate_sod_for_member(
    session: Session,
    organization_id: int,
    user_id: int,
    school_id: int | None,
    *,
    extra_allow: str | None = None,
    extra_allows: frozenset[str] | set[str] | None = None,
    ignore_deny_id: int | None = None,
    include_role_ids: frozenset[int] = frozenset(),
    rules: list[RbacSodRule] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if rules is None:
        rules = list(
            session.scalars(
                select(RbacSodRule).where(
                    RbacSodRule.organization_id == organization_id,
                    RbacSodRule.status == ACTIVE,
                )
            ).all()
        )
    if not rules:
        return [], []
    added = set(extra_allows or ())
    if extra_allow is not None:
        added.add(extra_allow)
    effective = _potential_permissions(
        session,
        organization_id,
        user_id,
        school_id,
        include_role_ids=include_role_ids,
        ignore_deny_id=ignore_deny_id,
        extra_allows=added or None,
    )
    mandatory: list[dict[str, Any]] = []
    advisory: list[dict[str, Any]] = []
    for r in rules:
        if r.permission_a_code in effective and r.permission_b_code in effective:
            info = {
                "rule_code": r.rule_code,
                "display_name": r.display_name,
                "severity": r.severity,
                "permission_a_code": r.permission_a_code,
                "permission_b_code": r.permission_b_code,
            }
            if r.severity == "MANDATORY":
                mandatory.append(info)
            else:
                advisory.append(info)
    return mandatory, advisory


def _scopes_of_user(session: Session, organization_id: int, user_id: int) -> list[int | None]:
    """Every scope at which the member holds, or is scheduled to hold, anything: the tenant plus each School."""
    school_ids = set(
        session.scalars(
            select(RoleAssignment.school_id)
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
                RoleAssignment.status == ACTIVE,
                RoleAssignment.school_id.is_not(None),
            )
        ).all()
    ) | set(
        session.scalars(
            select(UserPermissionOverride.school_id)
            .join(
                OrganizationMembership,
                and_(
                    OrganizationMembership.organization_id == UserPermissionOverride.organization_id,
                    OrganizationMembership.id == UserPermissionOverride.membership_id,
                ),
            )
            .where(
                UserPermissionOverride.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
                UserPermissionOverride.status == ACTIVE,
                UserPermissionOverride.scope_type == "SCHOOL",
            )
        ).all()
    )
    return [None, *sorted(i for i in school_ids if i is not None)]


def check_sod_for_user_all_scopes(
    session: Session,
    organization_id: int,
    user_id: int,
    *,
    include_role_ids: frozenset[int] = frozenset(),
    rules: list[RbacSodRule] | None = None,
    context_label: str = "restoring access",
) -> None:
    """Refuse (Conflict) if any MANDATORY rule would be violated by the member at any scope."""
    for scope in _scopes_of_user(session, organization_id, user_id):
        mandatory, _ = _evaluate_sod_for_member(
            session,
            organization_id,
            user_id,
            scope,
            include_role_ids=include_role_ids,
            rules=rules,
        )
        if mandatory:
            raise Conflict(
                f"{context_label.capitalize()} would violate mandatory separation-of-duties rule "
                f"{mandatory[0]['rule_code']}."
            )


def check_sod_for_role_holders(
    session: Session,
    organization_id: int,
    role_id: int,
    added_codes: frozenset[str] | set[str],
    *,
    reactivating: bool = False,
) -> None:
    """Refuse widening or reactivating a shared role if any holder would breach a MANDATORY rule."""
    holders = session.execute(
        select(OrganizationMembership.user_id, RoleAssignment.school_id)
        .join(
            RoleAssignment,
            and_(
                RoleAssignment.organization_id == OrganizationMembership.organization_id,
                RoleAssignment.membership_id == OrganizationMembership.id,
            ),
        )
        .where(
            RoleAssignment.organization_id == organization_id,
            RoleAssignment.role_id == role_id,
            RoleAssignment.status == ACTIVE,
            OrganizationMembership.membership_status != REVOKED,
        )
    ).all()
    include = frozenset({role_id}) if reactivating else frozenset()
    for holder_user_id, holder_school_id in sorted(set(holders), key=lambda h: (h[0], h[1] or 0)):
        scopes = (
            _scopes_of_user(session, organization_id, holder_user_id)
            if holder_school_id is None
            else [holder_school_id]
        )
        for scope in scopes:
            mandatory, _ = _evaluate_sod_for_member(
                session,
                organization_id,
                holder_user_id,
                scope,
                extra_allows=added_codes,
                include_role_ids=include,
            )
            if mandatory:
                raise Conflict(
                    f"Mandatory separation-of-duties conflict: {mandatory[0]['rule_code']}."
                )


def check_sod_for_role_change(
    session: Session,
    organization_id: int,
    user_id: int,
    school_id: int | None,
    added_permissions: frozenset[str] | set[str],
) -> list[dict[str, Any]]:
    """Evaluate active SoD rules for role assignment or shared role amendment.

    Raises Conflict if any MANDATORY rule is violated; returns advisory warnings.
    """
    if not added_permissions:
        return []
    mandatory, advisory = _evaluate_sod_for_member(
        session,
        organization_id,
        user_id,
        school_id,
        extra_allows=added_permissions,
    )
    if mandatory:
        raise Conflict(
            f"Mandatory separation-of-duties conflict: {mandatory[0]['rule_code']}."
        )
    return advisory


@authority_operation
@guarded("permission_override.grant")
def grant_permission_override(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    permission_code: str,
    effect: str,
    scope_type: str,
    school_id: int | None = None,
    resource_id: int | None = None,
    reason: str,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
) -> dict[str, Any]:
    """Grant an individual ALLOW addition or DENY restriction with full RBAC-012..024 guards."""
    _user_context(context)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Not permitted.")
        access = resolve(session, context)
        target_school = None if scope_type == "TENANT" else school_id
        access.require("role.manage", target_school)
        member = _owned(session, OrganizationMembership, org.id, membership_id)
        if effect not in ("ALLOW", "DENY"):
            raise InvalidInput("effect must be ALLOW or DENY.")
        if permission_code not in CATALOGUE:
            raise InvalidInput(f"Unknown permission code: {permission_code!r}.")
        clean_reason = text_value(reason, "reason", 500)
        starts_at = None if starts_at is None else instant_value(starts_at, "starts_at")
        ends_at = None if ends_at is None else instant_value(ends_at, "ends_at")
        _validate_scope_and_resource(
            session, org.id, scope_type, school_id, resource_id, permission_code
        )
        if member.user_id == context.actor_user_id:
            raise AccessDenied(
                "You cannot grant or restrict your own individual permissions.",
                reason="SELF_OVERRIDE",
            )
        if member.membership_status != ACTIVE:
            raise Conflict("The target member is not active.")
        if target_school is not None and effect == "ALLOW":
            if _owned(session, School, org.id, target_school).status != ACTIVE:
                raise Conflict("The school is not active.")

        # Ceiling, reserved governance, and access_admin.manage protection
        if effect == "ALLOW":
            _require_governing_permission_grantable(session, context, {permission_code})
            _within_ceiling(access, {permission_code}, target_school)
            _durably(session, context, {permission_code, "role.manage"}, target_school)
            mandatory_sod, advisory_sod = _evaluate_sod_for_member(
                session, org.id, member.user_id, target_school, extra_allow=permission_code
            )
            if mandatory_sod:
                raise Conflict(
                    f"Mandatory separation-of-duties conflict: {mandatory_sod[0]['rule_code']}."
                )
        else:
            advisory_sod = []
            # Only a Trust holder of access_admin.manage may deny role.manage/role.assign
            if permission_code in ACCESS_ADMIN_PERMISSIONS and not access.allows("access_admin.manage"):
                raise AccessDenied(
                    "Restricting permission-administration authority requires access_admin.manage.",
                    reason="ACCESS_ADMIN_APPOINTMENT_REQUIRED",
                )
            if scope_type == "TENANT" and permission_code in RECOVERY_PROTECTED_PERMISSIONS:
                # A lasting restriction on recovery authority may not rest on authority that ends.
                _durably(session, context, {"role.manage"}, None)

        marks = current_marks(session)
        if marks.started_through is None or (
            not marks.verified
            and (ends_at is not None or (starts_at is not None and starts_at > marks.started_through))
        ):
            raise TimeUnverified("Time cannot be verified for time-bound permission override.")
        if ends_at is not None and ends_at <= max(marks.ended_through, starts_at or marks.started_through):
            raise InvalidInput("ends_at must be in the future and after starts_at.")

        perm_id = session.scalar(select(Permission.id).where(Permission.code == permission_code))
        ov = UserPermissionOverride(
            organization_id=org.id,
            membership_id=member.id,
            permission_id=perm_id,
            effect=effect,
            scope_type=scope_type,
            school_id=school_id,
            resource_id=resource_id,
            status=ACTIVE,
            starts_at=starts_at or marks.started_through,
            ends_at=ends_at,
            reason=clean_reason,
            granted_by_user_id=context.actor_user_id,
        )
        # A new restriction on a grantor ends their continuing delegations (PO-20).
        with ending_lapsed(session, context, [org.id]) if effect == "DENY" else nullcontext():
            if effect == "DENY" and scope_type == "TENANT" and permission_code in RECOVERY_PROTECTED_PERMISSIONS:
                with keeping_an_administrator(session, [org.id]):
                    session.add(ov)
                    session.flush()
            else:
                session.add(ov)
                session.flush()
        tenant_event(
            session,
            context,
            "permission_override.granted",
            ov,
            changes={
                "membership_id": member.id,
                "permission_code": permission_code,
                "effect": effect,
                "scope_type": scope_type,
                "school_id": school_id,
                "resource_id": resource_id,
                "reason": clean_reason,
                "ends_at": ends_at,
            },
        )
        result = _serialize_override(ov, permission_code, current_marks(session))
        result["advisory_sod_warnings"] = advisory_sod
        return result


@authority_operation
@guarded("permission_override.update")
def update_permission_override(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    override_id: int,
    expected_row_version: int,
    reason: str | None = None,
    ends_at: datetime | None = None,
) -> dict[str, Any]:
    _user_context(context)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Not permitted.")
        ov = _owned(session, UserPermissionOverride, org.id, override_id)
        if ov.membership_id != membership_id:
            raise NotFound("UserPermissionOverride not found.")
        access = resolve(session, context)
        target_school = None if ov.scope_type == "TENANT" else ov.school_id
        access.require("role.manage", target_school)
        _check_version(ov, expected_row_version)
        if ov.status != ACTIVE:
            raise Conflict("Only ACTIVE overrides may be amended.")
        perm_code = session.scalar(select(Permission.code).where(Permission.id == ov.permission_id))
        member = _owned(session, OrganizationMembership, org.id, membership_id)
        if reason is not None:
            ov.reason = text_value(reason, "reason", 500)
        if ends_at is not None:
            clean_end = instant_value(ends_at, "ends_at")
            if clean_end <= ov.starts_at:
                raise InvalidInput("ends_at must be after starts_at.")
            previously_permanent = ov.ends_at is None
            extends = ov.ends_at is not None and clean_end > ov.ends_at
            if ov.effect == "ALLOW" and extends:
                # Prolonging an addition is a lasting change: same guards as creating it (R2 section D).
                _require_governing_permission_grantable(session, context, {perm_code})
                _within_ceiling(access, {perm_code}, target_school)
                _durably(session, context, {perm_code, "role.manage"}, target_school)
            ov.ends_at = clean_end
            session.flush()
            if ov.effect == "DENY" and previously_permanent and ov.scope_type in ("TENANT", "SCHOOL"):
                # A permanent restriction made temporary stops masking when it ends: re-prove SoD
                # for the permissions it hid.
                mandatory_sod, _ = _evaluate_sod_for_member(
                    session,
                    org.id,
                    member.user_id,
                    None if ov.scope_type == "TENANT" else ov.school_id,
                    ignore_deny_id=ov.id,
                )
                if mandatory_sod:
                    raise Conflict(
                        "Giving this restriction an end date would later violate mandatory "
                        f"separation-of-duties rule: {mandatory_sod[0]['rule_code']}."
                    )
        session.flush()
        tenant_event(
            session,
            context,
            "permission_override.updated",
            ov,
            changes={"reason": ov.reason, "ends_at": ov.ends_at},
        )
        return _serialize_override(ov, perm_code, current_marks(session))


@authority_operation
@guarded("permission_override.revoke")
def revoke_permission_override(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    override_id: int,
    expected_row_version: int,
    reason: str,
) -> dict[str, Any]:
    _user_context(context)
    clean_reason = text_value(reason, "reason", 500)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Not permitted.")
        ov = _owned(session, UserPermissionOverride, org.id, override_id)
        if ov.membership_id != membership_id:
            raise NotFound("UserPermissionOverride not found.")
        member = _owned(session, OrganizationMembership, org.id, membership_id)
        if member.user_id == context.actor_user_id and ov.effect == "DENY":
            raise AccessDenied(
                "You cannot revoke your own DENY restriction.",
                reason="SELF_RESTRICTION_REVOKE",
            )
        access = resolve(session, context)
        target_school = None if ov.scope_type == "TENANT" else ov.school_id
        access.require("role.manage", target_school)
        _check_version(ov, expected_row_version)
        if ov.status != ACTIVE:
            raise Conflict("Override is already revoked.")
        perm_code = session.scalar(select(Permission.code).where(Permission.id == ov.permission_id))
        if ov.effect == "DENY" and perm_code in ACCESS_ADMIN_PERMISSIONS and not access.allows("access_admin.manage"):
            raise AccessDenied(
                "Revoking a restriction on permission-administration authority requires access_admin.manage.",
                reason="ACCESS_ADMIN_APPOINTMENT_REQUIRED",
            )
        advisory_sod: list[dict[str, Any]] = []
        if ov.effect == "DENY":
            mandatory_sod, advisory_sod = _evaluate_sod_for_member(
                session,
                org.id,
                member.user_id,
                None if ov.scope_type == "TENANT" else ov.school_id,
                ignore_deny_id=ov.id,
            )
            if mandatory_sod:
                raise Conflict(
                    f"Revoking this DENY would violate mandatory separation-of-duties rule: "
                    f"{mandatory_sod[0]['rule_code']}."
                )
        now = session.scalar(select(UTC_NOW))
        ov.status = REVOKED
        ov.revoked_at = now
        ov.revoked_by_user_id = context.actor_user_id
        ov.revocation_reason = clean_reason
        session.flush()
        tenant_event(
            session,
            context,
            "permission_override.revoked",
            ov,
            changes={"permission_code": perm_code, "effect": ov.effect, "reason": clean_reason},
        )
        result = _serialize_override(ov, perm_code, current_marks(session))
        result["advisory_sod_warnings"] = advisory_sod
        return result


@dataclass
class _Snapshot:
    """One member's resolved access in one context, read once."""

    organization_id: int
    membership_id: int
    school_id: int | None
    trust_view: bool
    access: Access
    held: list
    overrides: list
    delegations: list
    module_states: dict[str, str]
    record_restricted: bool


def _access_snapshot(
    session: Session, context: AuthContext, membership_id: int, school_id: int | None
) -> _Snapshot:
    _user_context(context)
    caller_access = resolve(session, context)
    if not caller_access.allows("role.view", school_id):
        raise AccessDenied("Not permitted: role.view.")
    member = _owned(session, OrganizationMembership, context.organization_id, membership_id)
    trust_view = _require_visible_member(session, caller_access, context, member.id, school_id)
    if school_id is not None:
        _owned(session, School, context.organization_id, school_id)

    target_ctx = AuthContext(
        actor_user_id=member.user_id,
        organization_id=context.organization_id,
        scope=ScopeType.SCHOOL if school_id is not None else ScopeType.TENANT,
        school_ids=frozenset({school_id}) if school_id is not None else frozenset(),
    )
    overrides = effective_overrides(session, context.organization_id, member.user_id)
    if not trust_view:
        overrides = [
            replace(ov, reason=None) if ov.scope_type == ScopeType.TENANT.value else ov
            for ov in overrides
            if ov.scope_type == ScopeType.TENANT.value or ov.school_id == school_id
        ]
    from app.authz.delegations import effective_delegations

    return _Snapshot(
        organization_id=context.organization_id,
        membership_id=member.id,
        school_id=school_id,
        trust_view=trust_view,
        access=resolve(session, target_ctx),
        held=_held_by(session, target_ctx),
        overrides=overrides,
        delegations=effective_delegations(session, context.organization_id, member.user_id),
        module_states={},
        record_restricted=_has_record_restriction(session, context.organization_id, member.id, school_id),
    )


def _has_record_restriction(
    session: Session, organization_id: int, membership_id: int, school_id: int | None
) -> bool:
    """Whether a record DENY is in force for the member at this School, or at any School
    when none is chosen. Read through the same rule the student guard applies."""
    from app.teaching.models import DENY, StaffRecordAccess
    from app.teaching.restrictions import restriction_of, school_today

    R = StaffRecordAccess
    conditions = [
        R.organization_id == organization_id,
        R.membership_id == membership_id,
        R.effect == DENY,
        R.revoked_at.is_(None),
    ]
    if school_id is not None:
        conditions.append(R.school_id == school_id)
    return any(
        restriction_of(
            session, organization_id, sid, membership_id,
            school_today(session, session.get(School, sid)),
        )
        for sid in session.scalars(select(R.school_id).where(*conditions).distinct())
    )


def _explain(
    session: Session,
    snapshot: _Snapshot,
    permission_code: str,
    *,
    scope_type: str | None = None,
    resource_id: int | None = None,
) -> dict[str, Any]:
    """Provenance for one permission, taken from the authoritative resolver's answer."""
    school_id = snapshot.school_id
    access = snapshot.access
    on_resource = scope_type is not None and resource_id is not None
    allowed = (
        access.allows_resource(permission_code, school_id, scope_type, resource_id)
        if on_resource
        else access.allows(permission_code, school_id)
    )
    role_sources = [
        {"assignment_id": h.assignment_id, "scope_type": h.scope, "school_id": h.school_id, "ends_at": h.ends_at}
        for h in snapshot.held
        if permission_code in h.codes
        and (h.scope == "TENANT" or (school_id is not None and h.school_id == school_id))
    ]

    def overrides_of(effect: str) -> list[dict[str, Any]]:
        return [
            {
                "override_id": ov.override_id,
                "scope_type": ov.scope_type,
                "school_id": ov.school_id,
                "resource_id": ov.resource_id,
                "ends_at": ov.ends_at,
                "reason": ov.reason,
            }
            for ov in snapshot.overrides
            if ov.code == permission_code and ov.effect == effect
        ]

    allow_ovs, deny_ovs = overrides_of("ALLOW"), overrides_of("DENY")
    delegations = [
        {
            "delegation_id": did,
            "delegation_kind": kind,
            "scope_type": st,
            "school_id": sid,
            "resource_id": rid,
            "ends_at": ends_at,
        }
        for did, code, st, sid, rid, kind, ends_at in snapshot.delegations
        if code == permission_code and (st == "TENANT" or sid == school_id)
    ]

    blocked_reasons: list[str] = []
    if not allowed:
        if permission_code in access.denied_tenant:
            blocked_reasons.append("EXPLICIT_TENANT_DENY")
        elif school_id is not None and permission_code in access.denied_schools.get(school_id, ()):
            blocked_reasons.append("EXPLICIT_SCHOOL_DENY")
        elif (
            on_resource
            and school_id is not None
            and permission_code in access.resource_denies.get((scope_type, school_id, resource_id), ())
        ):
            blocked_reasons.append("EXPLICIT_RESOURCE_DENY")
        elif not role_sources and not allow_ovs:
            blocked_reasons.append("NO_GRANT")
        else:
            blocked_reasons.append("SCOPE_OR_LIFECYCLE_BLOCKED")

    return {
        "membership_id": snapshot.membership_id,
        "permission_code": permission_code,
        "school_id": school_id,
        "scope_type": scope_type or ("SCHOOL" if school_id is not None else "TENANT"),
        "resource_id": resource_id,
        "decision": "ALLOW" if allowed else "DENY",
        "allowed": allowed,
        "independent_allowed": not on_resource and access.independent_allows(permission_code, school_id),
        "role_sources": role_sources,
        "allow_overrides": allow_ovs,
        "deny_overrides": deny_ovs,
        "delegations": delegations,
        "blocked_reasons": blocked_reasons,
        # Apart from the permission decision, like entitlement: student records only.
        "record_restricted": snapshot.record_restricted
        and module_for_permission(permission_code) == STUDENT_MANAGEMENT,
        "entitlement": operational_entitlement(
            session,
            snapshot.organization_id,
            permission_code,
            school_id=school_id,
            states=snapshot.module_states,
        ),
    }


def explain_effective_access(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    permission_code: str,
    school_id: int | None = None,
    scope_type: str | None = None,
    resource_id: int | None = None,
) -> dict[str, Any]:
    """Structured provenance explanation derived directly from the authoritative resolver."""
    snapshot = _access_snapshot(session, context, membership_id, school_id)
    if permission_code not in CATALOGUE:
        raise InvalidInput(f"Unknown permission code: {permission_code!r}.")
    return _explain(
        session, snapshot, permission_code, scope_type=scope_type, resource_id=resource_id
    )


def effective_access_inventory(
    session: Session,
    context: AuthContext,
    *,
    membership_id: int,
    school_id: int | None = None,
) -> dict[str, Any]:
    """Every catalogue permission for one member in one context, plus the authority that is
    narrower than a permission: single resources, approval delegations and campus
    administration. Platform support access is not a member's authority and is not listed."""
    from app.authz.delegations import APPROVAL_AUTHORITY, list_delegations

    snapshot = _access_snapshot(session, context, membership_id, school_id)
    access = snapshot.access
    resources = [
        {
            "permission_code": code,
            "effect": effect,
            "scope_type": scope_type,
            "school_id": sid,
            "resource_id": rid,
        }
        for effect, table in (("ALLOW", access.resource_allows), ("DENY", access.resource_denies))
        for (scope_type, sid, rid), codes in sorted(table.items())
        if school_id is None or sid == school_id
        for code in sorted(codes)
    ]
    items = []
    for code in sorted(CATALOGUE):
        item = _explain(session, snapshot, code)
        trust = item["allowed"] and (
            any(s["scope_type"] == "TENANT" for s in item["role_sources"])
            or any(o["scope_type"] == "TENANT" for o in item["allow_overrides"])
            or any(d["scope_type"] == "TENANT" for d in item["delegations"])
        )
        item["authority_level"] = "TRUST" if trust else "SCHOOL" if item["allowed"] else "NONE"
        item["school_ids"] = (
            sorted(sid for sid, codes in access.schools.items() if code in codes)
            if school_id is None
            else []
        )
        items.append(item)

    approvals = [
        {
            "delegation_id": row["id"],
            "permission_code": row["permission_code"],
            "scope_type": row["scope_type"],
            "school_id": row["school_id"],
            "approval_policy_rule_id": row["approval_policy_rule_id"],
            "effective_state": row["effective_state"],
            "ineffective_reason": row["ineffective_reason"],
        }
        for row in list_delegations(
            session,
            context,
            delegation_kind=APPROVAL_AUTHORITY,
            recipient_membership_id=snapshot.membership_id,
            school_id=school_id,
        )
    ]
    administered = sorted(
        session.scalars(
            select(CampusAdministrator.campus_id).where(
                CampusAdministrator.organization_id == snapshot.organization_id,
                CampusAdministrator.membership_id == snapshot.membership_id,
                CampusAdministrator.status == ACTIVE,
            )
        )
    )
    linked = select(SchoolCampusAssignment.campus_id).where(
        SchoolCampusAssignment.organization_id == snapshot.organization_id,
        SchoolCampusAssignment.status == ACTIVE,
    )
    if school_id is not None:
        linked = linked.where(SchoolCampusAssignment.school_id == school_id)
    in_use = set(session.scalars(linked))
    conditional = [
        {
            "pathway": "CAMPUS_ADMINISTRATOR",
            "campus_id": campus_id,
            "permission_code": code,
            "condition": condition,
        }
        for campus_id in administered
        for code, applies, condition in (
            (
                "campus.manage",
                campus_id in in_use,
                "Applies on a shared campus only, together with campus.manage at a school using it.",
            ),
            (
                "campus_assignment.manage",
                True,
                "Lets a holder of campus_assignment.manage link this campus to a school it is not yet linked with.",
            ),
        )
        if applies
    ]
    return {
        "membership_id": snapshot.membership_id,
        "school_id": school_id,
        "items": items,
        "total": len(items),
        "resource_authority": resources,
        "approval_delegations": approvals,
        "conditional_authority": conditional,
    }


def list_sod_rules(
    session: Session, context: AuthContext, *, school_id: int | None = None
) -> list[dict[str, Any]]:
    """``school_id`` asks as that School's role viewer, and narrows the answer to rules with a
    permission a School role can carry. Without it, Trust-wide ``role.view`` is required."""
    _user_context(context)
    resolve(session, context).require("role.view", school_id)
    if school_id is not None and session.scalar(
        select(School.id).where(School.organization_id == context.organization_id, School.id == school_id)
    ) is None:
        raise NotFound("School not found.")
    rows = list(
        session.scalars(
            select(RbacSodRule)
            .where(RbacSodRule.organization_id == context.organization_id)
            .order_by(RbacSodRule.rule_code)
        ).all()
    )
    return [
        {
            "id": r.id,
            "organization_id": r.organization_id,
            "rule_code": r.rule_code,
            "display_name": r.display_name,
            "description": r.description,
            "permission_a_code": r.permission_a_code,
            "permission_b_code": r.permission_b_code,
            "severity": r.severity,
            "status": r.status,
            "row_version": r.row_version,
        }
        for r in rows
        if school_id is None
        or r.permission_a_code in SCHOOL_APPLICABLE
        or r.permission_b_code in SCHOOL_APPLICABLE
    ]


@authority_operation
@guarded("sod_rule.create")
def create_sod_rule(
    session: Session,
    context: AuthContext,
    *,
    rule_code: str,
    display_name: str,
    description: str,
    permission_a_code: str,
    permission_b_code: str,
    severity: str = "ADVISORY",
) -> dict[str, Any]:
    _user_context(context)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Not permitted.")
        resolve(session, context).require("role.manage")
        rule_code = code_value(rule_code, "rule_code", 64)
        display_name = text_value(display_name, "display_name", 120)
        description = text_value(description, "description", 500)
        if severity not in ("ADVISORY", "MANDATORY"):
            raise InvalidInput("severity must be ADVISORY or MANDATORY.")
        if permission_a_code not in CATALOGUE or permission_b_code not in CATALOGUE:
            raise InvalidInput("Both permissions must exist in the permission catalogue.")
        if permission_a_code == permission_b_code:
            raise InvalidInput("SoD rule permissions must be distinct.")
        rule = RbacSodRule(
            organization_id=org.id,
            rule_code=rule_code,
            display_name=display_name,
            description=description,
            permission_a_code=permission_a_code,
            permission_b_code=permission_b_code,
            severity=severity,
            status=ACTIVE,
            created_by_user_id=context.actor_user_id,
        )
        session.add(rule)
        session.flush()
        if severity == "MANDATORY":
            # A mandatory rule may not be created over members who already hold, or are scheduled to
            # hold, both permissions: resolve the conflict first (R2 section D).
            member_user_ids = session.scalars(
                select(OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == org.id,
                    OrganizationMembership.membership_status != REVOKED,
                )
                .distinct()
            ).all()
            for member_user_id in member_user_ids:
                # Protected TENANT_SUPER_ADMIN recovery accounts inherently hold every
                # catalogue permission; evaluating them here would make creating any
                # operational MANDATORY SoD rule impossible.
                if holds_administrator_role(session, org.id, member_user_id):
                    continue
                for scope in _scopes_of_user(session, org.id, member_user_id):
                    existing_mandatory, _ = _evaluate_sod_for_member(
                        session, org.id, member_user_id, scope, rules=[rule]
                    )
                    if existing_mandatory:
                        raise Conflict(
                            "Cannot create a mandatory separation-of-duties rule while existing or "
                            f"scheduled access already combines its permissions ({rule_code})."
                        )
        tenant_event(
            session,
            context,
            "sod_rule.created",
            rule,
            changes={"rule_code": rule_code, "severity": severity, "perms": [permission_a_code, permission_b_code]},
        )
        return {
            "id": rule.id,
            "organization_id": rule.organization_id,
            "rule_code": rule.rule_code,
            "display_name": rule.display_name,
            "description": rule.description,
            "permission_a_code": rule.permission_a_code,
            "permission_b_code": rule.permission_b_code,
            "severity": rule.severity,
            "status": rule.status,
            "row_version": rule.row_version,
        }


@authority_operation
@guarded("sod_rule.retire")
def retire_sod_rule(
    session: Session,
    context: AuthContext,
    *,
    rule_id: int,
    expected_row_version: int,
) -> dict[str, Any]:
    _user_context(context)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=True)
        if org is None or org.status != ACTIVE:
            raise AccessDenied("Not permitted.")
        resolve(session, context).require("role.manage")
        rule = _owned(session, RbacSodRule, org.id, rule_id)
        _check_version(rule, expected_row_version)
        rule.status = RETIRED
        session.flush()
        tenant_event(session, context, "sod_rule.retired", rule, changes={"rule_code": rule.rule_code})
        return {
            "id": rule.id,
            "organization_id": rule.organization_id,
            "rule_code": rule.rule_code,
            "display_name": rule.display_name,
            "description": rule.description,
            "permission_a_code": rule.permission_a_code,
            "permission_b_code": rule.permission_b_code,
            "severity": rule.severity,
            "status": rule.status,
            "row_version": rule.row_version,
        }
