"""REST endpoints for TRUST-019 (Trust branding, the Trust logo and official institutional identity)."""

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
from app.api.trust_branding_schemas import (
    LogoVersionListOut,
    LogoVersionOut,
    SchoolEffectiveBrandingOut,
    TrustBrandingActionIn,
    TrustBrandingCreateIn,
    TrustBrandingListOut,
    TrustBrandingOut,
    TrustBrandingUpdateIn,
    TrustIdentityOut,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.branding import trust_service as svc
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.documents.storage import DEFAULT_MAX_UPLOAD_BYTES
from app.organizations._guards import require_active_tenant_user

_DEPENDENCIES = [Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)]
router = APIRouter(prefix="/organizations/{organization_id}/trust-branding", tags=["trust-branding"], dependencies=_DEPENDENCIES)
school_router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}/branding/effective",
    tags=["trust-branding"],
    dependencies=_DEPENDENCIES,
)


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str) -> AuthContext:
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not Trust branding administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _file_response(version, raw: bytes) -> Response:
    return Response(
        content=raw,
        media_type=version.media_type,
        headers={
            "Content-Disposition": f'inline; filename="{version.display_filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.get("", response_model=TrustBrandingListOut)
def list_branding(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustBrandingListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.view")
    with service_transaction(session):
        rows = svc.list_trust_profiles(session, ctx, organization_id)
        return TrustBrandingListOut(items=[TrustBrandingOut.model_validate(r) for r in rows])


@router.post("", response_model=TrustBrandingOut, status_code=status.HTTP_201_CREATED)
def create_branding(
    organization_id: int,
    payload: TrustBrandingCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustBrandingOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.manage")
    with service_transaction(session):
        row = svc.create_trust_profile(session, ctx, organization_id, **payload.model_dump())
        return TrustBrandingOut.model_validate(row)


@router.get("/identity", response_model=TrustIdentityOut)
def get_identity(
    organization_id: int,
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustIdentityOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.view")
    with service_transaction(session):
        return TrustIdentityOut(**svc.trust_identity(session, ctx, organization_id, as_of=as_of))


@router.get("/logo/versions", response_model=LogoVersionListOut)
def list_logo_versions(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LogoVersionListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.view")
    with service_transaction(session):
        return LogoVersionListOut(items=[LogoVersionOut(**r) for r in svc.list_logo_versions(session, ctx, organization_id)])


@router.get("/logo")
def download_logo(
    organization_id: int,
    version_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> Response:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.view")
    with service_transaction(session):
        version, raw = svc.download_logo(session, ctx, organization_id, version_id=version_id)
        return _file_response(version, raw)


@router.post(
    "/logo",
    response_model=LogoVersionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_bounded_request(DEFAULT_MAX_UPLOAD_BYTES))],
)
def upload_logo(
    organization_id: int,
    change_reason: str = Form(...),
    file: UploadFile = File(...),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LogoVersionOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.manage")
    raw = _read_bounded_upload(file)
    with service_transaction(session):
        doc, version = svc.upload_logo(
            session, ctx, organization_id, filename=file.filename or "logo",
            media_type=file.content_type or "application/octet-stream", data=raw, change_reason=change_reason,
        )
        return LogoVersionOut(
            document_id=doc.id, version_id=version.id, version_number=version.version_number,
            media_type=version.media_type, file_size_bytes=version.file_size_bytes, scan_status=version.scan_status,
            uploaded_at=version.created_at, change_reason=version.change_reason, used_by_branding=False,
        )


@router.get("/{profile_id}", response_model=TrustBrandingOut)
def get_branding(
    organization_id: int,
    profile_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustBrandingOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.view")
    with service_transaction(session):
        return TrustBrandingOut.model_validate(svc.get_trust_profile(session, ctx, organization_id, profile_id))


@router.patch("/{profile_id}", response_model=TrustBrandingOut)
def update_branding(
    organization_id: int,
    profile_id: int,
    payload: TrustBrandingUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustBrandingOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.manage")
    values = payload.model_dump(exclude_unset=True)
    expected = values.pop("expected_row_version")
    with service_transaction(session):
        row = svc.update_trust_draft(
            session, ctx, organization_id, profile_id, expected_row_version=expected, values=values
        )
        return TrustBrandingOut.model_validate(row)


@router.post("/{profile_id}/activate", response_model=TrustBrandingOut)
def activate_branding(
    organization_id: int,
    profile_id: int,
    payload: TrustBrandingActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustBrandingOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.manage")
    with service_transaction(session):
        row = svc.activate_trust_profile(
            session, ctx, organization_id, profile_id,
            expected_row_version=payload.expected_row_version, replace_active=payload.replace_active,
        )
        return TrustBrandingOut.model_validate(row)


@router.post("/{profile_id}/retire", response_model=TrustBrandingOut)
def retire_branding(
    organization_id: int,
    profile_id: int,
    payload: TrustBrandingActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> TrustBrandingOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_branding.manage")
    with service_transaction(session):
        row = svc.retire_trust_profile(
            session, ctx, organization_id, profile_id, expected_row_version=payload.expected_row_version
        )
        return TrustBrandingOut.model_validate(row)


# ── School: effective presentation branding (own value first, then the Trust's) ─────────────


@school_router.get("", response_model=SchoolEffectiveBrandingOut)
def school_effective(
    organization_id: int,
    school_id: int,
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolEffectiveBrandingOut:
    ctx = _ctx(session, auth_session, organization_id, "branding.view")
    with service_transaction(session):
        r = svc.school_effective_branding(session, ctx, organization_id, school_id, as_of=as_of)
        return SchoolEffectiveBrandingOut(
            as_of=r.as_of, school_profile_id=r.school_profile_id, trust_profile_id=r.trust_profile_id,
            values=r.values, sources=r.sources, identity=r.identity,
        )


@school_router.get("/logo")
def school_effective_logo(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> Response:
    ctx = _ctx(session, auth_session, organization_id, "branding.view")
    with service_transaction(session):
        version, raw = svc.school_effective_logo(session, ctx, organization_id, school_id)
        return _file_response(version, raw)
