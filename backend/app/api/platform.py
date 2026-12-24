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

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies import (
    require_authenticated_session,
    require_csrf,
    require_session_token,
    require_recent_authentication,
)
from app.audit import repository as audit_repository
from app.authn.contracts import EmailDeliveryAdapter
from app.authn.models import AuthSession
from app.authz.context import PlatformContext
from app.db.session import get_authority_session, get_session
from app.errors import InvalidInput
from app.organizations.models import ACTIVE, INACTIVE
from app.platform import admin as platform_admin
from app.platform import emergency as emergency_service
from app.platform import invitations as operator_invitations
from app.platform import recovery as recovery_service
from app.platform import registry
from app.platform.models import OWNER
from app.platform.service import require_platform_role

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
    limit: int
    offset: int
    active: int
    pending: int
    inactive: int
    no_roles: int


@router.get("/operators", response_model=OperatorListOut)
def list_platform_operators(
    limit: int = Query(default=50, ge=1, le=registry.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OperatorListOut:
    page = registry.list_operators(session, _context(auth_session), limit=limit, offset=offset)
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
        for e in page.items
    ]
    return OperatorListOut(
        items=items,
        total=page.total,
        limit=limit,
        offset=offset,
        active=page.active,
        pending=page.pending,
        inactive=page.inactive,
        no_roles=page.no_roles,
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


def _date_range(
    from_date: date | None, to_date: date | None
) -> tuple[datetime | None, datetime | None]:
    if from_date and to_date and to_date < from_date:
        raise InvalidInput("to must not be before from.")
    if to_date == date.max:
        raise InvalidInput("to date exceeds the supported range.")
    start = datetime.combine(from_date, datetime.min.time()) if from_date else None
    end = (
        datetime.combine(to_date + timedelta(days=1), datetime.min.time())
        if to_date
        else None
    )
    return start, end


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
    start, end = _date_range(occurred_from, occurred_to)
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
    total: int
    limit: int
    offset: int
    counts: dict[str, int]
    scope: str


@router.get("/support-grants", response_model=SupportGrantPlatformListOut)
def list_platform_support_grants(
    state: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=50, ge=1, le=registry.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SupportGrantPlatformListOut:
    from app.authz.models import Permission
    from app.platform.models import SupportAccessGrantAction
    from sqlalchemy import select

    page = registry.list_support_grants(
        session, _context(auth_session), state=state, limit=limit, offset=offset
    )
    grant_ids = [e.grant.id for e in page.items]
    actions_by_grant: dict[int, list[str]] = {}
    if grant_ids:
        for gid, perm_code in session.execute(
            select(SupportAccessGrantAction.grant_id, Permission.code)
            .join(Permission, Permission.id == SupportAccessGrantAction.permission_id)
            .where(SupportAccessGrantAction.grant_id.in_(grant_ids))
            .order_by(Permission.code)
        ).all():
            actions_by_grant.setdefault(gid, []).append(perm_code)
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
                actions=actions_by_grant.get(e.grant.id, []),
            )
            for e in page.items
        ],
        total=page.total,
        limit=limit,
        offset=offset,
        counts=page.counts,
        scope=page.scope,
    )


# --- Institutional administrator invitation tracking (PLAT-024) -------------------------


class AdminInvitationIssuerOut(BaseModel):
    user_id: int | None
    username: str | None
    first_name: str | None
    last_name: str | None


class AdminInvitationOut(BaseModel):
    id: int
    organization_id: int
    purpose: str
    recipient_masked: str
    status: str
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    issuer: AdminInvitationIssuerOut


class AdminInvitationListOut(BaseModel):
    items: list[AdminInvitationOut]
    total: int
    limit: int
    offset: int
    status_counts: dict[str, int]


@router.get(
    "/organizations/{organization_id}/administrator-invitations",
    response_model=AdminInvitationListOut,
)
def list_organization_admin_invitations(
    organization_id: int,
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    limit: int = Query(default=20, ge=1, le=registry.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AdminInvitationListOut:
    page = registry.list_organization_admin_invitations(
        session,
        _context(auth_session),
        organization_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return AdminInvitationListOut(
        items=[
            AdminInvitationOut(
                id=e.id,
                organization_id=e.organization_id,
                purpose=e.purpose,
                recipient_masked=e.recipient_masked,
                status=e.status,
                created_at=e.created_at,
                expires_at=e.expires_at,
                accepted_at=e.accepted_at,
                revoked_at=e.revoked_at,
                issuer=AdminInvitationIssuerOut(
                    user_id=e.issuer_user_id,
                    username=e.issuer_username,
                    first_name=e.issuer_first_name,
                    last_name=e.issuer_last_name,
                ),
            )
            for e in page.items
        ],
        total=page.total,
        limit=limit,
        offset=offset,
        status_counts=page.status_counts,
    )


# --- Platform Operator invitations (PLAT-026) -------------------------------------------


class OperatorInvitationCreateIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    roles: list[str] = Field(min_length=1)


class OperatorInvitationRevokeIn(BaseModel):
    reason: str = Field(min_length=1, max_length=240)


class OperatorInvitationAcceptIn(BaseModel):
    token: str = Field(min_length=1, max_length=512)


class OperatorInvitationIssuerOut(BaseModel):
    user_id: int
    username: str | None
    first_name: str | None
    last_name: str | None


class OperatorInvitationOut(BaseModel):
    id: int
    recipient_masked: str
    roles: list[str]
    status: str
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    revocation_reason: str | None
    replaced_by_invitation_id: int | None
    delivery_status: str | None = None
    delivery_attempts: int = 0
    last_delivery_attempt_at: datetime | None = None
    last_delivery_error: str | None = None
    issuer: OperatorInvitationIssuerOut


class OperatorInvitationListOut(BaseModel):
    items: list[OperatorInvitationOut]
    total: int
    limit: int
    offset: int
    status_counts: dict[str, int]


class OperatorInvitationAcceptOut(BaseModel):
    invitation_id: int
    operator_id: int
    user_id: int
    roles: list[str]
    status: str


def _email_adapter(request: Request) -> EmailDeliveryAdapter | None:
    adapter = getattr(request.app.state, "email_delivery_adapter", None)
    return adapter if isinstance(adapter, EmailDeliveryAdapter) else None


@router.post(
    "/operator-invitations",
    response_model=OperatorInvitationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_platform_operator_invitation(
    payload: OperatorInvitationCreateIn,
    request: Request,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorInvitationOut:
    inv, _ = operator_invitations.issue_operator_invitation(
        authority_session,
        _context(auth_session),
        email=payload.email,
        roles=payload.roles,
        email_adapter=_email_adapter(request),
    )
    entry = operator_invitations.get_operator_invitation(
        authority_session, _context(auth_session), inv.id
    )
    return OperatorInvitationOut(**operator_invitations.invitation_summary(entry))


@router.get("/operator-invitations", response_model=OperatorInvitationListOut)
def list_platform_operator_invitations(
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    limit: int = Query(default=20, ge=1, le=registry.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OperatorInvitationListOut:
    page = operator_invitations.list_operator_invitations(
        session,
        _context(auth_session),
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return OperatorInvitationListOut(
        items=[OperatorInvitationOut(**operator_invitations.invitation_summary(e)) for e in page.items],
        total=page.total,
        limit=limit,
        offset=offset,
        status_counts=page.status_counts,
    )


@router.post("/operator-invitations/accept", response_model=OperatorInvitationAcceptOut)
def accept_platform_operator_invitation(
    payload: OperatorInvitationAcceptIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorInvitationAcceptOut:
    inv, operator, roles = operator_invitations.accept_operator_invitation(
        authority_session,
        token=payload.token,
        accepting_user_id=auth_session.user_id,
    )
    return OperatorInvitationAcceptOut(
        invitation_id=inv.id,
        operator_id=operator.id,
        user_id=operator.user_id,
        roles=roles,
        status=inv.status,
    )


@router.get("/operator-invitations/{invitation_id}", response_model=OperatorInvitationOut)
def read_platform_operator_invitation(
    invitation_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OperatorInvitationOut:
    entry = operator_invitations.get_operator_invitation(
        session, _context(auth_session), invitation_id
    )
    return OperatorInvitationOut(**operator_invitations.invitation_summary(entry))


@router.post(
    "/operator-invitations/{invitation_id}/resend",
    response_model=OperatorInvitationOut,
)
def resend_platform_operator_invitation(
    invitation_id: int,
    request: Request,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorInvitationOut:
    replacement, _ = operator_invitations.resend_operator_invitation(
        authority_session,
        _context(auth_session),
        invitation_id=invitation_id,
        email_adapter=_email_adapter(request),
    )
    entry = operator_invitations.get_operator_invitation(
        authority_session, _context(auth_session), replacement.id
    )
    return OperatorInvitationOut(**operator_invitations.invitation_summary(entry))


@router.post(
    "/operator-invitations/{invitation_id}/retry-delivery",
    response_model=OperatorInvitationOut,
)
def retry_platform_operator_invitation_delivery(
    invitation_id: int,
    request: Request,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorInvitationOut:
    inv = operator_invitations.retry_operator_invitation_delivery(
        authority_session,
        _context(auth_session),
        invitation_id=invitation_id,
        email_adapter=_email_adapter(request),
    )
    entry = operator_invitations.get_operator_invitation(
        authority_session, _context(auth_session), inv.id
    )
    return OperatorInvitationOut(**operator_invitations.invitation_summary(entry))


@router.post(
    "/operator-invitations/{invitation_id}/revoke",
    response_model=OperatorInvitationOut,
)
def revoke_platform_operator_invitation(
    invitation_id: int,
    payload: OperatorInvitationRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorInvitationOut:
    inv = operator_invitations.revoke_operator_invitation(
        authority_session,
        _context(auth_session),
        invitation_id=invitation_id,
        reason=payload.reason,
    )
    entry = operator_invitations.get_operator_invitation(
        authority_session, _context(auth_session), inv.id
    )
    return OperatorInvitationOut(**operator_invitations.invitation_summary(entry))


# --- Platform Operator lifecycle (PLAT-027) ---------------------------------------------


class OperatorStatusMutationIn(BaseModel):
    reason: str = Field(min_length=1, max_length=240)


class OperatorStatusMutationOut(BaseModel):
    user_id: int
    operator_status: str


@router.post("/operators/{user_id}/activate", response_model=OperatorStatusMutationOut)
def activate_platform_operator(
    user_id: int,
    payload: OperatorStatusMutationIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorStatusMutationOut:
    ctx = _context(auth_session)
    operator = platform_admin.set_operator_status(
        authority_session,
        user_id=user_id,
        status=ACTIVE,
        reason=payload.reason,
        context=ctx,
        require_transition=True,
    )
    return OperatorStatusMutationOut(user_id=operator.user_id, operator_status=operator.status)


@router.post("/operators/{user_id}/suspend", response_model=OperatorStatusMutationOut)
def suspend_platform_operator(
    user_id: int,
    payload: OperatorStatusMutationIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorStatusMutationOut:
    ctx = _context(auth_session)
    operator = platform_admin.set_operator_status(
        authority_session,
        user_id=user_id,
        status=INACTIVE,
        reason=payload.reason,
        context=ctx,
        require_transition=True,
    )
    return OperatorStatusMutationOut(user_id=operator.user_id, operator_status=operator.status)


# --- Platform role and permission administration (PLAT-028) -------------------------------


class PlatformRoleCatalogueEntryOut(BaseModel):
    role_code: str
    label: str
    description: str


class PlatformRoleCatalogueOut(BaseModel):
    items: list[PlatformRoleCatalogueEntryOut]


class OperatorRoleAssignmentOut(BaseModel):
    id: int
    role_code: str
    status: str
    created_at: datetime
    updated_at: datetime


class OperatorRolesOut(BaseModel):
    user_id: int
    active_roles: list[str]
    assignments: list[OperatorRoleAssignmentOut]


class OperatorRoleMutationIn(BaseModel):
    role_code: str = Field(min_length=1, max_length=30)
    reason: str = Field(min_length=1, max_length=240)


@router.get("/roles", response_model=PlatformRoleCatalogueOut)
def list_platform_roles(
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PlatformRoleCatalogueOut:
    require_platform_role(session, _context(auth_session), OWNER)
    return PlatformRoleCatalogueOut(
        items=[PlatformRoleCatalogueEntryOut(**entry) for entry in platform_admin.PLATFORM_ROLE_CATALOGUE]
    )


def _operator_roles_out(session: Session, user_id: int) -> OperatorRolesOut:
    operator, assignments = platform_admin.list_operator_roles(session, user_id=user_id)
    active_roles = sorted(a.role_code for a in assignments if a.status == ACTIVE)
    return OperatorRolesOut(
        user_id=operator.user_id,
        active_roles=active_roles,
        assignments=[
            OperatorRoleAssignmentOut(
                id=a.id,
                role_code=a.role_code,
                status=a.status,
                created_at=a.created_at,
                updated_at=a.updated_at,
            )
            for a in assignments
        ],
    )


@router.get("/operators/{user_id}/roles", response_model=OperatorRolesOut)
def read_platform_operator_roles(
    user_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OperatorRolesOut:
    require_platform_role(session, _context(auth_session), OWNER)
    return _operator_roles_out(session, user_id)


@router.post("/operators/{user_id}/roles/grant", response_model=OperatorRolesOut)
def grant_platform_operator_role(
    user_id: int,
    payload: OperatorRoleMutationIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorRolesOut:
    ctx = _context(auth_session)
    platform_admin.grant_operator_role(
        authority_session,
        user_id=user_id,
        role_code=payload.role_code,
        reason=payload.reason,
        context=ctx,
    )
    return _operator_roles_out(authority_session, user_id)


@router.post("/operators/{user_id}/roles/revoke", response_model=OperatorRolesOut)
def revoke_platform_operator_role(
    user_id: int,
    payload: OperatorRoleMutationIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorRolesOut:
    ctx = _context(auth_session)
    platform_admin.revoke_operator_role(
        authority_session,
        user_id=user_id,
        role_code=payload.role_code,
        reason=payload.reason,
        context=ctx,
    )
    return _operator_roles_out(authority_session, user_id)


# --- Platform security events (PLAT-032) -------------------------------------------------


class SecurityEventFeedItemOut(BaseModel):
    event_id: str
    source: str
    raw_id: int
    category: str
    event_type: str
    occurred_at: datetime
    outcome: str
    actor_type: str
    actor_id: int | None
    subject_kind: str | None
    subject_id: int | None
    organization_id: int | None
    reason_code: str | None
    correlation_id: str
    summary: str


class SecurityEventFeedOut(BaseModel):
    items: list[SecurityEventFeedItemOut]
    total: int
    limit: int
    offset: int


@router.get("/security-events", response_model=SecurityEventFeedOut)
def list_platform_security_events_feed(
    category: str | None = Query(default=None, max_length=40),
    event_type: str | None = Query(default=None, max_length=100),
    outcome: str | None = Query(default=None, max_length=20),
    organization_id: int | None = Query(default=None, ge=1),
    occurred_from: date | None = Query(default=None, alias="from"),
    occurred_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=audit_repository.SECURITY_FEED_MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SecurityEventFeedOut:
    start, end = _date_range(occurred_from, occurred_to)
    items, total = audit_repository.search_platform_security_feed(
        session,
        _context(auth_session),
        category=category,
        event_type=event_type,
        outcome=outcome,
        organization_id=organization_id,
        occurred_from=start,
        occurred_before=end,
        limit=limit,
        offset=offset,
    )
    return SecurityEventFeedOut(
        items=[SecurityEventFeedItemOut(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


class SecurityAlertOut(BaseModel):
    alert: str
    user_id: int | None
    count: int
    threshold: int
    window_minutes: int
    first_at: datetime
    last_at: datetime


class SecurityAlertListOut(BaseModel):
    items: list[SecurityAlertOut]


@router.get("/security-alerts", response_model=SecurityAlertListOut)
def list_platform_security_alerts(
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SecurityAlertListOut:
    """AUTH-028: authentication refusal thresholds currently crossed."""
    items = audit_repository.list_authentication_alerts(session, _context(auth_session))
    return SecurityAlertListOut(items=[SecurityAlertOut(**item) for item in items])


class MaintenanceRunOut(BaseModel):
    ran_at: datetime
    outcome: str
    detail: str


class MaintenanceRunListOut(BaseModel):
    items: list[MaintenanceRunOut]


@router.get("/authentication-maintenance", response_model=MaintenanceRunListOut)
def list_authentication_maintenance_runs(
    limit: int = Query(default=20, ge=1, le=100),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> MaintenanceRunListOut:
    """AUTH-029: recent cleanup runs: when, whether they succeeded and rows processed."""
    runs = audit_repository.list_maintenance_runs(session, _context(auth_session), limit=limit)
    return MaintenanceRunListOut(
        items=[
            MaintenanceRunOut(ran_at=r.occurred_at, outcome=r.outcome, detail=r.reason_code)
            for r in runs
        ]
    )


# --- Emergency suspension and review (PLAT-034) ------------------------------------------


class EmergencySuspensionCreateIn(BaseModel):
    organization_id: int = Field(ge=1)
    user_id: int = Field(ge=1)
    incident_reference: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=500)
    confidential: bool = False


class SuspensionReviewCreateIn(BaseModel):
    outcome: str = Field(min_length=1, max_length=20)
    reason: str = Field(min_length=1, max_length=500)


class SuspensionReviewOut(BaseModel):
    id: int
    emergency_suspension_id: int
    reviewer_operator_id: int
    outcome: str
    reason: str
    correlation_id: str
    reviewed_at: datetime


class EmergencySuspensionOut(BaseModel):
    id: int
    organization_id: int
    user_id: int
    incident_reference: str
    reason: str
    confidential: bool
    status: str
    suspended_by_operator_id: int
    created_at: datetime
    review_due_at: datetime | None
    review_state: str
    released_at: datetime | None
    released_by_operator_id: int | None
    review_note: str | None
    release_review_id: int | None


class EmergencySuspensionListOut(BaseModel):
    items: list[EmergencySuspensionOut]
    total: int
    limit: int
    offset: int


class EmergencySuspensionDetailOut(EmergencySuspensionOut):
    reviews: list[SuspensionReviewOut]


class OverdueSuspensionOut(BaseModel):
    suspension_id: int
    organization_id: int
    incident_reference: str
    review_due_at: datetime


class OverdueSuspensionListOut(BaseModel):
    items: list[OverdueSuspensionOut]
    total: int
    limit: int
    offset: int


@router.post(
    "/emergency-suspensions",
    response_model=EmergencySuspensionDetailOut,
    status_code=status.HTTP_201_CREATED,
)
def create_emergency_suspension(
    payload: EmergencySuspensionCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> EmergencySuspensionDetailOut:
    ctx = _context(auth_session)
    suspension = emergency_service.suspend(
        authority_session,
        ctx,
        organization_id=payload.organization_id,
        user_id=payload.user_id,
        incident_reference=payload.incident_reference,
        reason=payload.reason,
        confidential=payload.confidential,
    )
    data, reviews = emergency_service.get_suspension_detail(
        authority_session, ctx, suspension_id=suspension.id
    )
    return EmergencySuspensionDetailOut(
        **data,
        reviews=[
            SuspensionReviewOut(
                id=r.id,
                emergency_suspension_id=r.emergency_suspension_id,
                reviewer_operator_id=r.reviewer_operator_id,
                outcome=r.outcome,
                reason=r.reason,
                correlation_id=r.correlation_id,
                reviewed_at=r.reviewed_at,
            )
            for r in reviews
        ],
    )


@router.get("/emergency-suspensions", response_model=EmergencySuspensionListOut)
def list_emergency_suspensions(
    organization_id: int | None = Query(default=None, ge=1),
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    limit: int = Query(default=50, ge=1, le=emergency_service.EMERGENCY_MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EmergencySuspensionListOut:
    items, total = emergency_service.list_suspensions(
        session,
        _context(auth_session),
        organization_id=organization_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return EmergencySuspensionListOut(
        items=[EmergencySuspensionOut(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/emergency-suspensions/overdue", response_model=OverdueSuspensionListOut)
def list_overdue_emergency_suspensions(
    limit: int = Query(default=50, ge=1, le=emergency_service.EMERGENCY_MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OverdueSuspensionListOut:
    items, total = emergency_service.list_overdue(
        session, _context(auth_session), limit=limit, offset=offset
    )
    return OverdueSuspensionListOut(
        items=[
            OverdueSuspensionOut(
                suspension_id=o.suspension_id,
                organization_id=o.organization_id,
                incident_reference=o.incident_reference,
                review_due_at=o.review_due_at,
            )
            for o in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/emergency-suspensions/{suspension_id}", response_model=EmergencySuspensionDetailOut)
def read_emergency_suspension(
    suspension_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EmergencySuspensionDetailOut:
    data, reviews = emergency_service.get_suspension_detail(
        session, _context(auth_session), suspension_id=suspension_id
    )
    return EmergencySuspensionDetailOut(
        **data,
        reviews=[
            SuspensionReviewOut(
                id=r.id,
                emergency_suspension_id=r.emergency_suspension_id,
                reviewer_operator_id=r.reviewer_operator_id,
                outcome=r.outcome,
                reason=r.reason,
                correlation_id=r.correlation_id,
                reviewed_at=r.reviewed_at,
            )
            for r in reviews
        ],
    )


@router.post(
    "/emergency-suspensions/{suspension_id}/reviews",
    response_model=SuspensionReviewOut,
    status_code=status.HTTP_201_CREATED,
)
def review_emergency_suspension(
    suspension_id: int,
    payload: SuspensionReviewCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> SuspensionReviewOut:
    if payload.outcome == emergency_service.RELEASE:
        require_recent_authentication(
            authority_session, auth_session, "Confirm your identity again before lifting a suspension."
        )
    decision = emergency_service.review(
        authority_session,
        _context(auth_session),
        suspension_id=suspension_id,
        outcome=payload.outcome,
        reason=payload.reason,
    )
    return SuspensionReviewOut(
        id=decision.id,
        emergency_suspension_id=decision.emergency_suspension_id,
        reviewer_operator_id=decision.reviewer_operator_id,
        outcome=decision.outcome,
        reason=decision.reason,
        correlation_id=decision.correlation_id,
        reviewed_at=decision.reviewed_at,
    )


# --- Privileged operator recovery & sole-admin recovery cases (PLAT-030) -----------------


class OperatorRecoveryStatusOut(BaseModel):
    user_id: int
    operator_status: str
    account_status: str
    has_verified_email: bool
    has_verified_mobile: bool
    has_password_credential: bool
    active_roles: list[str]
    active_session_count: int
    self_service_recovery_eligible: bool
    authority_verified: bool


class OperatorRecoveryResetIn(BaseModel):
    reason: str = Field(min_length=1, max_length=240)


class OperatorRecoveryResetOut(BaseModel):
    user_id: int
    revoked_sessions: int
    self_service_recovery_eligible: bool


class RecoveryCaseCreateIn(BaseModel):
    organization_id: int = Field(ge=1)
    suspension_id: int = Field(ge=1)
    case_reference: str = Field(min_length=1, max_length=80)
    justification: str = Field(min_length=1, max_length=500)
    outcome: str = Field(default="RESTORE_ADMINISTRATOR", max_length=40)


class RecoveryCaseDecisionIn(BaseModel):
    decision: str = Field(min_length=1, max_length=20)
    reason: str = Field(min_length=1, max_length=500)


class RecoveryCaseOut(BaseModel):
    id: int
    organization_id: int
    emergency_suspension_id: int
    membership_id: int
    case_reference: str
    justification: str
    outcome: str
    status: str
    identity_status: str
    requested_by_operator_id: int
    decided_by_operator_id: int | None
    decided_at: datetime | None
    decision_reason: str | None
    executed_by_operator_id: int | None = None
    executed_at: datetime | None = None
    execution_expires_at: datetime | None = None
    replacement_invitation_id: int | None = None
    created_at: datetime


class RecoveryCaseListOut(BaseModel):
    items: list[RecoveryCaseOut]
    total: int
    limit: int
    offset: int


def _recovery_case_out(c) -> RecoveryCaseOut:
    return RecoveryCaseOut(
        id=c.id,
        organization_id=c.organization_id,
        emergency_suspension_id=c.emergency_suspension_id,
        membership_id=c.membership_id,
        case_reference=c.case_reference,
        justification=c.justification,
        outcome=c.outcome,
        status=c.status,
        identity_status=c.identity_status,
        requested_by_operator_id=c.requested_by_operator_id,
        decided_by_operator_id=c.decided_by_operator_id,
        decided_at=c.decided_at,
        decision_reason=c.decision_reason,
        executed_by_operator_id=c.executed_by_operator_id,
        executed_at=c.executed_at,
        execution_expires_at=c.execution_expires_at,
        replacement_invitation_id=c.replacement_invitation_id,
        created_at=c.created_at,
    )


@router.get("/operators/{user_id}/recovery-status", response_model=OperatorRecoveryStatusOut)
def read_operator_recovery_status(
    user_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> OperatorRecoveryStatusOut:
    return OperatorRecoveryStatusOut(
        **platform_admin.get_operator_recovery_status(
            session, user_id=user_id, context=_context(auth_session)
        )
    )


@router.post("/operators/{user_id}/recovery-reset", response_model=OperatorRecoveryResetOut)
def reset_operator_recovery_sessions(
    user_id: int,
    payload: OperatorRecoveryResetIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> OperatorRecoveryResetOut:
    require_recent_authentication(
        authority_session,
        auth_session,
        "Confirm your identity again before ending another account's sessions.",
    )
    return OperatorRecoveryResetOut(
        **platform_admin.initiate_operator_recovery_reset(
            authority_session,
            user_id=user_id,
            reason=payload.reason,
            context=_context(auth_session),
        )
    )


@router.get("/recovery-cases", response_model=RecoveryCaseListOut)
def list_platform_recovery_cases(
    organization_id: int | None = Query(default=None, ge=1),
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    limit: int = Query(default=50, ge=1, le=recovery_service.RECOVERY_MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RecoveryCaseListOut:
    items, total = recovery_service.list_recovery_cases(
        session,
        _context(auth_session),
        organization_id=organization_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return RecoveryCaseListOut(
        items=[_recovery_case_out(c) for c in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/recovery-cases/{case_id}", response_model=RecoveryCaseOut)
def read_platform_recovery_case(
    case_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RecoveryCaseOut:
    return _recovery_case_out(
        recovery_service.get_recovery_case(session, _context(auth_session), case_id=case_id)
    )


@router.post(
    "/recovery-cases",
    response_model=RecoveryCaseOut,
    status_code=status.HTTP_201_CREATED,
)
def create_platform_recovery_case(
    payload: RecoveryCaseCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RecoveryCaseOut:
    require_recent_authentication(
        authority_session, auth_session, "Confirm your identity again before requesting a recovery."
    )
    case = recovery_service.request_recovery(
        authority_session,
        _context(auth_session),
        organization_id=payload.organization_id,
        suspension_id=payload.suspension_id,
        case_reference=payload.case_reference,
        justification=payload.justification,
        outcome=payload.outcome,
    )
    return _recovery_case_out(case)


@router.post("/recovery-cases/{case_id}/decisions", response_model=RecoveryCaseOut)
def decide_platform_recovery_case(
    case_id: int,
    payload: RecoveryCaseDecisionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RecoveryCaseOut:
    require_recent_authentication(
        authority_session, auth_session, "Confirm your identity again before deciding a recovery."
    )
    case = recovery_service.decide_recovery(
        authority_session,
        _context(auth_session),
        case_id=case_id,
        decision=payload.decision,
        reason=payload.reason,
    )
    return _recovery_case_out(case)


class RecoveryCaseExecuteIn(BaseModel):
    identity_evidence_reference: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    replacement_email: str | None = Field(default=None, max_length=254)


@router.post("/recovery-cases/{case_id}/execute", response_model=RecoveryCaseOut)
def execute_platform_recovery_case(
    case_id: int,
    payload: RecoveryCaseExecuteIn,
    request: Request,
    auth_session: AuthSession = Depends(require_authenticated_session),
    authority_session: Session = Depends(get_authority_session),
) -> RecoveryCaseOut:
    require_recent_authentication(
        authority_session, auth_session, "Confirm your identity again before executing a recovery."
    )
    case = recovery_service.execute_recovery(
        authority_session,
        _context(auth_session),
        case_id=case_id,
        identity_evidence_reference=payload.identity_evidence_reference,
        reason=payload.reason,
        replacement_email=payload.replacement_email,
        email_adapter=_email_adapter(request),
    )
    return _recovery_case_out(case)


# --- Platform requests and approvals overview (PLAT-035) --------------------------------


class ApprovalOverviewItemOut(BaseModel):
    id: int
    organization_id: int
    organization_name: str
    scope_type: str
    school_id: int | None
    category: str
    requested_action: str
    status: str
    submitted_at: datetime
    expires_at: datetime | None
    completed_at: datetime | None
    pending_seconds: int | None
    correlation_id: str


class ApprovalOverviewListOut(BaseModel):
    items: list[ApprovalOverviewItemOut]
    total: int
    limit: int
    offset: int
    status_counts: dict[str, int]


@router.get("/approvals", response_model=ApprovalOverviewListOut)
def list_platform_approvals_overview(
    organization_id: int | None = Query(default=None, ge=1),
    category: str | None = Query(default=None, max_length=64),
    status_filter: str | None = Query(default=None, alias="status", max_length=20),
    submitted_from: date | None = Query(default=None, alias="from"),
    submitted_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=registry.MAX_PAGE),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalOverviewListOut:
    start, end = _date_range(submitted_from, submitted_to)
    page = registry.list_approval_requests_overview(
        session,
        _context(auth_session),
        organization_id=organization_id,
        category=category,
        status=status_filter,
        submitted_from=start,
        submitted_before=end,
        limit=limit,
        offset=offset,
    )
    return ApprovalOverviewListOut(
        items=[
            ApprovalOverviewItemOut(
                id=i.id,
                organization_id=i.organization_id,
                organization_name=i.organization_name,
                scope_type=i.scope_type,
                school_id=i.school_id,
                category=i.category,
                requested_action=i.requested_action,
                status=i.status,
                submitted_at=i.submitted_at,
                expires_at=i.expires_at,
                completed_at=i.completed_at,
                pending_seconds=i.pending_seconds,
                correlation_id=i.correlation_id,
            )
            for i in page.items
        ],
        total=page.total,
        limit=limit,
        offset=offset,
        status_counts=page.status_counts,
    )
