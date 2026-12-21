"""Services for SCH-025: Campus Buildings, Floors, and Facilities Management."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics.planning_models import AcademicFacilityAssociation
from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.facilities.models import CampusBuilding, CampusFacility, CampusFloor, FACILITY_STATUSES
from app.organizations.models import ACTIVE, Campus, Organization, School, SchoolCampusAssignment
from app.organizations.service import _is_campus_administrator
from app.organizations.timezones import local_date_for_timezone

RETIRED = "RETIRED"
_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,39}$")
_TYPE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,39}$")


def _clean_code(value: str, label: str) -> str:
    cleaned = value.strip().upper()
    if not _CODE_RE.fullmatch(cleaned):
        raise InvalidInput(f"{label} must be 1-40 uppercase alphanumeric, '_' or '-' characters.")
    return cleaned


def _clean_type(value: str) -> str:
    cleaned = value.strip().upper()
    if not _TYPE_RE.fullmatch(cleaned):
        raise InvalidInput("facility_type must be 2-40 uppercase letters, digits, or '_'.")
    return cleaned


def _clean_name(value: str, label: str, max_len: int = 160) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        raise InvalidInput(f"{label} must be 1-{max_len} characters.")
    return cleaned


def _active_campus_schools(session: Session, org: Organization, campus_id: int) -> set[int]:
    rows = session.execute(
        select(
            SchoolCampusAssignment.school_id,
            SchoolCampusAssignment.starts_on,
            SchoolCampusAssignment.ends_on,
            School.timezone,
            School.status,
        )
        .join(
            School,
            (School.organization_id == SchoolCampusAssignment.organization_id)
            & (School.id == SchoolCampusAssignment.school_id),
        )
        .where(
            SchoolCampusAssignment.organization_id == org.id,
            SchoolCampusAssignment.campus_id == campus_id,
            SchoolCampusAssignment.status == ACTIVE,
        )
    ).all()
    out: set[int] = set()
    for sid, starts_on, ends_on, sch_tz, _st in rows:
        today = local_date_for_timezone(sch_tz or org.timezone)
        if starts_on <= today and (ends_on is None or ends_on > today):
            out.add(sid)
    return out


def _require_campus_read(session: Session, ctx: AuthContext, organization_id: int, campus_id: int) -> Campus:
    """Current operational read authority for a Campus's facilities (F-21).

    Organization-wide ``campus.view`` (Trust administration) may read any Campus of the
    organization, including an inactive one, as administrative/historical retrieval.
    Anyone else needs a currently applicable School-Campus assignment: ACTIVE status,
    ``starts_on <= today < ends_on`` (exclusive end) in the School's timezone. Future,
    ended and cancelled assignments and inactive Campuses grant no operational access.
    """
    org = session.get(Organization, organization_id)
    if org is None:
        raise NotFound("Organization not found.")
    campus = session.scalar(
        select(Campus).where(Campus.organization_id == organization_id, Campus.id == campus_id)
    )
    if campus is None:
        raise NotFound("Campus not found.")
    access = resolve(session, ctx)
    if ctx.scope is ScopeType.TENANT and access.allows("campus.view"):
        # R2: Campus-keyed route has no School context; any School-keyed CAMPUS DENY fails closed.
        if access.resource_denied_anywhere("campus.view", "CAMPUS", campus_id):
            raise AccessDenied("Not permitted: campus.view on this Campus.")
        return campus
    if campus.status != ACTIVE:
        raise Conflict("Campus is not active; its facilities are not operationally available.")
    current = _active_campus_schools(session, org, campus_id)
    if ctx.scope is ScopeType.SCHOOL:
        ws_school_id = next(iter(ctx.school_ids))
        if ws_school_id not in current:
            raise AccessDenied("Campus is not currently assigned to the active School workspace.")
        access.require_resource("campus.view", ws_school_id, "CAMPUS", campus_id)
        return campus
    if any(access.allows_resource("campus.view", sid, "CAMPUS", campus_id) for sid in current):
        return campus
    raise AccessDenied("Not permitted: campus.view on a School currently using this Campus.")


def _require_campus_manage(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    *,
    for_update: bool = False,
) -> Campus:
    # F-49: the organization's shared lock comes before the first read, so a concurrent
    # revocation (which takes it exclusively) waits for this change or is seen by it.
    org = lock_organization(session, organization_id, exclusive=False)
    if org is None:
        raise NotFound("Organization not found.")
    if org.status != ACTIVE:
        raise Conflict("Organization is not active.")
    stmt = select(Campus).where(Campus.organization_id == organization_id, Campus.id == campus_id)
    if for_update:
        stmt = stmt.with_for_update()
    campus = session.scalar(stmt)
    if campus is None:
        raise NotFound("Campus not found.")
    if campus.status != ACTIVE:
        raise Conflict("Inactive or retired Campus cannot be modified.")

    access = resolve(session, ctx)
    active_schools = _active_campus_schools(session, org, campus_id)

    if ctx.scope is ScopeType.SCHOOL:
        ws_school_id = next(iter(ctx.school_ids))
        if ws_school_id not in active_schools:
            raise AccessDenied("Campus is not actively assigned to the selected School workspace.")
        sch = session.get(School, ws_school_id)
        if sch is None or sch.status != ACTIVE:
            raise Conflict("Inactive School cannot mutate Campus facilities.")
        if len(active_schools) > 1:
            if not (
                access.allows("campus.manage_shared")
                or (
                    _is_campus_administrator(session, organization_id, campus_id, ctx.actor_user_id)
                    and access.allows_resource("campus.manage", ws_school_id, "CAMPUS", campus_id)
                )
            ):
                raise AccessDenied("Shared Campus facility management requires CampusAdministrator delegation or campus.manage_shared.")
        else:
            access.require_resource("campus.manage", ws_school_id, "CAMPUS", campus_id)
        return campus

    if access.allows("campus.manage"):
        if access.resource_denied_anywhere("campus.manage", "CAMPUS", campus_id):
            raise AccessDenied("Not permitted: campus.manage on this Campus.")
        return campus
    if len(active_schools) > 1:
        if access.allows("campus.manage_shared") or (
            _is_campus_administrator(session, organization_id, campus_id, ctx.actor_user_id)
            and any(access.allows_resource("campus.manage", sid, "CAMPUS", campus_id) for sid in active_schools)
        ):
            return campus
        raise AccessDenied("Not permitted: campus.manage_shared or CampusAdministrator delegation.")
    if len(active_schools) == 1:
        sid = next(iter(active_schools))
        sch = session.get(School, sid)
        if sch is None or sch.status != ACTIVE:
            raise Conflict("Inactive School cannot mutate Campus facilities.")
        access.require_resource("campus.manage", sid, "CAMPUS", campus_id)
        return campus
    access.require("campus.manage")
    return campus


# ── Buildings ───────────────────────────────────────────────────────────────────────────────


def list_buildings(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    *,
    include_inactive: bool = False,
) -> list[CampusBuilding]:
    _require_campus_read(session, ctx, organization_id, campus_id)
    stmt = select(CampusBuilding).where(
        CampusBuilding.organization_id == organization_id,
        CampusBuilding.campus_id == campus_id,
    )
    if not include_inactive:
        stmt = stmt.where(CampusBuilding.status == ACTIVE)
    return list(session.scalars(stmt.order_by(CampusBuilding.building_code, CampusBuilding.id)).all())


def create_building(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    *,
    building_code: str,
    name: str,
    description: str | None = None,
) -> CampusBuilding:
    campus = _require_campus_manage(session, ctx, organization_id, campus_id, for_update=True)
    if campus.status != ACTIVE:
        raise Conflict("Cannot add buildings to an inactive Campus.")
    code = _clean_code(building_code, "building_code")
    clean_name = _clean_name(name, "name")
    dup = session.scalar(
        select(CampusBuilding.id).where(
            CampusBuilding.organization_id == organization_id,
            CampusBuilding.campus_id == campus_id,
            CampusBuilding.building_code == code,
        )
    )
    if dup is not None:
        raise Conflict("building_code already exists on this Campus.")

    row = CampusBuilding(
        organization_id=organization_id,
        campus_id=campus_id,
        building_code=code,
        name=clean_name,
        description=description.strip() if description else None,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(session, ctx, "campus_building.created", row, changes={"campus_id": campus_id, "building_code": code})
    return row


def update_building(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    building_id: int,
    *,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    expected_row_version: int,
) -> CampusBuilding:
    _require_campus_manage(session, ctx, organization_id, campus_id, for_update=True)
    row = session.scalar(
        select(CampusBuilding)
        .where(
            CampusBuilding.organization_id == organization_id,
            CampusBuilding.campus_id == campus_id,
            CampusBuilding.id == building_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Campus building not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Campus building was modified concurrently.")
    if row.status == RETIRED:
        raise Conflict("Retired buildings cannot be reactivated or edited.")

    changes: dict[str, object] = {}
    if name is not None:
        row.name = _clean_name(name, "name")
        changes["name"] = row.name
    if description is not None:
        row.description = description.strip() or None
        changes["description"] = row.description
    if status is not None:
        clean_st = status.strip().upper()
        if clean_st not in FACILITY_STATUSES:
            raise InvalidInput("Invalid building status.")
        if clean_st in ("INACTIVE", RETIRED) and row.status != clean_st:
            active_floor = session.scalar(
                select(CampusFloor.id).where(
                    CampusFloor.organization_id == organization_id,
                    CampusFloor.campus_id == campus_id,
                    CampusFloor.building_id == building_id,
                    CampusFloor.status == ACTIVE,
                )
                .with_for_update(read=True)
            )
            if active_floor is not None:
                raise Conflict("Cannot deactivate or retire a building with active floors.")
            active_fac = session.scalar(
                select(CampusFacility.id).where(
                    CampusFacility.organization_id == organization_id,
                    CampusFacility.campus_id == campus_id,
                    CampusFacility.building_id == building_id,
                    CampusFacility.status == ACTIVE,
                )
                .with_for_update(read=True)
            )
            if active_fac is not None:
                raise Conflict("Cannot deactivate or retire a building with active facilities.")
        row.status = clean_st
        changes["status"] = clean_st

    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "campus_building.updated", row, changes=changes)
    return row


# ── Floors ──────────────────────────────────────────────────────────────────────────────────


def list_floors(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    building_id: int,
    *,
    include_inactive: bool = False,
) -> list[CampusFloor]:
    _require_campus_read(session, ctx, organization_id, campus_id)
    stmt = select(CampusFloor).where(
        CampusFloor.organization_id == organization_id,
        CampusFloor.campus_id == campus_id,
        CampusFloor.building_id == building_id,
    )
    if not include_inactive:
        stmt = stmt.where(CampusFloor.status == ACTIVE)
    return list(session.scalars(stmt.order_by(CampusFloor.display_order, CampusFloor.id)).all())


def create_floor(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    building_id: int,
    *,
    floor_code: str,
    label: str,
    display_order: int = 0,
) -> CampusFloor:
    _require_campus_manage(session, ctx, organization_id, campus_id, for_update=True)
    bld = session.scalar(
        select(CampusBuilding).where(
            CampusBuilding.organization_id == organization_id,
            CampusBuilding.campus_id == campus_id,
            CampusBuilding.id == building_id,
        )
    )
    if bld is None:
        raise NotFound("Campus building not found.")
    if bld.status != ACTIVE:
        raise Conflict("Cannot add floors to an inactive or retired building.")
    code = _clean_code(floor_code, "floor_code")
    clean_label = _clean_name(label, "label", 120)
    dup = session.scalar(
        select(CampusFloor.id).where(
            CampusFloor.organization_id == organization_id,
            CampusFloor.campus_id == campus_id,
            CampusFloor.building_id == building_id,
            CampusFloor.floor_code == code,
        )
    )
    if dup is not None:
        raise Conflict("floor_code already exists in this building.")

    row = CampusFloor(
        organization_id=organization_id,
        campus_id=campus_id,
        building_id=building_id,
        floor_code=code,
        label=clean_label,
        display_order=display_order,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(session, ctx, "campus_floor.created", row, changes={"building_id": building_id, "floor_code": code})
    return row


def update_floor(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    building_id: int,
    floor_id: int,
    *,
    label: str | None = None,
    display_order: int | None = None,
    status: str | None = None,
    expected_row_version: int,
) -> CampusFloor:
    _require_campus_manage(session, ctx, organization_id, campus_id, for_update=True)
    row = session.scalar(
        select(CampusFloor)
        .where(
            CampusFloor.organization_id == organization_id,
            CampusFloor.campus_id == campus_id,
            CampusFloor.building_id == building_id,
            CampusFloor.id == floor_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Campus floor not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Campus floor was modified concurrently.")
    if row.status == RETIRED:
        raise Conflict("Retired floors cannot be reactivated or edited.")

    changes: dict[str, object] = {}
    if label is not None:
        row.label = _clean_name(label, "label", 120)
        changes["label"] = row.label
    if display_order is not None:
        row.display_order = display_order
        changes["display_order"] = display_order
    if status is not None:
        clean_st = status.strip().upper()
        if clean_st not in FACILITY_STATUSES:
            raise InvalidInput("Invalid floor status.")
        if clean_st in ("INACTIVE", RETIRED) and row.status != clean_st:
            active_fac = session.scalar(
                select(CampusFacility.id).where(
                    CampusFacility.organization_id == organization_id,
                    CampusFacility.campus_id == campus_id,
                    CampusFacility.floor_id == floor_id,
                    CampusFacility.status == ACTIVE,
                )
                .with_for_update(read=True)
            )
            if active_fac is not None:
                raise Conflict("Cannot deactivate or retire a floor with active facilities.")
        elif clean_st == ACTIVE:
            bld = session.scalar(
                select(CampusBuilding).where(
                    CampusBuilding.organization_id == organization_id,
                    CampusBuilding.campus_id == campus_id,
                    CampusBuilding.id == building_id,
                )
            )
            if bld is None or bld.status != ACTIVE:
                raise Conflict("Cannot reactivate a floor whose parent building is inactive or retired.")
        row.status = clean_st
        changes["status"] = clean_st

    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "campus_floor.updated", row, changes=changes)
    return row


# ── Facilities / Rooms ──────────────────────────────────────────────────────────────────────


def list_facilities(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    *,
    facility_type: str | None = None,
    building_id: int | None = None,
    include_inactive: bool = False,
) -> list[CampusFacility]:
    _require_campus_read(session, ctx, organization_id, campus_id)
    stmt = select(CampusFacility).where(
        CampusFacility.organization_id == organization_id,
        CampusFacility.campus_id == campus_id,
    )
    if facility_type is not None:
        stmt = stmt.where(CampusFacility.facility_type == _clean_type(facility_type))
    if building_id is not None:
        stmt = stmt.where(CampusFacility.building_id == building_id)
    if not include_inactive:
        stmt = stmt.where(CampusFacility.status == ACTIVE)
    return list(session.scalars(stmt.order_by(CampusFacility.facility_code, CampusFacility.id)).all())


def create_facility(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    *,
    facility_code: str,
    name: str,
    facility_type: str,
    building_id: int | None = None,
    floor_id: int | None = None,
    description: str | None = None,
    physical_capacity: int | None = None,
) -> CampusFacility:
    campus = _require_campus_manage(session, ctx, organization_id, campus_id, for_update=True)
    if campus.status != ACTIVE:
        raise Conflict("Cannot add facilities to an inactive Campus.")

    code = _clean_code(facility_code, "facility_code")
    clean_name = _clean_name(name, "name")
    clean_type = _clean_type(facility_type)
    if physical_capacity is not None and physical_capacity <= 0:
        raise InvalidInput("physical_capacity must be a positive integer.")

    if floor_id is not None and building_id is None:
        raise InvalidInput("floor_id requires building_id.")
    if building_id is not None:
        bld = session.scalar(
            select(CampusBuilding).where(
                CampusBuilding.organization_id == organization_id,
                CampusBuilding.campus_id == campus_id,
                CampusBuilding.id == building_id,
            )
        )
        if bld is None:
            raise NotFound("Campus building not found on this Campus.")
        if bld.status != ACTIVE:
            raise Conflict("Building must be ACTIVE.")
    if floor_id is not None:
        flr = session.scalar(
            select(CampusFloor).where(
                CampusFloor.organization_id == organization_id,
                CampusFloor.campus_id == campus_id,
                CampusFloor.building_id == building_id,
                CampusFloor.id == floor_id,
            )
        )
        if flr is None:
            raise NotFound("Campus floor not found in this building.")
        if flr.status != ACTIVE:
            raise Conflict("Floor must be ACTIVE.")

    dup = session.scalar(
        select(CampusFacility.id).where(
            CampusFacility.organization_id == organization_id,
            CampusFacility.campus_id == campus_id,
            CampusFacility.facility_code == code,
        )
    )
    if dup is not None:
        raise Conflict("facility_code already exists on this Campus.")

    row = CampusFacility(
        organization_id=organization_id,
        campus_id=campus_id,
        building_id=building_id,
        floor_id=floor_id,
        facility_code=code,
        name=clean_name,
        facility_type=clean_type,
        description=description.strip() if description else None,
        physical_capacity=physical_capacity,
        status=ACTIVE,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "campus_facility.created",
        row,
        changes={"campus_id": campus_id, "facility_code": code, "facility_type": clean_type},
    )
    return row


def _has_applicable_association(
    session: Session, organization_id: int, campus_id: int, facility_id: int
) -> bool:
    """Whether an association still applies today or later (D-06).

    Ended associations are history: they stay on record and do not keep a facility in service.
    ``effective_to`` is exclusive, judged in the associating School's local date.
    """
    rows = session.execute(
        select(AcademicFacilityAssociation.school_id, AcademicFacilityAssociation.effective_to)
        .where(
            AcademicFacilityAssociation.organization_id == organization_id,
            AcademicFacilityAssociation.campus_id == campus_id,
            AcademicFacilityAssociation.facility_id == facility_id,
            AcademicFacilityAssociation.status == ACTIVE,
        )
        .with_for_update(read=True)
    ).all()
    if not rows:
        return False
    organization = session.get(Organization, organization_id)
    zones = dict(
        session.execute(
            select(School.id, School.timezone).where(
                School.organization_id == organization_id, School.id.in_({r[0] for r in rows})
            )
        ).all()
    )
    return any(
        ends is None or ends > local_date_for_timezone(zones.get(school_id) or organization.timezone)
        for school_id, ends in rows
    )


def update_facility(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    campus_id: int,
    facility_id: int,
    *,
    name: str | None = None,
    facility_type: str | None = None,
    description: str | None = None,
    physical_capacity: int | None = None,
    clear_physical_capacity: bool = False,
    status: str | None = None,
    expected_row_version: int,
) -> CampusFacility:
    _require_campus_manage(session, ctx, organization_id, campus_id, for_update=True)
    row = session.scalar(
        select(CampusFacility)
        .where(
            CampusFacility.organization_id == organization_id,
            CampusFacility.campus_id == campus_id,
            CampusFacility.id == facility_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Campus facility not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Campus facility was modified concurrently.")
    if row.status == RETIRED:
        raise Conflict("Retired facilities cannot be reactivated or edited.")

    changes: dict[str, object] = {}
    if name is not None:
        row.name = _clean_name(name, "name")
        changes["name"] = row.name
    if facility_type is not None:
        row.facility_type = _clean_type(facility_type)
        changes["facility_type"] = row.facility_type
    if description is not None:
        row.description = description.strip() or None
        changes["description"] = row.description
    if clear_physical_capacity:
        row.physical_capacity = None
        changes["physical_capacity"] = None
    elif physical_capacity is not None:
        if physical_capacity <= 0:
            raise InvalidInput("physical_capacity must be a positive integer.")
        row.physical_capacity = physical_capacity
        changes["physical_capacity"] = physical_capacity
    if status is not None:
        clean_st = status.strip().upper()
        if clean_st not in FACILITY_STATUSES:
            raise InvalidInput("Invalid facility status.")
        if clean_st in ("INACTIVE", RETIRED) and row.status != clean_st:
            if _has_applicable_association(session, organization_id, campus_id, facility_id):
                raise Conflict(
                    "Cannot deactivate or retire a facility with current or future academic associations."
                )
        elif clean_st == ACTIVE:
            if row.building_id is not None:
                bld = session.scalar(
                    select(CampusBuilding).where(
                        CampusBuilding.organization_id == organization_id,
                        CampusBuilding.campus_id == campus_id,
                        CampusBuilding.id == row.building_id,
                    )
                )
                if bld is None or bld.status != ACTIVE:
                    raise Conflict("Cannot reactivate a facility whose parent building is inactive or retired.")
            if row.floor_id is not None:
                flr = session.scalar(
                    select(CampusFloor).where(
                        CampusFloor.organization_id == organization_id,
                        CampusFloor.campus_id == campus_id,
                        CampusFloor.id == row.floor_id,
                    )
                )
                if flr is None or flr.status != ACTIVE:
                    raise Conflict("Cannot reactivate a facility whose parent floor is inactive or retired.")
        row.status = clean_st
        changes["status"] = clean_st

    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "campus_facility.updated", row, changes=changes)
    return row
