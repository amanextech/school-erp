"""Legal documents, policy acceptance, consent and data-rights requests
(PRIVACY-LEGAL-001-BE). Contracts: docs/FOUNDATION-API-REFERENCE.md §12."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.legal_schemas import (
    AdminDocumentListOut,
    AdminDocumentOut,
    AdminVersionDetailOut,
    AdminVersionOut,
    ConsentGrantIn,
    ConsentHistoryItemOut,
    ConsentHistoryOut,
    ConsentStatusListOut,
    ConsentStatusOut,
    DraftCreateIn,
    LegalAcceptanceListOut,
    LegalAcceptanceOut,
    LegalAcceptancesIn,
    LegalDocumentListOut,
    LegalDocumentOut,
    LegalStatusDocumentOut,
    LegalStatusOut,
    LegalVersionHistoryOut,
    LegalVersionOut,
    LegalVersionSummaryOut,
    PrivacyRequestCreateIn,
    PrivacyRequestDetailOut,
    PrivacyRequestEventOut,
    PrivacyRequestHandlerDetailOut,
    PrivacyRequestListOut,
    PrivacyRequestOut,
    PrivacyRequestReplyIn,
    PrivacyRequestTransitionIn,
    PrivacyRequestWithdrawIn,
    ProcessingPurposeListOut,
    ProcessingPurposeOut,
    PublishIn,
    RegistrationRequirementOut,
    RegistrationRequirementsOut,
    RequesterOut,
    VersionChangeIn,
)
from app.authn.models import AuthSession
from app.authz.context import PlatformContext
from app.db.session import get_authority_session, get_session
from app.legal import acceptance, consent, documents
from app.legal import requests as privacy_requests
from app.legal.models import LegalDocument, LegalDocumentVersion, ProcessingPurpose

public_router = APIRouter(prefix="/legal", tags=["legal"])
_AUTH = [Depends(require_session_token), Depends(require_csrf)]
account_router = APIRouter(prefix="/account", tags=["privacy"], dependencies=_AUTH)
platform_router = APIRouter(prefix="/platform", tags=["platform-legal"], dependencies=_AUTH)
tenant_router = APIRouter(
    prefix="/organizations",
    tags=["privacy"],
    dependencies=[*_AUTH, Depends(bind_workspace_context_header)],
)


def _summary(version: LegalDocumentVersion, code: str) -> LegalVersionSummaryOut:
    return LegalVersionSummaryOut(
        id=version.id,
        document_code=code,
        version_label=version.version_label,
        language=version.language,
        title=version.title,
        content_sha256=version.content_sha256,
        material_change=version.material_change,
        effective_from=version.effective_from,
        published_at=version.published_at,
        supersedes_version_id=version.supersedes_version_id,
    )


def _full(version: LegalDocumentVersion, code: str) -> LegalVersionOut:
    return LegalVersionOut(**_summary(version, code).model_dump(), content=version.content)


# --- Public ---------------------------------------------------------------------------


@public_router.get("/documents", response_model=LegalDocumentListOut)
def list_public_documents(session: Session = Depends(get_session)) -> LegalDocumentListOut:
    """Public documents with the version in effect per language (empty until published)."""
    return LegalDocumentListOut(
        items=[
            LegalDocumentOut(
                document_code=d.document_code,
                current_versions=[_summary(v, d.document_code) for v in versions],
            )
            for d, versions in documents.public_documents(session)
        ]
    )


@public_router.get("/documents/{document_code}", response_model=LegalVersionOut)
def get_public_document(
    document_code: str,
    language: str = Query(default="en", min_length=2, max_length=8),
    session: Session = Depends(get_session),
) -> LegalVersionOut:
    return _full(documents.public_current(session, document_code, language), document_code)


@public_router.get("/documents/{document_code}/versions", response_model=LegalVersionHistoryOut)
def get_public_history(
    document_code: str, session: Session = Depends(get_session)
) -> LegalVersionHistoryOut:
    return LegalVersionHistoryOut(
        document_code=document_code,
        items=[_summary(v, document_code) for v in documents.public_history(session, document_code)],
    )


@public_router.get("/versions/{version_id}", response_model=LegalVersionOut)
def get_public_version(version_id: int, session: Session = Depends(get_session)) -> LegalVersionOut:
    view = documents.public_version(session, version_id)
    return _full(view.version, view.document_code)


@public_router.get("/registration-requirements", response_model=RegistrationRequirementsOut)
def get_registration_requirements(
    language: str = Query(default="en", min_length=2, max_length=8),
    session: Session = Depends(get_session),
) -> RegistrationRequirementsOut:
    result = acceptance.registration_requirements(session, documents.language_value(language))
    return RegistrationRequirementsOut(
        **{k: v for k, v in result.items() if k != "requirements"},
        requirements=[
            RegistrationRequirementOut(
                document_code=item.document_code,
                action=item.action,
                version=None if item.version is None else _summary(item.version, item.document_code),
            )
            for item in result["requirements"]
        ],
    )


@public_router.get("/purposes", response_model=ProcessingPurposeListOut)
def list_purposes(session: Session = Depends(get_session)) -> ProcessingPurposeListOut:
    """The processing-purpose catalogue (the collection notice's structured part)."""
    with session.begin():
        rows = session.execute(
            select(ProcessingPurpose, LegalDocument.document_code)
            .join(LegalDocument, LegalDocument.id == ProcessingPurpose.notice_document_id)
            .where(ProcessingPurpose.status == "ACTIVE")
            .order_by(ProcessingPurpose.id)
        ).all()
    return ProcessingPurposeListOut(
        items=[
            ProcessingPurposeOut(
                purpose_code=p.purpose_code,
                description=p.description,
                data_categories=list(p.data_categories),
                processing_context=p.processing_context,
                legal_basis=p.legal_basis,
                legal_basis_note=p.legal_basis_note,
                notice_document_code=code,
                consent_required=p.consent_required,
                optional=p.is_optional,
            )
            for p, code in rows
        ]
    )


# --- Account: acceptance --------------------------------------------------------------


@account_router.get("/legal-status", response_model=LegalStatusOut)
def get_legal_status(
    language: str = Query(default="en", min_length=2, max_length=8),
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> LegalStatusOut:
    """What the signed-in account has confirmed and what it must still confirm. Never
    blocks anything by itself: sign-out, legal pages and requests stay available."""
    result = acceptance.account_status(
        authority_session, auth_session.user_id, documents.language_value(language)
    )
    return LegalStatusOut(
        enforced=result["enforced"],
        action_required=result["action_required"],
        documents=[
            LegalStatusDocumentOut(
                **{k: v for k, v in d.items() if k != "current_version"},
                current_version=None
                if d["current_version"] is None
                else _summary(d["current_version"], d["document_code"]),
            )
            for d in result["documents"]
        ],
    )


@account_router.post(
    "/legal-acceptances", response_model=LegalAcceptanceListOut, status_code=status.HTTP_200_OK
)
def confirm_legal_documents(
    payload: LegalAcceptancesIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> LegalAcceptanceListOut:
    """Acknowledge/accept current versions. Idempotent: already-held ones are not repeated
    and are not returned again."""
    added = acceptance.confirm(authority_session, auth_session.user_id, payload.acceptances)
    return LegalAcceptanceListOut(
        recorded=[
            LegalAcceptanceOut(
                document_version_id=r.document_version_id,
                action=r.action,
                context=r.context,
                occurred_at=r.occurred_at,
            )
            for r in added
        ]
    )


# --- Account: consent -----------------------------------------------------------------


def _consent_out(state: consent.ConsentState) -> ConsentStatusOut:
    return ConsentStatusOut(
        purpose_code=state.purpose.purpose_code,
        description=state.purpose.description,
        optional=state.purpose.is_optional,
        status=state.status,
        notice_version_id=state.notice_version_id,
        changed_at=state.changed_at,
        current_notice_version_id=None if state.current_notice is None else state.current_notice.id,
        notice_updated=state.notice_updated,
    )


@account_router.get("/consents", response_model=ConsentStatusListOut)
def list_consents(
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ConsentStatusListOut:
    """Consent-based purposes and this account's status for each. Nothing is preselected:
    a purpose never granted is ``NOT_GIVEN``."""
    return ConsentStatusListOut(
        items=[_consent_out(s) for s in consent.statuses(authority_session, auth_session.user_id)]
    )


@account_router.get("/consents/history", response_model=ConsentHistoryOut)
def consent_history(
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ConsentHistoryOut:
    return ConsentHistoryOut(
        items=[
            ConsentHistoryItemOut(
                purpose_code=code,
                event_type=r.event_type,
                notice_version_id=r.notice_version_id,
                context=r.context,
                occurred_at=r.occurred_at,
            )
            for r, code in consent.history(authority_session, auth_session.user_id)
        ]
    )


@account_router.post("/consents", response_model=ConsentStatusOut)
def grant_consent(
    payload: ConsentGrantIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ConsentStatusOut:
    """Grant or re-grant consent under the notice version currently in effect."""
    return _consent_out(
        consent.grant(
            authority_session,
            auth_session.user_id,
            purpose_code=payload.purpose_code,
            notice_version_id=payload.notice_version_id,
        )
    )


@account_router.post("/consents/{purpose_code}/withdraw", response_model=ConsentStatusOut)
def withdraw_consent(
    purpose_code: str,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> ConsentStatusOut:
    """Withdraw consent. Records are kept; nothing is deleted."""
    return _consent_out(
        consent.withdraw(authority_session, auth_session.user_id, purpose_code=purpose_code)
    )


# --- Account: data-rights and grievance requests --------------------------------------


def _request_out(r) -> PrivacyRequestOut:
    return PrivacyRequestOut(
        id=r.id,
        reference=r.reference,
        category=r.category,
        processing_context=r.processing_context,
        organization_id=r.organization_id,
        status=r.status,
        created_at=r.created_at,
        closed_at=r.closed_at,
        row_version=r.row_version,
    )


def _detail(r, events) -> dict:
    return {
        **_request_out(r).model_dump(),
        "details": r.details,
        "history": [
            PrivacyRequestEventOut(
                actor_type=e.actor_type,
                from_status=e.from_status,
                to_status=e.to_status,
                note=e.note,
                occurred_at=e.occurred_at,
            )
            for e in events
        ],
    }


@account_router.post(
    "/privacy-requests", response_model=PrivacyRequestOut, status_code=status.HTTP_201_CREATED
)
def submit_privacy_request(
    payload: PrivacyRequestCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestOut:
    """Submit a request about one's own data. A repeated ``request_key`` returns the
    first request."""
    return _request_out(
        privacy_requests.submit(
            authority_session,
            auth_session.user_id,
            category=payload.category,
            processing_context=payload.processing_context,
            organization_id=payload.organization_id,
            details=payload.details,
            request_key=payload.request_key,
        )
    )


@account_router.get("/privacy-requests", response_model=PrivacyRequestListOut)
def list_my_privacy_requests(
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestListOut:
    rows = privacy_requests.list_own(authority_session, auth_session.user_id)
    return PrivacyRequestListOut(
        items=[_request_out(r) for r in rows], total=len(rows), limit=len(rows), offset=0
    )


@account_router.get("/privacy-requests/{request_id}", response_model=PrivacyRequestDetailOut)
def get_my_privacy_request(
    request_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestDetailOut:
    request, events = privacy_requests.get_own(authority_session, auth_session.user_id, request_id)
    return PrivacyRequestDetailOut(**_detail(request, events))


@account_router.post("/privacy-requests/{request_id}/withdraw", response_model=PrivacyRequestOut)
def withdraw_my_privacy_request(
    request_id: int,
    payload: PrivacyRequestWithdrawIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestOut:
    return _request_out(
        privacy_requests.withdraw_own(
            authority_session,
            auth_session.user_id,
            request_id,
            expected_row_version=payload.expected_row_version,
        )
    )


@account_router.post("/privacy-requests/{request_id}/reply", response_model=PrivacyRequestOut)
def reply_to_my_privacy_request(
    request_id: int,
    payload: PrivacyRequestReplyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestOut:
    return _request_out(
        privacy_requests.reply_own(
            authority_session,
            auth_session.user_id,
            request_id,
            note=payload.note,
            expected_row_version=payload.expected_row_version,
        )
    )


# --- Organization handling ------------------------------------------------------------


@tenant_router.get("/{organization_id}/privacy-requests", response_model=PrivacyRequestListOut)
def list_organization_privacy_requests(
    organization_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestListOut:
    """Requires ``privacy_request.view`` in the organization."""
    rows, total = privacy_requests.tenant_list(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return PrivacyRequestListOut(
        items=[_request_out(r) for r in rows], total=total, limit=limit, offset=offset
    )


@tenant_router.get(
    "/{organization_id}/privacy-requests/{request_id}",
    response_model=PrivacyRequestHandlerDetailOut,
)
def get_organization_privacy_request(
    organization_id: int,
    request_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestHandlerDetailOut:
    request, events, requester = privacy_requests.tenant_get(
        authority_session,
        actor_user_id=auth_session.user_id,
        organization_id=organization_id,
        request_id=request_id,
    )
    return PrivacyRequestHandlerDetailOut(
        **_detail(request, events), requester=RequesterOut(**requester)
    )


@tenant_router.post(
    "/{organization_id}/privacy-requests/{request_id}/transition",
    response_model=PrivacyRequestOut,
)
def transition_organization_privacy_request(
    organization_id: int,
    request_id: int,
    payload: PrivacyRequestTransitionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestOut:
    """Requires ``privacy_request.manage``. Nobody handles their own request."""
    return _request_out(
        privacy_requests.tenant_transition(
            authority_session,
            actor_user_id=auth_session.user_id,
            organization_id=organization_id,
            request_id=request_id,
            to_status=payload.to_status,
            note=payload.note,
            expected_row_version=payload.expected_row_version,
        )
    )


# --- Platform: legal administration ---------------------------------------------------


def _admin(version: LegalDocumentVersion, code: str, audience: str) -> AdminVersionOut:
    return AdminVersionOut(
        id=version.id,
        document_code=code,
        audience=audience,
        version_label=version.version_label,
        language=version.language,
        title=version.title,
        content_sha256=version.content_sha256,
        material_change=version.material_change,
        status=version.status,
        effective_from=version.effective_from,
        published_at=version.published_at,
        published_by_user_id=version.published_by_user_id,
        supersedes_version_id=version.supersedes_version_id,
        created_by_user_id=version.created_by_user_id,
        created_at=version.created_at,
        row_version=version.row_version,
    )


def _admin_detail(session: Session, context: PlatformContext, version_id: int) -> AdminVersionDetailOut:
    view = documents.admin_version(session, context, version_id)
    return AdminVersionDetailOut(
        **_admin(view.version, view.document_code, view.audience).model_dump(),
        content=view.version.content,
    )


@platform_router.get("/legal/documents", response_model=AdminDocumentListOut)
def admin_list_documents(
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> AdminDocumentListOut:
    """Requires ``PLATFORM_OWNER``, ``PLATFORM_LEGAL_EDITOR`` or ``PLATFORM_LEGAL_PUBLISHER``."""
    context = PlatformContext(actor_user_id=auth_session.user_id)
    return AdminDocumentListOut(
        items=[
            AdminDocumentOut(
                document_code=d.document_code,
                audience=d.audience,
                versions=[_admin(v, d.document_code, d.audience) for v in versions],
            )
            for d, versions in documents.admin_documents(authority_session, context)
        ]
    )


@platform_router.get("/legal/versions/{version_id}", response_model=AdminVersionDetailOut)
def admin_get_version(
    version_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> AdminVersionDetailOut:
    context = PlatformContext(actor_user_id=auth_session.user_id)
    return _admin_detail(authority_session, context, version_id)


@platform_router.post(
    "/legal/documents/{document_code}/versions",
    response_model=AdminVersionDetailOut,
    status_code=status.HTTP_201_CREATED,
)
def admin_create_draft(
    document_code: str,
    payload: DraftCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> AdminVersionDetailOut:
    """Requires ``PLATFORM_OWNER`` or ``PLATFORM_LEGAL_EDITOR``. Plain text or Markdown only;
    HTML is refused."""
    context = PlatformContext(actor_user_id=auth_session.user_id)
    version = documents.create_draft(
        authority_session,
        context,
        document_code=document_code,
        version_label=payload.version_label,
        language=payload.language,
        title=payload.title,
        content=payload.content,
        material_change=payload.material_change,
    )
    return _admin_detail(authority_session, context, version.id)


@platform_router.post("/legal/versions/{version_id}/discard", response_model=AdminVersionOut)
def admin_discard_draft(
    version_id: int,
    payload: VersionChangeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> AdminVersionOut:
    """Requires ``PLATFORM_OWNER`` or ``PLATFORM_LEGAL_EDITOR``. Only drafts can be discarded."""
    context = PlatformContext(actor_user_id=auth_session.user_id)
    documents.discard_draft(
        authority_session, context, version_id=version_id,
        expected_row_version=payload.expected_row_version,
    )
    return _admin_detail(authority_session, context, version_id)


@platform_router.post("/legal/versions/{version_id}/publish", response_model=AdminVersionOut)
def admin_publish(
    version_id: int,
    payload: PublishIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> AdminVersionOut:
    """Requires ``PLATFORM_OWNER`` or ``PLATFORM_LEGAL_PUBLISHER``. Publication is final."""
    context = PlatformContext(actor_user_id=auth_session.user_id)
    documents.publish(
        authority_session,
        context,
        version_id=version_id,
        expected_row_version=payload.expected_row_version,
        effective_from=payload.effective_from,
    )
    return _admin_detail(authority_session, context, version_id)


# --- Platform: platform-account requests ----------------------------------------------


@platform_router.get("/privacy-requests", response_model=PrivacyRequestListOut)
def platform_list_privacy_requests(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestListOut:
    """Requires ``PLATFORM_PRIVACY``. Platform-account requests only."""
    context = PlatformContext(actor_user_id=auth_session.user_id)
    rows, total = privacy_requests.platform_list(
        authority_session, context, status=status_filter, limit=limit, offset=offset
    )
    return PrivacyRequestListOut(
        items=[_request_out(r) for r in rows], total=total, limit=limit, offset=offset
    )


@platform_router.get(
    "/privacy-requests/{request_id}", response_model=PrivacyRequestHandlerDetailOut
)
def platform_get_privacy_request(
    request_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestHandlerDetailOut:
    context = PlatformContext(actor_user_id=auth_session.user_id)
    request, events, requester = privacy_requests.platform_get(authority_session, context, request_id)
    return PrivacyRequestHandlerDetailOut(
        **_detail(request, events), requester=RequesterOut(**requester)
    )


@platform_router.post(
    "/privacy-requests/{request_id}/transition", response_model=PrivacyRequestOut
)
def platform_transition_privacy_request(
    request_id: int,
    payload: PrivacyRequestTransitionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> PrivacyRequestOut:
    context = PlatformContext(actor_user_id=auth_session.user_id)
    return _request_out(
        privacy_requests.platform_transition(
            authority_session,
            context,
            request_id=request_id,
            to_status=payload.to_status,
            note=payload.note,
            expected_row_version=payload.expected_row_version,
        )
    )
