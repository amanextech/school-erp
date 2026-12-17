"""REST endpoints for TRUST-016 (Trustees & Governing Body Register)."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.trust_governance_schemas import (
    AppointmentCancelIn,
    AppointmentCreateIn,
    AppointmentEndIn,
    AppointmentListOut,
    AppointmentOut,
    AppointmentUpdateIn,
    BodyCreateIn,
    BodyListOut,
    BodyOut,
    BodyUpdateIn,
    MemberCreateIn,
    MemberListOut,
    MemberOut,
    MemberUpdateIn,
    OptionsOut,
    RegisterBodyOut,
    RegisterOut,
    VersionIn,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.governance.models import BODY_TYPES
from app.organizations._guards import require_active_tenant_user
from app.trust_governance import service as register

router = APIRouter(
    prefix="/organizations/{organization_id}/governance-register",
    tags=["trust-governance"],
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
        platform_message="Platform operators use a support grant, not governance register administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _appointment_out(row, today: date) -> AppointmentOut:
    dto = AppointmentOut.model_validate(row)
    dto.tenure_state = register.tenure_state(row, today)
    return dto


@router.get("/options", response_model=OptionsOut)
def get_options(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OptionsOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        register._authorize(session, ctx, "trust_governance.view")
    return OptionsOut(
        body_types=sorted(BODY_TYPES),
        suggested_designations=list(register.SUGGESTED_DESIGNATIONS),
        cessation_kinds=list(register.CESSATION_KINDS),
        tenure_states=list(register.TENURE_STATES),
    )


@router.get("/overview", response_model=RegisterOut)
def get_register(
    organization_id: int,
    as_of: date | None = None,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RegisterOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        today, day, rows = register.register_as_of(session, ctx, organization_id, as_of=as_of)
        return RegisterOut(
            today=today,
            as_of=day,
            bodies=[
                RegisterBodyOut(
                    body=BodyOut.model_validate(item.body),
                    appointments=[_appointment_out(a, today) for a in item.appointments],
                )
                for item in rows
            ],
        )


# ── Bodies ───────────────────────────────────────────────────────────────────────────────────


@router.get("/bodies", response_model=BodyListOut)
def list_bodies(
    organization_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BodyListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        rows = register.list_bodies(session, ctx, organization_id, status=status_filter)
        return BodyListOut(items=[BodyOut.model_validate(r) for r in rows])


@router.post("/bodies", response_model=BodyOut, status_code=status.HTTP_201_CREATED)
def create_body(
    organization_id: int,
    payload: BodyCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BodyOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    with service_transaction(session):
        row = register.create_body(session, ctx, organization_id, **payload.model_dump())
        return BodyOut.model_validate(row)


@router.get("/bodies/{body_id}", response_model=BodyOut)
def get_body(
    organization_id: int,
    body_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BodyOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        return BodyOut.model_validate(register.get_body(session, ctx, organization_id, body_id))


@router.patch("/bodies/{body_id}", response_model=BodyOut)
def update_body(
    organization_id: int,
    body_id: int,
    payload: BodyUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BodyOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    fields = set(payload.model_fields_set) - {"expected_row_version"}
    with service_transaction(session):
        row = register.update_body(
            session,
            ctx,
            organization_id,
            body_id,
            expected_row_version=payload.expected_row_version,
            changes={name: getattr(payload, name) for name in fields},
        )
        return BodyOut.model_validate(row)


@router.post("/bodies/{body_id}/retire", response_model=BodyOut)
def retire_body(
    organization_id: int,
    body_id: int,
    payload: VersionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BodyOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    with service_transaction(session):
        row = register.retire_body(
            session, ctx, organization_id, body_id, expected_row_version=payload.expected_row_version
        )
        return BodyOut.model_validate(row)


# ── Members ──────────────────────────────────────────────────────────────────────────────────


@router.get("/members", response_model=MemberListOut)
def list_members(
    organization_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MemberListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        rows = register.list_members(session, ctx, organization_id, status=status_filter)
        return MemberListOut(items=[MemberOut.model_validate(r) for r in rows])


@router.post("/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def create_member(
    organization_id: int,
    payload: MemberCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MemberOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    with service_transaction(session):
        row = register.create_member(session, ctx, organization_id, **payload.model_dump())
        return MemberOut.model_validate(row)


@router.get("/members/{person_id}", response_model=MemberOut)
def get_member(
    organization_id: int,
    person_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MemberOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        return MemberOut.model_validate(register.get_member(session, ctx, organization_id, person_id))


@router.patch("/members/{person_id}", response_model=MemberOut)
def update_member(
    organization_id: int,
    person_id: int,
    payload: MemberUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MemberOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    fields = set(payload.model_fields_set) - {"expected_row_version"}
    with service_transaction(session):
        row = register.update_member(
            session,
            ctx,
            organization_id,
            person_id,
            expected_row_version=payload.expected_row_version,
            changes={name: getattr(payload, name) for name in fields},
        )
        return MemberOut.model_validate(row)


# ── Appointments ─────────────────────────────────────────────────────────────────────────────


@router.get("/appointments", response_model=AppointmentListOut)
def list_appointments(
    organization_id: int,
    body_id: int | None = Query(default=None, ge=1),
    person_id: int | None = Query(default=None, ge=1),
    state: str | None = Query(default=None, max_length=24),
    as_of: date | None = None,
    representatives_only: bool = False,
    office_bearers_only: bool = False,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AppointmentListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        rows = register.list_appointments(
            session,
            ctx,
            organization_id,
            body_id=body_id,
            person_id=person_id,
            state=state,
            as_of=as_of,
            representatives_only=representatives_only,
            office_bearers_only=office_bearers_only,
        )
        today = register._today(session, organization_id)
        return AppointmentListOut(items=[_appointment_out(r, today) for r in rows], as_of=as_of)


@router.post("/appointments", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def create_appointment(
    organization_id: int,
    payload: AppointmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AppointmentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    with service_transaction(session):
        row = register.create_appointment(session, ctx, organization_id, **payload.model_dump())
        return _appointment_out(row, register._today(session, organization_id))


@router.get("/appointments/{appointment_id}", response_model=AppointmentOut)
def get_appointment(
    organization_id: int,
    appointment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AppointmentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.view")
    with service_transaction(session):
        row = register.get_appointment(session, ctx, organization_id, appointment_id)
        return _appointment_out(row, register._today(session, organization_id))


@router.patch("/appointments/{appointment_id}", response_model=AppointmentOut)
def update_appointment(
    organization_id: int,
    appointment_id: int,
    payload: AppointmentUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AppointmentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    fields = set(payload.model_fields_set) - {"expected_row_version", "change_reason"}
    with service_transaction(session):
        row = register.update_appointment(
            session,
            ctx,
            organization_id,
            appointment_id,
            expected_row_version=payload.expected_row_version,
            changes={name: getattr(payload, name) for name in fields},
            change_reason=payload.change_reason,
        )
        return _appointment_out(row, register._today(session, organization_id))


@router.post("/appointments/{appointment_id}/end", response_model=AppointmentOut)
def end_appointment(
    organization_id: int,
    appointment_id: int,
    payload: AppointmentEndIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AppointmentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    with service_transaction(session):
        row = register.end_appointment(session, ctx, organization_id, appointment_id, **payload.model_dump())
        return _appointment_out(row, register._today(session, organization_id))


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel_appointment(
    organization_id: int,
    appointment_id: int,
    payload: AppointmentCancelIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AppointmentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_governance.manage")
    with service_transaction(session):
        row = register.cancel_appointment(session, ctx, organization_id, appointment_id, **payload.model_dump())
        return _appointment_out(row, register._today(session, organization_id))
