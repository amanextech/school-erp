"""Centralized institutional module entitlement service (RBAC-025 / RBAC-IMPL-004).

Two independent checks govern optional business modules:
1. Institutional module entitlement (this service — managed ONLY by Platform Operators).
2. Individual user authorization (existing ``app.authz`` engine).

Neither substitutes for the other. Mandatory foundation modules are always eligible
(while still obeying all RBAC, scope, and security controls).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import platform_event
from app.authz.access import lock_organization
from app.authz.clock import current_marks
from app.authz.context import AuthContext, PlatformContext
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.entitlements.catalogue import (
    MANDATORY_MODULES,
    MODULE_CATALOGUE,
    MODULES_BY_CODE,
    OPTIONAL_MODULES,
    PARTNER_SCHOOL_PERMISSIONS,
    is_expiry_exempt_permission,
    module_for_permission,
)
from app.entitlements.models import ModuleCatalogue, OrganizationModuleEntitlement
from app.errors import AccessDenied, Conflict, ConcurrentUpdate, InvalidInput, NotFound
from app.organizations.models import ACTIVE, Organization, School
from app.platform.models import OWNER, PlatformOperator
from app.platform.service import require_platform_role
from app.validation import instant_value, text_value

STATE_MANDATORY = "MANDATORY"
STATE_ACTIVE = "ACTIVE"
STATE_SCHEDULED = "SCHEDULED"
STATE_EXPIRED = "EXPIRED"
STATE_RESTRICTED = "RESTRICTED"
STATE_REVOKED = "REVOKED"
STATE_NEVER_ENTITLED = "NEVER_ENTITLED"
STATE_TIME_UNVERIFIED = "TIME_UNVERIFIED"

STATUS_ACTIVE = "ACTIVE"
STATUS_REVOKED = "REVOKED"
STATUS_RESTRICTED = "RESTRICTED"


def _utc(value: datetime) -> datetime:
    """Normalize MariaDB naive UTC DATETIME(6) values for comparison with aware clock marks."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def resolve_module_state(
    session: Session,
    organization_id: int,
    module_code: str,
    *,
    school_id: int | None = None,
) -> str:
    """Resolve the authoritative entitlement state for ``(organization_id, module_code, school_id)``.

    Deterministic overlap rule (AC-025-23):
    - Mandatory modules -> ``MANDATORY`` (always available, subject to RBAC).
    - Unknown module code -> fails closed as ``NEVER_ENTITLED``.
    - Any active clock-valid row (TENANT or matching SCHOOL) -> ``ACTIVE``.
    - Else any ``RESTRICTED`` row -> ``RESTRICTED`` (no read, no write).
    - Else any previously active row whose ``ends_at`` has passed -> ``EXPIRED``
      (normal expiry: historical read/report/export allowed; operational writes refused).
    - Else any active future-dated row -> ``SCHEDULED`` (refused until ``starts_at``).
    - Else any ``REVOKED`` row -> ``REVOKED`` (refused).
    - Else -> ``NEVER_ENTITLED`` (refused).
    """
    if module_code in MANDATORY_MODULES:
        return STATE_MANDATORY
    if module_code not in OPTIONAL_MODULES:
        return STATE_NEVER_ENTITLED

    scope_clause = (
        OrganizationModuleEntitlement.scope_type == "TENANT"
        if school_id is None
        else or_(
            OrganizationModuleEntitlement.scope_type == "TENANT",
            and_(
                OrganizationModuleEntitlement.scope_type == "SCHOOL",
                OrganizationModuleEntitlement.school_id == school_id,
            ),
        )
    )

    rows = session.execute(
        select(
            OrganizationModuleEntitlement.status,
            OrganizationModuleEntitlement.starts_at,
            OrganizationModuleEntitlement.ends_at,
        )
        .join(ModuleCatalogue, ModuleCatalogue.id == OrganizationModuleEntitlement.module_id)
        .where(
            OrganizationModuleEntitlement.organization_id == organization_id,
            ModuleCatalogue.module_code == module_code,
            ModuleCatalogue.status == "ACTIVE",
            scope_clause,
        )
    ).all()
    if not rows:
        return STATE_NEVER_ENTITLED

    marks = current_marks(session)
    has_active = False
    has_restricted = False
    has_expired = False
    has_scheduled = False
    has_revoked = False
    has_unverified = False

    for status, starts_at, ends_at in rows:
        if status == STATUS_RESTRICTED:
            has_restricted = True
            continue
        if status == STATUS_REVOKED:
            has_revoked = True
            continue
        if status != STATUS_ACTIVE:
            continue
        if marks.started_through is None:
            has_unverified = True
            continue
        s_at = _utc(starts_at)
        e_at = None if ends_at is None else _utc(ends_at)
        if s_at > _utc(marks.started_through):
            has_scheduled = True
            continue
        if e_at is None:
            has_active = True
            continue
        if not marks.verified:
            has_unverified = True
            continue
        if e_at > _utc(marks.ended_through):
            has_active = True
            continue
        has_expired = True

    # AC-R1-02: security restriction ALWAYS takes precedence over active/expired entitlements.
    if has_restricted:
        return STATE_RESTRICTED
    if has_active:
        return STATE_ACTIVE
    if has_expired:
        return STATE_EXPIRED
    if has_scheduled:
        return STATE_SCHEDULED
    if has_unverified:
        return STATE_TIME_UNVERIFIED
    if has_revoked:
        return STATE_REVOKED
    return STATE_NEVER_ENTITLED


def operational_entitlement(
    session: Session,
    organization_id: int,
    permission_code: str,
    *,
    school_id: int | None,
    states: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Whether the institution's entitlement lets this permission be used. It says nothing
    about whether the person holds the permission; ``require_module_entitlement`` enforces.

    ``AVAILABLE``; ``HISTORICAL_READ_ONLY`` (expired: reads and exports only);
    ``BLOCKED``; ``DEPENDS_ON_SCHOOL`` (no School chosen and not entitled Trust-wide).
    """
    module = module_for_permission(permission_code)
    states = {} if states is None else states
    if module not in states:
        states[module] = resolve_module_state(session, organization_id, module, school_id=school_id)
    state = states[module]
    exempt = is_expiry_exempt_permission(permission_code)
    if state in (STATE_MANDATORY, STATE_ACTIVE):
        availability = "AVAILABLE"
    elif state == STATE_EXPIRED:
        availability = "AVAILABLE" if exempt else "HISTORICAL_READ_ONLY"
    elif school_id is None:
        availability = "DEPENDS_ON_SCHOOL"
    else:
        availability = "BLOCKED"
    return {
        "module_code": module,
        "state": state,
        "availability": availability,
        "expiry_exempt": exempt,
        "requires_partner_school": permission_code in PARTNER_SCHOOL_PERMISSIONS,
    }


def require_module_entitlement(
    session: Session,
    organization_id: int,
    module_code: str,
    *,
    school_id: int | None = None,
    write: bool = False,
    allow_expired_write: bool = False,
) -> str:
    """Enforce institutional module entitlement, raising distinguishable ``AccessDenied`` codes."""
    state = resolve_module_state(session, organization_id, module_code, school_id=school_id)
    if state in (STATE_MANDATORY, STATE_ACTIVE):
        return state
    if state == STATE_EXPIRED:
        if not write or allow_expired_write:
            return state
        raise AccessDenied(
            f"Module '{module_code}' entitlement has expired; historical read-only access remains available.",
            reason="ENTITLEMENT_EXPIRED",
        )
    if state == STATE_TIME_UNVERIFIED:
        raise AccessDenied(
            f"Module '{module_code}' entitlement cannot be verified because trusted time is unavailable.",
            reason="ENTITLEMENT_TIME_UNVERIFIED",
        )
    raise AccessDenied(
        f"Institution is not entitled to module '{module_code}'.",
        reason="ENTITLEMENT_REQUIRED",
    )


def _require_operator(session: Session, context: object) -> PlatformOperator:
    require_platform_role(session, context, (OWNER,))
    op = session.scalar(
        select(PlatformOperator).where(
            PlatformOperator.user_id == context.actor_user_id,
            PlatformOperator.status == ACTIVE,
        )
    )
    if op is None:
        raise AccessDenied("Not permitted.")
    return op


def _serialize(row: OrganizationModuleEntitlement, module_code: str) -> dict[str, Any]:
    return {
        "id": row.id,
        "organization_id": row.organization_id,
        "module_code": module_code,
        "scope_type": row.scope_type,
        "school_id": row.school_id,
        "status": row.status,
        "starts_at": row.starts_at,
        "ends_at": row.ends_at,
        "reason": row.reason,
        "granted_by_operator_id": row.granted_by_operator_id,
        "revoked_at": row.revoked_at,
        "revoked_by_operator_id": row.revoked_by_operator_id,
        "revocation_reason": row.revocation_reason,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "row_version": row.row_version,
    }


@authority_operation
@guarded("platform.entitlement.grant")
def grant_entitlement(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int,
    module_code: str,
    scope_type: str,
    school_id: int | None = None,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    reason: str,
) -> dict[str, Any]:
    """Grant a Trust-wide or School-specific module entitlement (Platform Owner only)."""
    clean_scope = scope_type.upper()
    if clean_scope not in ("TENANT", "SCHOOL"):
        raise InvalidInput("scope_type must be TENANT or SCHOOL.")
    if (clean_scope == "SCHOOL") != (school_id is not None):
        raise InvalidInput("SCHOOL scope requires school_id; TENANT scope takes none.")
    if module_code in MANDATORY_MODULES:
        raise InvalidInput(f"Module '{module_code}' is mandatory and does not use optional subscriptions.")
    if module_code not in OPTIONAL_MODULES:
        raise InvalidInput(f"Unknown or non-subscribable module code: {module_code!r}.")
    clean_reason = text_value(reason, "reason", 500)

    with service_transaction(session):
        operator = _require_operator(session, context)
        org = lock_organization(session, organization_id, exclusive=True)
        if org is None:
            raise NotFound("Organization not found.")
        if clean_scope == "SCHOOL":
            school = session.scalar(
                select(School).where(School.organization_id == org.id, School.id == school_id)
            )
            if school is None:
                raise NotFound("School not found.")

        mod = session.scalar(
            select(ModuleCatalogue).where(
                ModuleCatalogue.module_code == module_code,
                ModuleCatalogue.status == "ACTIVE",
            )
        )
        if mod is None:
            raise InvalidInput(f"Module '{module_code}' is not active in the catalogue.")

        now = session.scalar(select(UTC_NOW))
        marks = current_marks(session)
        eff_start = (
            _utc(marks.started_through)
            if (starts_at is None and marks.started_through is not None)
            else (_utc(now) if starts_at is None else _utc(instant_value(starts_at, "starts_at")))
        )
        eff_end = None if ends_at is None else _utc(instant_value(ends_at, "ends_at"))
        if eff_end is not None and eff_end <= eff_start:
            raise InvalidInput("ends_at must be after starts_at.")

        row = OrganizationModuleEntitlement(
            organization_id=org.id,
            module_id=mod.id,
            scope_type=clean_scope,
            school_id=school_id,
            status=STATUS_ACTIVE,
            starts_at=eff_start,
            ends_at=eff_end,
            reason=clean_reason,
            granted_by_operator_id=operator.id,
        )
        session.add(row)
        session.flush()
        platform_event(
            session,
            context,
            "module_entitlement.granted",
            row,
            organization_id=org.id,
            changes={
                "module_code": module_code,
                "scope_type": clean_scope,
                "school_id": school_id,
                "status": STATUS_ACTIVE,
                "starts_at": eff_start,
                "ends_at": eff_end,
                "reason": clean_reason,
            },
        )
        return _serialize(row, module_code)


@authority_operation
@guarded("platform.entitlement.amend")
def amend_entitlement(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int,
    entitlement_id: int,
    expected_row_version: int,
    ends_at: datetime | None = None,
    clear_ends_at: bool = False,
    reason: str,
) -> dict[str, Any]:
    """Amend an ACTIVE entitlement's expiry boundary or reason (optimistic concurrency)."""
    clean_reason = text_value(reason, "reason", 500)
    with service_transaction(session):
        _require_operator(session, context)
        org = lock_organization(session, organization_id, exclusive=True)
        if org is None:
            raise NotFound("Organization not found.")
        row = session.scalar(
            select(OrganizationModuleEntitlement)
            .where(
                OrganizationModuleEntitlement.organization_id == org.id,
                OrganizationModuleEntitlement.id == entitlement_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFound("Entitlement not found.")
        if row.row_version != expected_row_version:
            raise ConcurrentUpdate("Entitlement was modified concurrently.")
        if row.status != STATUS_ACTIVE:
            raise Conflict("Only ACTIVE entitlements may be amended.")

        prev_ends = row.ends_at
        if clear_ends_at:
            row.ends_at = None
        elif ends_at is not None:
            clean_end = instant_value(ends_at, "ends_at")
            if _utc(clean_end) <= _utc(row.starts_at):
                raise InvalidInput("ends_at must be after starts_at.")
            row.ends_at = clean_end
        row.reason = clean_reason
        session.flush()
        mod_code = session.scalar(
            select(ModuleCatalogue.module_code).where(ModuleCatalogue.id == row.module_id)
        )
        platform_event(
            session,
            context,
            "module_entitlement.amended",
            row,
            organization_id=org.id,
            changes={
                "module_code": mod_code,
                "previous_ends_at": prev_ends,
                "new_ends_at": row.ends_at,
                "reason": clean_reason,
            },
        )
        return _serialize(row, mod_code)


@authority_operation
@guarded("platform.entitlement.revoke")
def revoke_entitlement(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int,
    entitlement_id: int,
    expected_row_version: int,
    reason: str,
    target_status: str = STATUS_REVOKED,
) -> dict[str, Any]:
    """Revoke or restrict an entitlement while preserving its audit history."""
    clean_status = target_status.upper()
    if clean_status not in (STATUS_REVOKED, STATUS_RESTRICTED):
        raise InvalidInput("target_status must be REVOKED or RESTRICTED.")
    clean_reason = text_value(reason, "reason", 500)
    with service_transaction(session):
        operator = _require_operator(session, context)
        org = lock_organization(session, organization_id, exclusive=True)
        if org is None:
            raise NotFound("Organization not found.")
        row = session.scalar(
            select(OrganizationModuleEntitlement)
            .where(
                OrganizationModuleEntitlement.organization_id == org.id,
                OrganizationModuleEntitlement.id == entitlement_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFound("Entitlement not found.")
        if row.row_version != expected_row_version:
            raise ConcurrentUpdate("Entitlement was modified concurrently.")
        if row.status == clean_status:
            raise Conflict(f"Entitlement is already {clean_status}.")

        prev_status = row.status
        now = session.scalar(select(UTC_NOW))
        row.status = clean_status
        row.revoked_at = now
        row.revoked_by_operator_id = operator.id
        row.revocation_reason = clean_reason
        session.flush()
        mod_code = session.scalar(
            select(ModuleCatalogue.module_code).where(ModuleCatalogue.id == row.module_id)
        )
        platform_event(
            session,
            context,
            f"module_entitlement.{clean_status.lower()}",
            row,
            organization_id=org.id,
            changes={
                "module_code": mod_code,
                "previous_status": prev_status,
                "new_status": clean_status,
                "reason": clean_reason,
            },
        )
        return _serialize(row, mod_code)


def list_entitlements(
    session: Session,
    context: PlatformContext,
    *,
    organization_id: int,
    module_code: str | None = None,
    school_id: int | None = None,
) -> list[dict[str, Any]]:
    _require_operator(session, context)
    stmt = (
        select(OrganizationModuleEntitlement, ModuleCatalogue.module_code)
        .join(ModuleCatalogue, ModuleCatalogue.id == OrganizationModuleEntitlement.module_id)
        .where(OrganizationModuleEntitlement.organization_id == organization_id)
    )
    if module_code is not None:
        stmt = stmt.where(ModuleCatalogue.module_code == module_code)
    if school_id is not None:
        stmt = stmt.where(OrganizationModuleEntitlement.school_id == school_id)
    rows = session.execute(stmt.order_by(OrganizationModuleEntitlement.id.desc())).all()
    return [_serialize(r, code) for r, code in rows]


def get_institution_module_statuses(
    session: Session,
    organization_id: int,
    *,
    school_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return institutional module entitlement status summary (for future frontend workspace)."""
    out: list[dict[str, Any]] = []
    for mod in MODULE_CATALOGUE:
        state = resolve_module_state(session, organization_id, mod.module_code, school_id=school_id)
        out.append(
            {
                "module_code": mod.module_code,
                "display_name": mod.display_name,
                "is_mandatory": mod.is_mandatory,
                "commercial_package_code": mod.commercial_package_code,
                "state": state,
                "read_allowed": state in (STATE_MANDATORY, STATE_ACTIVE, STATE_EXPIRED),
                "write_allowed": state in (STATE_MANDATORY, STATE_ACTIVE),
                "read_only": state == STATE_EXPIRED,
            }
        )
    return out
