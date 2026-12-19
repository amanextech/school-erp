"""Routes for student reports, government identifiers, regulatory mappings and data exchange (STU-IMPL-008).

Same prefix and security dependencies as the other Student routers. Each route names the permission its service
enforces; the services own scope, privacy, state and concurrency rules. There is no route that searches identifiers by
value, lists identifiers across students, applies inbound data, or submits anything to an external system.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.student_reporting_schemas import (
    ExchangeExportIn,
    ExchangeValidateIn,
    GovIdCorrectIn,
    GovIdIn,
    GovIdListOut,
    GovIdOut,
    GovIdTypeIn,
    GovIdTypeListOut,
    GovIdTypeOut,
    GovIdTypeRetireIn,
    GovIdVerifyIn,
    MappingActivateIn,
    MappingEvaluateIn,
    MappingIn,
    MappingListOut,
    MappingOut,
    MappingRetireIn,
    MappingUpdateIn,
    ReportKindListOut,
    ReportOut,
)
from app.api.students import _ctx
from app.authn.models import AuthSession
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.students import exchange as exchange_svc
from app.students import government_ids as gov_svc
from app.students import regulatory as reg_svc
from app.students import reports as report_svc

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["student-reporting"],
    dependencies=[Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)],
)


def _filters(
    academic_year_id: int | None, class_id: int | None, stream_id: int | None, section_id: int | None,
    campus_id: int | None, report_status: str | None, date_from: date | None, date_to: date | None, as_of: date | None,
) -> report_svc.Filters:
    return report_svc.Filters(
        academic_year_id=academic_year_id, class_id=class_id, stream_id=stream_id, section_id=section_id,
        campus_id=campus_id, status=report_status, date_from=date_from, date_to=date_to, as_of=as_of,
    )


# --- STU-015: reports, export, dashboard ----------------------------------------------------------------------------


@router.get("/student-reports", response_model=ReportKindListOut)
def report_kinds(
    organization_id: int, school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> ReportKindListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_report.kinds")
    return ReportKindListOut(items=report_svc.list_kinds(session, ctx, organization_id, school_id))


@router.get("/student-reports/dashboard")
def report_dashboard(
    organization_id: int, school_id: int,
    academic_year_id: int | None = Query(default=None, ge=1), as_of: date | None = None,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> dict:
    ctx = _ctx(session, auth_session, organization_id, "student_report.dashboard")
    return report_svc.dashboard(session, ctx, organization_id, school_id, academic_year_id=academic_year_id, as_of=as_of)


@router.get("/student-reports/{kind}", response_model=ReportOut)
def run_report(
    organization_id: int, school_id: int, kind: str,
    academic_year_id: int | None = Query(default=None, ge=1), class_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1), section_id: int | None = Query(default=None, ge=1),
    campus_id: int | None = Query(default=None, ge=1),
    report_status: str | None = Query(default=None, alias="status", max_length=24),
    date_from: date | None = None, date_to: date | None = None, as_of: date | None = None,
    limit: int = Query(default=50, ge=1, le=report_svc.MAX_PAGE), offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> ReportOut:
    ctx = _ctx(session, auth_session, organization_id, "student_report.run")
    result = report_svc.run_report(
        session, ctx, organization_id, school_id, kind.upper(),
        _filters(academic_year_id, class_id, stream_id, section_id, campus_id, report_status, date_from, date_to, as_of),
        limit=limit, offset=offset,
    )
    return ReportOut(kind=result.kind, columns=result.columns, rows=result.rows, total=result.total,
                     limit=result.limit, offset=result.offset, summary=result.summary)


@router.get("/student-reports/{kind}/export")
def export_report(
    organization_id: int, school_id: int, kind: str,
    academic_year_id: int | None = Query(default=None, ge=1), class_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1), section_id: int | None = Query(default=None, ge=1),
    campus_id: int | None = Query(default=None, ge=1),
    report_status: str | None = Query(default=None, alias="status", max_length=24),
    date_from: date | None = None, date_to: date | None = None, as_of: date | None = None,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> Response:
    ctx = _ctx(session, auth_session, organization_id, "student_report.export")
    with service_transaction(session):
        body, name, _count = report_svc.export_csv(
            session, ctx, organization_id, school_id, kind.upper(),
            _filters(academic_year_id, class_id, stream_id, section_id, campus_id, report_status, date_from, date_to, as_of),
        )
    return Response(content=body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


# --- STU-021: government identifier types and identifiers -----------------------------------------------------------


@router.post("/student-government-id-types", response_model=GovIdTypeOut, status_code=status.HTTP_201_CREATED)
def create_gov_type(
    organization_id: int, school_id: int, payload: GovIdTypeIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> GovIdTypeOut:
    ctx = _ctx(session, auth_session, organization_id, "student_government_id_type.create")
    with service_transaction(session):
        return GovIdTypeOut.model_validate(gov_svc.create_type(session, ctx, organization_id, school_id, **payload.model_dump()))


@router.get("/student-government-id-types", response_model=GovIdTypeListOut)
def list_gov_types(
    organization_id: int, school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> GovIdTypeListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_government_id_type.list")
    rows = gov_svc.list_types(session, ctx, organization_id, school_id)
    return GovIdTypeListOut(items=[GovIdTypeOut.model_validate(r) for r in rows])


@router.post("/student-government-id-types/{type_id}/retire", response_model=GovIdTypeOut)
def retire_gov_type(
    organization_id: int, school_id: int, type_id: int, payload: GovIdTypeRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> GovIdTypeOut:
    ctx = _ctx(session, auth_session, organization_id, "student_government_id_type.retire")
    with service_transaction(session):
        return GovIdTypeOut.model_validate(gov_svc.retire_type(
            session, ctx, organization_id, school_id, type_id, expected_row_version=payload.expected_row_version))


def _gov_out(v: gov_svc.IdentifierView) -> GovIdOut:
    r = v.row
    return GovIdOut(
        id=r.id, school_id=r.school_id, type_id=r.type_id, type_code=v.type_code, display_name=v.display_name,
        value=v.value, value_revealed=v.revealed, status=r.status, verification_status=r.verification_status,
        verification_reference=r.verification_reference, verified_at=r.verified_at, effective_from=r.effective_from,
        superseded_on=r.superseded_on, issuing_authority_reference=r.issuing_authority_reference,
        replaces_identifier_id=r.replaces_identifier_id, reason=r.reason, row_version=r.row_version,
        created_at=r.created_at,
    )


@router.post("/students/{student_id}/government-identifiers", response_model=GovIdOut, status_code=status.HTTP_201_CREATED)
def record_gov_id(
    organization_id: int, school_id: int, student_id: int, payload: GovIdIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> GovIdOut:
    ctx = _ctx(session, auth_session, organization_id, "student_government_id.record")
    with service_transaction(session):
        return _gov_out(gov_svc.record_identifier(
            session, ctx, organization_id, school_id, student_id, type_id=payload.type_id, value=payload.value,
            effective_from=payload.effective_from, issuing_authority_reference=payload.issuing_authority_reference))


@router.get("/students/{student_id}/government-identifiers", response_model=GovIdListOut)
def list_gov_ids(
    organization_id: int, school_id: int, student_id: int, reveal: bool = False, include_history: bool = False,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> GovIdListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_government_id.list")
    with service_transaction(session):  # a reveal is audited
        views = gov_svc.list_identifiers(session, ctx, organization_id, school_id, student_id,
                                         reveal=reveal, include_history=include_history)
        return GovIdListOut(items=[_gov_out(v) for v in views])


@router.post("/students/{student_id}/government-identifiers/{identifier_id}/correct", response_model=GovIdOut)
def correct_gov_id(
    organization_id: int, school_id: int, student_id: int, identifier_id: int, payload: GovIdCorrectIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> GovIdOut:
    ctx = _ctx(session, auth_session, organization_id, "student_government_id.correct")
    with service_transaction(session):
        return _gov_out(gov_svc.correct_identifier(
            session, ctx, organization_id, school_id, student_id, identifier_id, new_value=payload.new_value,
            reason=payload.reason, expected_row_version=payload.expected_row_version,
            issuing_authority_reference=payload.issuing_authority_reference))


@router.post("/students/{student_id}/government-identifiers/{identifier_id}/verify", response_model=GovIdOut)
def verify_gov_id(
    organization_id: int, school_id: int, student_id: int, identifier_id: int, payload: GovIdVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> GovIdOut:
    ctx = _ctx(session, auth_session, organization_id, "student_government_id.verify")
    with service_transaction(session):
        return _gov_out(gov_svc.verify_identifier(
            session, ctx, organization_id, school_id, student_id, identifier_id, decision=payload.decision,
            reference=payload.reference, expected_row_version=payload.expected_row_version))


# --- STU-021: regulatory mappings -----------------------------------------------------------------------------------


def _mapping_out(row) -> MappingOut:
    return MappingOut(
        id=row.id, school_id=row.school_id, mapping_code=row.mapping_code, version_number=row.version_number,
        name=row.name, authority_name=row.authority_name, reporting_context=row.reporting_context, status=row.status,
        effective_from=row.effective_from, effective_to=row.effective_to, basis_reference=row.basis_reference,
        fields=reg_svc.mapping_fields(row), row_version=row.row_version, created_at=row.created_at,
        activated_at=row.activated_at,
    )


@router.post("/student-regulatory-mappings", response_model=MappingOut, status_code=status.HTTP_201_CREATED)
def create_mapping(
    organization_id: int, school_id: int, payload: MappingIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> MappingOut:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.create")
    data = payload.model_dump()
    with service_transaction(session):
        return _mapping_out(reg_svc.create_mapping(session, ctx, organization_id, school_id, **data))


@router.get("/student-regulatory-mappings", response_model=MappingListOut)
def list_mappings(
    organization_id: int, school_id: int, code: str | None = Query(default=None, max_length=64),
    mapping_status: str | None = Query(default=None, alias="status", max_length=12),
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> MappingListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.list")
    rows = reg_svc.list_mappings(session, ctx, organization_id, school_id, code=code, status=mapping_status)
    return MappingListOut(items=[_mapping_out(r) for r in rows])


@router.get("/student-regulatory-mappings/{mapping_id}", response_model=MappingOut)
def get_mapping(
    organization_id: int, school_id: int, mapping_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> MappingOut:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.read")
    return _mapping_out(reg_svc.get_mapping(session, ctx, organization_id, school_id, mapping_id))


@router.patch("/student-regulatory-mappings/{mapping_id}", response_model=MappingOut)
def update_mapping(
    organization_id: int, school_id: int, mapping_id: int, payload: MappingUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> MappingOut:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.update")
    data = payload.model_dump()
    with service_transaction(session):
        return _mapping_out(reg_svc.update_draft(session, ctx, organization_id, school_id, mapping_id, **data))


@router.post("/student-regulatory-mappings/{mapping_id}/activate", response_model=MappingOut)
def activate_mapping(
    organization_id: int, school_id: int, mapping_id: int, payload: MappingActivateIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> MappingOut:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.activate")
    with service_transaction(session):
        return _mapping_out(reg_svc.activate_mapping(session, ctx, organization_id, school_id, mapping_id,
                                                     **payload.model_dump()))


@router.post("/student-regulatory-mappings/{mapping_id}/retire", response_model=MappingOut)
def retire_mapping(
    organization_id: int, school_id: int, mapping_id: int, payload: MappingRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> MappingOut:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.retire")
    with service_transaction(session):
        return _mapping_out(reg_svc.retire_mapping(session, ctx, organization_id, school_id, mapping_id,
                                                   expected_row_version=payload.expected_row_version))


@router.post("/student-regulatory-mappings/{mapping_id}/new-version", response_model=MappingOut,
             status_code=status.HTTP_201_CREATED)
def new_mapping_version(
    organization_id: int, school_id: int, mapping_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> MappingOut:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.version")
    with service_transaction(session):
        return _mapping_out(reg_svc.new_version(session, ctx, organization_id, school_id, mapping_id))


@router.post("/student-regulatory-mappings/{mapping_id}/evaluate")
def evaluate_mapping(
    organization_id: int, school_id: int, mapping_id: int, payload: MappingEvaluateIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> dict:
    ctx = _ctx(session, auth_session, organization_id, "student_regulatory_mapping.evaluate")
    return reg_svc.evaluate_mapping(session, ctx, organization_id, school_id, mapping_id, payload.student_ids)


# --- STU-029: exchange ----------------------------------------------------------------------------------------------


@router.get("/student-exchange/schemas")
def exchange_schemas(
    organization_id: int, school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> dict:
    ctx = _ctx(session, auth_session, organization_id, "student_exchange.schemas")
    return {"items": exchange_svc.list_schemas(session, ctx, organization_id, school_id)}


@router.get("/student-exchange/schemas/{code}/versions/{version}")
def exchange_schema(
    organization_id: int, school_id: int, code: str, version: int,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> dict:
    ctx = _ctx(session, auth_session, organization_id, "student_exchange.schema")
    return exchange_svc.get_schema(session, ctx, organization_id, school_id, code, version)


@router.post("/student-exchange/export")
def exchange_export(
    organization_id: int, school_id: int, payload: ExchangeExportIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> dict:
    ctx = _ctx(session, auth_session, organization_id, "student_exchange.export")
    with service_transaction(session):
        return exchange_svc.export_records(
            session, ctx, organization_id, school_id, code=payload.schema_code, version=payload.version,
            student_ids=payload.student_ids, academic_year_id=payload.academic_year_id, class_id=payload.class_id,
            section_id=payload.section_id, mapping_id=payload.mapping_id)


@router.post("/student-exchange/validate")
def exchange_validate(
    organization_id: int, school_id: int, payload: ExchangeValidateIn,
    auth_session: AuthSession = Depends(require_authenticated_session), session: Session = Depends(get_session),
) -> dict:
    ctx = _ctx(session, auth_session, organization_id, "student_exchange.validate")
    with service_transaction(session):
        return exchange_svc.validate_records(
            session, ctx, organization_id, school_id, code=payload.schema_code, version=payload.version,
            records=payload.records, mapping_id=payload.mapping_id)
