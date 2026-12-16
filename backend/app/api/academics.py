"""Academic Foundation REST endpoints (SCH-010, SCH-011, SCH-012, SCH-017, SCH-018)."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.academics import service as academic_service
from app.api.academic_schemas import (
    AcademicBoardListOut,
    AcademicCalendarEntryCreateIn,
    AcademicCalendarEntryListOut,
    AcademicCalendarEntryOut,
    AcademicCalendarEntryUpdateIn,
    AcademicClassCreateIn,
    AcademicClassListOut,
    AcademicClassOut,
    AcademicClassUpdateIn,
    AcademicDepartmentCreateIn,
    AcademicDepartmentListOut,
    AcademicDepartmentOut,
    AcademicDepartmentUpdateIn,
    AcademicLevelCreateIn,
    AcademicLevelListOut,
    AcademicLevelOut,
    AcademicLevelUpdateIn,
    AcademicProgressionPreviewOut,
    AcademicProgressionRuleActionIn,
    AcademicProgressionRuleCreateIn,
    AcademicProgressionRuleListOut,
    AcademicProgressionRuleOut,
    AcademicSectionCreateIn,
    AcademicSectionListOut,
    AcademicSectionOut,
    AcademicSectionUpdateIn,
    AcademicStreamCreateIn,
    AcademicStreamListOut,
    AcademicStreamOut,
    AcademicStreamUpdateIn,
    AcademicTemplateVersionListOut,
    AcademicTemplateVersionOut,
    AcademicTermCreateIn,
    AcademicTermListOut,
    AcademicTermOut,
    AcademicTermUpdateIn,
    AcademicYearCreateIn,
    AcademicYearLifecycleIn,
    AcademicYearListOut,
    AcademicYearOut,
    AcademicYearUpdateIn,
    SchoolAcademicConfigCreateIn,
    SchoolAcademicConfigDetailOut,
    SchoolAcademicConfigFromTemplateIn,
    SchoolAcademicConfigListOut,
    SchoolAcademicConfigOut,
    SchoolAcademicConfigTransitionIn,
    SchoolAcademicConfigUpdateIn,
)
from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.authn.models import AuthSession
from app.db.session import get_session

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["academics"],
    dependencies=[
        Depends(require_session_token),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


def _patch_kwargs(payload: Any, *fields: str) -> dict[str, Any]:
    return {f: getattr(payload, f) for f in fields if f in payload.model_fields_set}


# ---------------------------------------------------------------------------
# Boards & Starter Templates (SCH-010)
# ---------------------------------------------------------------------------

@router.get("/academic-boards", response_model=AcademicBoardListOut)
def list_academic_boards(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicBoardListOut:
    items = academic_service.list_boards_and_templates_for_user(
        session, auth_session.user_id, organization_id, school_id
    )
    return AcademicBoardListOut(items=items)


@router.get(
    "/academic-templates/{template_id}/versions",
    response_model=AcademicTemplateVersionListOut,
)
def list_academic_template_versions(
    organization_id: int,
    school_id: int,
    template_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicTemplateVersionListOut:
    items = academic_service.list_template_versions_for_user(
        session, auth_session.user_id, organization_id, school_id, template_id
    )
    return AcademicTemplateVersionListOut(
        items=[AcademicTemplateVersionOut.model_validate(i) for i in items]
    )


@router.post(
    "/academic-configs/from-template",
    response_model=SchoolAcademicConfigOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_config_from_template(
    organization_id: int,
    school_id: int,
    payload: SchoolAcademicConfigFromTemplateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAcademicConfigOut:
    cfg = academic_service.create_config_from_template_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        template_version_id=payload.template_version_id,
        config_code=payload.config_code,
        name=payload.name,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        activate=payload.activate,
    )
    return SchoolAcademicConfigOut.model_validate(cfg)


# ---------------------------------------------------------------------------
# School Academic Configurations & History (SCH-010, SCH-018)
# ---------------------------------------------------------------------------

@router.get("/academic-configs", response_model=SchoolAcademicConfigListOut)
def list_academic_configs(
    organization_id: int,
    school_id: int,
    config_status: str | None = Query(default=None, alias="status"),
    as_of: date | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAcademicConfigListOut:
    rows, total = academic_service.list_academic_configs_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        status=config_status,
        as_of=as_of,
        limit=limit,
        offset=offset,
    )
    return SchoolAcademicConfigListOut(
        items=[SchoolAcademicConfigOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/academic-configs",
    response_model=SchoolAcademicConfigOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_config(
    organization_id: int,
    school_id: int,
    payload: SchoolAcademicConfigCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAcademicConfigOut:
    cfg = academic_service.create_academic_config_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_code=payload.config_code,
        name=payload.name,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        source_config_id=payload.source_config_id,
        source_board_id=payload.source_board_id,
    )
    return SchoolAcademicConfigOut.model_validate(cfg)


@router.get("/academic-configs/{config_id}", response_model=SchoolAcademicConfigDetailOut)
def get_academic_config_detail(
    organization_id: int,
    school_id: int,
    config_id: int,
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAcademicConfigDetailOut:
    detail = academic_service.get_academic_config_detail_for_user(
        session, auth_session.user_id, organization_id, school_id, config_id, as_of=as_of
    )
    return SchoolAcademicConfigDetailOut(
        config=SchoolAcademicConfigOut.model_validate(detail["config"]),
        levels=[AcademicLevelOut.model_validate(x) for x in detail["levels"]],
        streams=[AcademicStreamOut.model_validate(x) for x in detail["streams"]],
        classes=[AcademicClassOut.model_validate(x) for x in detail["classes"]],
        sections=[AcademicSectionOut.model_validate(x) for x in detail["sections"]],
    )


@router.patch("/academic-configs/{config_id}", response_model=SchoolAcademicConfigOut)
def update_academic_config(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: SchoolAcademicConfigUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAcademicConfigOut:
    cfg = academic_service.update_academic_config_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "effective_from", "effective_to"),
    )
    return SchoolAcademicConfigOut.model_validate(cfg)


@router.post("/academic-configs/{config_id}/activate", response_model=SchoolAcademicConfigOut)
def activate_academic_config(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: SchoolAcademicConfigTransitionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAcademicConfigOut:
    cfg = academic_service.transition_academic_config_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        action="ACTIVATE",
        expected_row_version=payload.expected_row_version,
    )
    return SchoolAcademicConfigOut.model_validate(cfg)


@router.post("/academic-configs/{config_id}/archive", response_model=SchoolAcademicConfigOut)
def archive_academic_config(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: SchoolAcademicConfigTransitionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAcademicConfigOut:
    cfg = academic_service.transition_academic_config_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        action="ARCHIVE",
        expected_row_version=payload.expected_row_version,
    )
    return SchoolAcademicConfigOut.model_validate(cfg)


# ---------------------------------------------------------------------------
# Academic Years, Terms & Calendars (SCH-011)
# ---------------------------------------------------------------------------

@router.get("/academic-years", response_model=AcademicYearListOut)
def list_academic_years(
    organization_id: int,
    school_id: int,
    year_status: str | None = Query(default=None, alias="status"),
    as_of: date | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicYearListOut:
    rows, total = academic_service.list_academic_years_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        status=year_status,
        as_of=as_of,
        limit=limit,
        offset=offset,
    )
    return AcademicYearListOut(
        items=[AcademicYearOut(**r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/academic-years",
    response_model=AcademicYearOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_year(
    organization_id: int,
    school_id: int,
    payload: AcademicYearCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicYearOut:
    year = academic_service.create_academic_year_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        year_code=payload.year_code,
        name=payload.name,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        academic_config_id=payload.academic_config_id,
        calendar_settings_json=payload.calendar_settings_json,
    )
    return AcademicYearOut(**year)


@router.get("/academic-years/{year_id}", response_model=AcademicYearOut)
def get_academic_year(
    organization_id: int,
    school_id: int,
    year_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicYearOut:
    year = academic_service.get_academic_year_for_user(
        session, auth_session.user_id, organization_id, school_id, year_id
    )
    return AcademicYearOut(**year)


@router.patch("/academic-years/{year_id}", response_model=AcademicYearOut)
def update_academic_year(
    organization_id: int,
    school_id: int,
    year_id: int,
    payload: AcademicYearUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicYearOut:
    year = academic_service.update_academic_year_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        year_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "starts_on", "ends_on", "academic_config_id", "calendar_settings_json"),
    )
    return AcademicYearOut(**year)


@router.post("/academic-years/{year_id}/lifecycle", response_model=AcademicYearOut)
def transition_academic_year(
    organization_id: int,
    school_id: int,
    year_id: int,
    payload: AcademicYearLifecycleIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicYearOut:
    year = academic_service.transition_academic_year_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        year_id,
        action=payload.action,
        expected_row_version=payload.expected_row_version,
    )
    return AcademicYearOut(**year)


@router.get("/academic-years/{year_id}/terms", response_model=AcademicTermListOut)
def list_academic_terms(
    organization_id: int,
    school_id: int,
    year_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicTermListOut:
    items = academic_service.list_terms_for_user(
        session, auth_session.user_id, organization_id, school_id, year_id
    )
    return AcademicTermListOut(items=[AcademicTermOut.model_validate(i) for i in items])


@router.post(
    "/academic-years/{year_id}/terms",
    response_model=AcademicTermOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_term(
    organization_id: int,
    school_id: int,
    year_id: int,
    payload: AcademicTermCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicTermOut:
    term = academic_service.create_term_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        year_id,
        term_code=payload.term_code,
        name=payload.name,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        display_order=payload.display_order,
    )
    return AcademicTermOut.model_validate(term)


@router.patch("/academic-years/{year_id}/terms/{term_id}", response_model=AcademicTermOut)
def update_academic_term(
    organization_id: int,
    school_id: int,
    year_id: int,
    term_id: int,
    payload: AcademicTermUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicTermOut:
    term = academic_service.update_term_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        year_id,
        term_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "display_order", "starts_on", "ends_on", "status"),
    )
    return AcademicTermOut.model_validate(term)


@router.get(
    "/academic-years/{year_id}/calendar-entries",
    response_model=AcademicCalendarEntryListOut,
)
def list_academic_calendar_entries(
    organization_id: int,
    school_id: int,
    year_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCalendarEntryListOut:
    items = academic_service.list_calendar_entries_for_user(
        session, auth_session.user_id, organization_id, school_id, year_id
    )
    return AcademicCalendarEntryListOut(
        items=[AcademicCalendarEntryOut.model_validate(i) for i in items]
    )


@router.post(
    "/academic-years/{year_id}/calendar-entries",
    response_model=AcademicCalendarEntryOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_calendar_entry(
    organization_id: int,
    school_id: int,
    year_id: int,
    payload: AcademicCalendarEntryCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCalendarEntryOut:
    entry = academic_service.create_calendar_entry_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        year_id,
        title=payload.title,
        entry_type=payload.entry_type,
        starts_on=payload.starts_on,
        ends_on=payload.ends_on,
        academic_term_id=payload.academic_term_id,
        entry_code=payload.entry_code,
        description=payload.description,
        is_working_day=payload.is_working_day,
    )
    return AcademicCalendarEntryOut.model_validate(entry)


@router.patch(
    "/academic-years/{year_id}/calendar-entries/{entry_id}",
    response_model=AcademicCalendarEntryOut,
)
def update_academic_calendar_entry(
    organization_id: int,
    school_id: int,
    year_id: int,
    entry_id: int,
    payload: AcademicCalendarEntryUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicCalendarEntryOut:
    entry = academic_service.update_calendar_entry_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        year_id,
        entry_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "title", "entry_type", "starts_on", "ends_on", "description", "is_working_day", "status"),
    )
    return AcademicCalendarEntryOut.model_validate(entry)


# ---------------------------------------------------------------------------
# Departments (SCH-017)
# ---------------------------------------------------------------------------

@router.get("/academic-departments", response_model=AcademicDepartmentListOut)
def list_academic_departments(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicDepartmentListOut:
    items = academic_service.list_departments_for_user(
        session, auth_session.user_id, organization_id, school_id
    )
    return AcademicDepartmentListOut(
        items=[AcademicDepartmentOut.model_validate(i) for i in items]
    )


@router.post(
    "/academic-departments",
    response_model=AcademicDepartmentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_department(
    organization_id: int,
    school_id: int,
    payload: AcademicDepartmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicDepartmentOut:
    dept = academic_service.create_department_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        department_code=payload.department_code,
        name=payload.name,
        description=payload.description,
        display_order=payload.display_order,
    )
    return AcademicDepartmentOut.model_validate(dept)


@router.patch("/academic-departments/{department_id}", response_model=AcademicDepartmentOut)
def update_academic_department(
    organization_id: int,
    school_id: int,
    department_id: int,
    payload: AcademicDepartmentUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicDepartmentOut:
    dept = academic_service.update_department_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        department_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "description", "display_order", "status"),
    )
    return AcademicDepartmentOut.model_validate(dept)


# ---------------------------------------------------------------------------
# Configurable Hierarchy: Streams, Levels, Classes, Sections (SCH-012, SCH-017, SCH-018)
# ---------------------------------------------------------------------------

@router.get("/academic-configs/{config_id}/streams", response_model=AcademicStreamListOut)
def list_academic_streams(
    organization_id: int,
    school_id: int,
    config_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicStreamListOut:
    items = academic_service.list_streams_for_user(
        session, auth_session.user_id, organization_id, school_id, config_id
    )
    return AcademicStreamListOut(items=[AcademicStreamOut.model_validate(i) for i in items])


@router.post(
    "/academic-configs/{config_id}/streams",
    response_model=AcademicStreamOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_stream(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: AcademicStreamCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicStreamOut:
    stream = academic_service.create_stream_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        stream_code=payload.stream_code,
        name=payload.name,
        department_id=payload.department_id,
        display_order=payload.display_order,
    )
    return AcademicStreamOut.model_validate(stream)


@router.patch(
    "/academic-configs/{config_id}/streams/{stream_id}",
    response_model=AcademicStreamOut,
)
def update_academic_stream(
    organization_id: int,
    school_id: int,
    config_id: int,
    stream_id: int,
    payload: AcademicStreamUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicStreamOut:
    stream = academic_service.update_stream_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        stream_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "department_id", "display_order", "status"),
    )
    return AcademicStreamOut.model_validate(stream)


@router.get("/academic-configs/{config_id}/levels", response_model=AcademicLevelListOut)
def list_academic_levels(
    organization_id: int,
    school_id: int,
    config_id: int,
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicLevelListOut:
    items = academic_service.list_levels_for_user(
        session, auth_session.user_id, organization_id, school_id, config_id, as_of=as_of
    )
    return AcademicLevelListOut(items=[AcademicLevelOut.model_validate(i) for i in items])


@router.post(
    "/academic-configs/{config_id}/levels",
    response_model=AcademicLevelOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_level(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: AcademicLevelCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicLevelOut:
    level = academic_service.create_level_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        level_code=payload.level_code,
        name=payload.name,
        parent_level_id=payload.parent_level_id,
        display_order=payload.display_order,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )
    return AcademicLevelOut.model_validate(level)


@router.patch(
    "/academic-configs/{config_id}/levels/{level_id}",
    response_model=AcademicLevelOut,
)
def update_academic_level(
    organization_id: int,
    school_id: int,
    config_id: int,
    level_id: int,
    payload: AcademicLevelUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicLevelOut:
    level = academic_service.update_level_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        level_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "parent_level_id", "display_order", "effective_from", "effective_to", "status"),
    )
    return AcademicLevelOut.model_validate(level)


@router.get("/academic-configs/{config_id}/classes", response_model=AcademicClassListOut)
def list_academic_classes(
    organization_id: int,
    school_id: int,
    config_id: int,
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicClassListOut:
    items = academic_service.list_classes_for_user(
        session, auth_session.user_id, organization_id, school_id, config_id, as_of=as_of
    )
    return AcademicClassListOut(items=[AcademicClassOut.model_validate(i) for i in items])


@router.post(
    "/academic-configs/{config_id}/classes",
    response_model=AcademicClassOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_class(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: AcademicClassCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicClassOut:
    cls = academic_service.create_class_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        class_code=payload.class_code,
        name=payload.name,
        level_id=payload.level_id,
        department_id=payload.department_id,
        display_order=payload.display_order,
        allows_streams=payload.allows_streams,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )
    return AcademicClassOut.model_validate(cls)


@router.patch(
    "/academic-configs/{config_id}/classes/{class_id}",
    response_model=AcademicClassOut,
)
def update_academic_class(
    organization_id: int,
    school_id: int,
    config_id: int,
    class_id: int,
    payload: AcademicClassUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicClassOut:
    cls = academic_service.update_class_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        class_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "level_id", "department_id", "display_order", "allows_streams", "effective_from", "effective_to", "status"),
    )
    return AcademicClassOut.model_validate(cls)


@router.get("/academic-configs/{config_id}/sections", response_model=AcademicSectionListOut)
def list_academic_sections(
    organization_id: int,
    school_id: int,
    config_id: int,
    class_id: int | None = Query(default=None),
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicSectionListOut:
    items = academic_service.list_sections_for_user(
        session, auth_session.user_id, organization_id, school_id, config_id, class_id=class_id, as_of=as_of
    )
    return AcademicSectionListOut(items=[AcademicSectionOut.model_validate(i) for i in items])


@router.post(
    "/academic-configs/{config_id}/sections",
    response_model=AcademicSectionOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_section(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: AcademicSectionCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicSectionOut:
    sec = academic_service.create_section_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        class_id=payload.class_id,
        section_code=payload.section_code,
        name=payload.name,
        stream_id=payload.stream_id,
        display_order=payload.display_order,
        capacity=payload.capacity,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )
    return AcademicSectionOut.model_validate(sec)


@router.patch(
    "/academic-configs/{config_id}/sections/{section_id}",
    response_model=AcademicSectionOut,
)
def update_academic_section(
    organization_id: int,
    school_id: int,
    config_id: int,
    section_id: int,
    payload: AcademicSectionUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicSectionOut:
    sec = academic_service.update_section_for_user(
        session,
        auth_session.user_id,
        organization_id,
        school_id,
        config_id,
        section_id,
        expected_row_version=payload.expected_row_version,
        **_patch_kwargs(payload, "name", "stream_id", "display_order", "capacity", "effective_from", "effective_to", "status"),
    )
    return AcademicSectionOut.model_validate(sec)


@router.get("/academic-progression-rules", response_model=AcademicProgressionRuleListOut)
def list_academic_progression_rules(
    organization_id: int,
    school_id: int,
    config_id: int | None = Query(default=None),
    source_class_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicProgressionRuleListOut:
    items = academic_service.list_progression_rules_for_user(
        session,
        user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        source_class_id=source_class_id,
        status=status_filter,
    )
    return AcademicProgressionRuleListOut(items=items)


@router.post(
    "/academic-progression-rules",
    response_model=AcademicProgressionRuleOut,
    status_code=status.HTTP_201_CREATED,
)
def create_academic_progression_rule(
    organization_id: int,
    school_id: int,
    payload: AcademicProgressionRuleCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicProgressionRuleOut:
    row = academic_service.create_progression_rule_for_user(
        session,
        user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        config_id=payload.config_id,
        rule_name=payload.rule_name,
        source_class_id=payload.source_class_id,
        source_stream_id=payload.source_stream_id,
        outcome_type=payload.outcome_type,
        target_class_id=payload.target_class_id,
        target_stream_id=payload.target_stream_id,
        is_default=payload.is_default,
        requires_approval=payload.requires_approval,
        criteria_json=payload.criteria_json,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
    )
    return AcademicProgressionRuleOut.model_validate(row)


@router.post(
    "/academic-progression-rules/{rule_id}/activate",
    response_model=AcademicProgressionRuleOut,
)
def activate_academic_progression_rule(
    organization_id: int,
    school_id: int,
    rule_id: int,
    payload: AcademicProgressionRuleActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicProgressionRuleOut:
    row = academic_service.activate_progression_rule_for_user(
        session,
        user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        rule_id=rule_id,
        expected_row_version=payload.expected_row_version,
    )
    return AcademicProgressionRuleOut.model_validate(row)


@router.post(
    "/academic-progression-rules/{rule_id}/retire",
    response_model=AcademicProgressionRuleOut,
)
def retire_academic_progression_rule(
    organization_id: int,
    school_id: int,
    rule_id: int,
    payload: AcademicProgressionRuleActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicProgressionRuleOut:
    row = academic_service.retire_progression_rule_for_user(
        session,
        user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        rule_id=rule_id,
        expected_row_version=payload.expected_row_version,
    )
    return AcademicProgressionRuleOut.model_validate(row)


@router.get("/academic-progression-rules/preview", response_model=AcademicProgressionPreviewOut)
def preview_academic_progression(
    organization_id: int,
    school_id: int,
    config_id: int = Query(ge=1),
    source_class_id: int = Query(ge=1),
    source_stream_id: int | None = Query(default=None, ge=1),
    as_of: date = Query(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicProgressionPreviewOut:
    result = academic_service.resolve_progression_for_user(
        session,
        user_id=auth_session.user_id,
        organization_id=organization_id,
        school_id=school_id,
        config_id=config_id,
        source_class_id=source_class_id,
        source_stream_id=source_stream_id,
        as_of=as_of,
    )
    return AcademicProgressionPreviewOut(
        config_id=result["config_id"],
        source_class_id=result["source_class_id"],
        source_stream_id=result["source_stream_id"],
        as_of=result["as_of"],
        default_rule=(
            AcademicProgressionRuleOut.model_validate(result["default_rule"])
            if result["default_rule"] is not None
            else None
        ),
        available_pathways=[
            AcademicProgressionRuleOut.model_validate(r) for r in result["available_pathways"]
        ],
    )
