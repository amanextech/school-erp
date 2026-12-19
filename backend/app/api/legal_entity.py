"""REST endpoints for TRUST-015 (Legal Entity & Registration Profile)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.legal_entity_schemas import (
    EntityTypeListOut,
    EntityTypeOut,
    InstitutionalIdentifierCreateIn,
    InstitutionalIdentifierRetireIn,
    InstitutionalIdentifierVerifyIn,
    LegalHistoryOut,
    LegalIdentifierListOut,
    LegalIdentifierOut,
    LegalOverviewOut,
    LegalProfileOut,
    LegalProfileRecordIn,
    LegalProfileVerifyIn,
)
from app.authn.models import AuthSession
from app.authz.context import AuthContext, ScopeType
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.governance import service as gov_service
from app.legal_entity import service as legal
from app.legal_entity.models import AMENDMENT_KINDS, ENTITY_TYPES, REGISTRATION_STATUSES
from app.organizations._guards import require_active_tenant_user

router = APIRouter(
    prefix="/organizations/{organization_id}/legal-entity",
    tags=["legal-entity"],
    dependencies=[
        Depends(require_session_token),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)

# Informational only: which statutory identifiers usually accompany an entity type. Nothing here
# is ever required, so an institution is never forced to hold an identifier that does not apply.
_SUGGESTED = {
    "PUBLIC_CHARITABLE_TRUST": ["TAX_PAN", "TAX_TAN", "TAX_12A", "TAX_80G", "FCRA_REG_NO"],
    "PRIVATE_TRUST": ["TAX_PAN", "TAX_TAN"],
    "REGISTERED_SOCIETY": ["TAX_PAN", "TAX_TAN", "TAX_12A", "TAX_80G", "FCRA_REG_NO"],
    "SECTION_8_COMPANY": ["TAX_PAN", "TAX_TAN", "TAX_GSTIN", "TAX_12A", "TAX_80G", "CSR1_REG_NO"],
    "COMPANY": ["TAX_PAN", "TAX_TAN", "TAX_GSTIN"],
    "LLP": ["TAX_PAN", "TAX_TAN", "TAX_GSTIN"],
    "PARTNERSHIP_FIRM": ["TAX_PAN", "TAX_TAN", "TAX_GSTIN"],
    "PROPRIETORSHIP": ["TAX_PAN", "TAX_GSTIN"],
    "GOVERNMENT_OR_LOCAL_BODY": ["TAX_TAN"],
    "RELIGIOUS_OR_MINORITY_INSTITUTION": ["TAX_PAN", "TAX_TAN", "TAX_12A", "TAX_80G"],
    "OTHER": [],
}
_REGISTRATION_EXPECTED = {"PROPRIETORSHIP": False, "GOVERNMENT_OR_LOCAL_BODY": False, "OTHER": False}


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str) -> AuthContext:
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not legal entity administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _profile_out(org_today, row) -> LegalProfileOut:
    dto = LegalProfileOut.model_validate(row)
    dto.registration_state = legal.registration_state(row, org_today)
    return dto


def _today(session: Session, organization_id: int):
    return gov_service._today_for(session, organization_id, None)


def _identifier_out(session: Session, ctx: AuthContext, organization_id: int, row, reveal: bool) -> LegalIdentifierOut:
    dto = LegalIdentifierOut.model_validate(row)
    dto.effective_status = gov_service.identifier_effective_status(row, _today(session, organization_id))
    masked = (not reveal) and legal.is_sensitive_identifier(row.identifier_type, row.sensitivity)
    if masked:
        dto.identifier_value = legal.mask_identifier(row.identifier_type, row.identifier_value, row.sensitivity)
    dto.value_masked = masked
    return dto


@router.get("", response_model=LegalOverviewOut)
def get_legal_entity(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalOverviewOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.view")
    with service_transaction(session):
        overview = legal.get_legal_overview(session, ctx, organization_id)
        today = _today(session, organization_id)
        return LegalOverviewOut(
            current=_profile_out(today, overview.current) if overview.current is not None else None,
            revision_count=overview.revision_count,
            registration_state=overview.registration_state,
        )


@router.get("/entity-types", response_model=EntityTypeListOut)
def list_entity_types(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EntityTypeListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.view")
    with service_transaction(session):
        legal._authorize(session, ctx, "trust_legal.view")
    return EntityTypeListOut(
        items=[
            EntityTypeOut(
                code=code,
                registration_expected=_REGISTRATION_EXPECTED.get(code, True),
                suggested_identifier_types=_SUGGESTED[code],
            )
            for code in sorted(ENTITY_TYPES)
        ],
        registration_statuses=sorted(REGISTRATION_STATUSES),
        amendment_kinds=sorted(AMENDMENT_KINDS),
    )


@router.get("/revisions", response_model=LegalHistoryOut)
def list_revisions(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalHistoryOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.view")
    with service_transaction(session):
        rows = legal.list_legal_history(session, ctx, organization_id)
        today = _today(session, organization_id)
        return LegalHistoryOut(items=[_profile_out(today, r) for r in rows])


@router.post("/revisions", response_model=LegalProfileOut, status_code=status.HTTP_201_CREATED)
def record_revision(
    organization_id: int,
    payload: LegalProfileRecordIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalProfileOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.manage")
    fields = set(payload.model_fields_set) & set(legal.CONTENT_FIELDS)
    with service_transaction(session):
        row = legal.record_legal_profile(
            session,
            ctx,
            organization_id,
            expected_revision_no=payload.expected_revision_no,
            amendment_kind=payload.amendment_kind,
            effective_from=payload.effective_from,
            changes={name: getattr(payload, name) for name in fields},
            amendment_date=payload.amendment_date,
            amendment_reference=payload.amendment_reference,
            change_reason=payload.change_reason,
        )
        return _profile_out(_today(session, organization_id), row)


@router.post("/verify", response_model=LegalProfileOut)
def verify_profile(
    organization_id: int,
    payload: LegalProfileVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalProfileOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.verify")
    with service_transaction(session):
        row = legal.verify_legal_profile(
            session,
            ctx,
            organization_id,
            expected_row_version=payload.expected_row_version,
            verification_status=payload.verification_status,
            verification_notes=payload.verification_notes,
        )
        return _profile_out(_today(session, organization_id), row)


@router.get("/identifiers", response_model=LegalIdentifierListOut)
def list_identifiers(
    organization_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalIdentifierListOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.view")
    with service_transaction(session):
        rows = gov_service.list_institutional_identifiers(
            session, ctx, organization_id, scope_type=ScopeType.TENANT, school_id=None, status=status_filter
        )
        reveal = legal.may_reveal_identifiers(session, ctx)
        return LegalIdentifierListOut(items=[_identifier_out(session, ctx, organization_id, r, reveal) for r in rows])


@router.post("/identifiers", response_model=LegalIdentifierOut, status_code=status.HTTP_201_CREATED)
def create_identifier(
    organization_id: int,
    payload: InstitutionalIdentifierCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalIdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.manage")
    with service_transaction(session):
        row = gov_service.create_institutional_identifier(
            session,
            ctx,
            organization_id,
            scope_type=ScopeType.TENANT,
            school_id=None,
            identifier_type=payload.identifier_type,
            identifier_value=payload.identifier_value,
            sensitivity=payload.sensitivity,
            issuing_authority=payload.issuing_authority,
            jurisdiction=payload.jurisdiction,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            change_reason=payload.change_reason,
        )
        return _identifier_out(session, ctx, organization_id, row, True)


@router.post("/identifiers/{identifier_id}/verify", response_model=LegalIdentifierOut)
def verify_identifier(
    organization_id: int,
    identifier_id: int,
    payload: InstitutionalIdentifierVerifyIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalIdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.verify")
    with service_transaction(session):
        row = gov_service.verify_institutional_identifier(
            session,
            ctx,
            organization_id,
            identifier_id,
            school_id=None,
            expected_row_version=payload.expected_row_version,
            verification_status=payload.verification_status,
            verification_notes=payload.verification_notes,
        )
        return _identifier_out(session, ctx, organization_id, row, True)


@router.post("/identifiers/{identifier_id}/retire", response_model=LegalIdentifierOut)
def retire_identifier(
    organization_id: int,
    identifier_id: int,
    payload: InstitutionalIdentifierRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> LegalIdentifierOut:
    ctx = _ctx(session, auth_session, organization_id, "trust_legal.manage")
    with service_transaction(session):
        row = gov_service.retire_institutional_identifier(
            session,
            ctx,
            organization_id,
            identifier_id,
            school_id=None,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
        )
        return _identifier_out(session, ctx, organization_id, row, True)
