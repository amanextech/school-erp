"""REST endpoints for TRUST-017 (Institutional Documents & Compliance Register)."""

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
from app.api.operations_schemas import DocumentVersionOut
from app.api.trust_document_schemas import (
    TrustDocumentCreateIn,
    TrustDocumentDetailOut,
    TrustDocumentLinkIn,
    TrustDocumentLinkOut,
    TrustDocumentListOut,
    TrustDocumentOptionsOut,
    TrustDocumentOut,
    TrustDocumentRetireIn,
    TrustDocumentUpdateIn,
    ValidityEntryOut,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.documents import trust_service as trust_docs
from app.documents.models import LINK_ROLES, TRUST_DOCUMENT_CATEGORIES, TRUST_LINK_KINDS
from app.documents.storage import ALLOWED_MEDIA_SIGNATURES, DEFAULT_MAX_UPLOAD_BYTES
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/trust-documents",
    tags=["trust-documents"],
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
        platform_message="Platform operators use a support grant, not Trust document administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _out(session: Session, organization_id: int, row) -> TrustDocumentOut:
    dto = TrustDocumentOut.model_validate(row)
    dto.has_file = row.current_version_id is not None
    dto.renewal_state = trust_docs.compute_renewal_state(row, trust_docs.today_for(session, organization_id))
    return dto


def _detail(session: Session, organization_id: int, detail) -> TrustDocumentDetailOut:
    return TrustDocumentDetailOut(
        document=_out(session, organization_id, detail.document),
        versions=[DocumentVersionOut.model_validate(v) for v in detail.versions],
        links=[TrustDocumentLinkOut.model_validate(link) for link in detail.links],
        history=[ValidityEntryOut.model_validate(h) for h in detail.history],
    )


@router.get("/options", response_model=TrustDocumentOptionsOut)
def get_options(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentOptionsOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.view")
    with service_transaction(session):
        trust_docs._authorize(session, ctx, "trust_document.view")
    return TrustDocumentOptionsOut(
        categories=sorted(TRUST_DOCUMENT_CATEGORIES),
        validity_states=list(trust_docs.VALIDITY_STATES),
        link_kinds=sorted(TRUST_LINK_KINDS),
        link_roles=sorted(LINK_ROLES),
        allowed_media_types=sorted(ALLOWED_MEDIA_SIGNATURES),
        max_upload_bytes=DEFAULT_MAX_UPLOAD_BYTES,
    )


@router.get("", response_model=TrustDocumentListOut)
def list_documents(
    organization_id: int,
    category: str | None = Query(default=None, max_length=40),
    status_filter: str = Query(default="ACTIVE", alias="status", max_length=10),
    validity: str | None = Query(default=None, max_length=24),
    attention: bool = False,
    expiring_within_days: int | None = Query(default=None, ge=0, le=3650),
    expiry_from: date | None = None,
    expiry_to: date | None = None,
    renewal_due_from: date | None = None,
    renewal_due_to: date | None = None,
    q: str | None = Query(default=None, max_length=100),
    has_file: bool | None = None,
    legal_profile_id: int | None = Query(default=None, ge=1),
    body_id: int | None = Query(default=None, ge=1),
    person_id: int | None = Query(default=None, ge=1),
    appointment_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.view")
    with service_transaction(session):
        rows, total, _ = trust_docs.list_documents(
            session, ctx, organization_id,
            category=category, status=status_filter, validity=validity, attention=attention,
            expiring_within_days=expiring_within_days, expiry_from=expiry_from, expiry_to=expiry_to,
            renewal_due_from=renewal_due_from, renewal_due_to=renewal_due_to, q=q, has_file=has_file,
            legal_profile_id=legal_profile_id, body_id=body_id, person_id=person_id,
            appointment_id=appointment_id, limit=limit, offset=offset,
        )
        return TrustDocumentListOut(
            items=[_out(session, organization_id, r) for r in rows], total=total, limit=limit, offset=offset
        )


@router.post("", response_model=TrustDocumentOut, status_code=status.HTTP_201_CREATED)
def create_document(
    organization_id: int,
    payload: TrustDocumentCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.manage")
    with service_transaction(session):
        row = trust_docs.create_document(session, ctx, organization_id, **payload.model_dump())
        return _out(session, organization_id, row)


@router.get("/{document_id}", response_model=TrustDocumentDetailOut)
def get_document(
    organization_id: int,
    document_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.view")
    with service_transaction(session):
        return _detail(session, organization_id, trust_docs.get_detail(session, ctx, organization_id, document_id))


@router.patch("/{document_id}", response_model=TrustDocumentOut)
def update_document(
    organization_id: int,
    document_id: int,
    payload: TrustDocumentUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.manage")
    fields = set(payload.model_fields_set) - {"expected_row_version", "change_reason"}
    with service_transaction(session):
        row = trust_docs.update_document(
            session, ctx, organization_id, document_id,
            expected_row_version=payload.expected_row_version,
            changes={name: getattr(payload, name) for name in fields},
            change_reason=payload.change_reason,
        )
        return _out(session, organization_id, row)


@router.post(
    "/{document_id}/versions",
    response_model=TrustDocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(DEFAULT_MAX_UPLOAD_BYTES))],
)
def upload_version(
    organization_id: int,
    document_id: int,
    expected_row_version: int = Form(...),
    change_reason: str = Form(...),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.manage")
    raw = _read_bounded_upload(file)
    with service_transaction(session):
        trust_docs.upload_version(
            session, ctx, organization_id, document_id,
            expected_row_version=expected_row_version,
            filename=file.filename or "document",
            media_type=file.content_type or "application/octet-stream",
            data=raw,
            change_reason=change_reason,
        )
        return _detail(session, organization_id, trust_docs.get_detail(session, ctx, organization_id, document_id))


@router.post(
    "/{document_id}/renewals",
    response_model=TrustDocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(DEFAULT_MAX_UPLOAD_BYTES))],
)
def record_renewal(
    organization_id: int,
    document_id: int,
    expected_row_version: int = Form(...),
    renewed_on: date = Form(...),
    reason: str = Form(...),
    renewal_reference: str | None = Form(default=None),
    reference_number: str | None = Form(default=None),
    issue_date: date | None = Form(default=None),
    effective_from: date | None = Form(default=None),
    expiry_date: date | None = Form(default=None),
    renewal_due_on: date | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.manage")
    payload = None
    if file is not None and file.filename:
        payload = (
            file.filename,
            file.content_type or "application/octet-stream",
            _read_bounded_upload(file),
        )
    with service_transaction(session):
        trust_docs.record_renewal(
            session, ctx, organization_id, document_id,
            expected_row_version=expected_row_version, renewed_on=renewed_on, reason=reason,
            renewal_reference=renewal_reference, reference_number=reference_number, issue_date=issue_date,
            effective_from=effective_from, expiry_date=expiry_date, renewal_due_on=renewal_due_on, file=payload,
        )
        return _detail(session, organization_id, trust_docs.get_detail(session, ctx, organization_id, document_id))


@router.get("/{document_id}/download")
def download_document(
    organization_id: int,
    document_id: int,
    version_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> Response:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.download")
    with service_transaction(session):
        version, raw = trust_docs.download(session, ctx, organization_id, document_id, version_id=version_id)
        media_type, filename = version.media_type, version.display_filename
    return Response(
        content=raw,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{document_id}/retire", response_model=TrustDocumentOut)
def retire_document(
    organization_id: int,
    document_id: int,
    payload: TrustDocumentRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.manage")
    with service_transaction(session):
        row = trust_docs.retire_document(
            session, ctx, organization_id, document_id,
            expected_row_version=payload.expected_row_version, change_reason=payload.change_reason,
        )
        return _out(session, organization_id, row)


@router.post("/{document_id}/links", response_model=TrustDocumentLinkOut, status_code=status.HTTP_201_CREATED)
def link_document(
    organization_id: int,
    document_id: int,
    payload: TrustDocumentLinkIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustDocumentLinkOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_document.manage")
    with service_transaction(session):
        link = trust_docs.link_document(
            session, ctx, organization_id, document_id,
            resource_kind=payload.resource_kind, target_id=payload.target_id,
            document_version_id=payload.document_version_id, link_role=payload.link_role,
        )
        return TrustDocumentLinkOut.model_validate(link)
