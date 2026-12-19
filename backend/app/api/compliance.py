"""SCH-029: compliance document requirements (Trust and School) and School compliance status."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.operations_schemas import DocumentLinkListOut, DocumentLinkOut, EvidenceRemoveIn
from app.documents.service import describe_links
from app.authn.models import AuthSession
from app.authz.context import AuthContext
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.documents import requirements as service
from app.organizations._guards import require_active_tenant_user

school_router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["compliance"],
    dependencies=[Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)],
)
trust_router = APIRouter(
    prefix="/organizations/{organization_id}",
    tags=["compliance"],
    dependencies=[Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)],
)


class RequirementFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    category: str = Field(max_length=40)
    designation: str = Field(max_length=24, description="MANDATORY, RECOMMENDED or (School only) NOT_APPLICABLE.")
    verification_required: bool = False
    effective_from: date
    effective_to: date | None = None
    change_reason: str = Field(min_length=1, max_length=500)


class RequirementCreateIn(RequirementFields):
    requirement_code: str = Field(min_length=2, max_length=40)


class RequirementActivateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)


class RequirementRetireIn(RequirementActivateIn):
    change_reason: str = Field(min_length=1, max_length=500)


class RequirementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    school_id: int | None = None
    requirement_code: str
    name: str
    description: str | None = None
    category: str
    designation: str
    verification_required: bool
    effective_from: date
    effective_to: date | None = None
    status: str
    supersedes_id: int | None = None
    change_reason: str
    created_at: datetime
    row_version: int
    state: str | None = Field(default=None, description="DRAFT, SCHEDULED, IN_FORCE, ENDED or RETIRED today.")


class RequirementListOut(BaseModel):
    items: list[RequirementOut]


class ComplianceEvidenceOut(BaseModel):
    link_id: int
    document_id: int
    title: str
    category: str
    renewal_state: str
    verification_status: str
    scan_status: str | None = None
    expiry_date: date | None = None
    state: str | None = None
    ineligible_reason: str | None = None


class ComplianceItemOut(BaseModel):
    requirement: RequirementOut
    overrides_trust: bool
    state: str = Field(
        description="SATISFIED, ATTENTION_REQUIRED, UNVERIFIED, EXPIRED, MISSING or NOT_APPLICABLE."
    )
    evidence: list[ComplianceEvidenceOut]


class SchoolComplianceOut(BaseModel):
    evaluated_on: date
    items: list[ComplianceItemOut]


class ComplianceEvidenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: int = Field(ge=1)


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str) -> AuthContext:
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not compliance administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _out(row, state: str | None = None) -> RequirementOut:
    dto = RequirementOut.model_validate(row)
    dto.state = state
    return dto


def _list(session: Session, auth_session: AuthSession, organization_id: int, school_id: int | None):
    ctx = _ctx(session, auth_session, organization_id, service.VIEW)
    rows = service.list_requirements(session, ctx, organization_id, school_id)
    return RequirementListOut(items=[_out(r["row"], r["state"]) for r in rows])


def _create(session, auth_session, organization_id, school_id, payload: RequirementCreateIn):
    ctx = _ctx(session, auth_session, organization_id, service.MANAGE)
    with service_transaction(session):
        return _out(service.create_requirement(session, ctx, organization_id, school_id, **payload.model_dump()))


def _supersede(session, auth_session, organization_id, school_id, requirement_id, payload: RequirementFields):
    ctx = _ctx(session, auth_session, organization_id, service.MANAGE)
    with service_transaction(session):
        return _out(
            service.supersede_requirement(
                session, ctx, organization_id, school_id, requirement_id, **payload.model_dump()
            )
        )


def _activate(session, auth_session, organization_id, school_id, requirement_id, payload: RequirementActivateIn):
    ctx = _ctx(session, auth_session, organization_id, service.MANAGE)
    with service_transaction(session):
        return _out(
            service.activate_requirement(
                session, ctx, organization_id, school_id, requirement_id, **payload.model_dump()
            )
        )


def _retire(session, auth_session, organization_id, school_id, requirement_id, payload: RequirementRetireIn):
    ctx = _ctx(session, auth_session, organization_id, service.MANAGE)
    with service_transaction(session):
        return _out(
            service.retire_requirement(
                session, ctx, organization_id, school_id, requirement_id, **payload.model_dump()
            )
        )


# ── Trust definitions ────────────────────────────────────────────────────────────────────────


@trust_router.get("/document-requirements", response_model=RequirementListOut)
def list_trust_requirements(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _list(session, auth_session, organization_id, None)


@trust_router.post("/document-requirements", response_model=RequirementOut, status_code=status.HTTP_201_CREATED)
def create_trust_requirement(
    organization_id: int,
    payload: RequirementCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _create(session, auth_session, organization_id, None, payload)


@trust_router.post(
    "/document-requirements/{requirement_id}/supersede",
    response_model=RequirementOut,
    status_code=status.HTTP_201_CREATED,
)
def supersede_trust_requirement(
    organization_id: int,
    requirement_id: int,
    payload: RequirementFields,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _supersede(session, auth_session, organization_id, None, requirement_id, payload)


@trust_router.post("/document-requirements/{requirement_id}/activate", response_model=RequirementOut)
def activate_trust_requirement(
    organization_id: int,
    requirement_id: int,
    payload: RequirementActivateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _activate(session, auth_session, organization_id, None, requirement_id, payload)


@trust_router.post("/document-requirements/{requirement_id}/retire", response_model=RequirementOut)
def retire_trust_requirement(
    organization_id: int,
    requirement_id: int,
    payload: RequirementRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _retire(session, auth_session, organization_id, None, requirement_id, payload)


# ── School definitions, status and evidence ──────────────────────────────────────────────────


@school_router.get("/document-requirements", response_model=RequirementListOut)
def list_school_requirements(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _list(session, auth_session, organization_id, school_id)


@school_router.post("/document-requirements", response_model=RequirementOut, status_code=status.HTTP_201_CREATED)
def create_school_requirement(
    organization_id: int,
    school_id: int,
    payload: RequirementCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _create(session, auth_session, organization_id, school_id, payload)


@school_router.post(
    "/document-requirements/{requirement_id}/supersede",
    response_model=RequirementOut,
    status_code=status.HTTP_201_CREATED,
)
def supersede_school_requirement(
    organization_id: int,
    school_id: int,
    requirement_id: int,
    payload: RequirementFields,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _supersede(session, auth_session, organization_id, school_id, requirement_id, payload)


@school_router.post("/document-requirements/{requirement_id}/activate", response_model=RequirementOut)
def activate_school_requirement(
    organization_id: int,
    school_id: int,
    requirement_id: int,
    payload: RequirementActivateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _activate(session, auth_session, organization_id, school_id, requirement_id, payload)


@school_router.post("/document-requirements/{requirement_id}/retire", response_model=RequirementOut)
def retire_school_requirement(
    organization_id: int,
    school_id: int,
    requirement_id: int,
    payload: RequirementRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    return _retire(session, auth_session, organization_id, school_id, requirement_id, payload)


@school_router.get("/document-compliance", response_model=SchoolComplianceOut)
def get_school_compliance(
    organization_id: int,
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, service.VIEW)
    result = service.school_compliance(session, ctx, organization_id, school_id)
    return SchoolComplianceOut(
        evaluated_on=result["evaluated_on"],
        items=[
            ComplianceItemOut(
                requirement=_out(item["requirement"], "IN_FORCE"),
                overrides_trust=item["overrides_trust"],
                state=item["state"],
                evidence=item["evidence"],
            )
            for item in result["items"]
        ],
    )


@school_router.get("/document-requirements/{requirement_id}/evidence", response_model=DocumentLinkListOut)
def list_requirement_evidence(
    organization_id: int,
    school_id: int,
    requirement_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, service.VIEW)
    links = service.evidence_history(session, ctx, organization_id, school_id, requirement_id)
    return DocumentLinkListOut(items=describe_links(session, ctx, organization_id, school_id, links))


@school_router.post(
    "/document-requirements/{requirement_id}/evidence",
    response_model=DocumentLinkOut,
    status_code=status.HTTP_201_CREATED,
)
def associate_requirement_evidence(
    organization_id: int,
    school_id: int,
    requirement_id: int,
    payload: ComplianceEvidenceIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "document.manage")
    with service_transaction(session):
        return DocumentLinkOut.model_validate(
            service.associate_evidence(
                session, ctx, organization_id, school_id, requirement_id, document_id=payload.document_id
            )
        )


@school_router.post("/document-requirement-evidence/{link_id}/remove", response_model=DocumentLinkOut)
def remove_requirement_evidence(
    organization_id: int,
    school_id: int,
    link_id: int,
    payload: EvidenceRemoveIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
):
    ctx = _ctx(session, auth_session, organization_id, "document.manage")
    with service_transaction(session):
        return DocumentLinkOut.model_validate(
            service.remove_evidence(session, ctx, organization_id, school_id, link_id, reason=payload.reason)
        )
