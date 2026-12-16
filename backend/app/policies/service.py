"""Services for typed School policies, legally scoped precedence, and School settings."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import Organization, School
from app.policies.definitions import (
    SETTING_SPECS,
    validate_typed_policy_value,
    validate_typed_setting_value,
)
from app.policies.models import (
    ACTIVE,
    DRAFT,
    LEGAL_VERIFICATION_STATUSES,
    RETIRED,
    PolicyDefinition,
    PolicyVersion,
    SchoolSetting,
)
from app.organizations.school_scope import require_school as _require_school


CANCELLED = "CANCELLED"
# Statuses that carry (or once carried) authority for the dates of their period (F-12). A RETIRED
# record is always end-dated at retirement; a CANCELLED one never took effect.
HISTORICAL_STATUSES = (ACTIVE, RETIRED)


def _pick(rows, eval_date: date):
    """Deterministic choice among records effective on ``eval_date`` (NR-10): latest start, then id."""
    applicable = [r for r in rows if _effective_on(r.effective_from, r.effective_to, eval_date)]
    applicable.sort(key=lambda r: (r.effective_from, r.id), reverse=True)
    return applicable[0] if applicable else None


def _lock_scope(session: Session, organization_id: int, school_id: int | None) -> None:
    """Serialize effective-dated writers of one scope (lock order: organization, then school)."""
    if school_id is None:
        lock_organization(session, organization_id, exclusive=True)
    else:
        lock_organization(session, organization_id, exclusive=False)
        session.scalar(
            select(School.id)
            .where(School.organization_id == organization_id, School.id == school_id)
            .with_for_update()
        )


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _intervals_overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    """Half-open interval overlap check: [from, to)."""
    if a_to is not None and a_to <= b_from:
        return False
    if b_to is not None and b_to <= a_from:
        return False
    return True


def _effective_on(row_from: date, row_to: date | None, as_of: date) -> bool:
    return row_from <= as_of and (row_to is None or as_of < row_to)


def _resolve_local_today(session: Session, organization_id: int, school_id: int | None) -> date:
    org = session.get(Organization, organization_id)
    tz_name = org.timezone if org is not None else "Asia/Kolkata"
    if school_id is not None:
        school = session.scalar(
            select(School).where(School.organization_id == organization_id, School.id == school_id)
        )
        if school is not None and school.timezone:
            tz_name = school.timezone
    return datetime.now(ZoneInfo(tz_name)).date()


def _authority_today(session: Session, organization_id: int, school_id: int | None) -> date:
    """Earliest date from which new authority of this scope may start (D-01).

    Trust authority applies to every School, so it must not start before "today" in any of them.
    """
    today = _resolve_local_today(session, organization_id, school_id)
    if school_id is None:
        zones = session.scalars(
            select(School.timezone).where(
                School.organization_id == organization_id, School.timezone.is_not(None)
            )
        ).all()
        for zone in set(zones):
            if zone:
                today = max(today, datetime.now(ZoneInfo(zone)).date())
    return today


def _refuse_backdated_authority(
    session: Session, organization_id: int, school_id: int | None, effective_from: date
) -> None:
    """New authority never starts in the past: past resolution must not change (D-01, F-12)."""
    if effective_from < _authority_today(session, organization_id, school_id):
        raise InvalidInput(
            "effective_from cannot be in the past; configuration never rewrites effective history."
        )


def _ctx_school_id(ctx: AuthContext) -> int | None:
    return next(iter(ctx.school_ids), None) if ctx.scope is ScopeType.SCHOOL else None


def _enforce_scope_context(ctx: AuthContext, scope_type: ScopeType, school_id: int | None) -> None:
    if scope_type is ScopeType.TENANT:
        if school_id is not None:
            raise InvalidInput("TENANT scope must not specify school_id.")
        if ctx.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot manage Trust-level policies or settings.")
    else:
        if school_id is None:
            raise InvalidInput("SCHOOL scope requires school_id.")
        if ctx.scope is ScopeType.SCHOOL and school_id not in ctx.school_ids:
            raise AccessDenied("Workspace context does not match target school.")


def _check_trust_override_allowed(
    session: Session,
    organization_id: int,
    definition: PolicyDefinition,
    effective_from: date,
    effective_to: date | None,
) -> None:
    if not definition.default_overridable:
        raise Conflict("This policy definition does not permit School overrides.")
    trust_policies = session.scalars(
        select(PolicyVersion).where(
            PolicyVersion.organization_id == organization_id,
            PolicyVersion.scope_type == ScopeType.TENANT.value,
            PolicyVersion.policy_definition_id == definition.id,
            PolicyVersion.status.in_(HISTORICAL_STATUSES),
        )
    ).all()
    for tp in trust_policies:
        if _intervals_overlap(tp.effective_from, tp.effective_to, effective_from, effective_to):
            if tp.is_mandatory or not tp.allow_school_override:
                raise Conflict("Cannot override a mandatory or non-overridable Trust policy.")


def list_policy_definitions(
    session: Session, ctx: AuthContext, organization_id: int, *, category: str | None = None
) -> list[PolicyDefinition]:
    resolve(session, ctx).require("policy.view", _ctx_school_id(ctx))
    stmt = select(PolicyDefinition).where(PolicyDefinition.status == ACTIVE)
    if category is not None:
        stmt = stmt.where(PolicyDefinition.category == category.strip().upper())
    return list(session.scalars(stmt.order_by(PolicyDefinition.category, PolicyDefinition.policy_code)).all())


def list_policy_versions(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    policy_code: str | None = None,
    scope_type: ScopeType | None = None,
    school_id: int | None = None,
    status: str | None = None,
) -> list[PolicyVersion]:
    target_school = _ctx_school_id(ctx) if ctx.scope is ScopeType.SCHOOL else school_id
    resolve(session, ctx).require("policy.view", target_school)
    if ctx.scope is ScopeType.SCHOOL and school_id is not None and school_id not in ctx.school_ids:
        raise AccessDenied("Workspace context does not match target school.")

    stmt = select(PolicyVersion).where(PolicyVersion.organization_id == organization_id)
    if policy_code is not None:
        defn = session.scalar(select(PolicyDefinition).where(PolicyDefinition.policy_code == policy_code.strip()))
        if defn is None:
            return []
        stmt = stmt.where(PolicyVersion.policy_definition_id == defn.id)
    if ctx.scope is ScopeType.SCHOOL:
        stmt = stmt.where(
            (PolicyVersion.scope_type == ScopeType.TENANT.value)
            | ((PolicyVersion.scope_type == ScopeType.SCHOOL.value) & (PolicyVersion.school_id == target_school))
        )
    else:
        if scope_type is not None:
            stmt = stmt.where(PolicyVersion.scope_type == scope_type.value)
        if school_id is not None:
            stmt = stmt.where(PolicyVersion.school_id == school_id)
    if status is not None:
        stmt = stmt.where(PolicyVersion.status == status.strip().upper())
    return list(
        session.scalars(
            stmt.order_by(PolicyVersion.policy_definition_id, PolicyVersion.scope_type, PolicyVersion.version_number.desc())
        ).all()
    )


def create_policy_version(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    policy_code: str,
    scope_type: ScopeType,
    school_id: int | None,
    value_json: dict[str, Any],
    is_mandatory: bool = False,
    allow_school_override: bool = True,
    legal_jurisdiction: str | None = None,
    legal_applicability: str | None = None,
    legal_source_ref: str | None = None,
    legal_verification_status: str | None = None,
    change_reason: str,
    effective_from: date,
    effective_to: date | None = None,
) -> PolicyVersion:
    _lock_scope(session, organization_id, school_id)  # F-49: before any read
    _enforce_scope_context(ctx, scope_type, school_id)
    resolve(session, ctx).require("policy.manage", school_id)
    if scope_type is ScopeType.SCHOOL:
        assert school_id is not None
        _require_school(session, organization_id, school_id, require_active=True)

    defn = session.scalar(
        select(PolicyDefinition).where(PolicyDefinition.policy_code == policy_code.strip(), PolicyDefinition.status == ACTIVE)
    )
    if defn is None:
        raise NotFound("Policy definition not found.")
    if defn.allowed_scopes == "SYSTEM_ONLY" or defn.is_system_mandatory:
        raise AccessDenied("System-mandatory policies cannot be modified or overridden.")
    if defn.allowed_scopes == "TRUST_ONLY" and scope_type is ScopeType.SCHOOL:
        raise InvalidInput("This policy can only be configured at Trust scope.")
    if defn.allowed_scopes == "SCHOOL_ONLY" and scope_type is ScopeType.TENANT:
        raise InvalidInput("This policy can only be configured at School scope.")
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")

    validated_value = validate_typed_policy_value(defn.value_type, defn.validation_spec_json, value_json)
    clean_legal_status = legal_verification_status.strip().upper() if legal_verification_status else None
    if clean_legal_status is not None and clean_legal_status not in LEGAL_VERIFICATION_STATUSES:
        raise InvalidInput("Invalid legal_verification_status.")
    if is_mandatory and defn.category == "LEGAL" and clean_legal_status != "VERIFIED":
        raise InvalidInput("Mandatory legal policies require VERIFIED legal_verification_status.")

    if scope_type is ScopeType.SCHOOL:
        if is_mandatory:
            raise InvalidInput("School-level policy overrides cannot be marked is_mandatory.")
        _check_trust_override_allowed(session, organization_id, defn, effective_from, effective_to)

    scope_key = 0 if scope_type is ScopeType.TENANT else int(school_id or 0)
    existing_max = session.scalar(
        select(func.coalesce(func.max(PolicyVersion.version_number), 0))
        .where(
            PolicyVersion.organization_id == organization_id,
            PolicyVersion.scope_key == scope_key,
            PolicyVersion.policy_definition_id == defn.id,
        )
        .with_for_update()
    )
    row = PolicyVersion(
        organization_id=organization_id,
        scope_type=scope_type.value,
        school_id=school_id,
        policy_definition_id=defn.id,
        version_number=int(existing_max or 0) + 1,
        value_json=validated_value,
        is_mandatory=is_mandatory,
        allow_school_override=False if (is_mandatory or not defn.default_overridable) else allow_school_override,
        legal_jurisdiction=legal_jurisdiction.strip() if legal_jurisdiction else None,
        legal_applicability=legal_applicability.strip() if legal_applicability else None,
        legal_source_ref=legal_source_ref.strip() if legal_source_ref else None,
        legal_verification_status=clean_legal_status,
        change_reason=clean_reason,
        status=DRAFT,
        effective_from=effective_from,
        effective_to=effective_to,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "policy_version.created",
        row,
        changes={"policy_code": defn.policy_code, "scope_type": row.scope_type, "version": row.version_number},
    )
    return row


def update_policy_version(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    version_id: int,
    *,
    expected_row_version: int,
    value_json: dict[str, Any] | None = None,
    is_mandatory: bool | None = None,
    allow_school_override: bool | None = None,
    legal_jurisdiction: str | None = None,
    legal_applicability: str | None = None,
    legal_source_ref: str | None = None,
    legal_verification_status: str | None = None,
    change_reason: str | None = None,
    effective_from: date | None = None,
    effective_to: date | None = None,
    clear_effective_to: bool = False,
) -> PolicyVersion:
    lock_organization(session, organization_id, exclusive=True)  # F-49: before any read
    row = session.scalar(
        select(PolicyVersion)
        .where(PolicyVersion.organization_id == organization_id, PolicyVersion.id == version_id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("Policy version not found.")
    scope_type = ScopeType(row.scope_type)
    _enforce_scope_context(ctx, scope_type, row.school_id)
    resolve(session, ctx).require("policy.manage", row.school_id)
    if row.school_id is not None:
        _require_school(session, organization_id, row.school_id, require_active=True)
    if row.row_version != expected_row_version:
        raise Conflict("Policy version was modified concurrently.")
    if row.status != DRAFT:
        raise Conflict("Only DRAFT policy versions can be edited; create a new version instead.")

    defn = session.get(PolicyDefinition, row.policy_definition_id)
    assert defn is not None
    if value_json is not None:
        row.value_json = validate_typed_policy_value(defn.value_type, defn.validation_spec_json, value_json)
    new_from = effective_from if effective_from is not None else row.effective_from
    new_to = None if clear_effective_to else (effective_to if effective_to is not None else row.effective_to)
    if new_to is not None and new_to <= new_from:
        raise InvalidInput("effective_to must be after effective_from.")
    row.effective_from = new_from
    row.effective_to = new_to
    if legal_jurisdiction is not None:
        row.legal_jurisdiction = legal_jurisdiction.strip() or None
    if legal_applicability is not None:
        row.legal_applicability = legal_applicability.strip() or None
    if legal_source_ref is not None:
        row.legal_source_ref = legal_source_ref.strip() or None
    if legal_verification_status is not None:
        clean_ls = legal_verification_status.strip().upper()
        if clean_ls not in LEGAL_VERIFICATION_STATUSES:
            raise InvalidInput("Invalid legal_verification_status.")
        row.legal_verification_status = clean_ls
    if is_mandatory is not None:
        if scope_type is ScopeType.SCHOOL and is_mandatory:
            raise InvalidInput("School-level policy overrides cannot be marked is_mandatory.")
        row.is_mandatory = is_mandatory
    if row.is_mandatory and defn.category == "LEGAL" and row.legal_verification_status != "VERIFIED":
        raise InvalidInput("Mandatory legal policies require VERIFIED legal_verification_status.")
    if allow_school_override is not None:
        row.allow_school_override = False if (row.is_mandatory or not defn.default_overridable) else allow_school_override
    if change_reason is not None:
        if not change_reason.strip():
            raise InvalidInput("change_reason cannot be blank.")
        row.change_reason = change_reason.strip()
    if scope_type is ScopeType.SCHOOL:
        _check_trust_override_allowed(session, organization_id, defn, row.effective_from, row.effective_to)

    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "policy_version.updated",
        row,
        changes={"version": row.version_number},
    )
    return row


def activate_policy_version(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    version_id: int,
    *,
    expected_row_version: int,
) -> PolicyVersion:
    lock_organization(session, organization_id, exclusive=True)  # F-49: before any read
    row = session.scalar(
        select(PolicyVersion)
        .where(PolicyVersion.organization_id == organization_id, PolicyVersion.id == version_id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("Policy version not found.")
    scope_type = ScopeType(row.scope_type)
    _enforce_scope_context(ctx, scope_type, row.school_id)
    resolve(session, ctx).require("policy.manage", row.school_id)
    if row.school_id is not None:
        _require_school(session, organization_id, row.school_id, require_active=True)
    if row.row_version != expected_row_version:
        raise Conflict("Policy version was modified concurrently.")
    if row.status != DRAFT:
        raise Conflict("Only DRAFT policy versions can be activated.")
    _lock_scope(session, organization_id, row.school_id)  # School row, after the organization
    _refuse_backdated_authority(session, organization_id, row.school_id, row.effective_from)

    defn = session.get(PolicyDefinition, row.policy_definition_id)
    assert defn is not None
    if row.is_mandatory and defn.category == "LEGAL" and row.legal_verification_status != "VERIFIED":
        raise InvalidInput("Mandatory legal policies require VERIFIED legal_verification_status.")
    if scope_type is ScopeType.SCHOOL:
        _check_trust_override_allowed(session, organization_id, defn, row.effective_from, row.effective_to)

    peers = session.scalars(
        select(PolicyVersion)
        .where(
            PolicyVersion.organization_id == organization_id,
            PolicyVersion.scope_key == row.scope_key,
            PolicyVersion.policy_definition_id == row.policy_definition_id,
            PolicyVersion.status.in_(HISTORICAL_STATUSES),
            PolicyVersion.id != row.id,
        )
        .with_for_update()
    ).all()
    for peer in peers:
        if _intervals_overlap(peer.effective_from, peer.effective_to, row.effective_from, row.effective_to):
            raise Conflict(
                "An active or historically effective policy version already covers an overlapping "
                "effective period at this scope."
            )

    row.status = ACTIVE
    row.activated_at = _utcnow()
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "policy_version.activated",
        row,
        changes={"policy_definition_id": row.policy_definition_id, "version": row.version_number},
    )
    return row


def retire_policy_version(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    version_id: int,
    *,
    expected_row_version: int,
    reason: str | None = None,
) -> PolicyVersion:
    lock_organization(session, organization_id, exclusive=True)  # F-49: before any read
    row = session.scalar(
        select(PolicyVersion)
        .where(PolicyVersion.organization_id == organization_id, PolicyVersion.id == version_id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("Policy version not found.")
    scope_type = ScopeType(row.scope_type)
    _enforce_scope_context(ctx, scope_type, row.school_id)
    resolve(session, ctx).require("policy.manage", row.school_id)
    if row.school_id is not None:
        _require_school(session, organization_id, row.school_id, require_active=True)
    if row.row_version != expected_row_version:
        raise Conflict("Policy version was modified concurrently.")
    if row.status in (RETIRED, CANCELLED):
        raise Conflict("Policy version is already retired.")

    local_today = _resolve_local_today(session, organization_id, row.school_id)
    if row.status != ACTIVE or local_today <= row.effective_from:
        # Never took effect (DRAFT, or ACTIVE but not yet started): withdrawn, no history (F-12).
        row.status = CANCELLED
    else:
        if row.effective_to is None or row.effective_to > local_today:
            row.effective_to = local_today
        row.status = RETIRED
    row.retired_at = _utcnow()
    if reason and reason.strip():
        row.change_reason = reason.strip()
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "policy_version.retired",
        row,
        changes={"version": row.version_number},
    )
    return row


def resolve_effective_policy(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    policy_code: str,
    school_id: int | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    target_school = _ctx_school_id(ctx) if ctx.scope is ScopeType.SCHOOL else school_id
    resolve(session, ctx).require("policy.view", target_school)
    if ctx.scope is ScopeType.SCHOOL and school_id is not None and school_id not in ctx.school_ids:
        raise AccessDenied("Workspace context does not match target school.")
    if target_school is not None:
        _require_school(session, organization_id, target_school, require_active=False)

    defn = session.scalar(
        select(PolicyDefinition).where(PolicyDefinition.policy_code == policy_code.strip(), PolicyDefinition.status == ACTIVE)
    )
    if defn is None:
        raise NotFound("Policy definition not found.")

    eval_date = as_of or _resolve_local_today(session, organization_id, target_school)

    # 1. Non-overridable system safeguard.
    if defn.is_system_mandatory or defn.allowed_scopes == "SYSTEM_ONLY":
        return {
            "policy_code": defn.policy_code,
            "as_of": eval_date,
            "school_id": target_school,
            "precedence_tier": "SYSTEM_MANDATORY",
            "value_json": defn.default_value_json,
            "policy_version_id": None,
            "is_overridable": False,
        }

    trust_active = [
        p
        for p in session.scalars(
            select(PolicyVersion).where(
                PolicyVersion.organization_id == organization_id,
                PolicyVersion.policy_definition_id == defn.id,
                PolicyVersion.scope_type == ScopeType.TENANT.value,
                PolicyVersion.status.in_(HISTORICAL_STATUSES),
            )
        ).all()
        if _effective_on(p.effective_from, p.effective_to, eval_date)
    ]
    trust_active.sort(key=lambda r: (r.effective_from, r.id), reverse=True)
    school_active: list[PolicyVersion] = []
    if target_school is not None:
        school_active = [
            p
            for p in session.scalars(
                select(PolicyVersion).where(
                    PolicyVersion.organization_id == organization_id,
                    PolicyVersion.policy_definition_id == defn.id,
                    PolicyVersion.scope_type == ScopeType.SCHOOL.value,
                    PolicyVersion.school_id == target_school,
                    PolicyVersion.status.in_(HISTORICAL_STATUSES),
                )
            ).all()
            if _effective_on(p.effective_from, p.effective_to, eval_date)
        ]
        school_active.sort(key=lambda r: (r.effective_from, r.id), reverse=True)

    # 2. Verified mandatory legal rule.
    if defn.category == "LEGAL":
        for p in trust_active:
            if p.is_mandatory and p.legal_verification_status == "VERIFIED":
                return {
                    "policy_code": defn.policy_code,
                    "as_of": eval_date,
                    "school_id": target_school,
                    "precedence_tier": "MANDATORY_LEGAL",
                    "value_json": p.value_json,
                    "policy_version_id": p.id,
                    "is_overridable": False,
                }

    # 3. Mandatory / non-overridable Trust policy.
    for p in trust_active:
        if p.is_mandatory or not p.allow_school_override:
            return {
                "policy_code": defn.policy_code,
                "as_of": eval_date,
                "school_id": target_school,
                "precedence_tier": "TRUST_MANDATORY",
                "value_json": p.value_json,
                "policy_version_id": p.id,
                "is_overridable": False,
            }

    # 4. Authorized School override.
    if school_active and defn.default_overridable:
        sp = school_active[0]
        return {
            "policy_code": defn.policy_code,
            "as_of": eval_date,
            "school_id": target_school,
            "precedence_tier": "SCHOOL_OVERRIDE",
            "value_json": sp.value_json,
            "policy_version_id": sp.id,
            "is_overridable": True,
        }

    # 5. Overridable Trust default.
    if trust_active:
        tp = trust_active[0]
        return {
            "policy_code": defn.policy_code,
            "as_of": eval_date,
            "school_id": target_school,
            "precedence_tier": "TRUST_DEFAULT",
            "value_json": tp.value_json,
            "policy_version_id": tp.id,
            "is_overridable": defn.default_overridable and tp.allow_school_override,
        }

    # 6. Documented system default.
    return {
        "policy_code": defn.policy_code,
        "as_of": eval_date,
        "school_id": target_school,
        "precedence_tier": "SYSTEM_DEFAULT",
        "value_json": defn.default_value_json,
        "policy_version_id": None,
        "is_overridable": defn.default_overridable,
    }


# ── SCH-014: Typed School Operational Settings ───────────────────────────────────────────────

def list_school_settings(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    setting_key: str | None = None,
    scope_type: ScopeType | None = None,
    school_id: int | None = None,
    status: str | None = None,
) -> list[SchoolSetting]:
    target_school = _ctx_school_id(ctx) if ctx.scope is ScopeType.SCHOOL else school_id
    resolve(session, ctx).require("policy.view", target_school)
    if ctx.scope is ScopeType.SCHOOL and school_id is not None and school_id not in ctx.school_ids:
        raise AccessDenied("Workspace context does not match target school.")

    stmt = select(SchoolSetting).where(SchoolSetting.organization_id == organization_id)
    if setting_key is not None:
        stmt = stmt.where(SchoolSetting.setting_key == setting_key.strip())
    if ctx.scope is ScopeType.SCHOOL:
        stmt = stmt.where(
            (SchoolSetting.scope_type == ScopeType.TENANT.value)
            | ((SchoolSetting.scope_type == ScopeType.SCHOOL.value) & (SchoolSetting.school_id == target_school))
        )
    else:
        if scope_type is not None:
            stmt = stmt.where(SchoolSetting.scope_type == scope_type.value)
        if school_id is not None:
            stmt = stmt.where(SchoolSetting.school_id == school_id)
    if status is not None:
        stmt = stmt.where(SchoolSetting.status == status.strip().upper())
    return list(session.scalars(stmt.order_by(SchoolSetting.setting_key, SchoolSetting.effective_from.desc())).all())


def upsert_school_setting(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    setting_key: str,
    scope_type: ScopeType,
    school_id: int | None,
    value_json: dict[str, Any],
    allow_school_override: bool = True,
    effective_from: date,
    effective_to: date | None = None,
    change_reason: str,
    setting_id: int | None = None,
    expected_row_version: int | None = None,
) -> SchoolSetting:
    """Create a setting, correct a not-yet-effective one, or replace an effective one.

    Invariants (F-01, NR-04, NR-10, F-12):
    - an existing record is bound to its own organization, scope, School and setting_key;
    - no write may overlap another ACTIVE or historically effective (RETIRED) record of the same
      scope and key, so effective history is never rewritten by backdating;
    - a record that has already taken effect is never edited in place: it is end-dated on the
      replacement's start, which must not be in the past;
    - writers of one scope are serialized, so concurrent overlapping writes cannot both commit.
    """
    _enforce_scope_context(ctx, scope_type, school_id)
    _lock_scope(session, organization_id, school_id)  # F-49: before any read
    resolve(session, ctx).require("policy.manage", school_id)
    if scope_type is ScopeType.SCHOOL:
        assert school_id is not None
        _require_school(session, organization_id, school_id, require_active=True)

    clean_key = setting_key.strip()
    validated = validate_typed_setting_value(clean_key, value_json)
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")

    local_today = _resolve_local_today(session, organization_id, school_id)

    row: SchoolSetting | None = None
    if setting_id is not None:
        row = session.scalar(
            select(SchoolSetting)
            .where(SchoolSetting.organization_id == organization_id, SchoolSetting.id == setting_id)
            .with_for_update()
        )
        if row is None or row.scope_type != scope_type.value or row.school_id != school_id:
            raise NotFound("School setting not found.")
        _enforce_scope_context(ctx, ScopeType(row.scope_type), row.school_id)
        resolve(session, ctx).require("policy.manage", row.school_id)
        if row.setting_key != clean_key:
            # NR-04: the payload may not re-key an existing record (validation, Trust locks and
            # overlap checks would otherwise run against a different key).
            raise InvalidInput("setting_key cannot be changed; create a separate setting for another key.")
        if expected_row_version is None or row.row_version != expected_row_version:
            raise Conflict("School setting was modified concurrently.")
        if row.status != ACTIVE:
            raise Conflict("Retired or cancelled settings cannot be modified.")

    replacing = row is not None and row.effective_from <= local_today
    # Creation, planned correction and replacement alike (D-01).
    _refuse_backdated_authority(session, organization_id, school_id, effective_from)

    if scope_type is ScopeType.SCHOOL:
        trust_settings = session.scalars(
            select(SchoolSetting).where(
                SchoolSetting.organization_id == organization_id,
                SchoolSetting.scope_type == ScopeType.TENANT.value,
                SchoolSetting.setting_key == clean_key,
                SchoolSetting.status.in_(HISTORICAL_STATUSES),
            )
        ).all()
        for ts in trust_settings:
            if not ts.allow_school_override and _intervals_overlap(
                ts.effective_from, ts.effective_to, effective_from, effective_to
            ):
                raise Conflict("Trust setting does not allow School overrides for this period.")

    peers = session.scalars(
        select(SchoolSetting)
        .where(
            SchoolSetting.organization_id == organization_id,
            SchoolSetting.scope_type == scope_type.value,
            SchoolSetting.school_id == school_id,
            SchoolSetting.setting_key == clean_key,
            SchoolSetting.status.in_(HISTORICAL_STATUSES),
        )
        .with_for_update()
    ).all()
    for peer in peers:
        if row is not None and peer.id == row.id:
            continue
        if _intervals_overlap(peer.effective_from, peer.effective_to, effective_from, effective_to):
            raise Conflict(
                "An active or historically effective setting already covers an overlapping "
                "effective period at this scope."
            )

    override_flag = allow_school_override if scope_type is ScopeType.TENANT else True
    if row is not None and replacing:
        replaced_id, replaced_end = row.id, row.effective_to
        # End the effective record on the replacement's first day; it keeps its past period.
        if row.effective_to is None or row.effective_to > effective_from:
            if effective_from <= row.effective_from:
                raise InvalidInput("The replacement must start after the setting it replaces began.")
            row.effective_to = effective_from
        if row.effective_to is not None and row.effective_to <= local_today:
            row.status = RETIRED
        row.row_version += 1
        session.flush()
        new_row = SchoolSetting(
            organization_id=organization_id,
            scope_type=row.scope_type,
            school_id=row.school_id,
            setting_key=row.setting_key,
            value_json=validated,
            allow_school_override=override_flag,
            effective_from=effective_from,
            effective_to=effective_to,
            status=ACTIVE,
            change_reason=clean_reason,
            created_by_user_id=ctx.actor_user_id,
            replaces_setting_id=replaced_id,
            replaced_effective_to=replaced_end,
        )
        session.add(new_row)
        row = new_row
        action = "school_setting.replaced"
    elif row is not None:
        # Not yet effective: a correction of the planned record.
        row.value_json = validated
        row.allow_school_override = override_flag
        row.effective_from = effective_from
        row.effective_to = effective_to
        row.change_reason = clean_reason
        row.row_version += 1
        action = "school_setting.updated"
    else:
        row = SchoolSetting(
            organization_id=organization_id,
            scope_type=scope_type.value,
            school_id=school_id,
            setting_key=clean_key,
            value_json=validated,
            allow_school_override=override_flag,
            effective_from=effective_from,
            effective_to=effective_to,
            status=ACTIVE,
            change_reason=clean_reason,
            created_by_user_id=ctx.actor_user_id,
        )
        session.add(row)
        action = "school_setting.created"

    session.flush()
    tenant_event(
        session,
        ctx,
        action,
        row,
        changes={"setting_key": clean_key, "scope_type": row.scope_type, "school_id": row.school_id},
    )
    return row


def retire_school_setting(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    setting_id: int,
    *,
    expected_row_version: int,
    change_reason: str,
) -> SchoolSetting:
    """Retire a setting: end-date an effective one, cancel one that never took effect (NR-09)."""
    lock_organization(session, organization_id, exclusive=True)  # F-49: before any read
    row = session.scalar(
        select(SchoolSetting)
        .where(SchoolSetting.organization_id == organization_id, SchoolSetting.id == setting_id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("School setting not found.")
    _enforce_scope_context(ctx, ScopeType(row.scope_type), row.school_id)
    resolve(session, ctx).require("policy.manage", row.school_id)
    if row.school_id is not None:
        _require_school(session, organization_id, row.school_id, require_active=True)
    if row.row_version != expected_row_version:
        raise Conflict("School setting was modified concurrently.")
    if row.status in (RETIRED, CANCELLED):
        raise Conflict("School setting is already retired.")
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")

    local_today = _resolve_local_today(session, organization_id, row.school_id)
    if local_today <= row.effective_from:
        successor = session.scalar(
            select(SchoolSetting.id)
            .where(
                SchoolSetting.organization_id == organization_id,
                SchoolSetting.replaces_setting_id == row.id,
                SchoolSetting.status == ACTIVE,
            )
            .with_for_update()
        )
        if successor is not None:
            raise Conflict("Retire the later replacement of this setting first.")
        row.status = CANCELLED
        if row.replaces_setting_id is not None:
            # A withdrawn replacement gives its predecessor the period back (D-05 parity).
            predecessor = session.scalar(
                select(SchoolSetting)
                .where(
                    SchoolSetting.organization_id == organization_id,
                    SchoolSetting.id == row.replaces_setting_id,
                )
                .with_for_update()
            )
            if predecessor is not None and predecessor.effective_to == row.effective_from:
                predecessor.effective_to = row.replaced_effective_to
                predecessor.status = ACTIVE
                predecessor.row_version += 1
    else:
        if row.effective_to is None or row.effective_to > local_today:
            row.effective_to = local_today
        row.status = RETIRED
    row.change_reason = clean_reason
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "school_setting.retired",
        row,
        changes={"setting_key": row.setting_key, "status": row.status},
    )
    return row


def _resolve_from_rows(
    rows,
    setting_key: str,
    school_id: int | None,
    eval_date: date,
    local_today: date,
) -> dict[str, Any]:
    """Shared precedence for public and internal resolution (Trust mandatory -> School override ->
    Trust default -> System default), over ACTIVE and historically effective records only."""
    key_rows = [r for r in rows if r.setting_key == setting_key and r.status in HISTORICAL_STATUSES]
    trust_row = _pick([r for r in key_rows if r.scope_type == ScopeType.TENANT.value], eval_date)
    school_row = (
        _pick(
            [r for r in key_rows if r.scope_type == ScopeType.SCHOOL.value and r.school_id == school_id],
            eval_date,
        )
        if school_id is not None
        else None
    )
    spec = SETTING_SPECS[setting_key]
    if trust_row is not None and not trust_row.allow_school_override:
        return {"value": trust_row.value_json["value"], "source": "TRUST_MANDATORY", "setting_id": trust_row.id}
    if school_row is not None:
        return {"value": school_row.value_json["value"], "source": "SCHOOL_OVERRIDE", "setting_id": school_row.id}
    if trust_row is not None:
        return {"value": trust_row.value_json["value"], "source": "TRUST_DEFAULT", "setting_id": trust_row.id}
    result: dict[str, Any] = {"value": spec["default"], "source": "SYSTEM_DEFAULT", "setting_id": None}
    if eval_date < local_today:
        # The architecture does not version system defaults; a past date shows today's default,
        # flagged rather than presented as verified history (F-12).
        result["historical_limitation"] = "SYSTEM_DEFAULT_IS_CURRENT_VALUE"
    return result


def _resolve_setting_for_date(
    session: Session,
    organization_id: int,
    school_id: int | None,
    setting_key: str,
    eval_date: date,
) -> dict[str, Any]:
    """Internal shared typed-setting resolver for ``eval_date`` (historical dates included)."""
    rows = session.scalars(
        select(SchoolSetting).where(
            SchoolSetting.organization_id == organization_id,
            SchoolSetting.setting_key == setting_key,
            SchoolSetting.status.in_(HISTORICAL_STATUSES),
        )
    ).all()
    local_today = _resolve_local_today(session, organization_id, school_id)
    return _resolve_from_rows(rows, setting_key, school_id, eval_date, local_today)


def resolve_effective_settings(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    school_id: int | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    target_school = _ctx_school_id(ctx) if ctx.scope is ScopeType.SCHOOL else school_id
    resolve(session, ctx).require("policy.view", target_school)
    if ctx.scope is ScopeType.SCHOOL and school_id is not None and school_id not in ctx.school_ids:
        raise AccessDenied("Workspace context does not match target school.")
    if target_school is not None:
        _require_school(session, organization_id, target_school, require_active=False)

    local_today = _resolve_local_today(session, organization_id, target_school)
    eval_date = as_of or local_today
    rows = session.scalars(
        select(SchoolSetting).where(
            SchoolSetting.organization_id == organization_id,
            SchoolSetting.status.in_(HISTORICAL_STATUSES),
        )
    ).all()

    resolved: dict[str, Any] = {
        key: _resolve_from_rows(rows, key, target_school, eval_date, local_today) for key in SETTING_SPECS
    }
    return {"as_of": eval_date, "school_id": target_school, "settings": resolved}

