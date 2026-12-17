"""REST endpoints for the Student Foundation: identity, personal details, documents,
corrections and duplicate review (STU-001, STU-002, STU-024).

Every route names a school: a student is tenant-owned, and a school reaches it only through
its own record of the student. All routes are authorized by the institutional permissions.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.operations import _read_bounded_upload, _require_bounded_request
from app.api.student_schemas import (
    CandidateOut,
    DocumentDetailOut,
    DocumentListOut,
    DocumentOut,
    DocumentRetireIn,
    DocumentVerifyIn,
    DocumentVersionOut,
    DuplicateCaseListOut,
    DuplicateCaseOut,
    DuplicateCheckIn,
    DuplicateCheckOut,
    DuplicateDecisionIn,
    IdentityCorrectionIn,
    IdentityOut,
    IdentityVersionListOut,
    PersonalDetailOut,
    PersonalDetailUpdateIn,
    SensitiveDetailOut,
    SensitiveDetailUpdateIn,
    StudentCreateIn,
    StudentListOut,
    StudentOut,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.documents.storage import DEFAULT_MAX_UPLOAD_BYTES
from app.organizations._guards import require_active_tenant_user
from app.students import documents as doc_svc
from app.students import duplicates as dup_svc
from app.students import service as svc
from app.students.service import UNSET, StudentView

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["students"],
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
        platform_message="Platform operators use a support grant, not student administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _student_out(view: StudentView, personal=None) -> StudentOut:
    return StudentOut(
        id=view.student.id,
        organization_id=view.student.organization_id,
        status=view.student.status,
        record_status=view.record_status,
        origin_school_id=view.student.origin_school_id,
        row_version=view.student.row_version,
        identity=IdentityOut.model_validate(view.identity),
        personal=PersonalDetailOut.model_validate(personal) if personal is not None else None,
    )


def _set(payload, name: str):
    return getattr(payload, name) if name in payload.model_fields_set else UNSET


# --- STU-001 ---


@router.post("/students", response_model=StudentOut, status_code=status.HTTP_201_CREATED)
def create_student(
    organization_id: int,
    school_id: int,
    payload: StudentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> StudentOut:
    ctx = _ctx(session, auth_session, organization_id, "student.create")
    with service_transaction(session):
        view = svc.create_student(session, ctx, organization_id, school_id, **payload.model_dump())
        return _student_out(view)


@router.post("/student-duplicate-checks", response_model=DuplicateCheckOut)
def check_duplicates(
    organization_id: int,
    school_id: int,
    payload: DuplicateCheckIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DuplicateCheckOut:
    ctx = _ctx(session, auth_session, organization_id, "student_duplicate.check")
    found = dup_svc.check_duplicates(
        session, ctx, organization_id, school_id,
        full_name=payload.full_name, date_of_birth=payload.date_of_birth,
    )
    return DuplicateCheckOut(candidates=[CandidateOut(**vars(c)) for c in found])


@router.get("/students", response_model=StudentListOut)
def list_students(
    organization_id: int,
    school_id: int,
    q: str | None = Query(default=None, max_length=100),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> StudentListOut:
    ctx = _ctx(session, auth_session, organization_id, "student.list")
    views, total = svc.list_students(
        session, ctx, organization_id, school_id, q=q, status=status_filter, limit=limit, offset=offset
    )
    return StudentListOut(items=[_student_out(v) for v in views], total=total)


@router.get("/students/{student_id}", response_model=StudentOut)
def get_student(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> StudentOut:
    ctx = _ctx(session, auth_session, organization_id, "student.get")
    view, personal = svc.get_student(session, ctx, organization_id, school_id, student_id)
    return _student_out(view, personal)


# --- STU-002 ---


@router.patch("/students/{student_id}/personal-details", response_model=PersonalDetailOut)
def update_personal_details(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: PersonalDetailUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PersonalDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_personal_detail.update")
    with service_transaction(session):
        row = svc.update_personal_details(
            session, ctx, organization_id, school_id, student_id,
            expected_row_version=payload.expected_row_version,
            gender=_set(payload, "gender"),
            contact_phone=_set(payload, "contact_phone"),
            contact_email=_set(payload, "contact_email"),
            address=_set(payload, "address"),
        )
        return PersonalDetailOut.model_validate(row)


@router.get("/students/{student_id}/sensitive-details", response_model=SensitiveDetailOut | None)
def get_sensitive_details(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SensitiveDetailOut | None:
    ctx = _ctx(session, auth_session, organization_id, "student_sensitive_detail.view")
    with service_transaction(session):  # the read is audited
        row = svc.read_sensitive_details(session, ctx, organization_id, school_id, student_id)
        return SensitiveDetailOut.model_validate(row) if row is not None else None


@router.patch("/students/{student_id}/sensitive-details", response_model=SensitiveDetailOut)
def update_sensitive_details(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: SensitiveDetailUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SensitiveDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_sensitive_detail.update")
    with service_transaction(session):
        row = svc.update_sensitive_details(
            session, ctx, organization_id, school_id, student_id,
            expected_row_version=payload.expected_row_version,
            blood_group=_set(payload, "blood_group"),
            special_needs_note=_set(payload, "special_needs_note"),
        )
        return SensitiveDetailOut.model_validate(row)


@router.post(
    "/students/{student_id}/documents",
    response_model=DocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(DEFAULT_MAX_UPLOAD_BYTES))],
)
def upload_document(
    organization_id: int,
    school_id: int,
    student_id: int,
    category: str = Form(...),
    title: str = Form(...),
    change_reason: str = Form(default="Initial upload"),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_document.create")
    raw = _read_bounded_upload(file)
    with service_transaction(session):
        doc, version = doc_svc.upload_document(
            session, ctx, organization_id, school_id, student_id,
            category=category, title=title, filename=file.filename or "document",
            media_type=file.content_type or "application/octet-stream", data=raw,
            change_reason=change_reason,
        )
        return DocumentDetailOut(
            document=DocumentOut.model_validate(doc), versions=[DocumentVersionOut.model_validate(version)]
        )


@router.get("/students/{student_id}/documents", response_model=DocumentListOut)
def list_documents(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_document.list")
    rows = doc_svc.list_documents(session, ctx, organization_id, school_id, student_id)
    return DocumentListOut(items=[DocumentOut.model_validate(r) for r in rows])


@router.get("/students/{student_id}/documents/{document_id}", response_model=DocumentDetailOut)
def get_document(
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_document.get")
    doc, versions = doc_svc.get_document(session, ctx, organization_id, school_id, student_id, document_id)
    return DocumentDetailOut(
        document=DocumentOut.model_validate(doc),
        versions=[DocumentVersionOut.model_validate(v) for v in versions],
    )


@router.post(
    "/students/{student_id}/documents/{document_id}/versions",
    response_model=DocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(DEFAULT_MAX_UPLOAD_BYTES))],
)
def upload_document_version(
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    expected_row_version: int = Form(..., ge=1),
    change_reason: str = Form(...),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "student_document.add_version")
    raw = _read_bounded_upload(file)
    with service_transaction(session):
        doc_svc.upload_version(
            session, ctx, organization_id, school_id, student_id, document_id,
            expected_row_version=expected_row_version, filename=file.filename or "document",
            media_type=file.content_type or "application/octet-stream", data=raw,
            change_reason=change_reason,
        )
        doc, versions = doc_svc.get_document(session, ctx, organization_id, school_id, student_id, document_id)
        return DocumentDetailOut(
            document=DocumentOut.model_validate(doc),
            versions=[DocumentVersionOut.model_validate(v) for v in versions],
        )


@router.get("/students/{student_id}/documents/{document_id}/download")
def download_document(
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    version_id: int | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> Response:
    ctx = _ctx(session, auth_session, organization_id, "student_document.download")
    with service_transaction(session):  # the download is audited
        version, raw = doc_svc.download_document(
            session, ctx, organization_id, school_id, student_id, document_id, version_id=version_id
        )
    return Response(
        content=raw,
        media_type=version.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{version.display_filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/students/{student_id}/documents/{document_id}/verify", response_model=DocumentOut)
def verify_document(
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    payload: DocumentVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_document.verify")
    with service_transaction(session):
        doc = doc_svc.verify_document(
            session, ctx, organization_id, school_id, student_id, document_id,
            expected_row_version=payload.expected_row_version,
            verification_status=payload.verification_status,
        )
        return DocumentOut.model_validate(doc)


@router.post("/students/{student_id}/documents/{document_id}/retire", response_model=DocumentOut)
def retire_document(
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    payload: DocumentRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_document.retire")
    with service_transaction(session):
        doc = doc_svc.retire_document(
            session, ctx, organization_id, school_id, student_id, document_id,
            expected_row_version=payload.expected_row_version,
        )
        return DocumentOut.model_validate(doc)


# --- STU-024 ---


@router.get("/students/{student_id}/identity-versions", response_model=IdentityVersionListOut)
def list_identity_versions(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> IdentityVersionListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_identity.list")
    rows = svc.list_identity_versions(session, ctx, organization_id, school_id, student_id)
    return IdentityVersionListOut(items=[IdentityOut.model_validate(r) for r in rows])


@router.post(
    "/students/{student_id}/identity-corrections",
    response_model=IdentityOut,
    status_code=status.HTTP_201_CREATED,
)
def correct_identity(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: IdentityCorrectionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> IdentityOut:
    ctx = _ctx(session, auth_session, organization_id, "student_identity.correct")
    with service_transaction(session):
        row = svc.correct_identity(
            session, ctx, organization_id, school_id, student_id,
            expected_version_number=payload.expected_version_number,
            reason=payload.reason,
            full_name=_set(payload, "full_name"),
            given_name=_set(payload, "given_name"),
            family_name=_set(payload, "family_name"),
            preferred_name=_set(payload, "preferred_name"),
            date_of_birth=_set(payload, "date_of_birth"),
        )
        return IdentityOut.model_validate(row)


def _case_out(case, sides) -> DuplicateCaseOut:
    return DuplicateCaseOut(
        id=case.id, status=case.status, match_basis=case.match_basis,
        similarity_permille=case.similarity_permille,
        students=[CandidateOut(**vars(s)) for s in sides],
        decided_by_user_id=case.decided_by_user_id, decided_at=case.decided_at,
        decision_reason=case.decision_reason, row_version=case.row_version,
    )


@router.post(
    "/students/{student_id}/duplicate-scan",
    response_model=DuplicateCaseListOut,
    status_code=status.HTTP_201_CREATED,
)
def scan_student(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DuplicateCaseListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_duplicate.scan")
    with service_transaction(session):
        opened = dup_svc.scan_student(session, ctx, organization_id, school_id, student_id)
        ids = {c.id for c in opened}
        cases, _ = dup_svc.list_cases(session, ctx, organization_id, school_id, limit=200)
        items = [_case_out(c, s) for c, s in cases if c.id in ids]
        return DuplicateCaseListOut(items=items, total=len(items))


@router.get("/student-duplicate-cases", response_model=DuplicateCaseListOut)
def list_cases(
    organization_id: int,
    school_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DuplicateCaseListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_duplicate.list")
    cases, total = dup_svc.list_cases(
        session, ctx, organization_id, school_id, status=status_filter, limit=limit, offset=offset
    )
    return DuplicateCaseListOut(items=[_case_out(c, s) for c, s in cases], total=total)


@router.post("/student-duplicate-cases/{case_id}/decision", response_model=DuplicateCaseOut)
def decide_case(
    organization_id: int,
    school_id: int,
    case_id: int,
    payload: DuplicateDecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DuplicateCaseOut:
    ctx = _ctx(session, auth_session, organization_id, "student_duplicate.decide")
    with service_transaction(session):
        case = dup_svc.decide_case(
            session, ctx, organization_id, school_id, case_id,
            outcome=payload.outcome, reason=payload.reason,
            expected_row_version=payload.expected_row_version,
        )
        cases, _ = dup_svc.list_cases(session, ctx, organization_id, school_id, limit=200)
        sides = next(s for c, s in cases if c.id == case.id)
        return _case_out(case, sides)
