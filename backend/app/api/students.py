"""REST endpoints for the Student Foundation: identity, personal details, documents,
corrections and duplicate review (STU-001, STU-002, STU-024).

Every route names a school: a student is tenant-owned, and a school reaches it only through
its own record of the student. All routes are authorized by the institutional permissions.
"""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.operations import _read_bounded_upload, _require_bounded_request
from app.api.student_relationship_schemas import (
    EmergencyContactCreateIn,
    EmergencyContactListOut,
    EmergencyContactOut,
    EmergencyContactUpdateIn,
    EndIn,
    GuardianContactRestrictionIn,
    GuardianCreateIn,
    GuardianListOut,
    GuardianOut,
    GuardianUpdateIn,
    GuardianVerifyIn,
    PersonIn,
    PersonOut,
    PersonSummaryListOut,
    PersonSummaryOut,
    PersonUpdateIn,
    PrimaryIn,
)
from app.api.student_enrollment_schemas import (
    EnrollmentCreateIn,
    EnrollmentEndIn,
    EnrollmentListOut,
    EnrollmentOut,
    EnrollmentUpdateIn,
    PlacementChangeIn,
    PlacementListOut,
    PlacementOut,
    YearEnrollmentPageOut,
)
from app.api.student_register_schemas import (
    AllocateIn,
    AllocationOut,
    CorrectIn,
    DecisionIn,
    DecisionListOut,
    DecisionOut,
    EntryCreateIn,
    EntryListOut,
    EntryOut,
    ExitIn,
    FinalizeIn,
    IdentifierListOut,
    IdentifierOut,
    ManualIssueIn,
    PolicyIn,
    PolicyListOut,
    PolicyOut,
    ReadmissionEvaluationOut,
    RegistryStatusListOut,
    RegistryStatusOut,
    SchemeSummaryOut,
)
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
from app.authz.access import resolve
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.documents.storage import DEFAULT_MAX_UPLOAD_BYTES
from app.organizations._guards import require_active_tenant_user
from app.students import documents as doc_svc
from app.students import enrollment as enr_svc
from app.students import duplicates as dup_svc
from app.students import register as reg_svc
from app.students import privacy as privacy_svc
from app.students import relationships as rel_svc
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


# --- STU-003 / STU-027: related persons, guardians and emergency contacts ---


def _person_out(p) -> PersonOut:
    return PersonOut(
        id=p.id, full_name=p.full_name, status=p.status, mobile_number=p.mobile_number, email=p.email,
        alternate_number=p.alternate_number, address=p.address_json, origin_school_id=p.origin_school_id,
        row_version=p.row_version,
    )


def _new_person(payload: PersonIn | None):
    return rel_svc.NewPerson(**payload.model_dump()) if payload is not None else None


def _guardian_out(row, person, current: bool) -> GuardianOut:
    return GuardianOut(
        id=row.id, student_id=row.student_id, person=_person_out(person),
        relationship_type=row.relationship_type, status=row.status, is_primary=row.is_primary,
        started_on=row.started_on, ended_on=row.ended_on, verification_status=row.verification_status,
        verified_by_user_id=row.verified_by_user_id, verified_at=row.verified_at,
        evidence_document_id=row.evidence_document_id, is_current=current, row_version=row.row_version,
        contact_restriction=row.contact_restriction,
    )


def _contact_out(row, person, current: bool) -> EmergencyContactOut:
    return EmergencyContactOut(
        id=row.id, student_id=row.student_id, person=_person_out(person),
        relationship_label=row.relationship_label, priority=row.priority,
        is_authorized_pickup=row.is_authorized_pickup, status=row.status, started_on=row.started_on,
        ended_on=row.ended_on, is_current=current, row_version=row.row_version,
    )


def _person_of(session: Session, row):
    from sqlalchemy import select

    from app.students.relationship_models import RelatedPerson

    return session.scalar(
        select(RelatedPerson).where(
            RelatedPerson.organization_id == row.organization_id, RelatedPerson.id == row.person_id
        )
    )


def _reveal_contacts(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> bool:
    """STU-020: contact details are unmasked only for a holder of ``student_relationship.contact_view``."""
    ctx = _ctx(session, auth_session, organization_id, "related_person.contact_view")
    with session.begin():
        return privacy_svc.can_see_contacts(session, ctx, school_id)


def _mask_person(person: PersonOut) -> PersonOut:
    return person.model_copy(update={
        "mobile_number": privacy_svc.mask_phone(person.mobile_number), "email": privacy_svc.mask_email(person.email),
        "alternate_number": privacy_svc.mask_phone(person.alternate_number), "address": None,
    })


def _person_out_m(reveal: bool, p) -> PersonOut:
    out = _person_out(p)
    return out if reveal else _mask_person(out)


def _guardian_out_m(reveal: bool, row, person, current: bool) -> GuardianOut:
    out = _guardian_out(row, person, current)
    return out if reveal else out.model_copy(update={"person": _mask_person(out.person)})


def _contact_out_m(reveal: bool, row, person, current: bool) -> EmergencyContactOut:
    out = _contact_out(row, person, current)
    return out if reveal else out.model_copy(update={"person": _mask_person(out.person)})


def _guardian_action_m(reveal: bool, session, row) -> GuardianOut:
    return _guardian_out_m(reveal, row, _person_of(session, row), row.status == "ACTIVE")


@router.post("/related-persons", response_model=PersonOut, status_code=status.HTTP_201_CREATED)
def create_related_person(
    organization_id: int,
    school_id: int,
    payload: PersonIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PersonOut:
    ctx = _ctx(session, auth_session, organization_id, "related_person.create")
    with service_transaction(session):
        return _person_out_m(reveal, rel_svc.create_person(session, ctx, organization_id, school_id, **payload.model_dump()))


@router.get("/related-persons", response_model=PersonSummaryListOut)
def search_related_persons(
    organization_id: int,
    school_id: int,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PersonSummaryListOut:
    ctx = _ctx(session, auth_session, organization_id, "related_person.list")
    rows = rel_svc.list_people(session, ctx, organization_id, school_id, q=q, limit=limit, offset=offset)
    return PersonSummaryListOut(
        items=[PersonSummaryOut(id=p.id, full_name=p.full_name, status=p.status) for p in rows]
    )


@router.get("/related-persons/{person_id}", response_model=PersonOut)
def get_related_person(
    organization_id: int,
    school_id: int,
    person_id: int,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PersonOut:
    ctx = _ctx(session, auth_session, organization_id, "related_person.get")
    return _person_out_m(reveal, rel_svc.get_person(session, ctx, organization_id, school_id, person_id))


@router.patch("/related-persons/{person_id}", response_model=PersonOut)
def update_related_person(
    organization_id: int,
    school_id: int,
    person_id: int,
    payload: PersonUpdateIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PersonOut:
    ctx = _ctx(session, auth_session, organization_id, "related_person.update")
    with service_transaction(session):
        row = rel_svc.update_person(
            session, ctx, organization_id, school_id, person_id,
            expected_row_version=payload.expected_row_version,
            full_name=_set(payload, "full_name"), mobile_number=_set(payload, "mobile_number"),
            email=_set(payload, "email"), alternate_number=_set(payload, "alternate_number"),
            address=_set(payload, "address"), status=_set(payload, "status"),
        )
        return _person_out_m(reveal, row)


@router.get("/students/{student_id}/guardians", response_model=GuardianListOut)
def list_guardians(
    organization_id: int,
    school_id: int,
    student_id: int,
    as_of: date | None = Query(default=None),
    include_history: bool = Query(default=False),
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> GuardianListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_guardian.list")
    rows = rel_svc.list_guardians(
        session, ctx, organization_id, school_id, student_id, as_of=as_of, include_history=include_history
    )
    return GuardianListOut(items=[_guardian_out_m(reveal, r, p, c) for r, p, c in rows])


@router.post(
    "/students/{student_id}/guardians", response_model=GuardianOut, status_code=status.HTTP_201_CREATED
)
def add_guardian(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: GuardianCreateIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> GuardianOut:
    ctx = _ctx(session, auth_session, organization_id, "student_guardian.create")
    with service_transaction(session):
        row = rel_svc.add_guardian(
            session, ctx, organization_id, school_id, student_id, person_id=payload.person_id,
            new_person=_new_person(payload.new_person), relationship_type=payload.relationship_type,
            is_primary=payload.is_primary, started_on=payload.started_on,
        )
        return _guardian_out_m(reveal, row, _person_of(session, row), True)


@router.patch("/students/{student_id}/guardians/{relationship_id}", response_model=GuardianOut)
def update_guardian(
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    payload: GuardianUpdateIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> GuardianOut:
    ctx = _ctx(session, auth_session, organization_id, "student_guardian.update")
    with service_transaction(session):
        row = rel_svc.update_guardian(
            session, ctx, organization_id, school_id, student_id, relationship_id,
            expected_row_version=payload.expected_row_version,
            relationship_type=_set(payload, "relationship_type"), started_on=_set(payload, "started_on"),
        )
        return _guardian_action_m(reveal, session, row)


@router.post("/students/{student_id}/guardians/{relationship_id}/verify", response_model=GuardianOut)
def verify_guardian(
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    payload: GuardianVerifyIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> GuardianOut:
    ctx = _ctx(session, auth_session, organization_id, "student_guardian.verify")
    with service_transaction(session):
        row = rel_svc.verify_guardian(
            session, ctx, organization_id, school_id, student_id, relationship_id,
            expected_row_version=payload.expected_row_version, outcome=payload.outcome,
            evidence_document_id=payload.evidence_document_id,
        )
        out = _guardian_action_m(reveal, session, row)
        # A verifier who does not maintain relationships never receives withheld contacts.
        if row.contact_restriction == "WITHHOLD" and not resolve(session, ctx).allows(
            "student_relationship.manage", school_id
        ):
            out = out.model_copy(update={"person": out.person.model_copy(update={
                "mobile_number": None, "email": None, "alternate_number": None, "address": None,
            })})
        return out


@router.put(
    "/students/{student_id}/guardians/{relationship_id}/contact-restriction",
    response_model=GuardianOut,
)
def set_guardian_contact_restriction(
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    payload: GuardianContactRestrictionIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> GuardianOut:
    ctx = _ctx(session, auth_session, organization_id, "student_guardian.contact_restriction")
    with service_transaction(session):
        row = rel_svc.set_contact_restriction(
            session, ctx, organization_id, school_id, student_id, relationship_id,
            expected_row_version=payload.expected_row_version,
            restriction=payload.contact_restriction, reason=payload.reason,
        )
        return _guardian_action_m(reveal, session, row)


@router.post("/students/{student_id}/guardians/{relationship_id}/primary", response_model=GuardianOut)
def set_primary_guardian(
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    payload: PrimaryIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> GuardianOut:
    ctx = _ctx(session, auth_session, organization_id, "student_guardian.primary")
    with service_transaction(session):
        row = rel_svc.set_primary(
            session, ctx, organization_id, school_id, student_id, relationship_id,
            expected_row_version=payload.expected_row_version, primary=payload.primary,
        )
        return _guardian_action_m(reveal, session, row)


@router.post("/students/{student_id}/guardians/{relationship_id}/end", response_model=GuardianOut)
def end_guardian(
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    payload: EndIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> GuardianOut:
    ctx = _ctx(session, auth_session, organization_id, "student_guardian.end")
    with service_transaction(session):
        row = rel_svc.end_guardian(
            session, ctx, organization_id, school_id, student_id, relationship_id,
            expected_row_version=payload.expected_row_version, ended_on=payload.ended_on,
        )
        return _guardian_out_m(reveal, row, _person_of(session, row), False)


@router.get("/students/{student_id}/emergency-contacts", response_model=EmergencyContactListOut)
def list_emergency_contacts(
    organization_id: int,
    school_id: int,
    student_id: int,
    as_of: date | None = Query(default=None),
    include_history: bool = Query(default=False),
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EmergencyContactListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_emergency_contact.list")
    rows = rel_svc.list_emergency_contacts(
        session, ctx, organization_id, school_id, student_id, as_of=as_of, include_history=include_history
    )
    return EmergencyContactListOut(items=[_contact_out_m(reveal, r, p, c) for r, p, c in rows])


@router.post(
    "/students/{student_id}/emergency-contacts",
    response_model=EmergencyContactOut,
    status_code=status.HTTP_201_CREATED,
)
def add_emergency_contact(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: EmergencyContactCreateIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EmergencyContactOut:
    ctx = _ctx(session, auth_session, organization_id, "student_emergency_contact.create")
    with service_transaction(session):
        row = rel_svc.add_emergency_contact(
            session, ctx, organization_id, school_id, student_id, person_id=payload.person_id,
            new_person=_new_person(payload.new_person), relationship_label=payload.relationship_label,
            priority=payload.priority, is_authorized_pickup=payload.is_authorized_pickup,
            started_on=payload.started_on,
        )
        return _contact_out_m(reveal, row, _person_of(session, row), True)


@router.patch(
    "/students/{student_id}/emergency-contacts/{contact_id}", response_model=EmergencyContactOut
)
def update_emergency_contact(
    organization_id: int,
    school_id: int,
    student_id: int,
    contact_id: int,
    payload: EmergencyContactUpdateIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EmergencyContactOut:
    ctx = _ctx(session, auth_session, organization_id, "student_emergency_contact.update")
    with service_transaction(session):
        row = rel_svc.update_emergency_contact(
            session, ctx, organization_id, school_id, student_id, contact_id,
            expected_row_version=payload.expected_row_version,
            relationship_label=_set(payload, "relationship_label"), priority=_set(payload, "priority"),
            is_authorized_pickup=_set(payload, "is_authorized_pickup"),
        )
        return _contact_out_m(reveal, row, _person_of(session, row), True)


@router.post(
    "/students/{student_id}/emergency-contacts/{contact_id}/end", response_model=EmergencyContactOut
)
def end_emergency_contact(
    organization_id: int,
    school_id: int,
    student_id: int,
    contact_id: int,
    payload: EndIn,
    reveal: bool = Depends(_reveal_contacts),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EmergencyContactOut:
    ctx = _ctx(session, auth_session, organization_id, "student_emergency_contact.end")
    with service_transaction(session):
        row = rel_svc.end_emergency_contact(
            session, ctx, organization_id, school_id, student_id, contact_id,
            expected_row_version=payload.expected_row_version, ended_on=payload.ended_on,
        )
        return _contact_out_m(reveal, row, _person_of(session, row), False)


# --- STU-004, STU-005, STU-018, STU-019: numbers, General Register, readmission gate ---


def _identifier_out(row) -> IdentifierOut:
    return IdentifierOut(
        id=row.id, student_id=row.student_id, student_school_record_id=row.student_school_record_id,
        registry=row.registry_type, value=row.identifier_value, status=row.status, source=row.source,
        effective_on=row.effective_on, superseded_on=row.superseded_on,
        replaces_identifier_id=row.replaces_identifier_id, reason=row.reason, row_version=row.row_version,
    )


def _entry_out(view) -> EntryOut:
    e = view.entry
    return EntryOut(
        id=e.id, student_id=e.student_id, student_school_record_id=e.student_school_record_id,
        registered_on=e.registered_on, status=view.status, exit_on=e.exit_on, exit_reference=e.exit_reference,
        admission_number=view.admission_number, gr_number=view.gr_number,
        admission_identifier_id=e.admission_identifier_id, gr_identifier_id=e.gr_identifier_id,
        previous_entry_id=e.previous_entry_id, readmission_rule=e.readmission_rule,
        readmission_basis=e.readmission_basis, readmission_policy_id=e.readmission_policy_id,
        finalized=e.finalized_at is not None, finalized_at=e.finalized_at, row_version=e.row_version,
    )


def _policy_out(row) -> PolicyOut:
    return PolicyOut(
        id=row.id, readmission_gr_rule=row.readmission_gr_rule, basis_reference=row.basis_reference,
        effective_from=row.effective_from, status=row.status, retired_on=row.retired_on,
        row_version=row.row_version,
    )


def _decision_out(row) -> DecisionOut:
    return DecisionOut(
        id=row.id, student_id=row.student_id, previous_entry_id=row.previous_entry_id, decision=row.decision,
        reason=row.reason, basis_reference=row.basis_reference, status=row.status,
        consumed_by_entry_id=row.consumed_by_entry_id, decided_by_user_id=row.decided_by_user_id,
        created_at=row.created_at,
    )


@router.get("/student-registries", response_model=RegistryStatusListOut)
def student_registries(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RegistryStatusListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_registry.list")
    items = []
    for r in reg_svc.registry_status(session, ctx, organization_id, school_id):
        scheme = None
        if r.scheme is not None:
            scheme = SchemeSummaryOut(
                id=r.scheme.id, scheme_code=r.scheme.scheme_code, version_number=r.scheme.version_number,
                format_pattern=r.scheme.format_pattern, reset_policy=r.scheme.reset_policy,
                effective_from=r.scheme.effective_from, effective_to=r.scheme.effective_to,
            )
        items.append(RegistryStatusOut(registry=r.registry, scheme=scheme, issued_count=r.issued_count))
    return RegistryStatusListOut(items=items)


@router.get("/student-register-policy", response_model=PolicyListOut)
def get_register_policy(
    organization_id: int,
    school_id: int,
    include_history: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register_policy.list")
    rows = reg_svc.get_register_policy(session, ctx, organization_id, school_id, include_history=include_history)
    return PolicyListOut(items=[_policy_out(r) for r in rows])


@router.put("/student-register-policy", response_model=PolicyOut)
def set_register_policy(
    organization_id: int,
    school_id: int,
    payload: PolicyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register_policy.set")
    with service_transaction(session):
        row = reg_svc.set_register_policy(
            session, ctx, organization_id, school_id, readmission_gr_rule=payload.readmission_gr_rule,
            basis_reference=payload.basis_reference, effective_from=payload.effective_from,
        )
        return _policy_out(row)


@router.get("/students/{student_id}/identifiers", response_model=IdentifierListOut)
def list_identifiers(
    organization_id: int,
    school_id: int,
    student_id: int,
    include_history: bool = Query(default=False),
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> IdentifierListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_identifier.list")
    rows = reg_svc.list_identifiers(
        session, ctx, organization_id, school_id, student_id, include_history=include_history, as_of=as_of
    )
    return IdentifierListOut(items=[_identifier_out(r) for r in rows])


@router.post("/students/{student_id}/identifiers/allocate", response_model=AllocationOut)
def allocate_identifier(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: AllocateIn,
    response: Response,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AllocationOut:
    ctx = _ctx(session, auth_session, organization_id, "student_identifier.allocate")
    with service_transaction(session):
        row, created = reg_svc.allocate_identifier(
            session, ctx, organization_id, school_id, student_id, payload.registry,
            effective_on=payload.effective_on,
        )
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return AllocationOut(identifier=_identifier_out(row), allocated_now=created)


@router.post(
    "/students/{student_id}/identifiers/manual", response_model=IdentifierOut, status_code=status.HTTP_201_CREATED
)
def issue_manual_identifier(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: ManualIssueIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> IdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "student_identifier.manual")
    with service_transaction(session):
        row = reg_svc.issue_manual_identifier(
            session, ctx, organization_id, school_id, student_id, payload.registry,
            value=payload.value, reason=payload.reason, effective_on=payload.effective_on,
        )
        return _identifier_out(row)


@router.post("/students/{student_id}/identifiers/{student_identifier_id}/correct", response_model=IdentifierOut)
def correct_identifier(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_identifier_id: int,
    payload: CorrectIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> IdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "student_identifier.correct")
    with service_transaction(session):
        row = reg_svc.correct_identifier(
            session, ctx, organization_id, school_id, student_id, student_identifier_id,
            expected_row_version=payload.expected_row_version, new_value=payload.new_value, reason=payload.reason,
        )
        return _identifier_out(row)


@router.get("/students/{student_id}/register", response_model=EntryListOut)
def list_register(
    organization_id: int,
    school_id: int,
    student_id: int,
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EntryListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register.list")
    views = reg_svc.list_register(session, ctx, organization_id, school_id, student_id, as_of=as_of)
    return EntryListOut(items=[_entry_out(v) for v in views])


@router.post("/students/{student_id}/register", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
def establish_register_entry(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: EntryCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EntryOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register.create")
    with service_transaction(session):
        entry = reg_svc.establish_register_entry(
            session, ctx, organization_id, school_id, student_id, registered_on=payload.registered_on
        )
        return _entry_out(reg_svc.entry_view(session, entry))


@router.post("/students/{student_id}/register/{register_entry_id}/exit", response_model=EntryOut)
def record_register_exit(
    organization_id: int,
    school_id: int,
    student_id: int,
    register_entry_id: int,
    payload: ExitIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EntryOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register.exit")
    with service_transaction(session):
        entry = reg_svc.record_exit_reference(
            session, ctx, organization_id, school_id, student_id, register_entry_id,
            expected_row_version=payload.expected_row_version, kind=payload.kind, exit_on=payload.exit_on,
            reference=payload.reference,
        )
        return _entry_out(reg_svc.entry_view(session, entry))


@router.post("/students/{student_id}/register/{register_entry_id}/finalize", response_model=EntryOut)
def finalize_register_entry(
    organization_id: int,
    school_id: int,
    student_id: int,
    register_entry_id: int,
    payload: FinalizeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EntryOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register.finalize")
    with service_transaction(session):
        entry = reg_svc.finalize_entry(
            session, ctx, organization_id, school_id, student_id, register_entry_id,
            expected_row_version=payload.expected_row_version,
        )
        return _entry_out(reg_svc.entry_view(session, entry))


@router.get("/students/{student_id}/register-readmission", response_model=ReadmissionEvaluationOut)
def evaluate_readmission(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ReadmissionEvaluationOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register.evaluate")
    state, live, current = reg_svc.evaluate_readmission(session, ctx, organization_id, school_id, student_id)
    prev = reg_svc.entry_view(session, state.previous) if state.previous is not None else None
    return ReadmissionEvaluationOut(
        student_id=student_id, state=state.state, decision_required=state.state == "DECISION_REQUIRED",
        resolved_rule=state.rule, previous_entry_id=state.previous.id if state.previous else None,
        previous_admission_number=prev.admission_number if prev else None,
        previous_gr_number=prev.gr_number if prev else None,
        policy=_policy_out(state.policy) if state.policy is not None else None,
        decision=_decision_out(state.decision) if state.decision is not None else None,
        live_record_id=live.id if live is not None else None, live_record_has_entry=current is not None,
    )


@router.get("/students/{student_id}/register-decisions", response_model=DecisionListOut)
def list_readmission_decisions(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DecisionListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register_decision.list")
    rows = reg_svc.list_readmission_decisions(session, ctx, organization_id, school_id, student_id)
    return DecisionListOut(items=[_decision_out(r) for r in rows])


@router.post(
    "/students/{student_id}/register-decisions", response_model=DecisionOut, status_code=status.HTTP_201_CREATED
)
def record_readmission_decision(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: DecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DecisionOut:
    ctx = _ctx(session, auth_session, organization_id, "student_register_decision.create")
    with service_transaction(session):
        row = reg_svc.record_readmission_decision(
            session, ctx, organization_id, school_id, student_id, previous_entry_id=payload.previous_entry_id,
            decision=payload.decision, reason=payload.reason, basis_reference=payload.basis_reference,
        )
        return _decision_out(row)



# --- academic enrollment and placement history (STU-006) ----------------------------------------------


def _placement_out(row) -> PlacementOut:
    return PlacementOut(
        id=row.id, enrollment_id=row.enrollment_id, class_id=row.class_id, stream_id=row.stream_id,
        section_id=row.section_id, campus_id=row.campus_id, effective_from=row.effective_from,
        effective_to=row.effective_to, status=row.status, reason=row.reason,
        reserves_capacity=bool(row.reserves_capacity), created_at=row.created_at,
        row_version=row.row_version,
    )


def _enrollment_out(view) -> EnrollmentOut:
    e = view.enrollment
    return EnrollmentOut(
        id=e.id, student_id=e.student_id, student_school_record_id=e.student_school_record_id,
        academic_year_id=e.academic_year_id, status=e.status, started_on=e.started_on, ended_on=e.ended_on,
        end_reason=e.end_reason, enrollment_reference=e.enrollment_reference, remarks=e.remarks,
        activated_at=e.activated_at, row_version=e.row_version,
        current_placement=_placement_out(view.placement) if view.placement is not None else None,
    )


def _placement_input(body) -> enr_svc.PlacementInput:
    return enr_svc.PlacementInput(
        class_id=body.class_id, stream_id=body.stream_id, section_id=body.section_id,
        campus_id=body.campus_id, effective_from=body.effective_from, reason=body.reason,
        reserve_capacity=getattr(body, "reserve_capacity", False),
    )


@router.post(
    "/students/{student_id}/enrollments", response_model=EnrollmentOut, status_code=status.HTTP_201_CREATED
)
def create_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: EnrollmentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.create")
    with service_transaction(session):
        view = enr_svc.create_enrollment(
            session, ctx, organization_id, school_id, student_id,
            academic_year_id=payload.academic_year_id, started_on=payload.started_on,
            enrollment_reference=payload.enrollment_reference, remarks=payload.remarks,
            placement=_placement_input(payload.placement) if payload.placement else None,
            lifecycle=payload.status,
        )
        return _enrollment_out(view)


@router.get("/students/{student_id}/enrollments", response_model=EnrollmentListOut)
def list_student_enrollments(
    organization_id: int,
    school_id: int,
    student_id: int,
    include_history: bool = Query(default=False),
    academic_year_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.list")
    views = enr_svc.list_enrollments(
        session, ctx, organization_id, school_id, student_id,
        include_history=include_history, academic_year_id=academic_year_id,
    )
    return EnrollmentListOut(items=[_enrollment_out(v) for v in views])


@router.get("/students/{student_id}/enrollments/current", response_model=EnrollmentOut)
def get_current_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.current")
    return _enrollment_out(enr_svc.current_enrollment(session, ctx, organization_id, school_id, student_id))


@router.get("/students/{student_id}/enrollments/{student_enrollment_id}", response_model=EnrollmentOut)
def get_student_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.get")
    return _enrollment_out(
        enr_svc.get_enrollment(session, ctx, organization_id, school_id, student_id, student_enrollment_id)
    )


@router.patch("/students/{student_id}/enrollments/{student_enrollment_id}", response_model=EnrollmentOut)
def update_student_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    payload: EnrollmentUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.update")
    with service_transaction(session):
        view = enr_svc.update_enrollment(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id,
            expected_row_version=payload.expected_row_version,
            fields=payload.model_dump(exclude_unset=True, exclude={"expected_row_version"}),
        )
        return _enrollment_out(view)


@router.post("/students/{student_id}/enrollments/{student_enrollment_id}/end", response_model=EnrollmentOut)
def end_student_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    payload: EnrollmentEndIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.end")
    with service_transaction(session):
        view = enr_svc.end_enrollment(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id,
            expected_row_version=payload.expected_row_version, ended_on=payload.ended_on, reason=payload.reason,
        )
        return _enrollment_out(view)


@router.get("/students/{student_id}/enrollments/{student_enrollment_id}/placements", response_model=PlacementListOut)
def list_enrollment_placements(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PlacementListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_placement.list")
    rows = enr_svc.list_placements(session, ctx, organization_id, school_id, student_id, student_enrollment_id)
    return PlacementListOut(items=[_placement_out(r) for r in rows])


@router.post(
    "/students/{student_id}/enrollments/{student_enrollment_id}/placements",
    response_model=PlacementOut,
    status_code=status.HTTP_201_CREATED,
)
def place_enrolled_student(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    payload: PlacementChangeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PlacementOut:
    ctx = _ctx(session, auth_session, organization_id, "student_placement.create")
    with service_transaction(session):
        row = enr_svc.place_student(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id,
            _placement_input(payload), expected_placement_version=payload.expected_placement_version,
        )
        return _placement_out(row)


@router.get("/academic-years/{year_id}/student-enrollments", response_model=YearEnrollmentPageOut)
def list_year_enrollments(
    organization_id: int,
    school_id: int,
    year_id: int,
    enrollment_status: str = Query(default="ACTIVE", alias="status"),
    class_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> YearEnrollmentPageOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.year_list")
    page = enr_svc.list_year_enrollments(
        session, ctx, organization_id, school_id, year_id, status=enrollment_status,
        class_id=class_id, stream_id=stream_id, section_id=section_id, limit=limit, offset=offset,
    )
    return YearEnrollmentPageOut(
        total=page.total, limit=limit, offset=offset, items=[_enrollment_out(v) for v in page.items]
    )
