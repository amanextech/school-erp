"""Routes for the student lifecycle (STU-IMPL-006: STU-009 .. STU-013).

Same prefix and security dependencies as the other Student routers. Each route names the permission its service
enforces; the services own scope, state and concurrency rules. No route edits identity or issued numbers, and none
deletes history.
"""

from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.student_lifecycle_schemas import (
    CertificateAmendIn,
    CertificateConfigActivateIn,
    CertificateConfigIn,
    CertificateConfigListOut,
    CertificateConfigOut,
    CertificateConfigRetireIn,
    CertificateDetailOut,
    CertificateIssueIn,
    CertificateListOut,
    CertificateOut,
    CertificateVersionOut,
    CertificateVoidIn,
    LifecycleEventOut,
    LifecycleHistoryOut,
    PromotionBatchIn,
    PromotionBatchListOut,
    PromotionBatchOut,
    PromotionCancelIn,
    PromotionItemOut,
    PromotionItemsOut,
    PromotionReviewIn,
    ReadmissionIn,
    ReadmissionListOut,
    ReadmissionOut,
    ReadmissionResultOut,
    TransferCancelIn,
    TransferCompleteIn,
    TransferDecisionIn,
    TransferListOut,
    TransferOut,
    TransferRequestIn,
    WithdrawalIn,
    WithdrawalListOut,
    WithdrawalOut,
)
from app.api.students import _ctx
from app.authn.models import AuthSession
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.students import certificates as cert_svc
from app.students import lifecycle as life_svc
from app.students import promotion as promo_svc

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["student-lifecycle"],
    dependencies=[Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)],
)


# --- mapping ------------------------------------------------------------------------------------------------------


def _transfer_out(view: life_svc.TransferView) -> TransferOut:
    t = view.transfer
    return TransferOut(
        id=t.id, student_id=t.student_id, student_name=view.student_name, source_school_id=t.source_school_id,
        destination_school_id=t.destination_school_id, status=t.status, reason=t.reason, effective_on=t.effective_on,
        decision_reason=t.decision_reason, decided_at=t.decided_at, completed_at=t.completed_at,
        source_record_id=t.source_record_id, destination_record_id=t.destination_record_id,
        destination_enrollment_id=t.destination_enrollment_id, cancel_reason=t.cancel_reason,
        created_at=t.created_at, row_version=t.row_version,
    )


def _batch_out(view: promo_svc.BatchView) -> PromotionBatchOut:
    out = PromotionBatchOut.model_validate({**{k: getattr(view.batch, k) for k in PromotionBatchOut.model_fields
                                               if k != "outcomes"}, "outcomes": view.counts})
    return out


def _item_out(item) -> PromotionItemOut:
    data = {k: getattr(item, k) for k in PromotionItemOut.model_fields if k != "reason_codes"}
    data["reason_codes"] = [c for c in (item.reason_codes or "").split(",") if c]
    return PromotionItemOut.model_validate(data)


def _config_out(row) -> CertificateConfigOut:
    data = {k: getattr(row, k) for k in CertificateConfigOut.model_fields if k != "field_keys"}
    data["field_keys"] = json.loads(row.field_keys_json)
    return CertificateConfigOut.model_validate(data)


def _version_out(v) -> CertificateVersionOut:
    return CertificateVersionOut.model_validate(v)


# --- STU-009: transfers --------------------------------------------------------------------------------------------


@router.post("/student-transfers", response_model=TransferOut, status_code=status.HTTP_201_CREATED)
def request_transfer(
    organization_id: int,
    school_id: int,
    payload: TransferRequestIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TransferOut:
    ctx = _ctx(session, auth_session, organization_id, "student_transfer.request")
    with service_transaction(session):
        view = life_svc.request_transfer(
            session, ctx, organization_id, school_id, payload.student_id,
            destination_school_id=payload.destination_school_id, effective_on=payload.effective_on,
            reason=payload.reason,
        )
        return _transfer_out(view)


@router.get("/student-transfers", response_model=TransferListOut)
def list_transfers(
    organization_id: int,
    school_id: int,
    direction: str = Query(default="all", max_length=10),
    transfer_status: str | None = Query(default=None, alias="status", max_length=12),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TransferListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_transfer.view")
    total, items = life_svc.list_transfers(
        session, ctx, organization_id, school_id, direction=direction, status=transfer_status, limit=limit,
        offset=offset,
    )
    return TransferListOut(total=total, limit=limit, offset=offset, items=[_transfer_out(v) for v in items])


@router.get("/student-transfers/{transfer_id}", response_model=TransferOut)
def get_transfer(
    organization_id: int,
    school_id: int,
    transfer_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TransferOut:
    ctx = _ctx(session, auth_session, organization_id, "student_transfer.view")
    return _transfer_out(life_svc.get_transfer(session, ctx, organization_id, school_id, transfer_id))


@router.post("/student-transfers/{transfer_id}/decision", response_model=TransferOut)
def decide_transfer(
    organization_id: int,
    school_id: int,
    transfer_id: int,
    payload: TransferDecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TransferOut:
    ctx = _ctx(session, auth_session, organization_id, "student_transfer.decide")
    with service_transaction(session):
        view = life_svc.decide_transfer(
            session, ctx, organization_id, school_id, transfer_id, accept=payload.decision == "ACCEPT",
            reason=payload.reason, expected_row_version=payload.expected_row_version,
        )
        return _transfer_out(view)


@router.post("/student-transfers/{transfer_id}/cancel", response_model=TransferOut)
def cancel_transfer(
    organization_id: int,
    school_id: int,
    transfer_id: int,
    payload: TransferCancelIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TransferOut:
    ctx = _ctx(session, auth_session, organization_id, "student_transfer.cancel")
    with service_transaction(session):
        view = life_svc.cancel_transfer(
            session, ctx, organization_id, school_id, transfer_id, reason=payload.reason,
            expected_row_version=payload.expected_row_version,
        )
        return _transfer_out(view)


@router.post("/student-transfers/{transfer_id}/complete", response_model=TransferOut)
def complete_transfer(
    organization_id: int,
    school_id: int,
    transfer_id: int,
    payload: TransferCompleteIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TransferOut:
    ctx = _ctx(session, auth_session, organization_id, "student_transfer.complete")
    placement = None
    if payload.placement is not None:
        p = payload.placement
        placement = life_svc.TransferPlacement(
            academic_year_id=p.academic_year_id, class_id=p.class_id, stream_id=p.stream_id, section_id=p.section_id,
            campus_id=p.campus_id, lifecycle=p.status, reserve_capacity=p.reserve_capacity, started_on=p.started_on,
        )
    with service_transaction(session):
        view = life_svc.complete_transfer(
            session, ctx, organization_id, school_id, transfer_id,
            expected_row_version=payload.expected_row_version, placement=placement,
        )
        return _transfer_out(view)


# --- STU-010: promotion --------------------------------------------------------------------------------------------


@router.post("/student-promotion-batches", response_model=PromotionBatchOut, status_code=status.HTTP_201_CREATED)
def create_promotion_batch(
    organization_id: int,
    school_id: int,
    payload: PromotionBatchIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PromotionBatchOut:
    ctx = _ctx(session, auth_session, organization_id, "student_promotion.preview")
    with service_transaction(session):
        view = promo_svc.create_batch(
            session, ctx, organization_id, school_id, source_year_id=payload.source_year_id,
            target_year_id=payload.target_year_id, class_id=payload.class_id, section_id=payload.section_id,
            reference=payload.reference,
        )
        return _batch_out(view)


@router.get("/student-promotion-batches", response_model=PromotionBatchListOut)
def list_promotion_batches(
    organization_id: int,
    school_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PromotionBatchListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_promotion.preview")
    total, views = promo_svc.list_batches(session, ctx, organization_id, school_id, limit=limit, offset=offset)
    return PromotionBatchListOut(total=total, limit=limit, offset=offset, items=[_batch_out(v) for v in views])


@router.get("/student-promotion-batches/{batch_id}", response_model=PromotionBatchOut)
def get_promotion_batch(
    organization_id: int,
    school_id: int,
    batch_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PromotionBatchOut:
    ctx = _ctx(session, auth_session, organization_id, "student_promotion.preview")
    return _batch_out(promo_svc.get_batch(session, ctx, organization_id, school_id, batch_id))


@router.get("/student-promotion-batches/{batch_id}/items", response_model=PromotionItemsOut)
def list_promotion_items(
    organization_id: int,
    school_id: int,
    batch_id: int,
    outcome: str | None = Query(default=None, max_length=24),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PromotionItemsOut:
    ctx = _ctx(session, auth_session, organization_id, "student_promotion.preview")
    total, items = promo_svc.list_items(
        session, ctx, organization_id, school_id, batch_id, outcome=outcome, limit=limit, offset=offset
    )
    return PromotionItemsOut(total=total, limit=limit, offset=offset, items=[_item_out(i) for i in items])


@router.post("/student-promotion-batches/{batch_id}/items/{item_id}/review", response_model=PromotionItemOut)
def review_promotion_item(
    organization_id: int,
    school_id: int,
    batch_id: int,
    item_id: int,
    payload: PromotionReviewIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PromotionItemOut:
    ctx = _ctx(session, auth_session, organization_id, "student_promotion.review")
    with service_transaction(session):
        item = promo_svc.review_item(
            session, ctx, organization_id, school_id, batch_id, item_id, decision=payload.decision,
            reason=payload.reason, expected_row_version=payload.expected_row_version,
            target_section_id=payload.target_section_id,
        )
        return _item_out(item)


@router.post("/student-promotion-batches/{batch_id}/execute", response_model=PromotionBatchOut)
def execute_promotion_batch(
    organization_id: int,
    school_id: int,
    batch_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PromotionBatchOut:
    ctx = _ctx(session, auth_session, organization_id, "student_promotion.execute")
    with service_transaction(session):
        return _batch_out(promo_svc.execute_batch(session, ctx, organization_id, school_id, batch_id))


@router.post("/student-promotion-batches/{batch_id}/cancel", response_model=PromotionBatchOut)
def cancel_promotion_batch(
    organization_id: int,
    school_id: int,
    batch_id: int,
    payload: PromotionCancelIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PromotionBatchOut:
    ctx = _ctx(session, auth_session, organization_id, "student_promotion.preview")
    with service_transaction(session):
        return _batch_out(promo_svc.cancel_batch(
            session, ctx, organization_id, school_id, batch_id, expected_row_version=payload.expected_row_version
        ))


# --- STU-011: withdrawal -------------------------------------------------------------------------------------------


@router.post("/students/{student_id}/withdrawal", response_model=WithdrawalOut, status_code=status.HTTP_201_CREATED)
def withdraw_student(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: WithdrawalIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WithdrawalOut:
    ctx = _ctx(session, auth_session, organization_id, "student_withdrawal.manage")
    with service_transaction(session):
        row = life_svc.withdraw_student(
            session, ctx, organization_id, school_id, student_id, leaving_on=payload.leaving_on,
            reason=payload.reason, institutional_reference=payload.institutional_reference, remarks=payload.remarks,
        )
        return WithdrawalOut.model_validate(row)


@router.get("/students/{student_id}/withdrawals", response_model=WithdrawalListOut)
def list_withdrawals(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> WithdrawalListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_lifecycle.view")
    rows = life_svc.list_withdrawals(session, ctx, organization_id, school_id, student_id)
    return WithdrawalListOut(items=[WithdrawalOut.model_validate(r) for r in rows])


# --- STU-012: certificates -----------------------------------------------------------------------------------------


@router.post("/student-certificate-configs", response_model=CertificateConfigOut, status_code=status.HTTP_201_CREATED)
def create_certificate_config(
    organization_id: int,
    school_id: int,
    payload: CertificateConfigIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateConfigOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate_config.create")
    with service_transaction(session):
        row = cert_svc.create_config(
            session, ctx, organization_id, school_id, certificate_type=payload.certificate_type, title=payload.title,
            field_keys=payload.field_keys, notice_text=payload.notice_text,
        )
        return _config_out(row)


@router.get("/student-certificate-configs", response_model=CertificateConfigListOut)
def list_certificate_configs(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateConfigListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate.view")
    rows = cert_svc.list_configs(session, ctx, organization_id, school_id)
    return CertificateConfigListOut(items=[_config_out(r) for r in rows])


@router.post("/student-certificate-configs/{config_id}/activate", response_model=CertificateConfigOut)
def activate_certificate_config(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: CertificateConfigActivateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateConfigOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate_config.activate")
    with service_transaction(session):
        row = cert_svc.activate_config(
            session, ctx, organization_id, school_id, config_id, approval_reference=payload.approval_reference,
            expected_row_version=payload.expected_row_version,
        )
        return _config_out(row)


@router.post("/student-certificate-configs/{config_id}/retire", response_model=CertificateConfigOut)
def retire_certificate_config(
    organization_id: int,
    school_id: int,
    config_id: int,
    payload: CertificateConfigRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateConfigOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate_config.retire")
    with service_transaction(session):
        row = cert_svc.retire_config(
            session, ctx, organization_id, school_id, config_id, expected_row_version=payload.expected_row_version
        )
        return _config_out(row)


@router.post("/students/{student_id}/certificates", response_model=CertificateDetailOut,
             status_code=status.HTTP_201_CREATED)
def issue_certificate(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: CertificateIssueIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate.issue")
    with service_transaction(session):
        row, version = cert_svc.issue_certificate(
            session, ctx, organization_id, school_id, student_id, certificate_type=payload.certificate_type
        )
        return _detail(row, version, [version])


def _detail(row, version, versions) -> CertificateDetailOut:
    base = CertificateOut.model_validate(row).model_dump()
    return CertificateDetailOut(
        **base, version=_version_out(version), snapshot=json.loads(version.snapshot_json),
        versions=[_version_out(v) for v in versions],
    )


@router.get("/students/{student_id}/certificates", response_model=CertificateListOut)
def list_certificates(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate.view")
    rows = cert_svc.list_certificates(session, ctx, organization_id, school_id, student_id)
    return CertificateListOut(items=[CertificateOut.model_validate(r) for r in rows])


@router.get("/students/{student_id}/certificates/{certificate_id}", response_model=CertificateDetailOut)
def get_certificate(
    organization_id: int,
    school_id: int,
    student_id: int,
    certificate_id: int,
    version: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate.view")
    row, chosen, versions = cert_svc.get_certificate(
        session, ctx, organization_id, school_id, student_id, certificate_id, version=version
    )
    return _detail(row, chosen, versions)


@router.post("/students/{student_id}/certificates/{certificate_id}/amend", response_model=CertificateDetailOut)
def amend_certificate(
    organization_id: int,
    school_id: int,
    student_id: int,
    certificate_id: int,
    payload: CertificateAmendIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate.correct")
    with service_transaction(session):
        row, version = cert_svc.amend_certificate(
            session, ctx, organization_id, school_id, student_id, certificate_id, kind=payload.kind,
            reason=payload.reason, expected_row_version=payload.expected_row_version,
        )
        _, _, versions = cert_svc.get_certificate(
            session, ctx, organization_id, school_id, student_id, certificate_id, version=None
        )
        return _detail(row, version, versions)


@router.post("/students/{student_id}/certificates/{certificate_id}/void", response_model=CertificateOut)
def void_certificate(
    organization_id: int,
    school_id: int,
    student_id: int,
    certificate_id: int,
    payload: CertificateVoidIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CertificateOut:
    ctx = _ctx(session, auth_session, organization_id, "student_certificate.void")
    with service_transaction(session):
        row = cert_svc.void_certificate(
            session, ctx, organization_id, school_id, student_id, certificate_id, reason=payload.reason,
            expected_row_version=payload.expected_row_version,
        )
        return CertificateOut.model_validate(row)


# --- STU-013: readmission ------------------------------------------------------------------------------------------


@router.post("/students/{student_id}/readmission", response_model=ReadmissionResultOut,
             status_code=status.HTTP_201_CREATED)
def readmit_student(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: ReadmissionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ReadmissionResultOut:
    ctx = _ctx(session, auth_session, organization_id, "student_readmission.manage")
    placement = None
    if payload.placement is not None:
        p = payload.placement
        placement = life_svc.ReadmissionPlacement(
            academic_year_id=p.academic_year_id, class_id=p.class_id, stream_id=p.stream_id, section_id=p.section_id,
            campus_id=p.campus_id, reserve_capacity=p.reserve_capacity,
        )
    with service_transaction(session):
        result = life_svc.readmit(
            session, ctx, organization_id, school_id, student_id, reason=payload.reason,
            admission_number_decision=payload.admission_number_decision, started_on=payload.started_on,
            placement=placement,
        )
        return ReadmissionResultOut(
            readmission=ReadmissionOut.model_validate(result.readmission),
            admission_number=result.admission_number, unresolved=result.unresolved,
        )


@router.get("/students/{student_id}/readmissions", response_model=ReadmissionListOut)
def list_readmissions(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ReadmissionListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_lifecycle.view")
    rows = life_svc.list_readmissions(session, ctx, organization_id, school_id, student_id)
    return ReadmissionListOut(items=[ReadmissionOut.model_validate(r) for r in rows])


# --- history -------------------------------------------------------------------------------------------------------


@router.get("/students/{student_id}/lifecycle-history", response_model=LifecycleHistoryOut)
def lifecycle_history(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LifecycleHistoryOut:
    ctx = _ctx(session, auth_session, organization_id, "student_lifecycle.view")
    events = life_svc.lifecycle_history(session, ctx, organization_id, school_id, student_id)
    return LifecycleHistoryOut(items=[LifecycleEventOut(**e) for e in events])
