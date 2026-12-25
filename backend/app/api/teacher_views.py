"""HTTP API for the teacher view, record exceptions and contact settings (RBAC-014-R2 S3-S6).

Every response model lists exactly the fields it may carry.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
)
from app.authn.models import AuthSession
from app.db.session import get_authority_session, get_session
from app.organizations._guards import require_active_tenant_user
from app.teaching import contacts, exceptions, views


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/organizations",
    tags=["teacher-views"],
    dependencies=[
        Depends(require_authenticated_session),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
        Depends(_no_store),
    ],
)

BASE = "/{organization_id}/schools/{school_id}"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TeacherOut(BaseModel):
    teacher_name: str
    responsibility: Literal["CLASS_TEACHER", "SUBJECT_TEACHER"]
    section_id: int | None
    subject_id: int | None
    subject_name: str | None
    left_school: bool | None
    work_email: str | None
    work_phone: str | None
    starts_on: date
    ends_on: date


class PastTeacherOut(TeacherOut):
    class_id: int


class MyClassOut(BaseModel):
    academic_year_id: int
    class_id: int
    class_name: str | None
    section_id: int | None
    section_name: str | None
    my_responsibilities: list[str]
    teachers: list[TeacherOut]


class MyClassListOut(BaseModel):
    items: list[MyClassOut]


class ClassStudentOut(BaseModel):
    student_id: int
    full_name: str | None
    academic_year_id: int
    class_id: int
    section_id: int | None


class ClassStudentPageOut(BaseModel):
    total: int
    items: list[ClassStudentOut]


class SubjectRefOut(BaseModel):
    subject_id: int
    name: str | None


class TeacherStudentOut(BaseModel):
    student_id: int
    full_name: str
    preferred_name: str | None
    date_of_birth: date | None
    gender: str | None
    admission_no: str | None
    academic_year_id: int
    class_id: int
    class_name: str | None
    section_id: int | None
    section_name: str | None
    subjects: list[SubjectRefOut]
    teachers: list[TeacherOut]


class TeacherGuardianOut(BaseModel):
    name: str
    relationship_type: str
    mobile_number: str | None
    email: str | None
    contact_status: Literal["AVAILABLE", "RESTRICTED", "NOT_ENABLED", "NOT_PERMITTED"]


class TeacherGuardianListOut(BaseModel):
    items: list[TeacherGuardianOut]


class HistoryYearOut(BaseModel):
    academic_year_id: int
    year_code: str
    name: str
    status: str
    starts_on: date
    ends_on: date


class HistoryYearListOut(BaseModel):
    items: list[HistoryYearOut]


class HistoryPlacementOut(BaseModel):
    class_id: int
    class_name: str | None
    section_id: int | None
    section_name: str | None
    from_date: date
    to_date: date | None


class HistoryStudentOut(BaseModel):
    student_id: int
    full_name: str | None
    academic_year_id: int
    placements: list[HistoryPlacementOut]
    subjects: list[SubjectRefOut]
    teachers: list[TeacherOut]


class PastTeacherListOut(BaseModel):
    items: list[PastTeacherOut]


class RecordAccessIn(_In):
    membership_id: int = Field(ge=1)
    effect: Literal["ALLOW", "DENY"]
    target_kind: Literal["CLASS", "SECTION", "STUDENT"]
    academic_year_id: int | None = Field(default=None, ge=1)
    class_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    student_id: int | None = Field(default=None, ge=1)
    starts_on: date | None = None
    ends_on: date | None = None
    reason: str = Field(min_length=1, max_length=500)


class RecordAccessRevokeIn(_In):
    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class RecordAccessOut(BaseModel):
    id: int
    school_id: int
    membership_id: int
    effect: str
    target_kind: str
    academic_year_id: int | None
    class_id: int | None
    section_id: int | None
    student_id: int | None
    starts_on: date
    ends_on: date | None
    state: str
    reason: str
    revoke_reason: str | None
    row_version: int


class RecordAccessListOut(BaseModel):
    items: list[RecordAccessOut]


class TeacherAccessSettingIn(_In):
    guardian_contacts_enabled: bool
    restrictions_reviewed: bool
    expected_row_version: int = Field(ge=0)


class TeacherAccessSettingOut(BaseModel):
    school_id: int
    guardian_contacts_enabled: bool
    reviewed_at: datetime | None
    reviewed_by_user_id: int | None
    row_version: int


class WorkContactIn(_In):
    work_email: str | None = Field(default=None, max_length=254)
    work_phone: str | None = Field(default=None, max_length=32)


class WorkContactOut(BaseModel):
    membership_id: int
    work_email: str | None
    work_phone: str | None


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str):
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators cannot use School teaching records.",
        correlation_id=str(uuid.uuid4()),
    )


# --- current view -------------------------------------------------------------------------------


@router.get(BASE + "/my-classes", response_model=MyClassListOut)
def list_my_classes(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.classes")
    return {"items": views.my_classes(session, ctx, organization_id, school_id)}


@router.get(BASE + "/my-students", response_model=ClassStudentPageOut)
def list_my_students(
    organization_id: int,
    school_id: int,
    class_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.students")
    return views.my_students(
        session, ctx, organization_id, school_id,
        class_id=class_id, section_id=section_id, limit=limit, offset=offset,
    )


@router.get(BASE + "/my-students/{student_id}", response_model=TeacherStudentOut)
def get_my_student(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.student")
    return views.my_student(session, ctx, organization_id, school_id, student_id)


@router.get(BASE + "/my-students/{student_id}/guardians", response_model=TeacherGuardianListOut)
def list_my_student_guardians(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.guardians")
    return views.my_student_guardians(session, ctx, organization_id, school_id, student_id)


# --- history ------------------------------------------------------------------------------------


@router.get(BASE + "/academic-history/years", response_model=HistoryYearListOut)
def list_history_years(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.history_years")
    return {"items": views.history_years(session, ctx, organization_id, school_id)}


@router.get(
    BASE + "/academic-history/years/{academic_year_id}/students", response_model=ClassStudentPageOut
)
def list_history_students(
    organization_id: int,
    school_id: int,
    academic_year_id: int,
    class_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.history_students")
    return views.history_students(
        session, ctx, organization_id, school_id, academic_year_id,
        class_id=class_id, section_id=section_id, limit=limit, offset=offset,
    )


@router.get(
    BASE + "/academic-history/years/{academic_year_id}/students/{student_id}",
    response_model=HistoryStudentOut,
)
def get_history_student(
    organization_id: int,
    school_id: int,
    academic_year_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.history_student")
    return views.history_student(session, ctx, organization_id, school_id, academic_year_id, student_id)


@router.get(
    BASE + "/academic-history/years/{academic_year_id}/teachers", response_model=PastTeacherListOut
)
def list_history_teachers(
    organization_id: int,
    school_id: int,
    academic_year_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_view.history_teachers")
    return {"items": views.history_teachers(session, ctx, organization_id, school_id, academic_year_id)}


# --- record exceptions --------------------------------------------------------------------------


@router.get(BASE + "/record-access", response_model=RecordAccessListOut)
def list_record_access(
    organization_id: int,
    school_id: int,
    membership_id: int | None = Query(default=None, ge=1),
    include_revoked: bool = False,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "record_access.list")
    return exceptions.list_record_access(
        session, ctx, school_id=school_id, membership_id=membership_id,
        include_revoked=include_revoked, limit=limit, offset=offset,
    )


@router.post(
    BASE + "/record-access", response_model=RecordAccessOut, status_code=status.HTTP_201_CREATED
)
def grant_record_access(
    organization_id: int,
    school_id: int,
    payload: RecordAccessIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_authority_session),
):
    ctx = _ctx(session, auth_session, organization_id, "record_access.grant")
    return exceptions.grant_record_access(session, ctx, school_id=school_id, **payload.model_dump())


@router.post(BASE + "/record-access/{record_access_id}/revoke", response_model=RecordAccessOut)
def revoke_record_access(
    organization_id: int,
    school_id: int,
    record_access_id: int,
    payload: RecordAccessRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_authority_session),
):
    ctx = _ctx(session, auth_session, organization_id, "record_access.revoke")
    return exceptions.revoke_record_access(
        session, ctx, school_id=school_id, record_access_id=record_access_id, **payload.model_dump()
    )


# --- contact settings ---------------------------------------------------------------------------


@router.get(BASE + "/teacher-access-setting", response_model=TeacherAccessSettingOut)
def get_teacher_access_setting(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_access_setting.read")
    return contacts.get_setting(session, ctx, school_id=school_id)


@router.put(BASE + "/teacher-access-setting", response_model=TeacherAccessSettingOut)
def update_teacher_access_setting(
    organization_id: int,
    school_id: int,
    payload: TeacherAccessSettingIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_authority_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teacher_access_setting.update")
    return contacts.update_setting(session, ctx, school_id=school_id, **payload.model_dump())


@router.get(BASE + "/teaching-staff/{membership_id}/work-contact", response_model=WorkContactOut)
def get_staff_work_contact(
    organization_id: int,
    school_id: int,
    membership_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "staff_work_contact.read")
    return contacts.get_work_contact(session, ctx, school_id=school_id, membership_id=membership_id)


@router.put(BASE + "/teaching-staff/{membership_id}/work-contact", response_model=WorkContactOut)
def set_staff_work_contact(
    organization_id: int,
    school_id: int,
    membership_id: int,
    payload: WorkContactIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_authority_session),
):
    ctx = _ctx(session, auth_session, organization_id, "staff_work_contact.update")
    return contacts.set_work_contact(
        session, ctx, school_id=school_id, membership_id=membership_id, **payload.model_dump()
    )
