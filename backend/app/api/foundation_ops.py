"""REST endpoints for SCH-032 (Rollover), SCH-034 (Bulk Import/Export), and SCH-033 (Readiness)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.academics import readiness_service as rdy_svc
from app.academics import rollover_service as roll_svc
from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.foundation_ops_schemas import (
    AcademicRolloverRunOut,
    BulkEntityInventoryOut,
    BulkImportBatchOut,
    BulkImportPreviewOut,
    BulkTemplateOut,
    RolloverExecuteIn,
    RolloverPreviewIn,
    RolloverPreviewOut,
    SchoolReadinessOut,
)
from app.api.operations import _read_bounded_upload, _require_bounded_request
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.bulk_data import service as bulk_svc
from app.db.session import get_session
from app.db.transaction import run_with_transient_retry
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["foundation-operations"],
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
        platform_message="Platform operators use a support grant, not school foundation operations.",
        correlation_id=str(uuid.uuid4()),
    )


# ── SCH-032: Academic Year Rollover ─────────────────────────────────────────────────────────


@router.post("/academic-rollovers/preview", response_model=RolloverPreviewOut)
def preview_rollover(
    organization_id: int,
    school_id: int,
    payload: RolloverPreviewIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RolloverPreviewOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_rollover.preview")
    data = roll_svc.preview_academic_rollover(
        session,
        ctx,
        organization_id,
        school_id,
        source_academic_year_id=payload.source_academic_year_id,
        source_config_id=payload.source_config_id,
        destination_year_code=payload.destination_year_code,
        destination_year_name=payload.destination_year_name,
        destination_starts_on=payload.destination_starts_on,
        destination_ends_on=payload.destination_ends_on,
        destination_config_code=payload.destination_config_code,
        destination_config_name=payload.destination_config_name,
        selected_categories=payload.selected_categories,
        include_draft_capacity=payload.include_draft_capacity,
    )
    return RolloverPreviewOut(**data)


@router.post("/academic-rollovers", response_model=AcademicRolloverRunOut, status_code=status.HTTP_201_CREATED)
def execute_rollover(
    organization_id: int,
    school_id: int,
    payload: RolloverExecuteIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicRolloverRunOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_rollover.execute")

    def _run() -> AcademicRolloverRunOut:
        row = roll_svc.execute_academic_rollover(
            session,
            ctx,
            organization_id,
            school_id,
            idempotency_key=payload.idempotency_key,
            source_academic_year_id=payload.source_academic_year_id,
            source_config_id=payload.source_config_id,
            destination_year_code=payload.destination_year_code,
            destination_year_name=payload.destination_year_name,
            destination_starts_on=payload.destination_starts_on,
            destination_ends_on=payload.destination_ends_on,
            destination_config_code=payload.destination_config_code,
            destination_config_name=payload.destination_config_name,
            selected_categories=payload.selected_categories,
            include_draft_capacity=payload.include_draft_capacity,
        )
        return AcademicRolloverRunOut.model_validate(row)

    return run_with_transient_retry(session, _run)


@router.get("/academic-rollovers/{run_id}", response_model=AcademicRolloverRunOut)
def get_rollover_run(
    organization_id: int,
    school_id: int,
    run_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AcademicRolloverRunOut:
    ctx = _ctx(session, auth_session, organization_id, "academic_rollover.get")
    row = roll_svc.get_rollover_run(session, ctx, organization_id, school_id, run_id)
    return AcademicRolloverRunOut.model_validate(row)


# ── SCH-034: Bulk Master Data Import & Export ───────────────────────────────────────────────


@router.get("/bulk-master-data/entities", response_model=BulkEntityInventoryOut)
def list_bulk_entities(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BulkEntityInventoryOut:
    ctx = _ctx(session, auth_session, organization_id, "bulk_master_data.entities")
    bulk_svc.require_catalogue_access(session, ctx, organization_id, school_id)
    return BulkEntityInventoryOut(**bulk_svc.list_supported_entities())


@router.get("/bulk-master-data/templates/{entity_type}", response_model=BulkTemplateOut)
def get_bulk_template(
    organization_id: int,
    school_id: int,
    entity_type: str,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BulkTemplateOut:
    ctx = _ctx(session, auth_session, organization_id, "bulk_master_data.template")
    bulk_svc.require_catalogue_access(session, ctx, organization_id, school_id, entity_type)
    return BulkTemplateOut(**bulk_svc.get_template(entity_type))


@router.post(
    "/bulk-master-data/import/preview",
    response_model=BulkImportPreviewOut,
    dependencies=[Depends(_require_bounded_request(bulk_svc.MAX_IMPORT_BYTES))],
)
def preview_bulk_import(
    organization_id: int,
    school_id: int,
    entity_type: str = Form(...),
    template_version: str = Form(default="1.0"),
    duplicate_mode: str = Form(default="FAIL_ON_DUPLICATE"),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BulkImportPreviewOut:
    ctx = _ctx(session, auth_session, organization_id, "bulk_master_data.preview")
    raw_bytes = _read_bounded_upload(file, max_bytes=bulk_svc.MAX_IMPORT_BYTES)
    data = bulk_svc.preview_bulk_import(
        session,
        ctx,
        organization_id,
        school_id,
        entity_type=entity_type,
        template_version=template_version,
        duplicate_mode=duplicate_mode,
        csv_bytes=raw_bytes,
    )
    return BulkImportPreviewOut(**data)


@router.post(
    "/bulk-master-data/import/execute",
    response_model=BulkImportBatchOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(bulk_svc.MAX_IMPORT_BYTES))],
)
def execute_bulk_import(
    organization_id: int,
    school_id: int,
    idempotency_key: str = Form(...),
    entity_type: str = Form(...),
    template_version: str = Form(default="1.0"),
    duplicate_mode: str = Form(default="FAIL_ON_DUPLICATE"),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BulkImportBatchOut:
    raw_bytes = _read_bounded_upload(file, max_bytes=bulk_svc.MAX_IMPORT_BYTES)
    ctx = _ctx(session, auth_session, organization_id, "bulk_master_data.execute")

    def _run() -> BulkImportBatchOut:
        row = bulk_svc.execute_bulk_import(
            session,
            ctx,
            organization_id,
            school_id,
            idempotency_key=idempotency_key,
            entity_type=entity_type,
            template_version=template_version,
            duplicate_mode=duplicate_mode,
            csv_bytes=raw_bytes,
        )
        return BulkImportBatchOut.model_validate(row)

    return run_with_transient_retry(session, _run)


@router.get("/bulk-master-data/imports/{batch_id}", response_model=BulkImportBatchOut)
def get_bulk_import_batch(
    organization_id: int,
    school_id: int,
    batch_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BulkImportBatchOut:
    ctx = _ctx(session, auth_session, organization_id, "bulk_master_data.get")
    row = bulk_svc.get_import_batch(session, ctx, organization_id, school_id, batch_id)
    return BulkImportBatchOut.model_validate(row)


@router.get("/bulk-master-data/export/{entity_type}")
def export_bulk_master_data(
    organization_id: int,
    school_id: int,
    entity_type: str,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> Response:
    ctx = _ctx(session, auth_session, organization_id, "bulk_master_data.export")
    key = bulk_svc.canonical_entity_type(entity_type)  # F-41: no raw text in the file name
    csv_text = bulk_svc.export_master_data_csv(
        session, ctx, organization_id, school_id, entity_type=key
    )
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{key.lower()}_export.csv"',
            "Cache-Control": "no-store",
        },
    )


# ── SCH-033: School Setup Readiness ─────────────────────────────────────────────────────────


@router.get("/readiness", response_model=SchoolReadinessOut)
def get_school_readiness(
    organization_id: int,
    school_id: int,
    category: str | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolReadinessOut:
    ctx = _ctx(session, auth_session, organization_id, "school.readiness")
    data = rdy_svc.evaluate_school_readiness(
        session, ctx, organization_id, school_id, category=category
    )
    return SchoolReadinessOut(**data)
