"""Platform Administration read API (GROUP-C-PLATFORM-OPERATIONS-001).

Dedicated ``/platform/...`` resources, each authorized by an active platform role
checked in the database by the service it calls. Responses are explicit minimal
schemas: platform registry metadata, operator directory entries, platform audit
events and support-grant records. No private institutional record (students,
guardians, staff, attendance, academic, fee or document data) is read or returned,
and no ORM object is serialized directly.

Organization activation and deactivation stay on the existing audited endpoints
(``POST /organizations/{id}/activate|deactivate``); the registry supplies the
``row_version`` they need.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.dependencies import (
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.audit import repository as audit_repository
from app.authn.models import AuthSession
from app.authz.context import PlatformContext
from app.db.session import get_session
from app.errors import InvalidInput
from app.platform import registry

router = APIRouter(
    prefix="/platform",
    tags=["platform"],
    dependencies=[Depends(require_session_token), Depends(require_csrf)],
)


def _context(auth_session: AuthSession) -> PlatformContext:
    return PlatformContext(actor_user_id=auth_session.user_id, correlation_id=str(uuid.uuid4()))


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Organizations ----------------------------------------------------------------------


class RegistryOrganizationOut(_Out):
    id: int
    legal_name: str
    display_name: str
    organization_type: str
    status: str
    onboarding_status: str
    created_at: datetime
    updated_at: datetime
    row_version: int
    school_count: int


class RegistryOrganizationListOut(BaseModel):
    items: list[RegistryOrganizationOut]
    total: int
    limit: int
    offset: int
    status_counts: dict[str, int]
    onboarding_pending: int


class RegistrySchoolSummaryOut(_Out):
    id: int
    school_code: str
    display_name: str
    status: str


class RegistryOrganizationDetailOut(RegistryOrganizationOut):
    timezone: str
    contact_email: str | None
    contact_phone: str | None
    contact_address: str | None
    administrator_state: str
    schools: list[RegistrySchoolSummaryOut]


def _organization(entry_org, school_count: int) -> dict:
    return {
        "id": entry_org.id,
        "legal_name": entry_org.legal_name,
        "display_name": entry_org.display_name,
        "organization_type": entry_org.organization_type,
        "status": entry_org.status,
        "onboarding_status": entry_org.onboarding_status,
        "created_at": entry_org.created_at,
        "updated_at": entry_org.updated_at,
        "row_version": entry_org.row_version,
        "school_count": school_count,
    }


@router.get("/organizations", response_model=RegistryOrganizationListOut)
def list_registry_organizations(
    search: str | None = Query(default=None, max_length=100),
    status: str | None = Query(default=None, max_length=20),
    organization_type: str | None = Query(default=None, max_length=30),
    onboarding: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=20, ge=1, le=registry.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RegistryOrganizationListOut:
    page = registry.list_organizations(
        session,
        _context(auth_session),
        search=search,
        status=status,
        organization_type=organization_type,
        onboarding=onboarding,
        limit=limit,
        offset=offset,
    )
    return RegistryOrganizationListOut(
        items=[RegistryOrganizationOut(**_organization(e.organization, e.school_count)) for e in page.items],
        total=page.total,
        limit=limit,
        offset=offset,
        status_counts=page.status_counts,
        onboarding_pending=page.onboarding_pending,
    )


@router.get("/organizations/{organization_id}", response_model=RegistryOrganizationDetailOut)
def read_registry_organization(
    organization_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RegistryOrganizationDetailOut:
    detail = registry.get_organization(session, _context(auth_session), organization_id)
    org = detail.organization
    return RegistryOrganizationDetailOut(
        **_organization(org, len(detail.schools)),
        timezone=org.timezone,
        contact_email=org.contact_email,
        contact_phone=org.contact_phone,
        contact_address=org.contact_address,
        administrator_state=detail.administrator_state,
        schools=[RegistrySchoolSummaryOut.model_validate(s) for s in detail.schools],
    )


# --- Schools ----------------------------------------------------------------------------


class RegistryParentOut(_Out):
    id: int
    display_name: str
    organization_type: str
    status: str


class RegistrySchoolOut(_Out):
    id: int
    school_code: str
    legal_name: str
    display_name: str
    status: str
    organization_type: str
    created_at: datetime
    updated_at: datetime
    row_version: int
    organization: RegistryParentOut


class RegistrySchoolDetailOut(RegistrySchoolOut):
    contact_email: str | None
    contact_phone: str | None
    contact_address: str | None


class RegistrySchoolListOut(BaseModel):
    items: list[RegistrySchoolOut]
    total: int
    limit: int
    offset: int
    status_counts: dict[str, int]


def _school(school, organization) -> dict:
    return {
        "id": school.id,
        "school_code": school.school_code,
        "legal_name": school.legal_name,
        "display_name": school.display_name,
        "status": school.status,
        "organization_type": school.organization_type,
        "created_at": school.created_at,
        "updated_at": school.updated_at,
        "row_version": school.row_version,
        "organization": RegistryParentOut.model_validate(organization),
    }


@router.get("/schools", response_model=RegistrySchoolListOut)
def list_registry_schools(
    search: str | None = Query(default=None, max_length=100),
    status: str | None = Query(default=None, max_length=20),
    organization_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=registry.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RegistrySchoolListOut:
    page = registry.list_schools(
        session,
        _context(auth_session),
        search=search,
        status=status,
        organization_id=organization_id,
        limit=limit,
        offset=offset,
    )
    return RegistrySchoolListOut(
        items=[RegistrySchoolOut(**_school(e.school, e.organization)) for e in page.items],
        total=page.total,
        limit=limit,
        offset=offset,
        status_counts=page.status_counts,
    )


@router.get("/schools/{school_id}", response_model=RegistrySchoolDetailOut)
def read_registry_school(
    school_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RegistrySchoolDetailOut:
    entry = registry.get_school(session, _context(auth_session), school_id)
    school = entry.school
    return RegistrySchoolDetailOut(
        **_school(school, entry.organization),
        contact_email=school.contact_email,
        contact_phone=school.contact_phone,
        contact_address=school.contact_address,
    )


# --- Overview metrics -------------------------------------------------------------------


class PlatformMetricsOut(BaseModel):
    registered_trusts: int
    standalone_school_organizations: int
    registered_organizations: int
    registered_schools: int
    active_operators: int
    pending_actions: int
    pending_onboarding: int
    pending_operator_activation: int
    pending_actions_definition: str


PENDING_ACTIONS_DEFINITION = (
    "Organizations whose onboarding is PENDING, plus active platform operators whose "
    "credentials or login-email verification are still outstanding."
)


@router.get("/metrics", response_model=PlatformMetricsOut)
def read_platform_metrics(
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PlatformMetricsOut:
    m = registry.platform_metrics(session, _context(auth_session))
    return PlatformMetricsOut(
        registered_trusts=m.trusts,
        standalone_school_organizations=m.standalone_schools,
        registered_organizations=m.organizations,
        registered_schools=m.schools,
        active_operators=m.active_operators,
        pending_actions=m.pending_actions,
        pending_onboarding=m.onboarding_pending,
        pending_operator_activation=m.operator_activation_pending,
        pending_actions_definition=PENDING_ACTIONS_DEFINITION,
    )


# --- Operators --------------------------------------------------------------------------


class OperatorOut(BaseModel):
    user_id: int
    first_name: str | None
    last_name: str | None
    username: str | None
    operator_status: str
    account_status: str
    roles: list[str]
    is_owner: bool
    activation_state: str
    created_at: datetime


class OperatorListOut(BaseModel):
    items: list[OperatorOut]
    total: int
    active: int
    pending: int
    inactive: int


@router.get("/operators", response_model=OperatorListOut)
def list_platform_operators(
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OperatorListOut:
    entries = registry.list_operators(session, _context(auth_session))
    items = [
        OperatorOut(
            user_id=e.user_id,
            first_name=e.first_name,
            last_name=e.last_name,
            username=e.username,
            operator_status=e.operator_status,
            account_status=e.account_status,
            roles=e.roles,
            is_owner="PLATFORM_OWNER" in e.roles,
            activation_state=e.activation_state,
            created_at=e.created_at,
        )
        for e in entries
    ]
    states = [item.activation_state for item in items]
    return OperatorListOut(
        items=items,
        total=len(items),
        active=states.count("ACTIVE"),
        pending=sum(1 for s in states if s.startswith("PENDING")),
        inactive=states.count("INACTIVE"),
    )


# --- Audit ------------------------------------------------------------------------------


class AuditActorOut(BaseModel):
    type: str
    user_id: int | None
    username: str | None
    first_name: str | None
    last_name: str | None


class AuditEventOut(BaseModel):
    id: int
    occurred_at: datetime
    action_code: str
    category: str
    outcome: str
    subject_kind: str
    subject_id: int
    organization_id: int | None
    correlation_id: str
    actor: AuditActorOut


class AuditEventDetailOut(AuditEventOut):
    changes: dict | None


class AuditEventListOut(BaseModel):
    items: list[AuditEventOut]
    total: int
    limit: int
    offset: int


class AuditSummaryOut(BaseModel):
    audit_events: int
    security_events: int
    operator_changes: int


def _event(event, account) -> dict:
    return {
        "id": event.id,
        "occurred_at": event.occurred_at,
        "action_code": event.action_code,
        "category": audit_repository.audit_category(event.action_code),
        "outcome": event.outcome,
        "subject_kind": event.subject_kind,
        "subject_id": event.subject_id,
        "organization_id": event.organization_id,
        "correlation_id": event.correlation_id,
        "actor": AuditActorOut(
            type=event.actor_type,
            user_id=event.actor_id,
            username=account.username if account else None,
            first_name=account.first_name if account else None,
            last_name=account.last_name if account else None,
        ),
    }


@router.get("/audit-events", response_model=AuditEventListOut)
def list_platform_audit_events(
    category: str | None = Query(default=None, max_length=30),
    search: str | None = Query(default=None, max_length=100),
    occurred_from: date | None = Query(default=None, alias="from"),
    occurred_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=audit_repository.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AuditEventListOut:
    if occurred_from and occurred_to and occurred_to < occurred_from:
        raise InvalidInput("to must not be before from.")
    start = datetime.combine(occurred_from, datetime.min.time()) if occurred_from else None
    end = (
        datetime.combine(occurred_to + timedelta(days=1), datetime.min.time())
        if occurred_to
        else None
    )
    rows, total = audit_repository.search_platform_audit_events(
        session,
        _context(auth_session),
        category=category,
        search=search,
        occurred_from=start,
        occurred_before=end,
        limit=limit,
        offset=offset,
    )
    return AuditEventListOut(
        items=[AuditEventOut(**_event(event, account)) for event, account in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/audit-events/summary", response_model=AuditSummaryOut)
def read_platform_audit_summary(
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AuditSummaryOut:
    return AuditSummaryOut(**audit_repository.platform_audit_summary(session, _context(auth_session)))


@router.get("/audit-events/{event_id}", response_model=AuditEventDetailOut)
def read_platform_audit_event(
    event_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AuditEventDetailOut:
    event, account = audit_repository.get_platform_audit_event(
        session, _context(auth_session), event_id
    )
    return AuditEventDetailOut(
        **_event(event, account),
        changes=audit_repository.redact_changes(event.changes_json),
    )


# --- Support grants ---------------------------------------------------------------------


class SupportGrantPlatformOut(BaseModel):
    id: int
    organization_id: int
    organization_name: str
    scope_type: str
    school_id: int | None
    operator_user_id: int
    operator_username: str | None
    operator_first_name: str | None
    operator_last_name: str | None
    reason: str
    starts_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    state: str
    actions: list[str]


class SupportGrantPlatformListOut(BaseModel):
    items: list[SupportGrantPlatformOut]
    counts: dict[str, int]
    scope: str


@router.get("/support-grants", response_model=SupportGrantPlatformListOut)
def list_platform_support_grants(
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SupportGrantPlatformListOut:
    from app.platform import support as support_service

    page = registry.list_support_grants(session, _context(auth_session))
    return SupportGrantPlatformListOut(
        items=[
            SupportGrantPlatformOut(
                id=e.grant.id,
                organization_id=e.grant.organization_id,
                organization_name=e.organization_name,
                scope_type=e.grant.scope_type,
                school_id=e.grant.school_id,
                operator_user_id=e.operator_user_id,
                operator_username=e.operator_username,
                operator_first_name=e.operator_first_name,
                operator_last_name=e.operator_last_name,
                reason=e.grant.reason,
                starts_at=e.grant.starts_at,
                expires_at=e.grant.expires_at,
                revoked_at=e.grant.revoked_at,
                state=e.state,
                actions=sorted(
                    support_service.grant_actions(session, e.grant.organization_id, e.grant.id)
                ),
            )
            for e in page.items
        ],
        counts=page.counts,
        scope=page.scope,
    )
