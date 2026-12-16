"""REST endpoints for SCH-035 (Academic Campus/Facility Associations) & SCH-026 (Capacity Planning)."""

from __future__ import annotations

from datetime import date
import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.academics import planning_service as plan_svc
from app.api.academic_planning_schemas import (
    AcademicAssociationEndIn,
    AcademicAssociationActionIn,
    AcademicAssociationUpdateIn,
    AcademicCampusAssociationCreateIn,
    AcademicCampusAssociationListOut,
    AcademicCampusAssociationOut,
    AcademicCapacityPlanActionIn,
    AcademicCapacityPlanCreateIn,
    AcademicCapacityPlanListOut,
    AcademicCapacityPlanOut,
    AcademicCapacityPlanReviseIn,
    AcademicCapacityPlanUpdateIn,
    AcademicFacilityAssociationCreateIn,
    AcademicFacilityAssociationListOut,
    AcademicFacilityAssociationOut,
    CapacityResolutionOut,
)
from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["academic-planning"],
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
        platform_message="Platform operators use a support grant, not school academic planning.",
        correlation_id=str(uuid.uuid4()),
    )


# ── SCH-035: Academic Campus Associations ───────────────────────────────────────────────────


@router.get(
    "/academic-configs/{config_id}/campus-associations",
    response_model=AcademicCampusAssociationListOut,
)
def list_campus_associations(
    organization_id: int,
    school_id: int,
    config_id: int,
    include_retired: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCampusAssociationListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = plan_svc.list_campus_associations(
        session, ctx, organization_id, school_id, config_id, include_retired=include_retired
    )
    return AcademicCampusAssociationListOut(items=[AcademicCampusAssociationOut.model_validate(r) for r in rows])


@router.post(
    "/academic-configs/{config_id}/campus-associations",
    response_model=AcademicCampusAssociationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_campus_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: AcademicCampusAssociationCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCampusAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.create_campus_association(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            target_kind=payload.target_kind,
            level_id=payload.level_id,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            section_id=payload.section_id,
            campus_id=payload.campus_id,
            is_primary=payload.is_primary,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
        )
        return AcademicCampusAssociationOut.model_validate(row)


@router.patch(
    "/academic-configs/{config_id}/campus-associations/{association_id}",
    response_model=AcademicCampusAssociationOut,
)
def update_campus_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    payload: AcademicAssociationUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCampusAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.update_campus_association(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            association_id,
            is_primary=payload.is_primary,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            clear_effective_to=payload.clear_effective_to,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCampusAssociationOut.model_validate(row)


@router.post(
    "/academic-configs/{config_id}/campus-associations/{association_id}/retire",
    response_model=AcademicCampusAssociationOut,
)
def retire_campus_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    payload: AcademicAssociationActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCampusAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.retire_campus_association(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            association_id,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCampusAssociationOut.model_validate(row)


# ── SCH-035: Academic Facility Associations ─────────────────────────────────────────────────


@router.get(
    "/academic-configs/{config_id}/facility-associations",
    response_model=AcademicFacilityAssociationListOut,
)
def list_facility_associations(
    organization_id: int,
    school_id: int,
    config_id: int,
    include_retired: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicFacilityAssociationListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = plan_svc.list_facility_associations(
        session, ctx, organization_id, school_id, config_id, include_retired=include_retired
    )
    return AcademicFacilityAssociationListOut(
        items=[AcademicFacilityAssociationOut.model_validate(r) for r in rows]
    )


@router.post(
    "/academic-configs/{config_id}/facility-associations",
    response_model=AcademicFacilityAssociationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_facility_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: AcademicFacilityAssociationCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicFacilityAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.create_facility_association(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            target_kind=payload.target_kind,
            level_id=payload.level_id,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            section_id=payload.section_id,
            campus_id=payload.campus_id,
            facility_id=payload.facility_id,
            is_primary=payload.is_primary,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
        )
        return AcademicFacilityAssociationOut.model_validate(row)


@router.patch(
    "/academic-configs/{config_id}/facility-associations/{association_id}",
    response_model=AcademicFacilityAssociationOut,
)
def update_facility_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    payload: AcademicAssociationUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicFacilityAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.update_facility_association(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            association_id,
            is_primary=payload.is_primary,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            clear_effective_to=payload.clear_effective_to,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicFacilityAssociationOut.model_validate(row)


@router.post(
    "/academic-configs/{config_id}/facility-associations/{association_id}/retire",
    response_model=AcademicFacilityAssociationOut,
)
def retire_facility_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    payload: AcademicAssociationActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicFacilityAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.retire_facility_association(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            association_id,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicFacilityAssociationOut.model_validate(row)


@router.post(
    "/academic-configs/{config_id}/campus-associations/{association_id}/end",
    response_model=AcademicCampusAssociationOut,
)
def end_campus_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    payload: AcademicAssociationEndIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCampusAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.end_association_applicability(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            association_id,
            association_kind="CAMPUS",
            effective_to=payload.effective_to,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCampusAssociationOut.model_validate(row)


@router.post(
    "/academic-configs/{config_id}/facility-associations/{association_id}/end",
    response_model=AcademicFacilityAssociationOut,
)
def end_facility_association(
    organization_id: int,
    school_id: int,
    config_id: int,
    association_id: int,
    payload: AcademicAssociationEndIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicFacilityAssociationOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.end_association_applicability(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            association_id,
            association_kind="FACILITY",
            effective_to=payload.effective_to,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicFacilityAssociationOut.model_validate(row)


# ── SCH-026: Academic Capacity Planning ─────────────────────────────────────────────────────


@router.get("/capacity-plans", response_model=AcademicCapacityPlanListOut)
def list_capacity_plans(
    organization_id: int,
    school_id: int,
    academic_year_id: int | None = Query(default=None, ge=1),
    include_history: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = plan_svc.list_capacity_plans(
        session,
        ctx,
        organization_id,
        school_id,
        academic_year_id=academic_year_id,
        include_history=include_history,
    )
    return AcademicCapacityPlanListOut(items=[AcademicCapacityPlanOut.model_validate(r) for r in rows])


@router.post("/capacity-plans", response_model=AcademicCapacityPlanOut, status_code=status.HTTP_201_CREATED)
def create_capacity_plan(
    organization_id: int,
    school_id: int,
    payload: AcademicCapacityPlanCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.create_capacity_plan(
            session,
            ctx,
            organization_id,
            school_id,
            academic_year_id=payload.academic_year_id,
            config_id=payload.config_id,
            scope_level=payload.scope_level,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            section_id=payload.section_id,
            campus_id=payload.campus_id,
            planned_capacity=payload.planned_capacity,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            remarks=payload.remarks,
        )
        return AcademicCapacityPlanOut.model_validate(row)


@router.patch("/capacity-plans/{plan_id}", response_model=AcademicCapacityPlanOut)
def update_capacity_plan(
    organization_id: int,
    school_id: int,
    plan_id: int,
    payload: AcademicCapacityPlanUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.update_capacity_plan(
            session,
            ctx,
            organization_id,
            school_id,
            plan_id,
            planned_capacity=payload.planned_capacity,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            remarks=payload.remarks,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCapacityPlanOut.model_validate(row)


@router.post("/capacity-plans/{plan_id}/submit", response_model=AcademicCapacityPlanOut)
def submit_capacity_plan(
    organization_id: int,
    school_id: int,
    plan_id: int,
    payload: AcademicCapacityPlanActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.submit_capacity_plan(
            session,
            ctx,
            organization_id,
            school_id,
            plan_id,
            reason=payload.reason,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCapacityPlanOut.model_validate(row)


@router.post("/capacity-plans/{plan_id}/approve", response_model=AcademicCapacityPlanOut)
def approve_capacity_plan(
    organization_id: int,
    school_id: int,
    plan_id: int,
    payload: AcademicCapacityPlanActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_capacity.approve")
    with service_transaction(session):
        row = plan_svc.approve_capacity_plan(
            session,
            ctx,
            organization_id,
            school_id,
            plan_id,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCapacityPlanOut.model_validate(row)


@router.post("/capacity-plans/{plan_id}/reject", response_model=AcademicCapacityPlanOut)
def reject_capacity_plan(
    organization_id: int,
    school_id: int,
    plan_id: int,
    payload: AcademicCapacityPlanActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_capacity.approve")
    with service_transaction(session):
        row = plan_svc.reject_capacity_plan(
            session,
            ctx,
            organization_id,
            school_id,
            plan_id,
            remarks=payload.remarks,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCapacityPlanOut.model_validate(row)


@router.post("/capacity-plans/{plan_id}/revise", response_model=AcademicCapacityPlanOut, status_code=status.HTTP_201_CREATED)
def revise_capacity_plan(
    organization_id: int,
    school_id: int,
    plan_id: int,
    payload: AcademicCapacityPlanReviseIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.revise_capacity_plan(
            session,
            ctx,
            organization_id,
            school_id,
            plan_id,
            planned_capacity=payload.planned_capacity,
            remarks=payload.remarks,
            effective_from=payload.effective_from,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCapacityPlanOut.model_validate(row)


@router.post("/capacity-plans/{plan_id}/retire", response_model=AcademicCapacityPlanOut)
def retire_capacity_plan(
    organization_id: int,
    school_id: int,
    plan_id: int,
    payload: AcademicCapacityPlanActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCapacityPlanOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = plan_svc.retire_capacity_plan(
            session,
            ctx,
            organization_id,
            school_id,
            plan_id,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicCapacityPlanOut.model_validate(row)


@router.get("/capacity-resolution", response_model=CapacityResolutionOut)
def resolve_capacity(
    organization_id: int,
    school_id: int,
    academic_year_id: int = Query(ge=1),
    class_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    campus_id: int | None = Query(default=None, ge=1),
    as_of_date: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CapacityResolutionOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    data = plan_svc.resolve_academic_capacity(
        session,
        ctx,
        organization_id,
        school_id,
        academic_year_id=academic_year_id,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
        campus_id=campus_id,
        as_of_date=as_of_date,
    )
    return CapacityResolutionOut(**data)
