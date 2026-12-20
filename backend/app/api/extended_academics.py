"""REST endpoints for SCH-023 (Mediums), SCH-024 (Subjects/Curriculum), and SCH-027 (Working Patterns/Shifts)."""

from __future__ import annotations

from datetime import date
import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.academics import extended_service as ext_svc
from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.extended_academic_schemas import (
    AcademicMediumAssignmentActionIn,
    AcademicMediumAssignmentCreateIn,
    AcademicMediumAssignmentListOut,
    AcademicMediumAssignmentOut,
    AcademicSubjectCreateIn,
    AcademicSubjectListOut,
    AcademicSubjectOut,
    AcademicSubjectUpdateIn,
    CurriculumOfferingActionIn,
    CurriculumOfferingCreateIn,
    CurriculumOfferingListOut,
    CurriculumOfferingOut,
    CurriculumOfferingUpdateIn,
    EffectiveMediumResolutionOut,
    SchoolShiftActionIn,
    SchoolShiftCreateIn,
    SchoolShiftListOut,
    SchoolShiftOut,
    HistoricalCorrectionIn,
    SchoolShiftRetireIn,
    SchoolShiftUpdateIn,
    SubjectGroupActionIn,
    SubjectGroupCreateIn,
    SubjectGroupItemCreateIn,
    SubjectGroupItemOut,
    SubjectGroupListOut,
    SubjectGroupOut,
    SubjectGroupUpdateIn,
    TeachingMediumCreateIn,
    TeachingMediumListOut,
    TeachingMediumOut,
    TeachingMediumUpdateIn,
    WorkingDayResolutionOut,
    WorkingPatternActionIn,
    WorkingPatternCreateIn,
    WorkingPatternListOut,
    WorkingPatternOut,
    WorkingPatternRetireIn,
    WorkingPatternUpdateIn,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["extended-academics"],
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
        platform_message="Platform operators use a support grant, not school academic administration.",
        correlation_id=str(uuid.uuid4()),
    )


# ── SCH-023: Teaching Mediums & Associations ────────────────────────────────────────────────


@router.get("/teaching-mediums", response_model=TeachingMediumListOut)
def list_teaching_mediums(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TeachingMediumListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = ext_svc.list_teaching_mediums(session, ctx, organization_id, school_id)
    return TeachingMediumListOut(items=[TeachingMediumOut.model_validate(r) for r in rows])


@router.post("/teaching-mediums", response_model=TeachingMediumOut, status_code=status.HTTP_201_CREATED)
def create_teaching_medium(
    organization_id: int,
    school_id: int,
    payload: TeachingMediumCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TeachingMediumOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.create_teaching_medium(
            session,
            ctx,
            organization_id,
            school_id,
            medium_code=payload.medium_code,
            name=payload.name,
            description=payload.description,
            is_default=payload.is_default,
        )
        return TeachingMediumOut.model_validate(row)


@router.patch("/teaching-mediums/{medium_id}", response_model=TeachingMediumOut)
def update_teaching_medium(
    organization_id: int,
    school_id: int,
    medium_id: int,
    payload: TeachingMediumUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TeachingMediumOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.update_teaching_medium(
            session,
            ctx,
            organization_id,
            school_id,
            medium_id,
            expected_row_version=payload.expected_row_version,
            name=payload.name,
            description=payload.description,
            is_default=payload.is_default,
            status=payload.status,
        )
        return TeachingMediumOut.model_validate(row)


@router.get("/academic-configs/{config_id}/medium-assignments", response_model=AcademicMediumAssignmentListOut)
def list_medium_assignments(
    organization_id: int,
    school_id: int,
    config_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicMediumAssignmentListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = ext_svc.list_medium_assignments(session, ctx, organization_id, school_id, config_id)
    return AcademicMediumAssignmentListOut(items=[AcademicMediumAssignmentOut.model_validate(r) for r in rows])


@router.post(
    "/academic-configs/{config_id}/medium-assignments",
    response_model=AcademicMediumAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_medium_assignment(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: AcademicMediumAssignmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicMediumAssignmentOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.create_medium_assignment(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            medium_id=payload.medium_id,
            target_kind=payload.target_kind,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            section_id=payload.section_id,
            is_primary=payload.is_primary,
        )
        return AcademicMediumAssignmentOut.model_validate(row)


@router.post(
    "/academic-configs/{config_id}/medium-assignments/{assignment_id}/retire",
    response_model=AcademicMediumAssignmentOut,
)
def retire_medium_assignment(
    organization_id: int,
    school_id: int,
    config_id: int,
    assignment_id: int,
    payload: AcademicMediumAssignmentActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicMediumAssignmentOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.retire_medium_assignment(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            assignment_id,
            expected_row_version=payload.expected_row_version,
        )
        return AcademicMediumAssignmentOut.model_validate(row)


@router.get("/academic-configs/{config_id}/effective-mediums", response_model=EffectiveMediumResolutionOut)
def resolve_effective_mediums(
    organization_id: int,
    school_id: int,
    config_id: int,
    class_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EffectiveMediumResolutionOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    res = ext_svc.resolve_effective_mediums(
        session,
        ctx,
        organization_id,
        school_id,
        config_id,
        class_id=class_id,
        stream_id=stream_id,
        section_id=section_id,
    )
    return EffectiveMediumResolutionOut(
        source_level=res["source_level"],
        mediums=[TeachingMediumOut.model_validate(m) for m in res["mediums"]],
    )


# ── SCH-024: Subject Master, Curriculum Offerings & Subject Groups ──────────────────────────


@router.get("/subjects", response_model=AcademicSubjectListOut)
def list_subjects(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicSubjectListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = ext_svc.list_subjects(session, ctx, organization_id, school_id)
    return AcademicSubjectListOut(items=[AcademicSubjectOut.model_validate(r) for r in rows])


@router.post("/subjects", response_model=AcademicSubjectOut, status_code=status.HTTP_201_CREATED)
def create_subject(
    organization_id: int,
    school_id: int,
    payload: AcademicSubjectCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicSubjectOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.create_subject(
            session,
            ctx,
            organization_id,
            school_id,
            subject_code=payload.subject_code,
            name=payload.name,
            category=payload.category,
            description=payload.description,
            department_id=payload.department_id,
        )
        return AcademicSubjectOut.model_validate(row)


@router.patch("/subjects/{subject_id}", response_model=AcademicSubjectOut)
def update_subject(
    organization_id: int,
    school_id: int,
    subject_id: int,
    payload: AcademicSubjectUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicSubjectOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.update_subject(
            session,
            ctx,
            organization_id,
            school_id,
            subject_id,
            expected_row_version=payload.expected_row_version,
            name=payload.name,
            category=payload.category,
            description=payload.description,
            department_id=payload.department_id,
            status=payload.status,
        )
        return AcademicSubjectOut.model_validate(row)


@router.get("/academic-configs/{config_id}/curriculum-offerings", response_model=CurriculumOfferingListOut)
def list_curriculum_offerings(
    organization_id: int,
    school_id: int,
    config_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CurriculumOfferingListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = ext_svc.list_curriculum_offerings(session, ctx, organization_id, school_id, config_id)
    return CurriculumOfferingListOut(items=[CurriculumOfferingOut.model_validate(r) for r in rows])


@router.post(
    "/academic-configs/{config_id}/curriculum-offerings",
    response_model=CurriculumOfferingOut,
    status_code=status.HTTP_201_CREATED,
)
def create_curriculum_offering(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: CurriculumOfferingCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CurriculumOfferingOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.create_curriculum_offering(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            subject_id=payload.subject_id,
            level_id=payload.level_id,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            section_id=payload.section_id,
            offering_type=payload.offering_type,
            display_order=payload.display_order,
        )
        return CurriculumOfferingOut.model_validate(row)


@router.patch(
    "/academic-configs/{config_id}/curriculum-offerings/{offering_id}",
    response_model=CurriculumOfferingOut,
)
def update_curriculum_offering(
    organization_id: int,
    school_id: int,
    config_id: int,
    offering_id: int,
    payload: CurriculumOfferingUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CurriculumOfferingOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.update_curriculum_offering(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            offering_id,
            offering_type=payload.offering_type,
            display_order=payload.display_order,
            expected_row_version=payload.expected_row_version,
        )
        return CurriculumOfferingOut.model_validate(row)


@router.post(
    "/academic-configs/{config_id}/curriculum-offerings/{offering_id}/retire",
    response_model=CurriculumOfferingOut,
)
def retire_curriculum_offering(
    organization_id: int,
    school_id: int,
    config_id: int,
    offering_id: int,
    payload: CurriculumOfferingActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CurriculumOfferingOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.retire_curriculum_offering(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            offering_id,
            expected_row_version=payload.expected_row_version,
        )
        return CurriculumOfferingOut.model_validate(row)


def _group_outs(
    session: Session, organization_id: int, school_id: int, config_id: int, rows: list
) -> list[SubjectGroupOut]:
    members = ext_svc.subject_group_members(session, organization_id, school_id, config_id, [r.id for r in rows])
    fields = [name for name in SubjectGroupOut.model_fields if name != "items"]
    return [
        SubjectGroupOut(
            **{name: getattr(row, name) for name in fields},
            items=[SubjectGroupItemOut.model_validate(item) for item in members[row.id]],
        )
        for row in rows
    ]


@router.get("/academic-configs/{config_id}/subject-groups", response_model=SubjectGroupListOut)
def list_subject_groups(
    organization_id: int,
    school_id: int,
    config_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectGroupListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = ext_svc.list_subject_groups(session, ctx, organization_id, school_id, config_id)
    return SubjectGroupListOut(items=_group_outs(session, organization_id, school_id, config_id, rows))


@router.post(
    "/academic-configs/{config_id}/subject-groups",
    response_model=SubjectGroupOut,
    status_code=status.HTTP_201_CREATED,
)
def create_subject_group(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: SubjectGroupCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectGroupOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.create_subject_group(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            group_code=payload.group_code,
            name=payload.name,
            group_kind=payload.group_kind,
            class_id=payload.class_id,
            stream_id=payload.stream_id,
            min_select=payload.min_select,
            max_select=payload.max_select,
            display_order=payload.display_order,
        )
        return _group_outs(session, organization_id, school_id, config_id, [row])[0]


@router.post(
    "/academic-configs/{config_id}/subject-groups/{group_id}/items",
    response_model=SubjectGroupItemOut,
    status_code=status.HTTP_201_CREATED,
)
def add_subject_group_item(
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    payload: SubjectGroupItemCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectGroupItemOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.add_subject_group_item(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            group_id,
            offering_id=payload.offering_id,
            display_order=payload.display_order,
        )
        return SubjectGroupItemOut.model_validate(row)


@router.patch(
    "/academic-configs/{config_id}/subject-groups/{group_id}",
    response_model=SubjectGroupOut,
)
def update_subject_group(
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    payload: SubjectGroupUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectGroupOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.update_subject_group(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            group_id,
            name=payload.name,
            min_select=payload.min_select,
            max_select=payload.max_select,
            display_order=payload.display_order,
            expected_row_version=payload.expected_row_version,
        )
        return _group_outs(session, organization_id, school_id, config_id, [row])[0]


@router.post(
    "/academic-configs/{config_id}/subject-groups/{group_id}/retire",
    response_model=SubjectGroupOut,
)
def retire_subject_group(
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    payload: SubjectGroupActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectGroupOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.retire_subject_group(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            group_id,
            expected_row_version=payload.expected_row_version,
        )
        return _group_outs(session, organization_id, school_id, config_id, [row])[0]


@router.post(
    "/academic-configs/{config_id}/subject-groups/{group_id}/items/{item_id}/retire",
    response_model=SubjectGroupItemOut,
)
def retire_subject_group_item(
    organization_id: int,
    school_id: int,
    config_id: int,
    group_id: int,
    item_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectGroupItemOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.retire_subject_group_item(
            session,
            ctx,
            organization_id,
            school_id,
            config_id,
            group_id,
            item_id,
        )
        return SubjectGroupItemOut.model_validate(row)


# ── SCH-027: Working Patterns, Shifts & Working-Day Resolution ──────────────────────────────


@router.get("/working-patterns", response_model=WorkingPatternListOut)
def list_working_patterns(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkingPatternListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = ext_svc.list_working_patterns(session, ctx, organization_id, school_id)
    ext_svc.describe_campus_assignments(session, organization_id, school_id, rows)
    return WorkingPatternListOut(items=[WorkingPatternOut.model_validate(r) for r in rows])


@router.post("/working-patterns", response_model=WorkingPatternOut, status_code=status.HTTP_201_CREATED)
def create_working_pattern(
    organization_id: int,
    school_id: int,
    payload: WorkingPatternCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkingPatternOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_calendar.manage")
    with service_transaction(session):
        row = ext_svc.create_working_pattern(
            session,
            ctx,
            organization_id,
            school_id,
            pattern_code=payload.pattern_code,
            name=payload.name,
            pattern_type=payload.pattern_type,
            weekdays=payload.weekdays,
            anchor_date=payload.anchor_date,
            alternate_weekdays=payload.alternate_weekdays,
            week_of_month_rules=payload.week_of_month_rules,
            campus_id=payload.campus_id,
            academic_year_id=payload.academic_year_id,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            historical=payload.historical,
            historical_reason=payload.historical_reason,
        )
        return WorkingPatternOut.model_validate(row)


@router.post("/working-patterns/{pattern_id}/activate", response_model=WorkingPatternOut)
def activate_working_pattern(
    organization_id: int,
    school_id: int,
    pattern_id: int,
    payload: WorkingPatternActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkingPatternOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_calendar.manage")
    with service_transaction(session):
        row = ext_svc.activate_working_pattern(
            session,
            ctx,
            organization_id,
            school_id,
            pattern_id,
            expected_row_version=payload.expected_row_version,
        )
        return WorkingPatternOut.model_validate(row)


@router.patch("/working-patterns/{pattern_id}", response_model=WorkingPatternOut)
def update_working_pattern(
    organization_id: int,
    school_id: int,
    pattern_id: int,
    payload: WorkingPatternUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkingPatternOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_calendar.manage")
    with service_transaction(session):
        row = ext_svc.update_working_pattern(
            session,
            ctx,
            organization_id,
            school_id,
            pattern_id,
            name=payload.name,
            pattern_type=payload.pattern_type,
            weekdays=payload.weekdays,
            anchor_date=payload.anchor_date,
            alternate_weekdays=payload.alternate_weekdays,
            week_of_month_rules=payload.week_of_month_rules,
            campus_id=payload.campus_id,
            academic_year_id=payload.academic_year_id,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            clear_effective_to=payload.clear_effective_to,
            clear_campus=payload.clear_campus,
            clear_academic_year=payload.clear_academic_year,
            expected_row_version=payload.expected_row_version,
        )
        return WorkingPatternOut.model_validate(row)


@router.post("/working-patterns/{pattern_id}/void-historical", response_model=WorkingPatternOut)
def void_historical_working_pattern(
    organization_id: int,
    school_id: int,
    pattern_id: int,
    payload: HistoricalCorrectionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkingPatternOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_calendar.manage")
    with service_transaction(session):
        row = ext_svc.void_historical_working_pattern(
            session,
            ctx,
            organization_id,
            school_id,
            pattern_id,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
        )
        return WorkingPatternOut.model_validate(row)


@router.post("/working-patterns/{pattern_id}/retire", response_model=WorkingPatternOut)
def retire_working_pattern(
    organization_id: int,
    school_id: int,
    pattern_id: int,
    payload: WorkingPatternRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkingPatternOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_calendar.manage")
    with service_transaction(session):
        row = ext_svc.retire_working_pattern(
            session,
            ctx,
            organization_id,
            school_id,
            pattern_id,
            effective_to=payload.effective_to,
            expected_row_version=payload.expected_row_version,
        )
        return WorkingPatternOut.model_validate(row)


@router.get("/shifts", response_model=SchoolShiftListOut)
def list_school_shifts(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolShiftListOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    rows = ext_svc.list_school_shifts(session, ctx, organization_id, school_id)
    ext_svc.describe_campus_assignments(session, organization_id, school_id, rows)
    return SchoolShiftListOut(items=[SchoolShiftOut.model_validate(r) for r in rows])


@router.post("/shifts", response_model=SchoolShiftOut, status_code=status.HTTP_201_CREATED)
def create_school_shift(
    organization_id: int,
    school_id: int,
    payload: SchoolShiftCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolShiftOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.create_school_shift(
            session,
            ctx,
            organization_id,
            school_id,
            shift_code=payload.shift_code,
            name=payload.name,
            start_time_local=payload.start_time_local,
            end_time_local=payload.end_time_local,
            campus_id=payload.campus_id,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            historical=payload.historical,
            historical_reason=payload.historical_reason,
        )
        return SchoolShiftOut.model_validate(row)


@router.post("/shifts/{shift_id}/activate", response_model=SchoolShiftOut)
def activate_school_shift(
    organization_id: int,
    school_id: int,
    shift_id: int,
    payload: SchoolShiftActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolShiftOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.activate_school_shift(
            session,
            ctx,
            organization_id,
            school_id,
            shift_id,
            expected_row_version=payload.expected_row_version,
        )
        return SchoolShiftOut.model_validate(row)


@router.patch("/shifts/{shift_id}", response_model=SchoolShiftOut)
def update_school_shift(
    organization_id: int,
    school_id: int,
    shift_id: int,
    payload: SchoolShiftUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolShiftOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.update_school_shift(
            session,
            ctx,
            organization_id,
            school_id,
            shift_id,
            name=payload.name,
            start_time_local=payload.start_time_local,
            end_time_local=payload.end_time_local,
            campus_id=payload.campus_id,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            clear_effective_to=payload.clear_effective_to,
            clear_campus=payload.clear_campus,
            expected_row_version=payload.expected_row_version,
        )
        return SchoolShiftOut.model_validate(row)


@router.post("/shifts/{shift_id}/void-historical", response_model=SchoolShiftOut)
def void_historical_school_shift(
    organization_id: int,
    school_id: int,
    shift_id: int,
    payload: HistoricalCorrectionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolShiftOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.void_historical_school_shift(
            session,
            ctx,
            organization_id,
            school_id,
            shift_id,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
        )
        return SchoolShiftOut.model_validate(row)


@router.post("/shifts/{shift_id}/retire", response_model=SchoolShiftOut)
def retire_school_shift(
    organization_id: int,
    school_id: int,
    shift_id: int,
    payload: SchoolShiftRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolShiftOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.manage")
    with service_transaction(session):
        row = ext_svc.retire_school_shift(
            session,
            ctx,
            organization_id,
            school_id,
            shift_id,
            effective_to=payload.effective_to,
            expected_row_version=payload.expected_row_version,
        )
        return SchoolShiftOut.model_validate(row)


@router.get("/working-day-resolution", response_model=WorkingDayResolutionOut)
def resolve_working_day(
    organization_id: int,
    school_id: int,
    target_date: date = Query(...),
    campus_id: int | None = Query(default=None, ge=1),
    academic_year_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WorkingDayResolutionOut:
    ctx = _ctx(session, auth_session, organization_id, "academic.view")
    res = ext_svc.resolve_working_day_and_shifts(
        session,
        ctx,
        organization_id,
        school_id,
        target_date,
        campus_id=campus_id,
        academic_year_id=academic_year_id,
    )
    return WorkingDayResolutionOut.model_validate(res)
