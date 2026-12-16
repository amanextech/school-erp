"""REST endpoints for SCH-025: Campus Buildings, Floors, and Facilities Management."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.facility_schemas import (
    CampusBuildingCreateIn,
    CampusBuildingListOut,
    CampusBuildingOut,
    CampusBuildingUpdateIn,
    CampusFacilityCreateIn,
    CampusFacilityListOut,
    CampusFacilityOut,
    CampusFacilityUpdateIn,
    CampusFloorCreateIn,
    CampusFloorListOut,
    CampusFloorOut,
    CampusFloorUpdateIn,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.facilities import service as fac_svc
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/campuses/{campus_id}",
    tags=["campus-facilities"],
    dependencies=[
        Depends(require_session_token),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str) -> AuthContext:
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not campus facility administration.",
        correlation_id=str(uuid.uuid4()),
    )


@router.get("/buildings", response_model=CampusBuildingListOut)
def list_buildings(
    organization_id: int,
    campus_id: int,
    include_inactive: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusBuildingListOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_building.list")
    rows = fac_svc.list_buildings(session, ctx, organization_id, campus_id, include_inactive=include_inactive)
    return CampusBuildingListOut(items=[CampusBuildingOut.model_validate(r) for r in rows])


@router.post("/buildings", response_model=CampusBuildingOut, status_code=status.HTTP_201_CREATED)
def create_building(
    organization_id: int,
    campus_id: int,
    payload: CampusBuildingCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusBuildingOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_building.create")
    with service_transaction(session):
        row = fac_svc.create_building(
            session,
            ctx,
            organization_id,
            campus_id,
            building_code=payload.building_code,
            name=payload.name,
            description=payload.description,
        )
        return CampusBuildingOut.model_validate(row)


@router.patch("/buildings/{building_id}", response_model=CampusBuildingOut)
def update_building(
    organization_id: int,
    campus_id: int,
    building_id: int,
    payload: CampusBuildingUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusBuildingOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_building.update")
    with service_transaction(session):
        row = fac_svc.update_building(
            session,
            ctx,
            organization_id,
            campus_id,
            building_id,
            name=payload.name,
            description=payload.description,
            status=payload.status,
            expected_row_version=payload.expected_row_version,
        )
        return CampusBuildingOut.model_validate(row)


@router.get("/buildings/{building_id}/floors", response_model=CampusFloorListOut)
def list_floors(
    organization_id: int,
    campus_id: int,
    building_id: int,
    include_inactive: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusFloorListOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_floor.list")
    rows = fac_svc.list_floors(
        session, ctx, organization_id, campus_id, building_id, include_inactive=include_inactive
    )
    return CampusFloorListOut(items=[CampusFloorOut.model_validate(r) for r in rows])


@router.post("/buildings/{building_id}/floors", response_model=CampusFloorOut, status_code=status.HTTP_201_CREATED)
def create_floor(
    organization_id: int,
    campus_id: int,
    building_id: int,
    payload: CampusFloorCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusFloorOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_floor.create")
    with service_transaction(session):
        row = fac_svc.create_floor(
            session,
            ctx,
            organization_id,
            campus_id,
            building_id,
            floor_code=payload.floor_code,
            label=payload.label,
            display_order=payload.display_order,
        )
        return CampusFloorOut.model_validate(row)


@router.patch("/buildings/{building_id}/floors/{floor_id}", response_model=CampusFloorOut)
def update_floor(
    organization_id: int,
    campus_id: int,
    building_id: int,
    floor_id: int,
    payload: CampusFloorUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusFloorOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_floor.update")
    with service_transaction(session):
        row = fac_svc.update_floor(
            session,
            ctx,
            organization_id,
            campus_id,
            building_id,
            floor_id,
            label=payload.label,
            display_order=payload.display_order,
            status=payload.status,
            expected_row_version=payload.expected_row_version,
        )
        return CampusFloorOut.model_validate(row)


@router.get("/facilities", response_model=CampusFacilityListOut)
def list_facilities(
    organization_id: int,
    campus_id: int,
    facility_type: str | None = Query(default=None),
    building_id: int | None = Query(default=None, ge=1),
    include_inactive: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusFacilityListOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_facility.list")
    rows = fac_svc.list_facilities(
        session,
        ctx,
        organization_id,
        campus_id,
        facility_type=facility_type,
        building_id=building_id,
        include_inactive=include_inactive,
    )
    return CampusFacilityListOut(items=[CampusFacilityOut.model_validate(r) for r in rows])


@router.post("/facilities", response_model=CampusFacilityOut, status_code=status.HTTP_201_CREATED)
def create_facility(
    organization_id: int,
    campus_id: int,
    payload: CampusFacilityCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusFacilityOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_facility.create")
    with service_transaction(session):
        row = fac_svc.create_facility(
            session,
            ctx,
            organization_id,
            campus_id,
            facility_code=payload.facility_code,
            name=payload.name,
            facility_type=payload.facility_type,
            building_id=payload.building_id,
            floor_id=payload.floor_id,
            description=payload.description,
            physical_capacity=payload.physical_capacity,
        )
        return CampusFacilityOut.model_validate(row)


@router.patch("/facilities/{facility_id}", response_model=CampusFacilityOut)
def update_facility(
    organization_id: int,
    campus_id: int,
    facility_id: int,
    payload: CampusFacilityUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CampusFacilityOut:
    ctx = _ctx(session, auth_session, organization_id, "campus_facility.update")
    with service_transaction(session):
        row = fac_svc.update_facility(
            session,
            ctx,
            organization_id,
            campus_id,
            facility_id,
            name=payload.name,
            facility_type=payload.facility_type,
            description=payload.description,
            physical_capacity=payload.physical_capacity,
            clear_physical_capacity=payload.clear_physical_capacity,
            status=payload.status,
            expected_row_version=payload.expected_row_version,
        )
        return CampusFacilityOut.model_validate(row)
