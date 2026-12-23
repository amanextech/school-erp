"""HTTP API for teaching assignments (RBAC-014-R2-S1). No route gives access to a student."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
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
from app.teaching import service

router = APIRouter(
    prefix="/organizations",
    tags=["teaching-assignments"],
    dependencies=[
        Depends(require_authenticated_session),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)

BASE = "/{organization_id}/schools/{school_id}/teaching-assignments"

Responsibility = Literal["CLASS_TEACHER", "SUBJECT_TEACHER"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TeachingAssignmentCreateIn(_In):
    membership_id: int = Field(ge=1)
    academic_year_id: int = Field(ge=1)
    responsibility: Responsibility
    class_id: int = Field(ge=1)
    section_id: int | None = Field(default=None, ge=1)
    subject_id: int | None = Field(default=None, ge=1)
    starts_on: date | None = None
    ends_on: date | None = None
    teacher_name: str | None = Field(default=None, min_length=1, max_length=201)
    reason: str = Field(min_length=1, max_length=500)


class TeachingHistoryIn(_In):
    membership_id: int | None = Field(default=None, ge=1)
    academic_year_id: int = Field(ge=1)
    responsibility: Responsibility
    class_id: int = Field(ge=1)
    section_id: int | None = Field(default=None, ge=1)
    subject_id: int | None = Field(default=None, ge=1)
    starts_on: date
    ends_on: date
    teacher_name: str | None = Field(default=None, min_length=1, max_length=201)
    reason: str = Field(min_length=1, max_length=500)


class TeachingAssignmentCloseIn(_In):
    expected_row_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class TeachingAssignmentOut(BaseModel):
    id: int
    school_id: int
    membership_id: int | None
    teacher_name: str
    staff_active: bool
    academic_year_id: int
    responsibility: Responsibility
    class_id: int
    section_id: int | None
    subject_id: int | None
    starts_on: date
    ends_on: date
    status: Literal["ACTIVE", "ENDED", "CANCELLED"]
    state: Literal["SCHEDULED", "CURRENT", "EXPIRED", "ENDED", "CANCELLED"]
    reason: str
    end_code: Literal["ADMINISTRATIVE", "LEFT_SCHOOL", "BACK_ENTRY"] | None
    end_reason: str | None
    row_version: int


class TeachingAssignmentListOut(BaseModel):
    items: list[TeachingAssignmentOut]
    total: int


class TeachingStaffOut(BaseModel):
    membership_id: int
    teacher_name: str | None


class TeachingStaffListOut(BaseModel):
    items: list[TeachingStaffOut]
    total: int


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str):
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators cannot manage teaching assignments.",
        correlation_id=str(uuid.uuid4()),
    )


@router.get(BASE, response_model=TeachingAssignmentListOut)
def list_teaching_assignments(
    organization_id: int,
    school_id: int,
    academic_year_id: int | None = Query(default=None, ge=1),
    class_id: int | None = Query(default=None, ge=1),
    membership_id: int | None = Query(default=None, ge=1),
    include_closed: bool = False,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teaching_assignment.list")
    items, total = service.list_assignments(
        session, ctx, school_id=school_id, academic_year_id=academic_year_id, class_id=class_id,
        membership_id=membership_id, include_closed=include_closed, limit=limit, offset=offset,
    )
    return {"items": items, "total": total}


@router.get("/{organization_id}/schools/{school_id}/teaching-staff", response_model=TeachingStaffListOut)
def list_teaching_staff(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teaching_assignment.staff")
    items = service.eligible_staff(session, ctx, school_id=school_id)
    return {"items": items, "total": len(items)}


@router.post(BASE, status_code=status.HTTP_201_CREATED, response_model=TeachingAssignmentOut)
def create_teaching_assignment(
    organization_id: int,
    school_id: int,
    payload: TeachingAssignmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
):
    ctx = _ctx(authority_session, auth_session, organization_id, "teaching_assignment.create")
    return service.create_assignment(authority_session, ctx, school_id=school_id, **payload.model_dump())


@router.post(BASE + "/history", status_code=status.HTTP_201_CREATED, response_model=TeachingAssignmentOut)
def record_teaching_history(
    organization_id: int,
    school_id: int,
    payload: TeachingHistoryIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
):
    ctx = _ctx(authority_session, auth_session, organization_id, "teaching_assignment.back_entry")
    return service.record_history(authority_session, ctx, school_id=school_id, **payload.model_dump())


@router.get(BASE + "/{assignment_id}", response_model=TeachingAssignmentOut)
def get_teaching_assignment(
    organization_id: int,
    school_id: int,
    assignment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "teaching_assignment.get")
    return service.get_assignment(session, ctx, school_id=school_id, assignment_id=assignment_id)


@router.post(BASE + "/{assignment_id}/end", response_model=TeachingAssignmentOut)
def end_teaching_assignment(
    organization_id: int,
    school_id: int,
    assignment_id: int,
    payload: TeachingAssignmentCloseIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
):
    ctx = _ctx(authority_session, auth_session, organization_id, "teaching_assignment.end")
    return service.end_assignment(
        authority_session, ctx, school_id=school_id, assignment_id=assignment_id, **payload.model_dump()
    )


@router.post(BASE + "/{assignment_id}/cancel", response_model=TeachingAssignmentOut)
def cancel_teaching_assignment(
    organization_id: int,
    school_id: int,
    assignment_id: int,
    payload: TeachingAssignmentCloseIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
):
    ctx = _ctx(authority_session, auth_session, organization_id, "teaching_assignment.cancel")
    return service.cancel_assignment(
        authority_session, ctx, school_id=school_id, assignment_id=assignment_id, **payload.model_dump()
    )
