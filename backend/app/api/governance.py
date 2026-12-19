"""REST endpoints for SCH-021 (Regulatory Profile & Identifiers), SCH-022 (Affiliations), and SCH-028 (Committees)."""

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
from app.api.governance_schemas import (
    InstitutionalAppointmentCreateIn,
    InstitutionalAppointmentEndIn,
    InstitutionalAppointmentListOut,
    InstitutionalAppointmentOut,
    InstitutionalBodyCreateIn,
    InstitutionalBodyListOut,
    InstitutionalBodyOut,
    InstitutionalBodyUpdateIn,
    InstitutionalIdentifierCreateIn,
    InstitutionalIdentifierListOut,
    InstitutionalIdentifierOut,
    InstitutionalIdentifierRetireIn,
    InstitutionalIdentifierVerifyIn,
    InstitutionalPersonCreateIn,
    InstitutionalPersonListOut,
    InstitutionalPersonOut,
    SchoolAffiliationActionIn,
    SchoolAffiliationCreateIn,
    SchoolAffiliationListOut,
    SchoolAffiliationOut,
    SchoolAffiliationRenewIn,
    SchoolAffiliationVerifyIn,
    SchoolRegulatoryOverviewOut,
    SchoolRegulatoryProfileOut,
    SchoolRegulatoryProfileUpsertIn,
    SchoolRegulatoryProfileVerifyIn,
)
from app.authn.models import AuthSession
from app.authz.access import resolve
from app.authz.access import resolve
from app.authz.context import AuthContext, ScopeType
from app.db.session import get_session
from app.legal_entity import service as legal_entity
from app.db.transaction import service_transaction
from app.errors import InvalidInput
from app.governance import service as gov_service
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["school-governance"],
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
        platform_message="Platform operators use a support grant, not school governance administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _may_reveal(session: Session, ctx: AuthContext, school_id: int) -> bool:
    """Sensitive values are whole only for those who manage or verify them, as on the Trust register."""
    access = resolve(session, ctx)
    return access.allows("school_regulatory.manage", school_id) or access.allows("school_regulatory.verify", school_id)


def _masked(dto: InstitutionalIdentifierOut, reveal: bool) -> InstitutionalIdentifierOut:
    if not reveal and legal_entity.is_sensitive_identifier(dto.identifier_type, dto.sensitivity):
        dto.identifier_value = legal_entity.mask_identifier(dto.identifier_type, dto.identifier_value, dto.sensitivity)
        dto.value_masked = True
    return dto


def _identifier_out(session: Session, organization_id: int, school_id: int, row) -> InstitutionalIdentifierOut:
    """The answer to a change: the caller manages or verifies, so the value is whole."""
    today = gov_service._today_for(session, organization_id, school_id)
    dto = InstitutionalIdentifierOut.model_validate(row)
    dto.effective_status = gov_service.identifier_effective_status(row, today)
    return dto


def _affiliation_out(session: Session, organization_id: int, school_id: int, row) -> SchoolAffiliationOut:
    today = gov_service._today_for(session, organization_id, school_id)
    dto = SchoolAffiliationOut.model_validate(row)
    dto.effective_status = gov_service.affiliation_effective_status(row, today)
    return dto


# ── SCH-021: Regulatory Profile & Identifiers ───────────────────────────────────────────────


@router.get("/regulatory-profile", response_model=SchoolRegulatoryOverviewOut)
def get_regulatory_profile(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolRegulatoryOverviewOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.view")
    data = gov_service.get_regulatory_profile(session, ctx, organization_id, school_id)
    return SchoolRegulatoryOverviewOut(
        profile=(
            SchoolRegulatoryProfileOut.model_validate(data["profile"])
            if data["profile"] is not None
            else None
        ),
        derived_academic_levels=data["derived_academic_levels"],
        identifiers=[
            _masked(InstitutionalIdentifierOut.model_validate(x), _may_reveal(session, ctx, school_id))
            for x in data["identifiers"]
        ],
    )


@router.put("/regulatory-profile", response_model=SchoolRegulatoryProfileOut)
def upsert_regulatory_profile(
    organization_id: int,
    school_id: int,
    payload: SchoolRegulatoryProfileUpsertIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolRegulatoryProfileOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = gov_service.upsert_regulatory_profile(
            session,
            ctx,
            organization_id,
            school_id,
            establishment_precision=payload.establishment_precision,
            establishment_year=payload.establishment_year,
            establishment_date=payload.establishment_date,
            management_classification=payload.management_classification,
            school_classification=payload.school_classification,
            regulatory_authorities=payload.regulatory_authorities,
            declared_grade_coverage=payload.declared_grade_coverage,
            change_reason=payload.change_reason,
            expected_row_version=payload.expected_row_version,
        )
        return SchoolRegulatoryProfileOut.model_validate(row)


@router.post("/regulatory-profile/verify", response_model=SchoolRegulatoryProfileOut)
def verify_regulatory_profile(
    organization_id: int,
    school_id: int,
    payload: SchoolRegulatoryProfileVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolRegulatoryProfileOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.verify")
    with service_transaction(session):
        row = gov_service.verify_regulatory_profile(
            session,
            ctx,
            organization_id,
            school_id,
            expected_row_version=payload.expected_row_version,
            verification_status=payload.verification_status,
            verification_notes=payload.verification_notes,
        )
        return SchoolRegulatoryProfileOut.model_validate(row)


@router.get("/regulatory-identifiers", response_model=InstitutionalIdentifierListOut)
def list_school_identifiers(
    organization_id: int,
    school_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalIdentifierListOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.view")
    items = gov_service.list_institutional_identifiers(
        session, ctx, organization_id, scope_type=ScopeType.SCHOOL, school_id=school_id, status=status_filter
    )
    reveal = _may_reveal(session, ctx, school_id)
    return InstitutionalIdentifierListOut(
        items=[_masked(InstitutionalIdentifierOut.model_validate(x), reveal) for x in items]
    )


@router.post(
    "/regulatory-identifiers",
    response_model=InstitutionalIdentifierOut,
    status_code=status.HTTP_201_CREATED,
)
def create_school_identifier(
    organization_id: int,
    school_id: int,
    payload: InstitutionalIdentifierCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalIdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = gov_service.create_institutional_identifier(
            session,
            ctx,
            organization_id,
            scope_type=ScopeType.SCHOOL,
            school_id=school_id,
            identifier_type=payload.identifier_type,
            identifier_value=payload.identifier_value,
            sensitivity=payload.sensitivity,
            issuing_authority=payload.issuing_authority,
            jurisdiction=payload.jurisdiction,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            change_reason=payload.change_reason,
        )
        return _identifier_out(session, organization_id, school_id, row)


@router.post(
    "/regulatory-identifiers/{identifier_id}/verify",
    response_model=InstitutionalIdentifierOut,
)
def verify_school_identifier(
    organization_id: int,
    school_id: int,
    identifier_id: int,
    payload: InstitutionalIdentifierVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalIdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.verify")
    with service_transaction(session):
        row = gov_service.verify_institutional_identifier(
            session,
            ctx,
            organization_id,
            identifier_id,
            school_id=school_id,
            expected_row_version=payload.expected_row_version,
            verification_status=payload.verification_status,
            verification_notes=payload.verification_notes,
        )
        return _identifier_out(session, organization_id, school_id, row)


@router.post(
    "/regulatory-identifiers/{identifier_id}/retire",
    response_model=InstitutionalIdentifierOut,
)
def retire_school_identifier(
    organization_id: int,
    school_id: int,
    identifier_id: int,
    payload: InstitutionalIdentifierRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalIdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = gov_service.retire_institutional_identifier(
            session,
            ctx,
            organization_id,
            identifier_id,
            school_id=school_id,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
        )
        return _identifier_out(session, organization_id, school_id, row)


# ── SCH-022: Board Affiliation & Recognition History ────────────────────────────────────────


@router.get("/affiliations", response_model=SchoolAffiliationListOut)
def list_affiliations(
    organization_id: int,
    school_id: int,
    record_kind: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAffiliationListOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.view")
    items = gov_service.list_school_affiliations(
        session, ctx, organization_id, school_id, record_kind=record_kind, status=status_filter
    )
    return SchoolAffiliationListOut(items=items)


@router.post(
    "/affiliations",
    response_model=SchoolAffiliationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_affiliation(
    organization_id: int,
    school_id: int,
    payload: SchoolAffiliationCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAffiliationOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = gov_service.create_school_affiliation(
            session,
            ctx,
            organization_id,
            school_id,
            record_kind=payload.record_kind,
            academic_board_id=payload.academic_board_id,
            authority_name=payload.authority_name,
            affiliation_number=payload.affiliation_number,
            category=payload.category,
            applicable_levels=payload.applicable_levels,
            effective_from=payload.effective_from,
            valid_until=payload.valid_until,
            renewal_due_on=payload.renewal_due_on,
            conditions_text=payload.conditions_text,
            supporting_doc_ref=payload.supporting_doc_ref,
            change_reason=payload.change_reason,
        )
        return _affiliation_out(session, organization_id, school_id, row)


@router.post("/affiliations/{affiliation_id}/activate", response_model=SchoolAffiliationOut)
def activate_affiliation(
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    payload: SchoolAffiliationActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAffiliationOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = gov_service.activate_school_affiliation(
            session,
            ctx,
            organization_id,
            school_id,
            affiliation_id,
            expected_row_version=payload.expected_row_version,
        )
        return _affiliation_out(session, organization_id, school_id, row)


@router.post("/affiliations/{affiliation_id}/renew", response_model=SchoolAffiliationOut)
def renew_affiliation(
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    payload: SchoolAffiliationRenewIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAffiliationOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = gov_service.renew_school_affiliation(
            session,
            ctx,
            organization_id,
            school_id,
            affiliation_id,
            expected_row_version=payload.expected_row_version,
            effective_from=payload.effective_from,
            valid_until=payload.valid_until,
            renewal_due_on=payload.renewal_due_on,
            conditions_text=payload.conditions_text,
            supporting_doc_ref=payload.supporting_doc_ref,
            change_reason=payload.change_reason,
        )
        return _affiliation_out(session, organization_id, school_id, row)


@router.post("/affiliations/{affiliation_id}/verify", response_model=SchoolAffiliationOut)
def verify_affiliation(
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    payload: SchoolAffiliationVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAffiliationOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.verify")
    with service_transaction(session):
        row = gov_service.verify_school_affiliation(
            session,
            ctx,
            organization_id,
            school_id,
            affiliation_id,
            expected_row_version=payload.expected_row_version,
            verification_status=payload.verification_status,
        )
        return _affiliation_out(session, organization_id, school_id, row)


@router.post("/affiliations/{affiliation_id}/retire", response_model=SchoolAffiliationOut)
def retire_affiliation(
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    payload: SchoolAffiliationActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolAffiliationOut:
    if not payload.change_reason or not payload.change_reason.strip():
        raise InvalidInput("change_reason is required.")
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = gov_service.retire_school_affiliation(
            session,
            ctx,
            organization_id,
            school_id,
            affiliation_id,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
        )
        return _affiliation_out(session, organization_id, school_id, row)


# ── SCH-028: School Committees & Membership Register ────────────────────────────────────────


@router.get("/committees", response_model=InstitutionalBodyListOut)
def list_committees(
    organization_id: int,
    school_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalBodyListOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.view")
    items = gov_service.list_institutional_bodies(
        session, ctx, organization_id, scope_type=ScopeType.SCHOOL, school_id=school_id, status=status_filter
    )
    return InstitutionalBodyListOut(items=items)


@router.post("/committees", response_model=InstitutionalBodyOut, status_code=status.HTTP_201_CREATED)
def create_committee(
    organization_id: int,
    school_id: int,
    payload: InstitutionalBodyCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalBodyOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.manage")
    with service_transaction(session):
        row = gov_service.create_institutional_body(
            session,
            ctx,
            organization_id,
            scope_type=ScopeType.SCHOOL,
            school_id=school_id,
            body_code=payload.body_code,
            name=payload.name,
            body_type=payload.body_type,
            description=payload.description,
        )
        return InstitutionalBodyOut.model_validate(row)


@router.patch("/committees/{body_id}", response_model=InstitutionalBodyOut)
def update_committee(
    organization_id: int,
    school_id: int,
    body_id: int,
    payload: InstitutionalBodyUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalBodyOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.manage")
    with service_transaction(session):
        row = gov_service.update_institutional_body(
            session,
            ctx,
            organization_id,
            body_id,
            school_id=school_id,
            expected_row_version=payload.expected_row_version,
            name=payload.name,
            description=payload.description,
            status=payload.status,
        )
        return InstitutionalBodyOut.model_validate(row)


@router.get("/committee-people", response_model=InstitutionalPersonListOut)
def list_committee_people(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalPersonListOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.view")
    items = gov_service.list_institutional_people(session, ctx, organization_id, school_id=school_id)
    can_view_contact = resolve(session, ctx).allows("committee.manage", school_id)
    out_items = []
    for row in items:
        dto = InstitutionalPersonOut.model_validate(row)
        if not can_view_contact:
            # Contact details and free-text notes are personal information visible only to
            # committee managers; committee.view holders see names and roles (F-45).
            dto.contact_email = None
            dto.contact_phone = None
            dto.notes = None
        out_items.append(dto)
    return InstitutionalPersonListOut(items=out_items)


@router.post(
    "/committee-people",
    response_model=InstitutionalPersonOut,
    status_code=status.HTTP_201_CREATED,
)
def create_committee_person(
    organization_id: int,
    school_id: int,
    payload: InstitutionalPersonCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalPersonOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.manage")
    with service_transaction(session):
        row = gov_service.create_institutional_person(
            session,
            ctx,
            organization_id,
            school_id=school_id,
            person_type=payload.person_type,
            membership_id=payload.membership_id,
            full_name=payload.full_name,
            contact_email=payload.contact_email,
            contact_phone=payload.contact_phone,
            notes=payload.notes,
        )
        return InstitutionalPersonOut.model_validate(row)


@router.get("/committees/{body_id}/appointments", response_model=InstitutionalAppointmentListOut)
def list_committee_appointments(
    organization_id: int,
    school_id: int,
    body_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalAppointmentListOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.view")
    items = gov_service.list_appointments(
        session, ctx, organization_id, body_id, school_id=school_id, status=status_filter
    )
    return InstitutionalAppointmentListOut(items=items)


@router.post(
    "/committees/{body_id}/appointments",
    response_model=InstitutionalAppointmentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_committee_appointment(
    organization_id: int,
    school_id: int,
    body_id: int,
    payload: InstitutionalAppointmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalAppointmentOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.manage")
    with service_transaction(session):
        row = gov_service.create_appointment(
            session,
            ctx,
            organization_id,
            body_id,
            school_id=school_id,
            person_id=payload.person_id,
            designation=payload.designation,
            is_office_bearer=payload.is_office_bearer,
            appointed_on=payload.appointed_on,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            tenure_label=payload.tenure_label,
            supporting_doc_ref=payload.supporting_doc_ref,
        )
        return InstitutionalAppointmentOut.model_validate(row)


@router.post(
    "/committees/{body_id}/appointments/{appointment_id}/end",
    response_model=InstitutionalAppointmentOut,
)
def end_committee_appointment(
    organization_id: int,
    school_id: int,
    body_id: int,
    appointment_id: int,
    payload: InstitutionalAppointmentEndIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> InstitutionalAppointmentOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.manage")
    with service_transaction(session):
        row = gov_service.end_appointment(
            session,
            ctx,
            organization_id,
            body_id,
            appointment_id,
            school_id=school_id,
            expected_row_version=payload.expected_row_version,
            effective_to=payload.effective_to,
            end_reason=payload.end_reason,
        )
        return InstitutionalAppointmentOut.model_validate(row)
