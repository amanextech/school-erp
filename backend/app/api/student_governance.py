"""Routes for student data governance (STU-IMPL-007: STU-008, STU-014, STU-016, STU-026).

Same prefix and security dependencies as the other Student routers. Each route names the permission its service
enforces; the services own scope, state, privacy and concurrency rules. No route merges students, discloses another
school's data, or deletes anything.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.operations import _read_bounded_upload, _require_bounded_request
from app.api.student_governance_schemas import (
    ConsentIn,
    ConsentListOut,
    ConsentOut,
    HistoryEventOut,
    HistoryOut,
    HoldIn,
    HoldListOut,
    HoldOut,
    HoldReleaseIn,
    ImportJobListOut,
    ImportJobOut,
    ImportRowDecisionIn,
    ImportRowListOut,
    ImportRowOut,
    MatchCaseListOut,
    MatchCaseOut,
    MatchDecisionListOut,
    MatchDecisionOut,
    MatchReviewIn,
    PolicyActivateIn,
    PolicyRejectIn,
    PolicyRetireIn,
    PrivacyApproveIn,
    PrivacyCompleteIn,
    PrivacyDecideIn,
    PrivacyEventListOut,
    PrivacyEventOut,
    PrivacyRequestDetailOut,
    PrivacyRequestIn,
    PrivacyReturnIn,
    PrivacyRequestListOut,
    PrivacyRequestOut,
    PrivacyVerifyIn,
    PrivacyWithdrawIn,
    PurposeEvaluationOut,
    PurposeIn,
    PurposeListOut,
    PurposeOut,
    RetentionEvaluationOut,
    RetentionPolicyIn,
    RetentionPolicyListOut,
    RetentionPolicyOut,
)
from app.api.students import _ctx
from app.authn.models import AuthSession
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.errors import InvalidInput
from app.students import history as history_svc
from app.students import importer as import_svc
from app.students import import_files
from app.students import matching as match_svc
from app.students import privacy as privacy_svc
from app.students import retention as retention_svc
from app.students.history import KINDS as HISTORY_KINDS

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["student-governance"],
    dependencies=[Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)],
)


# --- mapping ------------------------------------------------------------------------------------------------------


def _job_out(view: import_svc.JobView) -> ImportJobOut:
    skip = ("outcomes", "replayed", "legacy_number_rows", "scheme_overlap_rows", "excluded_columns", "date_format")
    data = {k: getattr(view.job, k) for k in ImportJobOut.model_fields if k not in skip}
    return ImportJobOut(
        **data, outcomes=view.outcomes, replayed=view.replayed, legacy_number_rows=view.legacy_number_rows,
        scheme_overlap_rows=view.scheme_overlap_rows, excluded_columns=list(view.excluded_columns),
        date_format=view.date_format,
    )


def _row_out(row) -> ImportRowOut:
    data = {k: getattr(row, k) for k in ImportRowOut.model_fields if k != "reason_codes"}
    return ImportRowOut(**data, reason_codes=[c for c in (row.reason_codes or "").split(",") if c])


def _match_out(m: match_svc.MaskedMatch) -> MatchCaseOut:
    c = m.case
    return MatchCaseOut(
        id=c.id, student_id=c.student_id, masked_name=m.masked_name, birth_year=m.birth_year, basis=c.basis,
        similarity_permille=c.similarity_permille, status=c.status, decision_reason=c.decision_reason,
        decided_at=c.decided_at, row_version=c.row_version,
    )


# --- STU-008: imports ---------------------------------------------------------------------------------------------


@router.post(
    "/student-imports",
    response_model=ImportJobOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(import_files.MAX_BYTES))],
)
def upload_student_import(
    organization_id: int,
    school_id: int,
    mapping: str | None = Form(default=None, max_length=2000),
    idempotency_key: str | None = Form(default=None, max_length=64),
    excluded_columns: str | None = Form(default=None, max_length=2000),
    date_format: str = Form(default="ISO", max_length=8),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ImportJobOut:
    """Parse and validate the file and store row outcomes. Student records are not touched."""
    ctx = _ctx(session, auth_session, organization_id, "student_import.preview")
    raw = _read_bounded_upload(file, max_bytes=import_files.MAX_BYTES)
    try:
        columns = json.loads(mapping) if mapping else None
    except ValueError as exc:
        raise InvalidInput("mapping must be a JSON object.") from exc
    if columns is not None and not isinstance(columns, dict):
        raise InvalidInput("mapping must be a JSON object.")
    try:
        excluded = json.loads(excluded_columns) if excluded_columns else None
    except ValueError as exc:
        raise InvalidInput("excluded_columns must be a JSON list of column names.") from exc
    if excluded is not None and not (isinstance(excluded, list) and all(isinstance(x, str) for x in excluded)):
        raise InvalidInput("excluded_columns must be a JSON list of column names.")
    with service_transaction(session):
        view = import_svc.preview_import(
            session, ctx, organization_id, school_id, raw=raw, file_name=None, mapping=columns,
            idempotency_key=idempotency_key, excluded_columns=excluded, date_format=date_format,
        )
        return _job_out(view)


@router.get("/student-imports", response_model=ImportJobListOut)
def list_student_imports(
    organization_id: int,
    school_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ImportJobListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_import.list")
    jobs = import_svc.list_jobs(session, ctx, organization_id, school_id, limit=limit, offset=offset)
    return ImportJobListOut(items=[ImportJobOut.model_validate(j) for j in jobs])


@router.get("/student-imports/{job_id}", response_model=ImportJobOut)
def get_student_import(
    organization_id: int,
    school_id: int,
    job_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ImportJobOut:
    ctx = _ctx(session, auth_session, organization_id, "student_import.get")
    return _job_out(import_svc.get_job(session, ctx, organization_id, school_id, job_id))


@router.get("/student-imports/{job_id}/rows", response_model=ImportRowListOut)
def list_student_import_rows(
    organization_id: int,
    school_id: int,
    job_id: int,
    outcome: str | None = Query(default=None, max_length=24),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ImportRowListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_import.rows")
    rows = import_svc.list_rows(
        session, ctx, organization_id, school_id, job_id, outcome=outcome, limit=limit, offset=offset
    )
    return ImportRowListOut(items=[_row_out(r) for r in rows])


@router.post("/student-imports/{job_id}/rows/{row_number}/decision", response_model=ImportRowOut)
def decide_student_import_row(
    organization_id: int,
    school_id: int,
    job_id: int,
    row_number: int,
    payload: ImportRowDecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ImportRowOut:
    ctx = _ctx(session, auth_session, organization_id, "student_import.decide")
    with service_transaction(session):
        row = import_svc.decide_row(
            session, ctx, organization_id, school_id, job_id, row_number, decision=payload.decision,
            reason=payload.reason,
        )
        return _row_out(row)


@router.post("/student-imports/{job_id}/execute", response_model=ImportJobOut)
def execute_student_import(
    organization_id: int,
    school_id: int,
    job_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ImportJobOut:
    ctx = _ctx(session, auth_session, organization_id, "student_import.execute")
    with service_transaction(session):
        return _job_out(import_svc.execute_import(session, ctx, organization_id, school_id, job_id))


@router.post("/student-imports/{job_id}/cancel", response_model=ImportJobOut)
def cancel_student_import(
    organization_id: int,
    school_id: int,
    job_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ImportJobOut:
    ctx = _ctx(session, auth_session, organization_id, "student_import.cancel")
    with service_transaction(session):
        return _job_out(import_svc.cancel_job(session, ctx, organization_id, school_id, job_id))


# --- STU-014: consolidated history --------------------------------------------------------------------------------


@router.get("/students/{student_id}/history", response_model=HistoryOut)
def get_student_history(
    organization_id: int,
    school_id: int,
    student_id: int,
    kind: list[str] | None = Query(default=None, max_length=12),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> HistoryOut:
    ctx = _ctx(session, auth_session, organization_id, "student_history.view")
    if kind and any(k not in HISTORY_KINDS for k in kind):
        raise InvalidInput("Unknown history kind.")
    items, total = history_svc.student_history(
        session, ctx, organization_id, school_id, student_id, kinds=frozenset(kind) if kind else None,
        limit=limit, offset=offset,
    )
    return HistoryOut(items=[HistoryEventOut(**e) for e in items], total=total, limit=limit, offset=offset)


# --- STU-016: masked matching -------------------------------------------------------------------------------------


@router.post("/students/{student_id}/identity-matches/search", response_model=MatchCaseListOut)
def search_identity_matches(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MatchCaseListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_match.search")
    with service_transaction(session):
        found = match_svc.search_matches(session, ctx, organization_id, school_id, student_id)
        return MatchCaseListOut(items=[_match_out(m) for m in found])


@router.get("/student-identity-matches", response_model=MatchCaseListOut)
def list_identity_matches(
    organization_id: int,
    school_id: int,
    match_status: str | None = Query(default=None, alias="status", max_length=24),
    student_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MatchCaseListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_match.list")
    rows = match_svc.list_cases(
        session, ctx, organization_id, school_id, status=match_status, student_id=student_id, limit=limit,
        offset=offset,
    )
    return MatchCaseListOut(items=[_match_out(m) for m in rows])


@router.get("/student-identity-matches/{case_id}", response_model=MatchCaseOut)
def get_identity_match(
    organization_id: int,
    school_id: int,
    case_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MatchCaseOut:
    ctx = _ctx(session, auth_session, organization_id, "student_match.get")
    return _match_out(match_svc.get_case(session, ctx, organization_id, school_id, case_id))


@router.post("/student-identity-matches/{case_id}/review", response_model=MatchCaseOut)
def review_identity_match(
    organization_id: int,
    school_id: int,
    case_id: int,
    payload: MatchReviewIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MatchCaseOut:
    ctx = _ctx(session, auth_session, organization_id, "student_match.review")
    with service_transaction(session):
        return _match_out(
            match_svc.review_case(
                session, ctx, organization_id, school_id, case_id, decision=payload.decision, reason=payload.reason,
                evidence_reference=payload.evidence_reference, expected_row_version=payload.expected_row_version,
            )
        )


@router.get("/student-identity-matches/{case_id}/decisions", response_model=MatchDecisionListOut)
def list_identity_match_decisions(
    organization_id: int,
    school_id: int,
    case_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MatchDecisionListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_match.decisions")
    rows = match_svc.case_decisions(session, ctx, organization_id, school_id, case_id)
    return MatchDecisionListOut(items=[MatchDecisionOut.model_validate(r) for r in rows])


# --- STU-026: purposes and consent --------------------------------------------------------------------------------


@router.post("/student-processing-purposes", response_model=PurposeOut, status_code=status.HTTP_201_CREATED)
def create_processing_purpose(
    organization_id: int,
    school_id: int,
    payload: PurposeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PurposeOut:
    ctx = _ctx(session, auth_session, organization_id, "student_consent.configure")
    with service_transaction(session):
        row = privacy_svc.create_purpose(session, ctx, organization_id, school_id, **payload.model_dump())
        return PurposeOut.model_validate(row)


@router.get("/student-processing-purposes", response_model=PurposeListOut)
def list_processing_purposes(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PurposeListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_consent.purposes")
    rows = privacy_svc.list_purposes(session, ctx, organization_id, school_id)
    return PurposeListOut(items=[PurposeOut.model_validate(r) for r in rows])


@router.post("/student-processing-purposes/{purpose_id}/retire", response_model=PurposeOut)
def retire_processing_purpose(
    organization_id: int,
    school_id: int,
    purpose_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PurposeOut:
    ctx = _ctx(session, auth_session, organization_id, "student_consent.retire_purpose")
    with service_transaction(session):
        return PurposeOut.model_validate(
            privacy_svc.retire_purpose(session, ctx, organization_id, school_id, purpose_id)
        )


@router.post("/students/{student_id}/consents", response_model=ConsentOut, status_code=status.HTTP_201_CREATED)
def record_student_consent(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: ConsentIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ConsentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_consent.record")
    with service_transaction(session):
        row = privacy_svc.record_consent(
            session, ctx, organization_id, school_id, student_id, **payload.model_dump()
        )
        return ConsentOut.model_validate(row)


@router.get("/students/{student_id}/consents", response_model=ConsentListOut)
def list_student_consents(
    organization_id: int,
    school_id: int,
    student_id: int,
    purpose_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ConsentListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_consent.list")
    rows = privacy_svc.list_consents(session, ctx, organization_id, school_id, student_id, purpose_id=purpose_id)
    return ConsentListOut(items=[ConsentOut.model_validate(r) for r in rows])


@router.get("/students/{student_id}/consents/evaluate", response_model=PurposeEvaluationOut)
def evaluate_student_purpose(
    organization_id: int,
    school_id: int,
    student_id: int,
    purpose_code: str = Query(min_length=1, max_length=64),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PurposeEvaluationOut:
    ctx = _ctx(session, auth_session, organization_id, "student_consent.evaluate")
    return PurposeEvaluationOut(
        **privacy_svc.evaluate_purpose(session, ctx, organization_id, school_id, student_id, purpose_code)
    )


# --- STU-026: privacy requests ------------------------------------------------------------------------------------


@router.post("/student-privacy-requests", response_model=PrivacyRequestOut, status_code=status.HTTP_201_CREATED)
def submit_privacy_request(
    organization_id: int,
    school_id: int,
    payload: PrivacyRequestIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.submit")
    with service_transaction(session):
        data = payload.model_dump()
        row = privacy_svc.submit_request(session, ctx, organization_id, school_id, data.pop("student_id"), **data)
        return PrivacyRequestOut.model_validate(row)


@router.get("/student-privacy-requests", response_model=PrivacyRequestListOut)
def list_privacy_requests(
    organization_id: int,
    school_id: int,
    request_status: str | None = Query(default=None, alias="status", max_length=24),
    student_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.list")
    rows = privacy_svc.list_requests(
        session, ctx, organization_id, school_id, status=request_status, student_id=student_id, limit=limit,
        offset=offset,
    )
    return PrivacyRequestListOut(items=[PrivacyRequestOut.model_validate(r) for r in rows])


@router.get("/student-privacy-requests/{request_id}", response_model=PrivacyRequestDetailOut)
def get_privacy_request(
    organization_id: int,
    school_id: int,
    request_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.get")
    return PrivacyRequestDetailOut.model_validate(
        privacy_svc.get_request(session, ctx, organization_id, school_id, request_id)
    )


@router.get("/student-privacy-requests/{request_id}/events", response_model=PrivacyEventListOut)
def list_privacy_request_events(
    organization_id: int,
    school_id: int,
    request_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyEventListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.events")
    rows = privacy_svc.request_events(session, ctx, organization_id, school_id, request_id)
    return PrivacyEventListOut(items=[PrivacyEventOut.model_validate(r) for r in rows])


@router.post("/student-privacy-requests/{request_id}/verify", response_model=PrivacyRequestOut)
def verify_privacy_request(
    organization_id: int,
    school_id: int,
    request_id: int,
    payload: PrivacyVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.verify")
    with service_transaction(session):
        return PrivacyRequestOut.model_validate(
            privacy_svc.verify_request(
                session, ctx, organization_id, school_id, request_id,
                verification_reference=payload.verification_reference,
                expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/student-privacy-requests/{request_id}/decide", response_model=PrivacyRequestOut)
def decide_privacy_request(
    organization_id: int,
    school_id: int,
    request_id: int,
    payload: PrivacyDecideIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.decide")
    with service_transaction(session):
        return PrivacyRequestOut.model_validate(
            privacy_svc.decide_request(
                session, ctx, organization_id, school_id, request_id, disposition=payload.disposition,
                reason=payload.reason, expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/student-privacy-requests/{request_id}/approve-decision", response_model=PrivacyRequestOut)
def approve_privacy_decision(
    organization_id: int,
    school_id: int,
    request_id: int,
    payload: PrivacyApproveIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.approve")
    with service_transaction(session):
        return PrivacyRequestOut.model_validate(
            privacy_svc.approve_decision(
                session, ctx, organization_id, school_id, request_id, note=payload.note,
                expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/student-privacy-requests/{request_id}/return-decision", response_model=PrivacyRequestOut)
def return_privacy_decision(
    organization_id: int,
    school_id: int,
    request_id: int,
    payload: PrivacyReturnIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.return")
    with service_transaction(session):
        return PrivacyRequestOut.model_validate(
            privacy_svc.return_decision(
                session, ctx, organization_id, school_id, request_id, note=payload.note,
                expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/student-privacy-requests/{request_id}/complete", response_model=PrivacyRequestOut)
def complete_privacy_request(
    organization_id: int,
    school_id: int,
    request_id: int,
    payload: PrivacyCompleteIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.complete")
    with service_transaction(session):
        return PrivacyRequestOut.model_validate(
            privacy_svc.complete_request(
                session, ctx, organization_id, school_id, request_id,
                completion_evidence=payload.completion_evidence, expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/student-privacy-requests/{request_id}/withdraw", response_model=PrivacyRequestOut)
def withdraw_privacy_request(
    organization_id: int,
    school_id: int,
    request_id: int,
    payload: PrivacyWithdrawIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PrivacyRequestOut:
    ctx = _ctx(session, auth_session, organization_id, "student_privacy.withdraw")
    with service_transaction(session):
        return PrivacyRequestOut.model_validate(
            privacy_svc.withdraw_request(
                session, ctx, organization_id, school_id, request_id, note=payload.note,
                expected_row_version=payload.expected_row_version,
            )
        )


# --- STU-026: retention -------------------------------------------------------------------------------------------


@router.post("/student-retention-policies", response_model=RetentionPolicyOut, status_code=status.HTTP_201_CREATED)
def create_retention_policy(
    organization_id: int,
    school_id: int,
    payload: RetentionPolicyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RetentionPolicyOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.manage")
    with service_transaction(session):
        row = retention_svc.create_policy(session, ctx, organization_id, school_id, **payload.model_dump())
        return RetentionPolicyOut.model_validate(row)


@router.get("/student-retention-policies", response_model=RetentionPolicyListOut)
def list_retention_policies(
    organization_id: int,
    school_id: int,
    policy_status: str | None = Query(default=None, alias="status", max_length=12),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RetentionPolicyListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.list")
    rows = retention_svc.list_policies(session, ctx, organization_id, school_id, status=policy_status)
    return RetentionPolicyListOut(items=[RetentionPolicyOut.model_validate(r) for r in rows])


@router.post("/student-retention-policies/{policy_id}/activate", response_model=RetentionPolicyOut)
def activate_retention_policy(
    organization_id: int,
    school_id: int,
    policy_id: int,
    payload: PolicyActivateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RetentionPolicyOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.activate")
    with service_transaction(session):
        return RetentionPolicyOut.model_validate(
            retention_svc.activate_policy(
                session, ctx, organization_id, school_id, policy_id, approval_reference=payload.approval_reference,
                expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/student-retention-policies/{policy_id}/reject", response_model=RetentionPolicyOut)
def reject_retention_policy(
    organization_id: int,
    school_id: int,
    policy_id: int,
    payload: PolicyRejectIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RetentionPolicyOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention_policy.reject")
    with service_transaction(session):
        return RetentionPolicyOut.model_validate(
            retention_svc.reject_policy(
                session, ctx, organization_id, school_id, policy_id, reason=payload.reason,
                expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/student-retention-policies/{policy_id}/retire", response_model=RetentionPolicyOut)
def retire_retention_policy(
    organization_id: int,
    school_id: int,
    policy_id: int,
    payload: PolicyRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RetentionPolicyOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.retire")
    with service_transaction(session):
        return RetentionPolicyOut.model_validate(
            retention_svc.retire_policy(
                session, ctx, organization_id, school_id, policy_id,
                expected_row_version=payload.expected_row_version,
            )
        )


@router.post("/students/{student_id}/retention-holds", response_model=HoldOut, status_code=status.HTTP_201_CREATED)
def place_retention_hold(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: HoldIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> HoldOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.place_hold")
    with service_transaction(session):
        row = retention_svc.place_hold(session, ctx, organization_id, school_id, student_id, **payload.model_dump())
        return HoldOut.model_validate(row)


@router.get("/students/{student_id}/retention-holds", response_model=HoldListOut)
def list_retention_holds(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> HoldListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.holds")
    rows = retention_svc.list_holds(session, ctx, organization_id, school_id, student_id)
    return HoldListOut(items=[HoldOut.model_validate(r) for r in rows])


@router.post("/student-retention-holds/{hold_id}/release", response_model=HoldOut)
def release_retention_hold(
    organization_id: int,
    school_id: int,
    hold_id: int,
    payload: HoldReleaseIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> HoldOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.release_hold")
    with service_transaction(session):
        return HoldOut.model_validate(
            retention_svc.release_hold(
                session, ctx, organization_id, school_id, hold_id, reason=payload.reason,
                expected_row_version=payload.expected_row_version,
            )
        )


@router.get("/students/{student_id}/retention-evaluation", response_model=RetentionEvaluationOut)
def evaluate_student_retention(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RetentionEvaluationOut:
    ctx = _ctx(session, auth_session, organization_id, "student_retention.evaluate")
    return RetentionEvaluationOut(
        **retention_svc.evaluate_retention(session, ctx, organization_id, school_id, student_id)
    )
