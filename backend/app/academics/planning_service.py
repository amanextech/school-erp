"""Services for SCH-035 (Academic Campus/Facility Associations) & SCH-026 (Capacity Planning)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import uuid
from typing import Any

from sqlalchemy import and_, case, or_, select
from sqlalchemy.orm import Session

from app.academics.extended_service import (
    _enforce_school_ctx,
    _intervals_overlap,
    _require_school,
    _validate_campus_for_school,
)
from app.academics.models import (
    ACTIVE,
    ARCHIVED,
    DRAFT,
    AcademicClass,
    AcademicLevel,
    AcademicSection,
    AcademicStream,
    AcademicYear,
    SchoolAcademicConfig,
)
from app.academics.planning_models import (
    ASSOCIATION_TARGET_KINDS,
    CAPACITY_SCOPE_LEVELS,
    AcademicCampusAssociation,
    AcademicCapacityPlan,
    AcademicFacilityAssociation,
)
from app.academics.service import _assert_config_mutable, _require_config
from app.approvals.models import APPROVED, CANCELLED, EXPIRED, PENDING, REJECTED as REQ_REJECTED, ApprovalPolicyRule, ApprovalRequest
from app.approvals.service import (
    RuleResolution,
    assert_rule_supported,
    close_linked_request,
    effective_status,
    record_execution,
    resolve_governing_rule,
    rule_still_governs,
)
from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.db.columns import UTC_NOW
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.facilities.models import CampusFacility
from app.organizations.models import ACTIVE as ORG_ACTIVE, Campus, Organization, School, SchoolCampusAssignment
from app.organizations.timezones import local_date_for_timezone
from app.policies.models import SchoolSetting

RETIRED = "RETIRED"
PENDING_APPROVAL = "PENDING_APPROVAL"
REJECTED = "REJECTED"
SUPERSEDED = "SUPERSEDED"


def _validate_target_hierarchy(
    session: Session,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    target_kind: str,
    level_id: int | None,
    class_id: int | None,
    stream_id: int | None,
    section_id: int | None,
) -> str:
    kind = target_kind.strip().upper()
    if kind not in ASSOCIATION_TARGET_KINDS:
        raise InvalidInput("target_kind must be CONFIG, LEVEL, CLASS, STREAM, or SECTION.")
    if kind == "CONFIG":
        if any(x is not None for x in (level_id, class_id, stream_id, section_id)):
            raise InvalidInput("CONFIG association must not set level_id, class_id, stream_id, or section_id.")
    elif kind == "LEVEL":
        if level_id is None or any(x is not None for x in (class_id, stream_id, section_id)):
            raise InvalidInput("LEVEL association requires level_id only.")
        if (
            session.scalar(
                select(AcademicLevel.id).where(
                    AcademicLevel.organization_id == organization_id,
                    AcademicLevel.school_id == school_id,
                    AcademicLevel.config_id == config_id,
                    AcademicLevel.id == level_id,
                )
            )
            is None
        ):
            raise NotFound("Academic level not found in this configuration.")
    elif kind == "CLASS":
        if class_id is None or any(x is not None for x in (level_id, stream_id, section_id)):
            raise InvalidInput("CLASS association requires class_id only.")
        if (
            session.scalar(
                select(AcademicClass.id).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.school_id == school_id,
                    AcademicClass.config_id == config_id,
                    AcademicClass.id == class_id,
                )
            )
            is None
        ):
            raise NotFound("Academic class not found in this configuration.")
    elif kind == "STREAM":
        if stream_id is None or any(x is not None for x in (level_id, class_id, section_id)):
            raise InvalidInput("STREAM association requires stream_id only.")
        if (
            session.scalar(
                select(AcademicStream.id).where(
                    AcademicStream.organization_id == organization_id,
                    AcademicStream.school_id == school_id,
                    AcademicStream.config_id == config_id,
                    AcademicStream.id == stream_id,
                )
            )
            is None
        ):
            raise NotFound("Academic stream not found in this configuration.")
    else:
        if section_id is None or any(x is not None for x in (level_id, class_id, stream_id)):
            raise InvalidInput("SECTION association requires section_id only.")
        if (
            session.scalar(
                select(AcademicSection.id).where(
                    AcademicSection.organization_id == organization_id,
                    AcademicSection.school_id == school_id,
                    AcademicSection.config_id == config_id,
                    AcademicSection.id == section_id,
                )
            )
            is None
        ):
            raise NotFound("Academic section not found in this configuration.")
    return kind


def _validate_association_dates(
    cfg: SchoolAcademicConfig,
    effective_from: date,
    effective_to: date | None,
) -> None:
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")
    if effective_from < cfg.effective_from:
        raise InvalidInput("effective_from cannot precede the academic configuration effective_from.")
    if cfg.effective_to is not None and (effective_to is None or effective_to > cfg.effective_to):
        raise InvalidInput("Association effective dates cannot extend beyond the academic configuration effective_to.")


def _lock_campus_window(
    session: Session,
    organization_id: int,
    school_id: int,
    campus_id: int,
    effective_from: date,
    effective_to: date | None,
) -> Campus:
    """Locking variant of the School-Campus coverage check for associations (F-22).

    Takes a shared lock on the School row (the row ``end_assignment`` locks exclusively),
    the Campus row and this School's assignment rows for the Campus, and validates the
    locked current rows rather than the transaction snapshot, so an association cannot
    commit beside a concurrent assignment end or Campus retirement that contradicts it.
    Assignment ``ends_on`` and association ``effective_to`` are both exclusive.
    """
    from app.organizations.models import School as _School

    session.scalar(
        select(_School.id)
        .where(_School.organization_id == organization_id, _School.id == school_id)
        .with_for_update(read=True)
    )
    campus = session.scalar(
        select(Campus)
        .where(Campus.organization_id == organization_id, Campus.id == campus_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if campus is None or campus.status != ORG_ACTIVE:
        raise Conflict("Target Campus is inactive or retired.")
    assignments = list(
        session.scalars(
            select(SchoolCampusAssignment)
            .where(
                SchoolCampusAssignment.organization_id == organization_id,
                SchoolCampusAssignment.school_id == school_id,
                SchoolCampusAssignment.campus_id == campus_id,
                SchoolCampusAssignment.status == ORG_ACTIVE,
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        ).all()
    )
    if not assignments:
        raise NotFound("Active School-Campus assignment not found for this Campus.")
    for a in assignments:
        if a.starts_on <= effective_from and (
            a.ends_on is None or (effective_to is not None and effective_to <= a.ends_on)
        ):
            return campus
    raise Conflict("Campus assignment effective dates do not cover the requested effective range.")


# ── SCH-035: Academic Campus Associations ───────────────────────────────────────────────────


def list_campus_associations(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    include_retired: bool = False,
) -> list[AcademicCampusAssociation]:
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("academic.view", school_id)
    _require_config(session, organization_id, school_id, config_id)
    stmt = select(AcademicCampusAssociation).where(
        AcademicCampusAssociation.organization_id == organization_id,
        AcademicCampusAssociation.school_id == school_id,
        AcademicCampusAssociation.config_id == config_id,
    )
    hidden = access.resource_denied_ids("campus.view", "CAMPUS", school_id)  # R2 campus scope
    if hidden:
        stmt = stmt.where(AcademicCampusAssociation.campus_id.not_in(hidden))
    if not include_retired:
        stmt = stmt.where(AcademicCampusAssociation.status == ACTIVE)
    return list(session.scalars(stmt.order_by(AcademicCampusAssociation.id)).all())


def create_campus_association(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    target_kind: str,
    level_id: int | None = None,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    campus_id: int,
    is_primary: bool = True,
    effective_from: date,
    effective_to: date | None = None,
) -> AcademicCampusAssociation:
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)  # F-49
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("campus.view", school_id)
    access.require_resource("campus.view", school_id, "CAMPUS", campus_id)  # R2 campus scope
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)
    kind = _validate_target_hierarchy(
        session,
        organization_id,
        school_id,
        config_id,
        target_kind=target_kind,
        level_id=level_id,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
    )
    _validate_association_dates(cfg, effective_from, effective_to)
    _lock_campus_window(session, organization_id, school_id, campus_id, effective_from, effective_to)

    campus = session.scalar(
        select(Campus).where(Campus.organization_id == organization_id, Campus.id == campus_id)
    )
    if campus is None:
        raise NotFound("Campus not found.")
    if campus.status != ORG_ACTIVE:
        raise Conflict("Only ACTIVE campuses can be associated.")

    ref_id = section_id or stream_id or class_id or level_id or 0
    if is_primary:
        peers = list(
            session.scalars(
                select(AcademicCampusAssociation)
                .where(
                    AcademicCampusAssociation.organization_id == organization_id,
                    AcademicCampusAssociation.school_id == school_id,
                    AcademicCampusAssociation.config_id == config_id,
                    AcademicCampusAssociation.target_kind == kind,
                    AcademicCampusAssociation.target_ref_id == ref_id,
                    AcademicCampusAssociation.is_primary.is_(True),
                    AcademicCampusAssociation.status == ACTIVE,
                )
                .with_for_update()
            ).all()
        )
        for peer in peers:
            if _intervals_overlap(effective_from, effective_to, peer.effective_from, peer.effective_to):
                raise Conflict("An overlapping primary Campus association already exists for this target.")

    row = AcademicCampusAssociation(
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        target_kind=kind,
        level_id=level_id,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
        campus_id=campus_id,
        campus_code_snapshot=campus.campus_code,
        campus_name_snapshot=campus.name,
        is_primary=is_primary,
        effective_from=effective_from,
        effective_to=effective_to,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_campus_association.created",
        row,
        changes={"config_id": config_id, "target_kind": kind, "campus_id": campus_id, "is_primary": is_primary},
    )
    return row


def update_campus_association(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    *,
    is_primary: bool | None = None,
    effective_from: date | None = None,
    effective_to: date | None = None,
    clear_effective_to: bool = False,
    expected_row_version: int,
) -> AcademicCampusAssociation:
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)  # F-49
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("campus.view", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(AcademicCampusAssociation)
        .where(
            AcademicCampusAssociation.organization_id == organization_id,
            AcademicCampusAssociation.school_id == school_id,
            AcademicCampusAssociation.config_id == config_id,
            AcademicCampusAssociation.id == association_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Academic Campus association not found.")
    access.require_resource("campus.view", school_id, "CAMPUS", row.campus_id)  # R2 campus scope
    if row.row_version != expected_row_version:
        raise Conflict("Academic Campus association was modified concurrently.")
    if row.status != ACTIVE:
        raise Conflict("Retired Campus associations cannot be edited.")

    eff_from = effective_from if effective_from is not None else row.effective_from
    eff_to = None if clear_effective_to else (effective_to if effective_to is not None else row.effective_to)
    new_primary = row.is_primary if is_primary is None else is_primary
    _validate_association_dates(cfg, eff_from, eff_to)
    _lock_campus_window(session, organization_id, school_id, row.campus_id, eff_from, eff_to)

    if new_primary:
        peers = list(
            session.scalars(
                select(AcademicCampusAssociation)
                .where(
                    AcademicCampusAssociation.organization_id == organization_id,
                    AcademicCampusAssociation.school_id == school_id,
                    AcademicCampusAssociation.config_id == config_id,
                    AcademicCampusAssociation.target_kind == row.target_kind,
                    AcademicCampusAssociation.target_ref_id == row.target_ref_id,
                    AcademicCampusAssociation.is_primary.is_(True),
                    AcademicCampusAssociation.status == ACTIVE,
                    AcademicCampusAssociation.id != row.id,
                )
                .with_for_update()
            ).all()
        )
        for peer in peers:
            if _intervals_overlap(eff_from, eff_to, peer.effective_from, peer.effective_to):
                raise Conflict("An overlapping primary Campus association already exists for this target.")

    row.is_primary = new_primary
    row.effective_from = eff_from
    row.effective_to = eff_to
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_campus_association.updated",
        row,
        changes={"is_primary": new_primary, "effective_from": str(eff_from)},
    )
    return row


def retire_campus_association(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    *,
    expected_row_version: int,
) -> AcademicCampusAssociation:
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)  # F-49
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("campus.view", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(AcademicCampusAssociation)
        .where(
            AcademicCampusAssociation.organization_id == organization_id,
            AcademicCampusAssociation.school_id == school_id,
            AcademicCampusAssociation.config_id == config_id,
            AcademicCampusAssociation.id == association_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Academic Campus association not found.")
    access.require_resource("campus.view", school_id, "CAMPUS", row.campus_id)  # R2 campus scope
    if row.row_version != expected_row_version:
        raise Conflict("Academic Campus association was modified concurrently.")
    if row.status != ACTIVE:
        raise Conflict("Academic Campus association is already retired.")

    row.status = RETIRED
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "academic_campus_association.retired", row, changes={"status": RETIRED})
    return row


# ── SCH-035: Academic Facility Associations ─────────────────────────────────────────────────


def list_facility_associations(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    include_retired: bool = False,
) -> list[AcademicFacilityAssociation]:
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("academic.view", school_id)
    _require_config(session, organization_id, school_id, config_id)
    stmt = select(AcademicFacilityAssociation).where(
        AcademicFacilityAssociation.organization_id == organization_id,
        AcademicFacilityAssociation.school_id == school_id,
        AcademicFacilityAssociation.config_id == config_id,
    )
    hidden = access.resource_denied_ids("campus.view", "CAMPUS", school_id)  # R2 campus scope
    if hidden:
        stmt = stmt.where(AcademicFacilityAssociation.campus_id.not_in(hidden))
    if not include_retired:
        stmt = stmt.where(AcademicFacilityAssociation.status == ACTIVE)
    return list(session.scalars(stmt.order_by(AcademicFacilityAssociation.id)).all())


def create_facility_association(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    target_kind: str,
    level_id: int | None = None,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    campus_id: int,
    facility_id: int,
    is_primary: bool = True,
    effective_from: date,
    effective_to: date | None = None,
) -> AcademicFacilityAssociation:
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)  # F-49
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("campus.view", school_id)
    access.require_resource("campus.view", school_id, "CAMPUS", campus_id)  # R2 campus scope
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)
    kind = _validate_target_hierarchy(
        session,
        organization_id,
        school_id,
        config_id,
        target_kind=target_kind,
        level_id=level_id,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
    )
    _validate_association_dates(cfg, effective_from, effective_to)
    _lock_campus_window(session, organization_id, school_id, campus_id, effective_from, effective_to)

    fac = session.scalar(
        select(CampusFacility)
        .where(
            CampusFacility.organization_id == organization_id,
            CampusFacility.campus_id == campus_id,
            CampusFacility.id == facility_id,
        )
        .with_for_update()
    )
    if fac is None:
        raise NotFound("Campus facility not found on the specified Campus.")
    if fac.status != ACTIVE:
        raise Conflict("Only ACTIVE facilities can be associated.")

    ref_id = section_id or stream_id or class_id or level_id or 0
    if is_primary:
        peers = list(
            session.scalars(
                select(AcademicFacilityAssociation)
                .where(
                    AcademicFacilityAssociation.organization_id == organization_id,
                    AcademicFacilityAssociation.school_id == school_id,
                    AcademicFacilityAssociation.config_id == config_id,
                    AcademicFacilityAssociation.target_kind == kind,
                    AcademicFacilityAssociation.target_ref_id == ref_id,
                    AcademicFacilityAssociation.is_primary.is_(True),
                    AcademicFacilityAssociation.status == ACTIVE,
                )
                .with_for_update()
            ).all()
        )
        for peer in peers:
            if _intervals_overlap(effective_from, effective_to, peer.effective_from, peer.effective_to):
                raise Conflict("An overlapping primary facility association already exists for this target.")

    row = AcademicFacilityAssociation(
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        target_kind=kind,
        level_id=level_id,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
        campus_id=campus_id,
        facility_id=facility_id,
        facility_code_snapshot=fac.facility_code,
        facility_name_snapshot=fac.name,
        facility_type_snapshot=fac.facility_type,
        facility_capacity_snapshot=fac.physical_capacity,
        is_primary=is_primary,
        effective_from=effective_from,
        effective_to=effective_to,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_facility_association.created",
        row,
        changes={"config_id": config_id, "target_kind": kind, "facility_id": facility_id, "is_primary": is_primary},
    )
    return row


def update_facility_association(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    *,
    is_primary: bool | None = None,
    effective_from: date | None = None,
    effective_to: date | None = None,
    clear_effective_to: bool = False,
    expected_row_version: int,
) -> AcademicFacilityAssociation:
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)  # F-49
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("campus.view", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(AcademicFacilityAssociation)
        .where(
            AcademicFacilityAssociation.organization_id == organization_id,
            AcademicFacilityAssociation.school_id == school_id,
            AcademicFacilityAssociation.config_id == config_id,
            AcademicFacilityAssociation.id == association_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Academic facility association not found.")
    access.require_resource("campus.view", school_id, "CAMPUS", row.campus_id)  # R2 campus scope
    if row.row_version != expected_row_version:
        raise Conflict("Academic facility association was modified concurrently.")
    if row.status != ACTIVE:
        raise Conflict("Retired facility associations cannot be edited.")

    eff_from = effective_from if effective_from is not None else row.effective_from
    eff_to = None if clear_effective_to else (effective_to if effective_to is not None else row.effective_to)
    new_primary = row.is_primary if is_primary is None else is_primary
    _validate_association_dates(cfg, eff_from, eff_to)
    _lock_campus_window(session, organization_id, school_id, row.campus_id, eff_from, eff_to)

    if new_primary:
        peers = list(
            session.scalars(
                select(AcademicFacilityAssociation)
                .where(
                    AcademicFacilityAssociation.organization_id == organization_id,
                    AcademicFacilityAssociation.school_id == school_id,
                    AcademicFacilityAssociation.config_id == config_id,
                    AcademicFacilityAssociation.target_kind == row.target_kind,
                    AcademicFacilityAssociation.target_ref_id == row.target_ref_id,
                    AcademicFacilityAssociation.is_primary.is_(True),
                    AcademicFacilityAssociation.status == ACTIVE,
                    AcademicFacilityAssociation.id != row.id,
                )
                .with_for_update()
            ).all()
        )
        for peer in peers:
            if _intervals_overlap(eff_from, eff_to, peer.effective_from, peer.effective_to):
                raise Conflict("An overlapping primary facility association already exists for this target.")

    row.is_primary = new_primary
    row.effective_from = eff_from
    row.effective_to = eff_to
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_facility_association.updated",
        row,
        changes={"is_primary": new_primary, "effective_from": str(eff_from)},
    )
    return row


def retire_facility_association(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    *,
    expected_row_version: int,
) -> AcademicFacilityAssociation:
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)  # F-49
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("campus.view", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    _assert_config_mutable(cfg, structural=True)

    row = session.scalar(
        select(AcademicFacilityAssociation)
        .where(
            AcademicFacilityAssociation.organization_id == organization_id,
            AcademicFacilityAssociation.school_id == school_id,
            AcademicFacilityAssociation.config_id == config_id,
            AcademicFacilityAssociation.id == association_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Academic facility association not found.")
    access.require_resource("campus.view", school_id, "CAMPUS", row.campus_id)  # R2 campus scope
    if row.row_version != expected_row_version:
        raise Conflict("Academic facility association was modified concurrently.")
    if row.status != ACTIVE:
        raise Conflict("Academic facility association is already retired.")

    row.status = RETIRED
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "academic_facility_association.retired", row, changes={"status": RETIRED})
    return row


def end_association_applicability(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    *,
    association_kind: str,
    effective_to: date,
    expected_row_version: int,
) -> AcademicCampusAssociation | AcademicFacilityAssociation:
    """End the present/future applicability of an association (F-22 historical path).

    Allowed on history-locked configurations because it only shortens the period from
    today onward: the past period, snapshots and the record itself stay as they were,
    so no historical academic evidence is rewritten. The new (exclusive) end cannot be
    earlier than today in the School's timezone and can only move earlier.
    """
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)  # F-49
    access = resolve(session, ctx)
    access.require("academic.manage", school_id)
    access.require("campus.view", school_id)
    school = _require_school(session, organization_id, school_id, require_active=True)
    cfg = _require_config(session, organization_id, school_id, config_id, for_update=True)
    if cfg.status == ARCHIVED:
        raise Conflict("Archived academic configuration cannot be modified.")
    kind = association_kind.strip().upper()
    if kind == "CAMPUS":
        model: Any = AcademicCampusAssociation
    elif kind == "FACILITY":
        model = AcademicFacilityAssociation
    else:
        raise InvalidInput("association_kind must be CAMPUS or FACILITY.")
    row = session.scalar(
        select(model)
        .where(
            model.organization_id == organization_id,
            model.school_id == school_id,
            model.config_id == config_id,
            model.id == association_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Academic association not found.")
    access.require_resource("campus.view", school_id, "CAMPUS", row.campus_id)  # R2 campus scope
    if row.row_version != expected_row_version:
        raise Conflict("Academic association was modified concurrently.")
    if row.status != ACTIVE:
        raise Conflict("Only ACTIVE associations can have their applicability ended.")
    org = session.get(Organization, organization_id)
    today = local_date_for_timezone(school.timezone or org.timezone)
    if effective_to < today:
        raise InvalidInput("effective_to cannot be earlier than today; past applicability is not rewritten.")
    if effective_to <= row.effective_from:
        raise InvalidInput("effective_to must be after effective_from; retire a not-yet-effective association instead.")
    if row.effective_to is not None and effective_to >= row.effective_to:
        raise Conflict("Applicability can only be shortened.")
    previous = row.effective_to
    row.effective_to = effective_to
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        f"academic_{kind.lower()}_association.applicability_ended",
        row,
        changes={"effective_to": [str(previous) if previous else None, str(effective_to)]},
    )
    return row


def clone_planning_associations(
    session: Session,
    src_cfg: SchoolAcademicConfig,
    dst_cfg: SchoolAcademicConfig,
    *,
    level_map: dict[int, int],
    class_map: dict[int, int],
    stream_map: dict[int, int],
    section_map: dict[int, int],
    include_campus_associations: bool = True,
    include_facility_associations: bool = True,
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Deterministic SCH-035 cloning: remaps hierarchy, skips unavailable associations, and returns diagnostics."""
    dest_start = dst_cfg.effective_from
    dest_end = dst_cfg.effective_to
    diagnostics: dict[str, dict[str, list[dict[str, Any]]]] = {
        "campus_associations": {"copied": [], "skipped": []},
        "facility_associations": {"copied": [], "skipped": []},
    }

    assignments = list(
        session.scalars(
            select(SchoolCampusAssignment).where(
                SchoolCampusAssignment.organization_id == dst_cfg.organization_id,
                SchoolCampusAssignment.school_id == dst_cfg.school_id,
                SchoolCampusAssignment.status == ORG_ACTIVE,
            )
        ).all()
    )

    def _campus_ok(campus_id: int, eff_from: date, eff_to: date | None) -> bool:
        return any(
            a.campus_id == campus_id
            and a.starts_on <= eff_from
            and (a.ends_on is None or (eff_to is not None and eff_to <= a.ends_on))
            for a in assignments
        )

    def _remap(kind: str, lid: int | None, cid: int | None, stid: int | None, secid: int | None) -> tuple[bool, int | None, int | None, int | None, int | None]:
        if kind == "CONFIG":
            return True, None, None, None, None
        if kind == "LEVEL":
            return (lid in level_map), level_map.get(lid), None, None, None  # type: ignore[arg-type]
        if kind == "CLASS":
            return (cid in class_map), None, class_map.get(cid), None, None  # type: ignore[arg-type]
        if kind == "STREAM":
            return (stid in stream_map), None, None, stream_map.get(stid), None  # type: ignore[arg-type]
        return (secid in section_map), None, None, None, section_map.get(secid)  # type: ignore[arg-type]

    cloned_ca: list[tuple[int, AcademicCampusAssociation]] = []
    if include_campus_associations:
        for src_ca in session.scalars(
            select(AcademicCampusAssociation).where(
                AcademicCampusAssociation.organization_id == src_cfg.organization_id,
                AcademicCampusAssociation.school_id == src_cfg.school_id,
                AcademicCampusAssociation.config_id == src_cfg.id,
                AcademicCampusAssociation.status == ACTIVE,
            )
        ).all():
            ok, nl, nc, nst, nsec = _remap(
                src_ca.target_kind, src_ca.level_id, src_ca.class_id, src_ca.stream_id, src_ca.section_id
            )
            if not ok:
                diagnostics["campus_associations"]["skipped"].append(
                    {"source_id": src_ca.id, "target_kind": src_ca.target_kind, "campus_id": src_ca.campus_id, "reason": "TARGET_NOT_IN_DESTINATION"}
                )
                continue
            eff_from = max(dest_start, src_ca.effective_from)
            eff_to = dest_end
            if eff_to is not None and eff_to <= eff_from:
                diagnostics["campus_associations"]["skipped"].append(
                    {"source_id": src_ca.id, "target_kind": src_ca.target_kind, "campus_id": src_ca.campus_id, "reason": "DESTINATION_DATE_RANGE_EMPTY"}
                )
                continue
            campus = session.scalar(
                select(Campus).where(Campus.organization_id == dst_cfg.organization_id, Campus.id == src_ca.campus_id)
            )
            if campus is None or campus.status != ORG_ACTIVE or not _campus_ok(src_ca.campus_id, eff_from, eff_to):
                diagnostics["campus_associations"]["skipped"].append(
                    {"source_id": src_ca.id, "target_kind": src_ca.target_kind, "campus_id": src_ca.campus_id, "reason": "CAMPUS_INACTIVE_OR_UNASSIGNED"}
                )
                continue
            dst_ca = AcademicCampusAssociation(
                organization_id=dst_cfg.organization_id,
                school_id=dst_cfg.school_id,
                config_id=dst_cfg.id,
                target_kind=src_ca.target_kind,
                level_id=nl,
                class_id=nc,
                stream_id=nst,
                section_id=nsec,
                campus_id=src_ca.campus_id,
                campus_code_snapshot=campus.campus_code,
                campus_name_snapshot=campus.name,
                is_primary=src_ca.is_primary,
                effective_from=eff_from,
                effective_to=eff_to,
                status=ACTIVE,
            )
            session.add(dst_ca)
            cloned_ca.append((src_ca.id, dst_ca))

    cloned_fa: list[tuple[int, AcademicFacilityAssociation]] = []
    if include_facility_associations:
        for src_fa in session.scalars(
            select(AcademicFacilityAssociation).where(
                AcademicFacilityAssociation.organization_id == src_cfg.organization_id,
                AcademicFacilityAssociation.school_id == src_cfg.school_id,
                AcademicFacilityAssociation.config_id == src_cfg.id,
                AcademicFacilityAssociation.status == ACTIVE,
            )
        ).all():
            ok, nl, nc, nst, nsec = _remap(
                src_fa.target_kind, src_fa.level_id, src_fa.class_id, src_fa.stream_id, src_fa.section_id
            )
            if not ok:
                diagnostics["facility_associations"]["skipped"].append(
                    {"source_id": src_fa.id, "target_kind": src_fa.target_kind, "campus_id": src_fa.campus_id, "facility_id": src_fa.facility_id, "reason": "TARGET_NOT_IN_DESTINATION"}
                )
                continue
            eff_from = max(dest_start, src_fa.effective_from)
            eff_to = dest_end
            if eff_to is not None and eff_to <= eff_from:
                diagnostics["facility_associations"]["skipped"].append(
                    {"source_id": src_fa.id, "target_kind": src_fa.target_kind, "campus_id": src_fa.campus_id, "facility_id": src_fa.facility_id, "reason": "DESTINATION_DATE_RANGE_EMPTY"}
                )
                continue
            fac = session.scalar(
                select(CampusFacility).where(
                    CampusFacility.organization_id == dst_cfg.organization_id,
                    CampusFacility.campus_id == src_fa.campus_id,
                    CampusFacility.id == src_fa.facility_id,
                )
            )
            if fac is None or fac.status != ACTIVE or not _campus_ok(src_fa.campus_id, eff_from, eff_to):
                diagnostics["facility_associations"]["skipped"].append(
                    {"source_id": src_fa.id, "target_kind": src_fa.target_kind, "campus_id": src_fa.campus_id, "facility_id": src_fa.facility_id, "reason": "FACILITY_OR_CAMPUS_UNAVAILABLE"}
                )
                continue
            dst_fa = AcademicFacilityAssociation(
                organization_id=dst_cfg.organization_id,
                school_id=dst_cfg.school_id,
                config_id=dst_cfg.id,
                target_kind=src_fa.target_kind,
                level_id=nl,
                class_id=nc,
                stream_id=nst,
                section_id=nsec,
                campus_id=src_fa.campus_id,
                facility_id=src_fa.facility_id,
                facility_code_snapshot=fac.facility_code,
                facility_name_snapshot=fac.name,
                facility_type_snapshot=fac.facility_type,
                facility_capacity_snapshot=fac.physical_capacity,
                is_primary=src_fa.is_primary,
                effective_from=eff_from,
                effective_to=eff_to,
                status=ACTIVE,
            )
            session.add(dst_fa)
            cloned_fa.append((src_fa.id, dst_fa))

    session.flush()
    for src_id, dst_ca in cloned_ca:
        diagnostics["campus_associations"]["copied"].append(
            {"source_id": src_id, "destination_id": dst_ca.id, "target_kind": dst_ca.target_kind, "campus_id": dst_ca.campus_id}
        )
    for src_id, dst_fa in cloned_fa:
        diagnostics["facility_associations"]["copied"].append(
            {"source_id": src_id, "destination_id": dst_fa.id, "target_kind": dst_fa.target_kind, "campus_id": dst_fa.campus_id, "facility_id": dst_fa.facility_id}
        )
    return diagnostics


# ── SCH-026: Academic Capacity & Seat Planning ──────────────────────────────────────────────


def _capacity_approval_resolution(
    session: Session,
    organization_id: int,
    school_id: int,
    on_date: date,
    *,
    planned_capacity: int | None = None,
) -> RuleResolution:
    """The governing capacity approval rule, chosen by the shared resolver (decision 004-D-04).

    Resolution is by workflow (CAPACITY_PLAN / APPROVE), not by rule code, so a mandatory Trust rule
    governs whatever a School's rule is called, an ordinary Trust rule yields to a School rule, and
    only rules in force on the date count. Within a tier, a matching typed threshold rule beats an
    unconditioned fallback rule; ambiguous peers at the strongest tier are refused with Conflict.
    """
    metrics = {"planned_capacity": planned_capacity} if planned_capacity is not None else None
    resolution = resolve_governing_rule(
        session,
        organization_id,
        rule_code=None,
        target_kind="CAPACITY_PLAN",
        action_code="APPROVE",
        scope=ScopeType.SCHOOL,
        school_id=school_id,
        as_of=on_date,
        metrics=metrics,
    )
    if resolution.rule is not None and resolution.rule.threshold_json is None:
        fallback_peers = [
            r
            for r, tier in resolution.considered
            if tier == resolution.tier and r.threshold_json is None
        ]
        if len(fallback_peers) > 1:
            raise Conflict(
                "More than one capacity approval rule of the same strength is in force; "
                "retire or re-date the extra rule before capacity plans can be submitted or approved."
            )
    return resolution


def _active_capacity_approval_rule(
    session: Session,
    organization_id: int,
    school_id: int,
    on_date: date,
    *,
    planned_capacity: int | None = None,
) -> ApprovalPolicyRule | None:
    return _capacity_approval_resolution(
        session, organization_id, school_id, on_date, planned_capacity=planned_capacity
    ).rule


def _capacity_request_payload(session: Session, row: AcademicCapacityPlan) -> dict[str, Any]:
    """What an approver needs to decide: the plan in words, inside the plan's own School."""
    school = session.get(School, row.school_id)
    year = session.get(AcademicYear, row.academic_year_id)
    config = session.get(SchoolAcademicConfig, row.config_id)
    klass = session.get(AcademicClass, row.class_id) if row.class_id else None
    stream = session.get(AcademicStream, row.stream_id) if row.stream_id else None
    section = session.get(AcademicSection, row.section_id) if row.section_id else None
    campus = session.get(Campus, row.campus_id) if row.campus_id else None
    previous = session.scalar(
        select(AcademicCapacityPlan)
        .where(
            AcademicCapacityPlan.organization_id == row.organization_id,
            AcademicCapacityPlan.school_id == row.school_id,
            AcademicCapacityPlan.academic_year_id == row.academic_year_id,
            AcademicCapacityPlan.config_id == row.config_id,
            AcademicCapacityPlan.scope_level == row.scope_level,
            AcademicCapacityPlan.scope_ref_id == row.scope_ref_id,
            AcademicCapacityPlan.campus_ref_id == row.campus_ref_id,
            AcademicCapacityPlan.approved_slot_marker.is_not(None),
            AcademicCapacityPlan.id != row.id,
        )
        .order_by(AcademicCapacityPlan.effective_from.desc(), AcademicCapacityPlan.id.desc())
    )
    return {
        "academic_year_id": row.academic_year_id,
        "scope_level": row.scope_level,
        "planned_capacity": row.planned_capacity,
        "revision_number": row.revision_number,
        "school_name": None if school is None else school.display_name,
        "academic_year_name": None if year is None else year.name,
        "configuration_name": None if config is None else config.name,
        "class_name": None if klass is None else klass.name,
        "stream_name": None if stream is None else stream.name,
        "section_name": None if section is None else section.name,
        "campus_name": None if campus is None else campus.name,
        "effective_from": row.effective_from.isoformat(),
        "effective_to": None if row.effective_to is None else row.effective_to.isoformat(),
        "previous_approved_capacity": None if previous is None else previous.approved_capacity,
        "previous_revision_number": None if previous is None else previous.revision_number,
    }


def _validate_capacity_scope(
    session: Session,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    scope_level: str,
    class_id: int | None,
    stream_id: int | None,
    section_id: int | None,
) -> str:
    lvl = scope_level.strip().upper()
    if lvl not in CAPACITY_SCOPE_LEVELS:
        raise InvalidInput("scope_level must be SCHOOL, CLASS, STREAM, or SECTION.")
    if lvl == "SCHOOL":
        if any(x is not None for x in (class_id, stream_id, section_id)):
            raise InvalidInput("SCHOOL capacity plan must not set class_id, stream_id, or section_id.")
    elif lvl == "CLASS":
        if class_id is None or stream_id is not None or section_id is not None:
            raise InvalidInput("CLASS capacity plan requires class_id only.")
        if (
            session.scalar(
                select(AcademicClass.id).where(
                    AcademicClass.organization_id == organization_id,
                    AcademicClass.school_id == school_id,
                    AcademicClass.config_id == config_id,
                    AcademicClass.id == class_id,
                )
            )
            is None
        ):
            raise NotFound("Academic class not found in this configuration.")
    elif lvl == "STREAM":
        if stream_id is None or class_id is not None or section_id is not None:
            raise InvalidInput("STREAM capacity plan requires stream_id only.")
        if (
            session.scalar(
                select(AcademicStream.id).where(
                    AcademicStream.organization_id == organization_id,
                    AcademicStream.school_id == school_id,
                    AcademicStream.config_id == config_id,
                    AcademicStream.id == stream_id,
                )
            )
            is None
        ):
            raise NotFound("Academic stream not found in this configuration.")
    else:
        if section_id is None or class_id is not None or stream_id is not None:
            raise InvalidInput("SECTION capacity plan requires section_id only.")
        if (
            session.scalar(
                select(AcademicSection.id).where(
                    AcademicSection.organization_id == organization_id,
                    AcademicSection.school_id == school_id,
                    AcademicSection.config_id == config_id,
                    AcademicSection.id == section_id,
                )
            )
            is None
        ):
            raise NotFound("Academic section not found in this configuration.")
    return lvl


def list_capacity_plans(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    academic_year_id: int | None = None,
    include_history: bool = False,
) -> list[AcademicCapacityPlan]:
    _enforce_school_ctx(ctx, school_id)
    _access = resolve(session, ctx)
    _access.require("academic.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)
    stmt = select(AcademicCapacityPlan).where(
        AcademicCapacityPlan.organization_id == organization_id,
        AcademicCapacityPlan.school_id == school_id,
    )
    if academic_year_id is not None:
        stmt = stmt.where(AcademicCapacityPlan.academic_year_id == academic_year_id)
    _hidden = _access.resource_denied_ids("academic.view", "ACADEMIC_YEAR", school_id)  # R2
    if _hidden:
        stmt = stmt.where(AcademicCapacityPlan.academic_year_id.not_in(_hidden))
    if not include_history:
        stmt = stmt.where(AcademicCapacityPlan.status.in_((DRAFT, PENDING_APPROVAL, APPROVED)))
    rows = list(session.scalars(stmt.order_by(AcademicCapacityPlan.id)).all())
    for row in rows:
        row.may_approve, row.may_reject = capacity_plan_capabilities(session, ctx, row)
    return rows


def capacity_plan_capabilities(
    session: Session, ctx: AuthContext, row: AcademicCapacityPlan
) -> tuple[bool, bool]:
    """(may_approve, may_reject) as ``approve_/reject_capacity_plan`` would judge them now.

    A hint for screens; both operations check everything again.
    """
    from app.approvals.service import delegated_authority

    if row.status not in (DRAFT, PENDING_APPROVAL):
        return False, False
    school = _require_school(session, row.organization_id, row.school_id, require_active=False)
    if school.status != ACTIVE:
        return False, False
    independent = resolve(session, ctx).independent_allows("academic_capacity.approve", row.school_id)
    req = None
    if row.approval_request_id is not None:
        req = session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.organization_id == row.organization_id,
                ApprovalRequest.school_id == row.school_id,
                ApprovalRequest.id == row.approval_request_id,
            )
        )
    delegated = (
        not independent and req is not None and delegated_authority(session, ctx, req) is not None
    )
    if not (independent or delegated):
        return False, False

    org = session.get(Organization, row.organization_id)
    today = local_date_for_timezone(school.timezone or (org.timezone if org is not None else "Asia/Kolkata"))
    rule, usable = None, True
    try:
        rule = _active_capacity_approval_rule(
            session, row.organization_id, row.school_id, today, planned_capacity=row.planned_capacity
        )
        if rule is not None:
            assert_rule_supported(rule)
    except Conflict:
        usable = False
    current = not delegated or (usable and (rule is None or req.policy_rule_id == rule.id))
    own = req is not None and req.requested_by_user_id == ctx.actor_user_id

    if not usable:
        may_approve = False
    elif rule is None and row.approval_request_id is None:
        may_approve = independent
    else:
        now = session.scalar(select(UTC_NOW))
        may_approve = (
            req is not None
            and current
            and not own
            and req.status == APPROVED
            and req.executed_at is None
            and (req.expires_at is None or req.expires_at > now)
            and req.target_id == row.id
            and isinstance(req.payload_json, dict)
            and req.payload_json.get("revision_number") == row.revision_number
        )
    may_reject = row.status == PENDING_APPROVAL and current and not own
    return may_approve, may_reject


def capacity_plan_decision(
    session: Session, ctx: AuthContext, req: ApprovalRequest
) -> dict[str, Any] | None:
    """What a reader of ``req`` needs to finalize or reject its plan without academic read access."""
    row = session.scalar(
        select(AcademicCapacityPlan).where(
            AcademicCapacityPlan.organization_id == req.organization_id,
            AcademicCapacityPlan.school_id == req.school_id,
            AcademicCapacityPlan.id == req.target_id,
            AcademicCapacityPlan.approval_request_id == req.id,
        )
    )
    if row is None:
        return None
    may_approve, may_reject = capacity_plan_capabilities(session, ctx, row)
    return {
        "id": row.id,
        "status": row.status,
        "row_version": row.row_version,
        "may_approve": may_approve,
        "may_reject": may_reject,
    }


def create_capacity_plan(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    academic_year_id: int,
    config_id: int,
    scope_level: str,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    campus_id: int | None = None,
    planned_capacity: int,
    effective_from: date | None = None,
    effective_to: date | None = None,
    remarks: str | None = None,
) -> AcademicCapacityPlan:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    if planned_capacity < 0:
        raise InvalidInput("planned_capacity must be a non-negative integer.")
    yr = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.id == academic_year_id,
        )
    )
    if yr is None:
        raise NotFound("Academic year not found in this School.")
    if yr.academic_config_id is not None and yr.academic_config_id != config_id:
        raise InvalidInput("config_id does not match the academic year's configured academic_config_id.")
    cfg = _require_config(session, organization_id, school_id, config_id)
    if cfg.status == ARCHIVED:
        raise Conflict("Cannot create capacity plans against an ARCHIVED academic configuration.")

    lvl = _validate_capacity_scope(
        session,
        organization_id,
        school_id,
        config_id,
        scope_level=scope_level,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
    )

    eff_from = effective_from if effective_from is not None else yr.starts_on
    eff_to = effective_to if effective_to is not None else yr.ends_on
    if eff_to is not None and eff_to < eff_from:
        raise InvalidInput("effective_to (inclusive) must not be before effective_from.")
    if eff_from < yr.starts_on or (eff_to is not None and eff_to > yr.ends_on):
        raise InvalidInput("Capacity plan effective dates must fall within the academic year.")

    if campus_id is not None:
        _validate_campus_for_school(session, organization_id, school_id, campus_id, eff_from, eff_to)

    scope_ref = section_id or stream_id or class_id or 0
    campus_ref = campus_id or 0
    pending_dup = session.scalar(
        select(AcademicCapacityPlan.id).where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.academic_year_id == academic_year_id,
            AcademicCapacityPlan.config_id == config_id,
            AcademicCapacityPlan.scope_level == lvl,
            AcademicCapacityPlan.scope_ref_id == scope_ref,
            AcademicCapacityPlan.campus_ref_id == campus_ref,
            AcademicCapacityPlan.pending_slot_marker == 1,
        )
    )
    if pending_dup is not None:
        raise Conflict("A draft or pending capacity plan already exists for this scope and academic year.")
    approved_dup = session.scalar(
        select(AcademicCapacityPlan.id).where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.academic_year_id == academic_year_id,
            AcademicCapacityPlan.config_id == config_id,
            AcademicCapacityPlan.scope_level == lvl,
            AcademicCapacityPlan.scope_ref_id == scope_ref,
            AcademicCapacityPlan.campus_ref_id == campus_ref,
            AcademicCapacityPlan.approved_slot_marker.is_not(None),
        )
    )
    if approved_dup is not None:
        raise Conflict("An approved capacity plan already exists for this scope and academic year; use revise.")

    row = AcademicCapacityPlan(
        organization_id=organization_id,
        school_id=school_id,
        academic_year_id=academic_year_id,
        config_id=config_id,
        scope_level=lvl,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
        campus_id=campus_id,
        revision_number=1,
        planned_capacity=planned_capacity,
        approved_capacity=None,
        effective_from=eff_from,
        effective_to=eff_to,
        remarks=remarks.strip() if remarks else None,
        status=DRAFT,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_capacity_plan.created",
        row,
        changes={"academic_year_id": academic_year_id, "scope_level": lvl, "planned_capacity": planned_capacity},
    )
    return row


def update_capacity_plan(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    plan_id: int,
    *,
    planned_capacity: int | None = None,
    effective_from: date | None = None,
    effective_to: date | None = None,
    remarks: str | None = None,
    expected_row_version: int,
) -> AcademicCapacityPlan:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(AcademicCapacityPlan)
        .where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.id == plan_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Capacity plan not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Capacity plan was modified concurrently.")
    if row.status != DRAFT:
        raise Conflict("Only DRAFT capacity plans can be edited; use revise for APPROVED plans.")

    yr = session.scalar(select(AcademicYear).where(AcademicYear.id == row.academic_year_id))
    assert yr is not None

    eff_from = effective_from if effective_from is not None else row.effective_from
    eff_to = effective_to if effective_to is not None else row.effective_to
    if eff_to is not None and eff_to < eff_from:
        raise InvalidInput("effective_to (inclusive) must not be before effective_from.")
    if row.supersedes_plan_id is not None:
        prev = session.get(AcademicCapacityPlan, row.supersedes_plan_id)
        if prev is not None and eff_from < prev.effective_from:
            raise InvalidInput("A replacement revision cannot start before the plan it replaces.")
    if eff_from < yr.starts_on or (eff_to is not None and eff_to > yr.ends_on):
        raise InvalidInput("Capacity plan effective dates must fall within the academic year.")
    if row.campus_id is not None:
        _validate_campus_for_school(session, organization_id, school_id, row.campus_id, eff_from, eff_to)

    if planned_capacity is not None:
        if planned_capacity < 0:
            raise InvalidInput("planned_capacity must be a non-negative integer.")
        row.planned_capacity = planned_capacity
    if remarks is not None:
        row.remarks = remarks.strip() or None
    row.effective_from = eff_from
    row.effective_to = eff_to
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_capacity_plan.updated",
        row,
        changes={"planned_capacity": row.planned_capacity},
    )
    return row


def submit_capacity_plan(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    plan_id: int,
    *,
    reason: str | None = None,
    expected_row_version: int,
) -> AcademicCapacityPlan:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    school = _require_school(session, organization_id, school_id, require_active=True)
    org = session.get(Organization, organization_id)
    today = local_date_for_timezone(school.timezone or (org.timezone if org is not None else "Asia/Kolkata"))

    row = session.scalar(
        select(AcademicCapacityPlan)
        .where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.id == plan_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Capacity plan not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Capacity plan was modified concurrently.")
    if row.status == PENDING_APPROVAL and row.approval_request_id is not None:
        # F-20: a lapsed request (derived expiry, no scheduler) must not strand the plan; the
        # expiry is recorded and a fresh request is raised.
        prior = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.school_id == school_id,
                ApprovalRequest.id == row.approval_request_id,
            )
            .with_for_update()
        )
        now = session.scalar(select(UTC_NOW))
        if prior is None or effective_status(prior, now) != EXPIRED:
            raise Conflict("Only DRAFT capacity plans (or ones whose approval request expired) can be submitted.")
        if prior.status == PENDING:
            prior.status = EXPIRED
            prior.row_version += 1
        row.approval_request_id = None
    elif row.status != DRAFT:
        raise Conflict("Only DRAFT capacity plans can be submitted.")

    resolution = _capacity_approval_resolution(
        session, organization_id, school_id, today, planned_capacity=row.planned_capacity
    )
    rule = resolution.rule
    if rule is not None:
        assert_rule_supported(rule)
        # The rule names who may raise the request; the plan's own manager check above is not enough.
        resolve(session, ctx).require(rule.create_permission, school_id)
        req = ApprovalRequest(
            organization_id=organization_id,
            scope_type=ScopeType.SCHOOL.value,
            school_id=school_id,
            request_type=rule.rule_code,
            target_kind="CAPACITY_PLAN",
            target_id=row.id,
            requested_action="APPROVE",
            payload_json=_capacity_request_payload(session, row),
            reason=(reason or f"Approve capacity plan #{row.id} (rev {row.revision_number})").strip()[:500],
            required_permission=rule.approve_permission,
            requested_by_user_id=ctx.actor_user_id,
            status=PENDING,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=rule.validity_hours),
            correlation_id=str(uuid.uuid4()),
            policy_rule_id=rule.id,
        )
        session.add(req)
        session.flush()
        row.approval_request_id = req.id
        tenant_event(
            session,
            ctx,
            "approval_request.created",
            req,
            changes={
                "request_type": req.request_type,
                "target_kind": "CAPACITY_PLAN",
                "requested_action": "APPROVE",
                "required_permission": rule.approve_permission,
                "scope_type": ScopeType.SCHOOL.value,
                "school_id": school_id,
                "policy_rule_id": rule.id,
                "policy_rule_tier": resolution.tier,
                "matched_threshold_json": rule.threshold_json,
                "evaluated_metrics": resolution.evaluated_metrics,
                "displaced_rule_ids": [r.id for r, _ in resolution.considered if r.id != rule.id],
                "capacity_plan_id": row.id,
                "revision_number": row.revision_number,
            },
        )

    row.status = PENDING_APPROVAL
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_capacity_plan.submitted",
        row,
        changes={"status": PENDING_APPROVAL, "approval_request_id": row.approval_request_id},
    )
    return row


def approve_capacity_plan(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    plan_id: int,
    *,
    expected_row_version: int,
) -> AcademicCapacityPlan:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    # F-18: check direct permission or a valid APPROVAL_AUTHORITY delegation under an active
    # delegation-enabled governing rule BEFORE looking up the plan (never widens operational access).
    school = _require_school(session, organization_id, school_id, require_active=True)
    org = session.get(Organization, organization_id)
    today = local_date_for_timezone(school.timezone or (org.timezone if org is not None else "Asia/Kolkata"))
    row = None
    delegation_id: int | None = None
    if not access.independent_allows("academic_capacity.approve", school_id):
        row = session.scalar(
            select(AcademicCapacityPlan)
            .where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.id == plan_id,
            )
            .with_for_update()
        )
        if row is not None and row.approval_request_id is not None:
            linked_req = session.get(ApprovalRequest, row.approval_request_id, populate_existing=True)
            if linked_req is not None and linked_req.policy_rule_id is not None:
                linked_rule = session.get(ApprovalPolicyRule, linked_req.policy_rule_id, populate_existing=True)
                if linked_rule is not None and linked_rule.status == "ACTIVE" and linked_rule.allow_delegation:
                    from app.authz.delegations import find_valid_approval_delegation

                    delegation_id = find_valid_approval_delegation(
                        session,
                        organization_id,
                        ctx.actor_user_id,
                        rule=linked_rule,
                        school_id=school_id,
                        requester_user_id=linked_req.requested_by_user_id,
                    )
        if delegation_id is None:
            access.independent_require("academic_capacity.approve", school_id)

    if row is None:
        row = session.scalar(
            select(AcademicCapacityPlan)
            .where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.id == plan_id,
            )
            .with_for_update()
        )
    if row is None:
        raise NotFound("Capacity plan not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Capacity plan was modified concurrently.")
    if row.status not in (DRAFT, PENDING_APPROVAL):
        raise Conflict("Only DRAFT or PENDING_APPROVAL capacity plans can be approved.")

    rule = _active_capacity_approval_rule(
        session, organization_id, school_id, today, planned_capacity=row.planned_capacity
    )
    if rule is not None:
        assert_rule_supported(rule)
    now = session.scalar(select(UTC_NOW))
    if rule is not None or row.approval_request_id is not None:
        if row.approval_request_id is None:
            raise Conflict("Active approval policy requires submitting the capacity plan for approval first.")
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.school_id == school_id,
                ApprovalRequest.id == row.approval_request_id,
            )
            .with_for_update()
        )
        if req is None:
            raise Conflict("Linked ApprovalRequest not found for this School.")
        if (
            req.target_kind != "CAPACITY_PLAN"
            or req.target_id != row.id
            or req.requested_action != "APPROVE"
            or not isinstance(req.payload_json, dict)
            or req.payload_json.get("revision_number") != row.revision_number
        ):
            raise Conflict("ApprovalRequest does not match this capacity plan revision.")
        if req.executed_at is not None:
            raise Conflict("Linked ApprovalRequest has already been executed.")
        if req.status != APPROVED:
            raise Conflict("Linked ApprovalRequest must be APPROVED before finalizing approval.")
        # F-17: an APPROVED request whose validity has lapsed can never be executed
        # (effective_status() only derives expiry for PENDING requests).
        if req.expires_at is not None and req.expires_at <= now:
            raise Conflict("Linked ApprovalRequest approval has expired and can no longer be executed.")
        if req.requested_by_user_id == ctx.actor_user_id:
            raise AccessDenied(
                "Requester cannot finalize their own policy-governed capacity plan approval.",
                reason="SELF_APPROVAL_FORBIDDEN",
            )
        if delegation_id is None:
            access.independent_require(req.required_permission, school_id)
        elif not rule_still_governs(session, req, lock=True):
            raise Conflict("Governing approval policy changed; delegated approval is no longer valid.")
        record_execution(session, ctx, req, now)
        row.approved_by_user_id = req.decided_by_user_id or ctx.actor_user_id
    else:
        row.approved_by_user_id = ctx.actor_user_id

    # F-19: an approved replacement takes effect on its own effective_from. Earlier APPROVED periods
    # in the same slot stay authoritative until the day before (inclusive end); periods starting on
    # or after the replacement are fully superseded. No two APPROVED periods ever overlap.
    prev_approved = list(
        session.scalars(
            select(AcademicCapacityPlan)
            .where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.academic_year_id == row.academic_year_id,
                AcademicCapacityPlan.config_id == row.config_id,
                AcademicCapacityPlan.scope_level == row.scope_level,
                AcademicCapacityPlan.scope_ref_id == row.scope_ref_id,
                AcademicCapacityPlan.campus_ref_id == row.campus_ref_id,
                AcademicCapacityPlan.approved_slot_marker.is_not(None),
                AcademicCapacityPlan.id != row.id,
            )
            .order_by(AcademicCapacityPlan.effective_from, AcademicCapacityPlan.id)
            .with_for_update()
        ).all()
    )
    _refuse_capacity_backdating(session, organization_id, school_id, row, prev_approved)
    for prev in prev_approved:
        if row.effective_to is not None and prev.effective_from > row.effective_to:
            continue
        if prev.effective_from >= row.effective_from:
            prev.status = SUPERSEDED
        elif prev.effective_to is None or prev.effective_to >= row.effective_from:
            prev.effective_to = row.effective_from - timedelta(days=1)
        else:
            continue
        prev.row_version += 1
    if prev_approved:
        session.flush()

    row.approved_capacity = row.planned_capacity
    row.approved_at = now
    row.status = APPROVED
    row.row_version += 1
    session.flush()
    approved_changes: dict[str, Any] = {
        "approved_capacity": row.approved_capacity,
        "revision_number": row.revision_number,
    }
    if delegation_id is not None:
        approved_changes["delegation_id"] = delegation_id
    tenant_event(
        session,
        ctx,
        "academic_capacity_plan.approved",
        row,
        changes=approved_changes,
    )
    return row


def reject_capacity_plan(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    plan_id: int,
    *,
    remarks: str | None = None,
    expected_row_version: int,
) -> AcademicCapacityPlan:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    _require_school(session, organization_id, school_id, require_active=True)
    row = None
    delegation_id: int | None = None
    if not access.independent_allows("academic_capacity.approve", school_id):
        row = session.scalar(
            select(AcademicCapacityPlan)
            .where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.id == plan_id,
            )
            .with_for_update()
        )
        if row is not None and row.approval_request_id is not None:
            linked_req = session.get(ApprovalRequest, row.approval_request_id, populate_existing=True)
            if linked_req is not None and linked_req.policy_rule_id is not None:
                linked_rule = session.get(ApprovalPolicyRule, linked_req.policy_rule_id, populate_existing=True)
                if linked_rule is not None and linked_rule.status == "ACTIVE" and linked_rule.allow_delegation:
                    from app.authz.delegations import find_valid_approval_delegation

                    delegation_id = find_valid_approval_delegation(
                        session,
                        organization_id,
                        ctx.actor_user_id,
                        rule=linked_rule,
                        school_id=school_id,
                        requester_user_id=linked_req.requested_by_user_id,
                    )
        if delegation_id is None:
            access.independent_require("academic_capacity.approve", school_id)

    if row is None:
        row = session.scalar(
            select(AcademicCapacityPlan)
            .where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.id == plan_id,
            )
            .with_for_update()
        )
    if row is None:
        raise NotFound("Capacity plan not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Capacity plan was modified concurrently.")
    if row.status != PENDING_APPROVAL:
        raise Conflict("Only PENDING_APPROVAL capacity plans can be rejected.")

    if row.approval_request_id is not None:
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.school_id == school_id,
                ApprovalRequest.id == row.approval_request_id,
            )
            .with_for_update()
        )
        if req is not None:
            if req.requested_by_user_id == ctx.actor_user_id:
                # Withdrawing one's own request is the approval-request cancel operation.
                raise AccessDenied(
                    "Requester cannot approve or reject their own request.",
                    reason="SELF_APPROVAL_FORBIDDEN",
                )
            if delegation_id is not None and not rule_still_governs(session, req, lock=True):
                raise Conflict(
                    "Governing approval policy changed; delegated rejection is no longer valid."
                )
            close_linked_request(
                session,
                ctx,
                req,
                rejected=True,
                remarks=remarks,
                delegation_id=delegation_id,
            )

    row.status = REJECTED
    if remarks is not None:
        row.remarks = remarks.strip() or row.remarks
    row.row_version += 1
    session.flush()
    rejected_changes: dict[str, Any] = {"status": REJECTED}
    if delegation_id is not None:
        rejected_changes["delegation_id"] = delegation_id
    tenant_event(session, ctx, "academic_capacity_plan.rejected", row, changes=rejected_changes)
    return row


def revise_capacity_plan(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    plan_id: int,
    *,
    planned_capacity: int,
    remarks: str | None = None,
    effective_from: date | None = None,
    expected_row_version: int,
) -> AcademicCapacityPlan:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)
    if planned_capacity < 0:
        raise InvalidInput("planned_capacity must be a non-negative integer.")

    old = session.scalar(
        select(AcademicCapacityPlan)
        .where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.id == plan_id,
        )
        .with_for_update()
    )
    if old is None:
        raise NotFound("Capacity plan not found.")
    if old.row_version != expected_row_version:
        raise Conflict("Capacity plan was modified concurrently.")
    if old.status != APPROVED:
        raise Conflict("Only APPROVED capacity plans can be revised.")
    later = session.scalar(
        select(AcademicCapacityPlan.id).where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.academic_year_id == old.academic_year_id,
            AcademicCapacityPlan.config_id == old.config_id,
            AcademicCapacityPlan.scope_level == old.scope_level,
            AcademicCapacityPlan.scope_ref_id == old.scope_ref_id,
            AcademicCapacityPlan.campus_ref_id == old.campus_ref_id,
            AcademicCapacityPlan.approved_slot_marker.is_not(None),
            AcademicCapacityPlan.effective_from > old.effective_from,
        )
    )
    if later is not None:
        raise Conflict("A later approved period exists for this scope; revise the latest approved plan.")
    yr = session.scalar(select(AcademicYear).where(AcademicYear.id == old.academic_year_id))
    assert yr is not None
    # F-19: a revision never rewrites days the current plan has already governed.
    today = _school_today(session, organization_id, school_id)
    earliest = max(old.effective_from, today)
    old_end = old.effective_to if old.effective_to is not None else yr.ends_on
    if earliest > old_end:
        raise Conflict("The approved plan's period has ended; it is history and cannot be revised.")
    new_from = effective_from if effective_from is not None else earliest
    if new_from < earliest or new_from > old_end:
        raise InvalidInput(
            "Replacement effective_from must be today or later and within the approved plan's period."
        )

    pending_dup = session.scalar(
        select(AcademicCapacityPlan.id).where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.academic_year_id == old.academic_year_id,
            AcademicCapacityPlan.config_id == old.config_id,
            AcademicCapacityPlan.scope_level == old.scope_level,
            AcademicCapacityPlan.scope_ref_id == old.scope_ref_id,
            AcademicCapacityPlan.campus_ref_id == old.campus_ref_id,
            AcademicCapacityPlan.pending_slot_marker == 1,
        )
    )
    if pending_dup is not None:
        raise Conflict("A pending replacement revision already exists for this approved capacity plan.")

    # Keep `old` APPROVED & authoritative until the replacement revision is approved!
    new_row = AcademicCapacityPlan(
        organization_id=organization_id,
        school_id=school_id,
        academic_year_id=old.academic_year_id,
        config_id=old.config_id,
        scope_level=old.scope_level,
        class_id=old.class_id,
        stream_id=old.stream_id,
        section_id=old.section_id,
        campus_id=old.campus_id,
        revision_number=old.revision_number + 1,
        supersedes_plan_id=old.id,
        planned_capacity=planned_capacity,
        approved_capacity=None,
        effective_from=new_from,
        effective_to=old.effective_to,
        remarks=remarks.strip() if remarks else old.remarks,
        status=DRAFT,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(new_row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_capacity_plan.revised",
        new_row,
        changes={"supersedes_plan_id": old.id, "revision_number": new_row.revision_number, "planned_capacity": planned_capacity},
    )
    return new_row


def retire_capacity_plan(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    plan_id: int,
    *,
    expected_row_version: int,
) -> AcademicCapacityPlan:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    # F-18: every retirement needs academic.manage before the plan is disclosed; retiring an
    # APPROVED plan additionally needs the protected academic_capacity.approve permission.
    access.require("academic.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    row = session.scalar(
        select(AcademicCapacityPlan)
        .where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.id == plan_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Capacity plan not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Capacity plan was modified concurrently.")
    if row.status in (SUPERSEDED, RETIRED):
        raise Conflict("Capacity plan is already retired or superseded.")
    if row.status == APPROVED:
        access.independent_require("academic_capacity.approve", school_id)

    if row.approval_request_id is not None:
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == organization_id,
                ApprovalRequest.school_id == school_id,
                ApprovalRequest.id == row.approval_request_id,
            )
            .with_for_update()
        )
        if req is not None:
            close_linked_request(session, ctx, req, rejected=False, remarks="Capacity plan retired.")

    if row.status == APPROVED:
        # F-19: the days already governed stay resolvable. A plan that never took effect keeps no
        # authoritative figure (approved_capacity is what historical resolution reads).
        today = _school_today(session, organization_id, school_id)
        if row.effective_from >= today:
            row.approved_capacity = None
        else:
            last_day = today - timedelta(days=1)
            if row.effective_to is None or row.effective_to > last_day:
                row.effective_to = last_day

    row.status = RETIRED
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "academic_capacity_plan.retired", row, changes={"status": RETIRED})
    return row


def sync_capacity_plan_with_request(session: Session, ctx: AuthContext, req: ApprovalRequest) -> None:
    """F-20: keep a capacity plan coherent when its generic approval request is decided elsewhere.

    REJECTED -> plan REJECTED; CANCELLED or EXPIRED -> plan back to DRAFT (resubmittable), the link
    cleared. An already APPROVED plan is never changed. Called inside the caller's transaction.
    """
    if req.target_kind != "CAPACITY_PLAN" or req.target_id is None:
        return
    row = session.scalar(
        select(AcademicCapacityPlan)
        .where(
            AcademicCapacityPlan.organization_id == req.organization_id,
            AcademicCapacityPlan.id == req.target_id,
            AcademicCapacityPlan.approval_request_id == req.id,
        )
        .with_for_update()
    )
    if row is None or row.status != PENDING_APPROVAL:
        return
    if req.status == REQ_REJECTED:
        row.status = REJECTED
    elif req.status in (CANCELLED, EXPIRED):
        row.status = DRAFT
        row.approval_request_id = None
    else:
        return
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "academic_capacity_plan.request_synchronized",
        row,
        changes={"status": row.status, "approval_request_id": req.id, "request_status": req.status},
    )


def _school_today(session: Session, organization_id: int, school_id: int) -> date:
    school = _require_school(session, organization_id, school_id)
    org = session.get(Organization, organization_id)
    return local_date_for_timezone(school.timezone or (org.timezone if org is not None else "Asia/Kolkata"))


def _refuse_capacity_backdating(
    session: Session,
    organization_id: int,
    school_id: int,
    row: AcademicCapacityPlan,
    approved_peers: list[AcademicCapacityPlan],
) -> None:
    """F-19: approval may not change the figure of days another approved plan already governed."""
    today = _school_today(session, organization_id, school_id)
    if row.effective_from >= today:
        return
    retired = session.scalars(
        select(AcademicCapacityPlan).where(
            AcademicCapacityPlan.organization_id == organization_id,
            AcademicCapacityPlan.school_id == school_id,
            AcademicCapacityPlan.academic_year_id == row.academic_year_id,
            AcademicCapacityPlan.config_id == row.config_id,
            AcademicCapacityPlan.scope_level == row.scope_level,
            AcademicCapacityPlan.scope_ref_id == row.scope_ref_id,
            AcademicCapacityPlan.campus_ref_id == row.campus_ref_id,
            AcademicCapacityPlan.status == RETIRED,
            AcademicCapacityPlan.approved_capacity.is_not(None),
        )
    ).all()
    last_past = today - timedelta(days=1)
    if row.effective_to is not None and row.effective_to < last_past:
        last_past = row.effective_to
    for peer in [*approved_peers, *retired]:
        peer_end = peer.effective_to if peer.effective_to is not None else date.max
        if peer.effective_from <= last_past and peer_end >= row.effective_from:
            raise Conflict(
                "This plan would replace capacity already in effect on past days; "
                "revise the approved plan from today instead."
            )


def resolve_academic_capacity(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    academic_year_id: int,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    campus_id: int | None = None,
    as_of_date: date | None = None,
) -> dict[str, Any]:
    """Deterministic read-only, as-of capacity resolution & advisory inspection (SCH-026).

    APPROVED plans apply on the dates of their (inclusive) period only. ``as_of_date`` defaults to
    the School's local today clamped into the academic year. A broader approved figure is reported
    as an aggregate constraint, never as capacity independently available to the narrower scope
    (F-19); final Admissions enforcement remains a Product Owner decision (P-3).
    """
    _enforce_school_ctx(ctx, school_id)
    _access = resolve(session, ctx)
    _access.require("academic.view", school_id)
    _access.require_resource("academic.view", school_id, "ACADEMIC_YEAR", academic_year_id)  # R2
    school_row = _require_school(session, organization_id, school_id, require_active=False)

    yr = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.id == academic_year_id,
        )
    )
    if yr is None:
        raise NotFound("Academic year not found in this School.")
    if as_of_date is None:
        org_row = session.get(Organization, organization_id)
        local_today = local_date_for_timezone(
            school_row.timezone or (org_row.timezone if org_row is not None else "Asia/Kolkata")
        )
        as_of = min(max(local_today, yr.starts_on), yr.ends_on)
    else:
        if as_of_date < yr.starts_on or as_of_date > yr.ends_on:
            raise InvalidInput("as_of_date must fall within the academic year.")
        as_of = as_of_date

    def _applies(p: AcademicCapacityPlan) -> bool:
        if p.status == RETIRED:
            if p.approved_capacity is None:
                return False
        elif p.status != APPROVED:
            return True
        end = p.effective_to if p.effective_to is not None else yr.ends_on
        return p.effective_from <= as_of <= end

    sec_row: AcademicSection | None = None
    if section_id is not None:
        sec_row = session.scalar(
            select(AcademicSection).where(
                AcademicSection.organization_id == organization_id,
                AcademicSection.school_id == school_id,
                AcademicSection.id == section_id,
            )
        )
        if sec_row is None:
            raise NotFound("Academic section not found.")
        if class_id is not None and class_id != sec_row.class_id:
            raise InvalidInput("section_id does not belong to the specified class_id.")
        if stream_id is not None and stream_id != sec_row.stream_id:
            raise InvalidInput("section_id does not belong to the specified stream_id.")
        class_id = class_id or sec_row.class_id
        stream_id = stream_id or sec_row.stream_id

    plans = list(
        session.scalars(
            select(AcademicCapacityPlan).where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.academic_year_id == academic_year_id,
                AcademicCapacityPlan.status.in_((DRAFT, PENDING_APPROVAL, APPROVED, RETIRED)),
            )
            .order_by(AcademicCapacityPlan.id)
        ).all()
    )
    plans = [p for p in plans if _applies(p)]

    def _find_plan(status_filter: tuple[str, ...]) -> AcademicCapacityPlan | None:
        targets: list[tuple[str, int]] = []
        if section_id is not None:
            targets.append(("SECTION", section_id))
        if stream_id is not None:
            targets.append(("STREAM", stream_id))
        if class_id is not None:
            targets.append(("CLASS", class_id))
        targets.append(("SCHOOL", 0))
        campus_order = [campus_id, None] if campus_id is not None else [None]
        for lvl, ref_id in targets:
            for cid in campus_order:
                for p in plans:
                    if p.scope_level == lvl and (p.scope_ref_id or 0) == ref_id and p.campus_id == cid and p.status in status_filter:
                        return p
        return None

    # A retired plan remains the authority for the days of its (end-dated) period.
    authoritative = (APPROVED, RETIRED)
    approved_plan = _find_plan(authoritative)
    draft_plan = _find_plan((DRAFT, PENDING_APPROVAL))

    resolved_cap: int | None = None
    source_kind = "UNCONFIGURED"
    resolved_scope: str | None = None
    approval_status: str | None = None
    is_authoritative = False
    is_inherited = False
    plan_id: int | None = None

    requested_scope = (
        "SECTION"
        if section_id is not None
        else ("STREAM" if stream_id is not None else ("CLASS" if class_id is not None else "SCHOOL"))
    )

    inherited_aggregate: int | None = None
    if approved_plan is not None and approved_plan.scope_level != requested_scope:
        # The broader figure constrains the narrower scope in aggregate; it is not seats available
        # to each narrower unit. Present it only as an aggregate constraint (F-19).
        inherited_aggregate = approved_plan.approved_capacity
        source_kind = "INHERITED_AGGREGATE_CONSTRAINT"
        resolved_scope = approved_plan.scope_level
        approval_status = approved_plan.status
        is_authoritative = True
        is_inherited = True
        plan_id = approved_plan.id
    elif approved_plan is not None:
        resolved_cap = approved_plan.approved_capacity
        source_kind = "APPROVED_CAPACITY_PLAN"
        resolved_scope = approved_plan.scope_level
        approval_status = approved_plan.status
        is_authoritative = True
        is_inherited = False
        plan_id = approved_plan.id
    elif draft_plan is not None:
        resolved_cap = draft_plan.planned_capacity
        source_kind = "DRAFT_CAPACITY_PLAN"
        resolved_scope = draft_plan.scope_level
        approval_status = draft_plan.status
        is_authoritative = False
        is_inherited = draft_plan.scope_level != requested_scope
        plan_id = draft_plan.id
    elif sec_row is not None and sec_row.capacity is not None:
        resolved_cap = sec_row.capacity
        source_kind = "STRUCTURAL_SECTION_CAPACITY"
        resolved_scope = "SECTION"
        is_authoritative = False
    else:
        from app.policies.service import _resolve_local_today, _resolve_setting_for_date

        # F-09: the default is resolved for the as-of date inside this academic year (respecting
        # Trust allow_school_override), not blindly from today's value.
        cap_setting = _resolve_setting_for_date(
            session,
            organization_id,
            school_id,
            "default_section_capacity",
            as_of,
        )
        raw_val = cap_setting.get("value")
        if isinstance(raw_val, int) and not isinstance(raw_val, bool) and cap_setting.get("source") != "SYSTEM_DEFAULT":
            resolved_cap = raw_val
            source_kind = "SCHOOL_DEFAULT_SETTING"
            resolved_scope = "TENANT" if cap_setting.get("source") in ("TRUST_MANDATORY", "TRUST_DEFAULT") else "SCHOOL"
            is_authoritative = False
            is_inherited = requested_scope != "SCHOOL"

    # F-19: a plan of another Campus never constrains this one. A School-wide plan applies to every
    # Campus; a Campus plan only to its own.
    campus_order: list[int | None] = [campus_id, None] if campus_id is not None else [None]

    def _approved_at(level: str, ref_id: int, cid: int | None) -> AcademicCapacityPlan | None:
        return next(
            (
                p
                for p in plans
                if p.scope_level == level
                and (p.scope_ref_id or 0) == ref_id
                and p.campus_id == cid
                and p.status in authoritative
            ),
            None,
        )

    scope_refs = {"SECTION": section_id, "STREAM": stream_id, "CLASS": class_id, "SCHOOL": 0}
    levels = ["SECTION", "STREAM", "CLASS", "SCHOOL"]
    broader_approved_constraints: list[dict[str, Any]] = []
    for level in levels[levels.index(requested_scope):]:
        ref_id = scope_refs[level]
        if ref_id is None:
            continue
        for cid in campus_order:
            # At the requested level only the School-wide figure can constrain a Campus figure.
            if level == requested_scope and cid is not None:
                continue
            b_plan = _approved_at(level, ref_id, cid)
            if b_plan is None or (b_plan.id == plan_id and not is_inherited):
                continue
            broader_approved_constraints.append(
                {
                    "plan_id": b_plan.id,
                    "scope_level": b_plan.scope_level,
                    "campus_id": b_plan.campus_id,
                    "approved_capacity": b_plan.approved_capacity,
                }
            )
    broader_approved_constraint = broader_approved_constraints[0] if broader_approved_constraints else None

    # Aggregate vs detailed advisory (prevent silent double-counting)
    aggregate_advisory: dict[str, Any] | None = None
    if class_id is not None:
        cls_plan = next(
            (p for cid in campus_order if (p := _approved_at("CLASS", class_id, cid)) is not None), None
        )
        sec_ids = list(
            session.scalars(
                select(AcademicSection.id)
                .where(
                    AcademicSection.organization_id == organization_id,
                    AcademicSection.school_id == school_id,
                    AcademicSection.class_id == class_id,
                )
                .order_by(AcademicSection.id)
            ).all()
        )
        sec_approved: list[AcademicCapacityPlan] = []
        for sid in sec_ids:
            chosen = next(
                (p for cid in campus_order if (p := _approved_at("SECTION", sid, cid)) is not None), None
            )
            if chosen is not None:
                sec_approved.append(chosen)
            elif campus_id is None:
                # No School-wide figure for the section: its Campus figures are its detail.
                sec_approved.extend(
                    p for p in plans
                    if p.scope_level == "SECTION" and p.section_id == sid and p.status in authoritative
                )
        if cls_plan is not None or sec_approved:
            sec_sum = sum(p.approved_capacity or 0 for p in sec_approved)
            aggregate_advisory = {
                "class_approved_capacity": cls_plan.approved_capacity if cls_plan else None,
                "section_approved_sum": sec_sum,
                "section_plan_count": len(sec_approved),
                "over_allocated": bool(cls_plan and sec_approved and sec_sum > (cls_plan.approved_capacity or 0)),
            }

    # Physical facility advisory
    physical_advisory: dict[str, Any] | None = None
    if yr.academic_config_id is not None and (section_id is not None or stream_id is not None or class_id is not None):
        fac_assocs = list(
            session.scalars(
                select(AcademicFacilityAssociation).where(
                    AcademicFacilityAssociation.organization_id == organization_id,
                    AcademicFacilityAssociation.school_id == school_id,
                    AcademicFacilityAssociation.config_id == yr.academic_config_id,
                    AcademicFacilityAssociation.status == ACTIVE,
                    AcademicFacilityAssociation.effective_from <= as_of,
                    or_(
                        AcademicFacilityAssociation.effective_to.is_(None),
                        AcademicFacilityAssociation.effective_to > as_of,
                    ),
                    *((AcademicFacilityAssociation.campus_id == campus_id,) if campus_id is not None else ()),
                    or_(
                        AcademicFacilityAssociation.section_id == section_id if section_id is not None else False,
                        AcademicFacilityAssociation.stream_id == stream_id if stream_id is not None else False,
                        AcademicFacilityAssociation.class_id == class_id if class_id is not None else False,
                    ),
                )
            ).all()
        )
        if fac_assocs:
            caps = [a.facility_capacity_snapshot for a in fac_assocs if a.facility_capacity_snapshot is not None]
            min_cap = min(caps) if caps else None
            physical_advisory = {
                "associated_facility_count": len(fac_assocs),
                "min_physical_capacity": min_cap,
                "has_unbounded_facility": any(a.facility_capacity_snapshot is None for a in fac_assocs),
                "exceeds_min_physical_capacity": bool(
                    resolved_cap is not None and min_cap is not None and resolved_cap > min_cap
                ),
            }

    return {
        "academic_year_id": academic_year_id,
        "as_of_date": as_of,
        "inherited_aggregate_capacity": inherited_aggregate,
        "resolved_capacity": resolved_cap,
        "source_kind": source_kind,
        "resolved_scope": resolved_scope,
        "approval_status": approval_status,
        "is_authoritative": is_authoritative,
        "is_inherited": is_inherited,
        "plan_id": plan_id,
        "broader_approved_constraint": broader_approved_constraint,
        "broader_approved_constraints": broader_approved_constraints,
        "aggregate_advisory": aggregate_advisory,
        "physical_advisory": physical_advisory,
    }
