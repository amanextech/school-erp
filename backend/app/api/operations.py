"""REST endpoints for SCH-029 (Documents), SCH-022/028 evidence links, SCH-030 (Branding), and SCH-031 (Numbering)."""

from __future__ import annotations

from datetime import date
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.operations_schemas import (
    BrandingProfileActionIn,
    BrandingProfileCreateIn,
    BrandingProfileListOut,
    BrandingProfileOut,
    DocumentDetailOut,
    DocumentItemOut,
    DocumentLinkCreateIn,
    DocumentLinkListOut,
    DocumentLinkOut,
    DocumentListOut,
    DocumentOut,
    DocumentRetireIn,
    DocumentUpdateIn,
    EvidenceRemoveIn,
    ResponsibleOfficerListOut,
    DocumentVerifyIn,
    DocumentVersionOut,
    NumberingPreviewOut,
    NumberingSchemeActionIn,
    NumberingSchemeCreateIn,
    NumberingSchemeListOut,
    NumberingSchemeRetireIn,
    NumberingSchemeOut,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.branding import service as branding_service
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.documents import service as doc_service
from app.documents.storage import DEFAULT_MAX_UPLOAD_BYTES
from app.errors import InvalidInput
from app.numbering import service as num_service
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["school-operations"],
    dependencies=[
        Depends(require_session_token),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


def _require_bounded_request(max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES):
    def _guard(request: Request) -> None:
        raw_len = request.headers.get("content-length")
        if raw_len is not None:
            try:
                content_len = int(raw_len)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Invalid Content-Length header.") from exc
            if content_len > max_bytes + 65536:
                raise HTTPException(
                    status_code=413,
                    detail=f"Request body exceeds maximum allowed size of {max_bytes} bytes.",
                )

    return _guard


def _read_bounded_upload(upload: UploadFile, max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES) -> bytes:
    raw = upload.file.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise InvalidInput(f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes.")
    return raw


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str) -> AuthContext:
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not school document/branding/numbering administration.",
        correlation_id=str(uuid.uuid4()),
    )


# ── SCH-029: Private Institutional Documents & Compliance Register ──────────────────────────


def _documents_out(session: Session, organization_id: int, rows) -> list[DocumentOut]:
    """Documents with the responsible officer's name."""
    names = doc_service.officer_names(
        session, organization_id, {d.responsible_membership_id for d in rows if d.responsible_membership_id}
    )
    out = []
    for row in rows:
        dto = DocumentOut.model_validate(row)
        dto.responsible_officer_name = names.get(row.responsible_membership_id)
        out.append(dto)
    return out


def _document_out(session: Session, organization_id: int, row) -> DocumentOut:
    return _documents_out(session, organization_id, [row])[0]


def _detail_out(session: Session, organization_id: int, detail) -> DocumentDetailOut:
    return DocumentDetailOut(
        document=_document_out(session, organization_id, detail["doc"]),
        renewal_state=detail["renewal_state"],
        versions=[DocumentVersionOut.model_validate(v) for v in detail["versions"]],
    )


@router.get("/documents", response_model=DocumentListOut)
def list_documents(
    organization_id: int,
    school_id: int,
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentListOut:
    ctx = _ctx(session, auth_session, organization_id, "document.view")
    rows = doc_service.list_school_documents(
        session, ctx, organization_id, school_id, category=category, status=status_filter
    )
    documents = _documents_out(session, organization_id, [r["doc"] for r in rows])
    return DocumentListOut(
        items=[
            DocumentItemOut(document=document, renewal_state=r["renewal_state"])
            for document, r in zip(documents, rows)
        ]
    )


@router.post(
    "/documents",
    response_model=DocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(DEFAULT_MAX_UPLOAD_BYTES))],
)
def upload_document(
    organization_id: int,
    school_id: int,
    category: str = Form(...),
    title: str = Form(...),
    issuing_authority: str | None = Form(default=None),
    reference_number: str | None = Form(default=None),
    issue_date: date | None = Form(default=None),
    effective_from: date | None = Form(default=None),
    expiry_date: date | None = Form(default=None),
    renewal_due_on: date | None = Form(default=None),
    renewal_reminder_days: int | None = Form(default=None),
    responsible_membership_id: int | None = Form(default=None),
    retention_classification: str = Form(default="STANDARD_INSTITUTIONAL"),
    conditions_text: str | None = Form(default=None),
    change_reason: str = Form(default="Initial upload"),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "document.manage")
    raw = _read_bounded_upload(file)
    with service_transaction(session):
        doc, _ = doc_service.upload_new_school_document(
            session,
            ctx,
            organization_id,
            school_id,
            category=category,
            title=title,
            filename=file.filename or "document",
            media_type=file.content_type or "application/octet-stream",
            data=raw,
            issuing_authority=issuing_authority,
            reference_number=reference_number,
            issue_date=issue_date,
            effective_from=effective_from,
            expiry_date=expiry_date,
            renewal_due_on=renewal_due_on,
            renewal_reminder_days=renewal_reminder_days,
            responsible_membership_id=responsible_membership_id,
            retention_classification=retention_classification,
            conditions_text=conditions_text,
            change_reason=change_reason,
        )
        detail = doc_service.get_school_document_detail(session, ctx, organization_id, school_id, doc.id)
        return _detail_out(session, organization_id, detail)


@router.get("/documents/responsible-officers", response_model=ResponsibleOfficerListOut)
def list_responsible_officers(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ResponsibleOfficerListOut:
    ctx = _ctx(session, auth_session, organization_id, "document.manage")
    return ResponsibleOfficerListOut(
        items=doc_service.list_responsible_officers(session, ctx, organization_id, school_id)
    )


@router.patch("/documents/{document_id}", response_model=DocumentDetailOut)
def update_document(
    organization_id: int,
    school_id: int,
    document_id: int,
    payload: DocumentUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "document.manage")
    changes = payload.model_dump(exclude_unset=True, exclude={"expected_row_version", "change_reason"})
    with service_transaction(session):
        doc_service.update_school_document(
            session,
            ctx,
            organization_id,
            school_id,
            document_id,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
            changes=changes,
        )
        # Reading the record back needs document.view, which a manager holds.
        detail = doc_service.get_school_document_detail(session, ctx, organization_id, school_id, document_id)
        return _detail_out(session, organization_id, detail)


@router.get("/documents/{document_id}", response_model=DocumentDetailOut)
def get_document_detail(
    organization_id: int,
    school_id: int,
    document_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "document.view")
    detail = doc_service.get_school_document_detail(session, ctx, organization_id, school_id, document_id)
    return _detail_out(session, organization_id, detail)


@router.post(
    "/documents/{document_id}/versions",
    response_model=DocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(DEFAULT_MAX_UPLOAD_BYTES))],
)
def upload_document_version(
    organization_id: int,
    school_id: int,
    document_id: int,
    expected_row_version: int = Form(...),
    change_reason: str = Form(...),
    expiry_date: date | None = Form(default=None),
    renewal_due_on: date | None = Form(default=None),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentDetailOut:
    ctx = _ctx(session, auth_session, organization_id, "document.manage")
    raw = _read_bounded_upload(file)
    with service_transaction(session):
        doc_service.upload_document_version(
            session,
            ctx,
            organization_id,
            school_id,
            document_id,
            expected_row_version=expected_row_version,
            filename=file.filename or "document",
            media_type=file.content_type or "application/octet-stream",
            data=raw,
            change_reason=change_reason,
            expiry_date=expiry_date,
            renewal_due_on=renewal_due_on,
        )
        detail = doc_service.get_school_document_detail(session, ctx, organization_id, school_id, document_id)
        return _detail_out(session, organization_id, detail)


@router.post("/documents/{document_id}/verify", response_model=DocumentOut)
def verify_document(
    organization_id: int,
    school_id: int,
    document_id: int,
    payload: DocumentVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentOut:
    ctx = _ctx(session, auth_session, organization_id, "document.verify")
    with service_transaction(session):
        row = doc_service.verify_school_document(
            session,
            ctx,
            organization_id,
            school_id,
            document_id,
            expected_row_version=payload.expected_row_version,
            verification_status=payload.verification_status,
            verification_notes=payload.verification_notes,
        )
        return _document_out(session, organization_id, row)


@router.post("/documents/{document_id}/retire", response_model=DocumentOut)
def retire_document(
    organization_id: int,
    school_id: int,
    document_id: int,
    payload: DocumentRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentOut:
    ctx = _ctx(session, auth_session, organization_id, "document.manage")
    with service_transaction(session):
        row = doc_service.retire_school_document(
            session,
            ctx,
            organization_id,
            school_id,
            document_id,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
        )
        return _document_out(session, organization_id, row)


@router.get("/documents/{document_id}/download")
def download_document(
    organization_id: int,
    school_id: int,
    document_id: int,
    version_id: int | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> Response:
    ctx = _ctx(session, auth_session, organization_id, "document.download")
    ver, raw = doc_service.download_school_document_bytes(
        session, ctx, organization_id, school_id, document_id, version_id=version_id
    )
    return Response(
        content=raw,
        media_type=ver.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{ver.display_filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


# ── SCH-022 & SCH-028 Evidence Links ────────────────────────────────────────────────────────


@router.get("/affiliations/{affiliation_id}/documents", response_model=DocumentLinkListOut)
def list_affiliation_documents(
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    include_removed: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentLinkListOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.view")
    items = doc_service.list_resource_document_links(
        session,
        ctx,
        organization_id,
        school_id,
        resource_kind="SCHOOL_AFFILIATION",
        affiliation_id=affiliation_id,
        include_removed=include_removed,
    )
    return DocumentLinkListOut(items=doc_service.describe_links(session, ctx, organization_id, school_id, items))


@router.post("/affiliations/{affiliation_id}/documents/{link_id}/remove", response_model=DocumentLinkOut)
def remove_affiliation_document(
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    link_id: int,
    payload: EvidenceRemoveIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentLinkOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = doc_service.unlink_affiliation_document(
            session, ctx, organization_id, school_id, affiliation_id, link_id, reason=payload.reason
        )
        return DocumentLinkOut.model_validate(row)


@router.post(
    "/affiliations/{affiliation_id}/documents",
    response_model=DocumentLinkOut,
    status_code=status.HTTP_201_CREATED,
)
def attach_affiliation_document(
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    payload: DocumentLinkCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentLinkOut:
    ctx = _ctx(session, auth_session, organization_id, "school_regulatory.manage")
    with service_transaction(session):
        row = doc_service.link_document_to_affiliation(
            session,
            ctx,
            organization_id,
            school_id,
            affiliation_id,
            document_id=payload.document_id,
            document_version_id=payload.document_version_id,
            link_role=payload.link_role,
        )
        return DocumentLinkOut.model_validate(row)


@router.get("/committees/{body_id}/appointments/{appointment_id}/documents", response_model=DocumentLinkListOut)
def list_appointment_documents(
    organization_id: int,
    school_id: int,
    body_id: int,
    appointment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentLinkListOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.view")
    items = doc_service.list_resource_document_links(
        session,
        ctx,
        organization_id,
        school_id,
        resource_kind="INSTITUTIONAL_APPOINTMENT",
        appointment_id=appointment_id,
        body_id=body_id,
    )
    return DocumentLinkListOut(items=items)


@router.post(
    "/committees/{body_id}/appointments/{appointment_id}/documents",
    response_model=DocumentLinkOut,
    status_code=status.HTTP_201_CREATED,
)
def attach_appointment_document(
    organization_id: int,
    school_id: int,
    body_id: int,
    appointment_id: int,
    payload: DocumentLinkCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> DocumentLinkOut:
    ctx = _ctx(session, auth_session, organization_id, "committee.manage")
    with service_transaction(session):
        row = doc_service.link_document_to_appointment(
            session,
            ctx,
            organization_id,
            school_id,
            body_id,
            appointment_id,
            document_id=payload.document_id,
            document_version_id=payload.document_version_id,
            link_role=payload.link_role,
        )
        return DocumentLinkOut.model_validate(row)


# ── SCH-030: School Branding Profiles ───────────────────────────────────────────────────────


@router.get("/branding-profiles", response_model=BrandingProfileListOut)
def list_branding_profiles(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BrandingProfileListOut:
    ctx = _ctx(session, auth_session, organization_id, "branding.view")
    items = branding_service.list_school_branding_profiles(session, ctx, organization_id, school_id)
    return BrandingProfileListOut(items=items)


@router.post("/branding-profiles", response_model=BrandingProfileOut, status_code=status.HTTP_201_CREATED)
def create_branding_profile(
    organization_id: int,
    school_id: int,
    payload: BrandingProfileCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BrandingProfileOut:
    ctx = _ctx(session, auth_session, organization_id, "branding.manage")
    with service_transaction(session):
        row = branding_service.create_school_branding_profile(
            session,
            ctx,
            organization_id,
            school_id,
            profile_name=payload.profile_name,
            official_title_override=payload.official_title_override,
            primary_color_hex=payload.primary_color_hex,
            secondary_color_hex=payload.secondary_color_hex,
            accent_color_hex=payload.accent_color_hex,
            secondary_display_name=payload.secondary_display_name,
            tagline=payload.tagline,
            logo_document_id=payload.logo_document_id,
            logo_version_id=payload.logo_version_id,
            letterhead_json=payload.letterhead_json,
            header_text=payload.header_text,
            footer_text=payload.footer_text,
            contact_override_json=payload.contact_override_json,
            signatories_json=payload.signatories_json,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            change_reason=payload.change_reason,
        )
        return BrandingProfileOut.model_validate(row)


@router.post("/branding-profiles/{profile_id}/activate", response_model=BrandingProfileOut)
def activate_branding_profile(
    organization_id: int,
    school_id: int,
    profile_id: int,
    payload: BrandingProfileActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BrandingProfileOut:
    ctx = _ctx(session, auth_session, organization_id, "branding.manage")
    with service_transaction(session):
        row = branding_service.activate_school_branding_profile(
            session,
            ctx,
            organization_id,
            school_id,
            profile_id,
            expected_row_version=payload.expected_row_version,
            replace_active=payload.replace_active,
        )
        return BrandingProfileOut.model_validate(row)


@router.post("/branding-profiles/{profile_id}/retire", response_model=BrandingProfileOut)
def retire_branding_profile(
    organization_id: int,
    school_id: int,
    profile_id: int,
    payload: BrandingProfileActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> BrandingProfileOut:
    ctx = _ctx(session, auth_session, organization_id, "branding.manage")
    if payload.replace_active:
        raise InvalidInput("replace_active applies only to activation.")
    with service_transaction(session):
        row = branding_service.retire_school_branding_profile(
            session,
            ctx,
            organization_id,
            school_id,
            profile_id,
            expected_row_version=payload.expected_row_version,
        )
        return BrandingProfileOut.model_validate(row)


# ── SCH-031: Numbering Schemes & Non-Consuming Previews ─────────────────────────────────────


@router.get("/numbering-schemes", response_model=NumberingSchemeListOut)
def list_numbering_schemes(
    organization_id: int,
    school_id: int,
    reference_type: str | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> NumberingSchemeListOut:
    ctx = _ctx(session, auth_session, organization_id, "numbering.view")
    items = num_service.list_numbering_schemes(
        session, ctx, organization_id, school_id, reference_type=reference_type
    )
    return NumberingSchemeListOut(items=items)


@router.post("/numbering-schemes", response_model=NumberingSchemeOut, status_code=status.HTTP_201_CREATED)
def create_numbering_scheme(
    organization_id: int,
    school_id: int,
    payload: NumberingSchemeCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> NumberingSchemeOut:
    ctx = _ctx(session, auth_session, organization_id, "numbering.manage")
    with service_transaction(session):
        row = num_service.create_numbering_scheme(
            session,
            ctx,
            organization_id,
            school_id,
            scheme_code=payload.scheme_code,
            reference_type=payload.reference_type,
            prefix=payload.prefix,
            suffix=payload.suffix,
            padding_width=payload.padding_width,
            start_number=payload.start_number,
            format_pattern=payload.format_pattern,
            reset_policy=payload.reset_policy,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
        )
        return NumberingSchemeOut.model_validate(row)


@router.post("/numbering-schemes/{scheme_id}/activate", response_model=NumberingSchemeOut)
def activate_numbering_scheme(
    organization_id: int,
    school_id: int,
    scheme_id: int,
    payload: NumberingSchemeActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> NumberingSchemeOut:
    ctx = _ctx(session, auth_session, organization_id, "numbering.manage")
    with service_transaction(session):
        row = num_service.activate_numbering_scheme(
            session,
            ctx,
            organization_id,
            school_id,
            scheme_id,
            expected_row_version=payload.expected_row_version,
        )
        return NumberingSchemeOut.model_validate(row)


@router.post("/numbering-schemes/{scheme_id}/retire", response_model=NumberingSchemeOut)
def retire_numbering_scheme(
    organization_id: int,
    school_id: int,
    scheme_id: int,
    payload: NumberingSchemeRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> NumberingSchemeOut:
    ctx = _ctx(session, auth_session, organization_id, "numbering.manage")
    with service_transaction(session):
        row = num_service.retire_numbering_scheme(
            session,
            ctx,
            organization_id,
            school_id,
            scheme_id,
            expected_row_version=payload.expected_row_version,
            effective_to=payload.effective_to,
        )
        return NumberingSchemeOut.model_validate(row)


@router.get("/numbering-schemes/{scheme_id}/preview", response_model=NumberingPreviewOut)
def preview_numbering_scheme(
    organization_id: int,
    school_id: int,
    scheme_id: int,
    as_of: date = Query(...),
    academic_year_code: str | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> NumberingPreviewOut:
    ctx = _ctx(session, auth_session, organization_id, "numbering.view")
    data = num_service.preview_reference_number(
        session, ctx, organization_id, school_id, scheme_id, as_of=as_of, academic_year_code=academic_year_code
    )
    return NumberingPreviewOut(**data)
