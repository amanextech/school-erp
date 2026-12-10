"""Changes to the organizational hierarchy.

Each function is one transaction and commits it, so it must be given a session
with no transaction already open. Nothing here deletes a row.

Every change checks the actor's permissions inside its own transaction. Creating or
suspending an organization is platform work and needs Platform Owner authority,
which gives no access to anything inside a tenant.

Every change is audited in the same transaction, and refusals are recorded. Creating
and suspending organizations needs the authority database identity.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any, TypeVar
from zoneinfo import available_timezones

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import changes_between, platform_event, security_change, tenant_event
from app.audit.models import PlatformAuditEvent
from app.authz.access import Access, lock_organization, resolve
from app.authz.context import AuthContext, PlatformContext, ScopeType, SupportContext
from app.authz.service import create_system_role
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound, ServiceError
from app.organizations.models import (
    ACTIVE,
    CANCELLED,
    INACTIVE,
    LIFECYCLE_STATUSES,
    ONBOARDING_COMPLETE,
    ONBOARDING_PENDING,
    ORGANIZATION_TYPES,
    STANDALONE_SCHOOL_ORGANIZATION,
    TRUST_ORGANIZATION,
    Campus,
    Organization,
    School,
    SchoolCampusAssignment,
)
from app.platform.service import require_platform_owner
from app.validation import code_value, date_value, email_value, text_value

_UNCHANGED: Any = object()
_Model = TypeVar("_Model", School, Campus, SchoolCampusAssignment)


def _tenant(context: object) -> AuthContext | SupportContext:
    """Refuse anything else before the request is looked at."""
    if type(context) not in (AuthContext, SupportContext):
        raise AccessDenied("A tenant authorization context is required.")
    return context


@contextmanager
def _tenant_change(
    session: Session, context: object, *, exclusive: bool = False
) -> Iterator[tuple[Organization | None, "_Gate"]]:
    """One transaction under the organization's lock.

    The gate is called after any further row locks, so that the permissions it reads
    (the first ordinary read) are current.
    """
    organization_id = _tenant(context).organization_id
    with service_transaction(session):
        organization = lock_organization(session, organization_id, exclusive=exclusive)
        yield organization, _Gate(session, context, organization)


class _Gate:
    def __init__(self, session: Session, context: object, organization: Organization | None):
        self._session, self._context, self._organization = session, context, organization

    def __call__(self) -> Access:
        access = resolve(self._session, self._context)
        if self._organization is None:
            raise AccessDenied("Not permitted.")
        return access


def _timezone(value: object) -> str:
    name = text_value(value, "timezone", 64)
    if name not in available_timezones():
        raise InvalidInput("timezone is not a known IANA time zone.")
    return name


def _campus_code(value: object) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return code_value(value, "campus_code", 40)


def _address(value: object) -> dict[str, Any] | None:
    if value is not None and not isinstance(value, dict):
        raise InvalidInput("address must be an object.")
    return value


def _contact(name: str, value: object) -> str | None:
    """A school's public contact detail; ``None`` or blank clears it."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if name == "contact_email":
        return email_value(value)
    if name == "contact_phone":
        value = text_value(value, name, 32)
        if not re.fullmatch(r"\+?[0-9 ()./-]{5,31}", value):
            raise InvalidInput("contact_phone is not a telephone number.")
        return value
    return text_value(value, name, 500)


def _status(value: object) -> str:
    if value not in LIFECYCLE_STATUSES:
        raise InvalidInput("status must be ACTIVE or INACTIVE.")
    return value


def _check_version(record: Any, expected: int) -> None:
    if record.row_version != expected:
        raise ConcurrentUpdate("The record was changed by someone else.")


def _find(
    session: Session,
    model: type[_Model],
    organization_id: int,
    record_id: int,
    *,
    lock: str | None = None,
) -> _Model | None:
    """One record of this tenant, freshly read, optionally locked."""
    query = select(model).where(model.organization_id == organization_id, model.id == record_id)
    if lock:
        query = query.with_for_update(read=lock == "share")
    return session.scalar(query.execution_options(populate_existing=True))


def _found(record: _Model | None, model: type[_Model]) -> _Model:
    if record is None:
        raise NotFound(f"{model.__name__} not found.")
    return record


def _require_active(organization: Organization) -> None:
    if organization.status != ACTIVE:
        raise Conflict("The organization is not active.")


# --- Organization ---


@authority_operation
@guarded("platform.organization.create", errors=(AccessDenied, InvalidInput, Conflict))
def create_organization(
    session: Session,
    platform: PlatformContext,
    *,
    legal_name: str,
    display_name: str,
    timezone: str,
    organization_type: str = TRUST_ORGANIZATION,
    idempotency_key: str | None = None,
) -> Organization:
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    if organization_type not in ORGANIZATION_TYPES:
        raise InvalidInput(f"organization_type must be one of {sorted(ORGANIZATION_TYPES)}.")
    if organization_type != TRUST_ORGANIZATION:
        # A standalone school is only complete with its school: use onboarding.
        raise InvalidInput(
            "Standalone schools are created through standalone-school onboarding, "
            "not organization registration."
        )
    clean_legal = text_value(legal_name, "legal_name", 240)
    clean_display = text_value(display_name, "display_name", 160)
    clean_tz = _timezone(timezone)
    if idempotency_key is not None:
        clean_key = text_value(idempotency_key, "idempotency_key", 120)
        corr_id = str(
            uuid.uuid5(uuid.NAMESPACE_OID, f"org.create:{platform.actor_user_id}:{clean_key}")
        )
        platform = PlatformContext(actor_user_id=platform.actor_user_id, correlation_id=corr_id)

    record = Organization(
        organization_type=organization_type,
        legal_name=clean_legal,
        display_name=clean_display,
        timezone=clean_tz,
    )
    with service_transaction(session):
        require_platform_owner(session, platform)
        if idempotency_key is not None:
            prior = session.scalar(
                select(PlatformAuditEvent).where(
                    PlatformAuditEvent.action_code == "organization.created",
                    PlatformAuditEvent.correlation_id == platform.correlation_id,
                    PlatformAuditEvent.actor_id == platform.actor_user_id,
                )
            )
            if prior is not None:
                existing = session.get(Organization, prior.subject_id)
                if existing is not None:
                    if (
                        existing.organization_type != organization_type
                        or existing.legal_name != clean_legal
                        or existing.display_name != clean_display
                        or existing.timezone != clean_tz
                    ):
                        raise Conflict(
                            "Idempotency-Key was already used with different registration details."
                        )
                    return existing
        session.add(record)
        session.flush()
        create_system_role(session, record.id)
        details = {
            "organization_type": record.organization_type,
            "legal_name": record.legal_name,
            "display_name": record.display_name,
            "timezone": record.timezone,
        }
        tenant_event(
            session,
            platform,
            "organization.created",
            record,
            organization_id=record.id,
            changes=details,
        )
        platform_event(
            session, platform, "organization.created", record, organization_id=record.id
        )
    return record


@guarded("platform.organization.onboard", errors=(AccessDenied, InvalidInput, Conflict))
def authorize_standalone_onboarding(session: Session, platform: PlatformContext) -> None:
    """Platform Owner authority, checked before anything about the request is examined."""
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    with service_transaction(session):
        require_platform_owner(session, platform)


@authority_operation
@guarded("platform.organization.onboard", errors=(AccessDenied, InvalidInput, Conflict))
def begin_standalone_onboarding(
    session: Session,
    platform: PlatformContext,
    *,
    onboarding_key: str,
    legal_name: str,
    display_name: str,
    timezone: str,
    school_code: str,
) -> Organization:
    """Step 1 of standalone-school onboarding: the organization, born INACTIVE/PENDING.

    Single-flight by ``onboarding_key`` (unique in the database): the same key returns the
    same organization, however often and however concurrently it is sent. The organization
    cannot be used until ``complete_standalone_onboarding`` has seen its school.
    """
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    with service_transaction(session):
        require_platform_owner(session, platform)
        prior = session.scalar(
            select(Organization).where(Organization.onboarding_key == onboarding_key)
        )
        if prior is not None:
            if (
                prior.legal_name != legal_name
                or prior.display_name != display_name
                or prior.timezone != timezone
            ):
                raise Conflict("Idempotency-Key was already used with different onboarding details.")
            return prior
        same_name = list(
            session.scalars(
                select(Organization).where(
                    Organization.organization_type == STANDALONE_SCHOOL_ORGANIZATION,
                    Organization.legal_name == legal_name,
                )
            )
        )
        for other in same_name:
            if other.onboarding_key == onboarding_key:
                # Our own request, committed by a concurrent identical one between the
                # lookup above and this read (the transaction may not be a snapshot).
                return other
            if other.onboarding_status == ONBOARDING_PENDING:
                if other.display_name == display_name and other.timezone == timezone:
                    # The same onboarding, started under another key and never finished
                    # (for instance the key was lost): resume it instead of duplicating.
                    return other
                continue
            coded = session.scalar(
                select(School.id).where(
                    School.organization_id == other.id, School.school_code == school_code
                )
            )
            if coded is not None:
                raise Conflict(
                    "This standalone school is already onboarded; do not repeat it under "
                    "a new Idempotency-Key."
                )
        record = Organization(
            organization_type=STANDALONE_SCHOOL_ORGANIZATION,
            status=INACTIVE,
            onboarding_status=ONBOARDING_PENDING,
            onboarding_key=onboarding_key,
            legal_name=legal_name,
            display_name=display_name,
            timezone=timezone,
        )
        session.add(record)
        session.flush()
        create_system_role(session, record.id)
        details = {
            "organization_type": record.organization_type,
            "onboarding_status": record.onboarding_status,
            "legal_name": record.legal_name,
            "display_name": record.display_name,
            "timezone": record.timezone,
        }
        tenant_event(
            session, platform, "organization.onboarding_started", record,
            organization_id=record.id, changes=details,
        )
        platform_event(
            session, platform, "organization.onboarding_started", record,
            organization_id=record.id, changes=details,
        )
    return record


@guarded("platform.organization.onboard", errors=(AccessDenied, InvalidInput, Conflict))
def create_standalone_initial_school(
    session: Session,
    platform: PlatformContext,
    *,
    organization_id: int,
    school_code: str,
    legal_name: str,
    display_name: str,
    contact_email: str | None = None,
    contact_phone: str | None = None,
    contact_address: str | None = None,
) -> School:
    """Step 2: create (or return) the one School of a STANDALONE_SCHOOL organization.

    The organization is still INACTIVE/PENDING here, so no tenant operation can reach it.
    The database refuses a second school for it (``uq_school_standalone_single``).
    """
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    clean_code = code_value(school_code, "school_code", 40)
    clean_legal = text_value(legal_name, "legal_name", 200)
    clean_display = text_value(display_name, "display_name", 200)
    clean_email = _contact("contact_email", contact_email)
    clean_phone = _contact("contact_phone", contact_phone)
    clean_address = _contact("contact_address", contact_address)

    with service_transaction(session):
        # The lock comes before any ordinary read, so a request that waited for an
        # identical one sees its school (the transaction's snapshot starts after the wait).
        org = lock_organization(session, organization_id, exclusive=True)
        require_platform_owner(session, platform)
        if org is None:
            raise NotFound("Organization not found.")
        if org.organization_type != STANDALONE_SCHOOL_ORGANIZATION:
            raise Conflict("Organization is not classified as STANDALONE_SCHOOL.")
        existing = session.scalar(
            select(School)
            .where(School.organization_id == org.id)
            .order_by(School.id.asc())
            .limit(1)
        )
        if existing is not None:
            if existing.school_code != clean_code:
                raise Conflict("This organization already has its school, with a different code.")
            return existing
        school = School(
            organization_id=org.id,
            organization_type=org.organization_type,
            school_code=clean_code,
            legal_name=clean_legal,
            display_name=clean_display,
            contact_email=clean_email,
            contact_phone=clean_phone,
            contact_address=clean_address,
        )
        session.add(school)
        session.flush()
        tenant_event(
            session,
            platform,
            "school.standalone_initialized",
            school,
            organization_id=org.id,
            changes={"school_code": clean_code, "legal_name": clean_legal},
        )
        return school


@authority_operation
@guarded("platform.organization.onboard", errors=(AccessDenied, InvalidInput, Conflict))
def complete_standalone_onboarding(
    session: Session, platform: PlatformContext, organization_id: int
) -> Organization:
    """Step 3: only an organization that owns its school becomes ACTIVE/COMPLETE."""
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    with service_transaction(session):
        record = lock_organization(session, organization_id, exclusive=True)
        require_platform_owner(session, platform)
        if record is None:
            raise NotFound("Organization not found.")
        if record.organization_type != STANDALONE_SCHOOL_ORGANIZATION:
            raise Conflict("Organization is not classified as STANDALONE_SCHOOL.")
        if record.onboarding_status == ONBOARDING_COMPLETE:
            return record
        schools = session.scalar(
            select(func.count(School.id)).where(School.organization_id == record.id)
        )
        if schools != 1:
            raise Conflict("The initial school has not been created yet.")
        record.status = ACTIVE
        record.onboarding_status = ONBOARDING_COMPLETE
        changes = {"status": ACTIVE, "onboarding_status": ONBOARDING_COMPLETE}
        tenant_event(
            session, platform, "organization.onboarding_completed", record,
            organization_id=record.id, changes=changes,
        )
        platform_event(
            session, platform, "organization.onboarding_completed", record,
            organization_id=record.id, changes=changes,
        )
        security_change(
            session, platform, record.id, "ORGANIZATION_STATUS",
            "organization.onboarding_completed", reason=ACTIVE,
        )
    return record


@authority_operation
@guarded("platform.organization.set_status")
def set_organization_status(
    session: Session,
    platform: PlatformContext,
    organization_id: int,
    status: str,
) -> Organization:
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    status = _status(status)
    with service_transaction(session):
        record = lock_organization(session, organization_id, exclusive=True)
        require_platform_owner(session, platform)
        if record is None:
            raise NotFound("Organization not found.")
        if status == ACTIVE and record.onboarding_status != ONBOARDING_COMPLETE:
            raise Conflict("The organization has not finished onboarding.")
        changes = changes_between(record, {"status": status})
        if changes:
            record.status = status
            tenant_event(
                session,
                platform,
                "organization.status_changed",
                record,
                organization_id=record.id,
                changes=changes,
            )
            platform_event(
                session,
                platform,
                "organization.status_changed",
                record,
                organization_id=record.id,
                changes=changes,
            )
            security_change(
                session,
                platform,
                record.id,
                "ORGANIZATION_STATUS",
                "organization.set_status",
                reason=status,
            )
    return record


def _transition_organization_status(
    session: Session,
    platform: PlatformContext,
    organization_id: int,
    *,
    target_status: str,
    expected_row_version: int,
    reason: str,
    action_code: str,
    security_action: str,
    already_message: str,
) -> Organization:
    """Transition an organization between ACTIVE and INACTIVE with optimistic concurrency and audit."""
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    if not isinstance(expected_row_version, int) or isinstance(expected_row_version, bool) or expected_row_version < 1:
        raise InvalidInput("expected_row_version must be a positive integer.")
    clean_reason = text_value(reason, "reason", 500)
    with service_transaction(session):
        record = lock_organization(session, organization_id, exclusive=True)
        require_platform_owner(session, platform)
        if record is None:
            raise NotFound("Organization not found.")
        _check_version(record, expected_row_version)
        if target_status == ACTIVE and record.onboarding_status != ONBOARDING_COMPLETE:
            raise Conflict("The organization has not finished onboarding.")
        if record.status == target_status:
            raise Conflict(already_message)
        changes = {**changes_between(record, {"status": target_status}), "reason": clean_reason}
        record.status = target_status
        tenant_event(
            session,
            platform,
            action_code,
            record,
            organization_id=record.id,
            changes=changes,
        )
        platform_event(
            session,
            platform,
            action_code,
            record,
            organization_id=record.id,
            changes=changes,
        )
        security_change(
            session,
            platform,
            record.id,
            "ORGANIZATION_STATUS",
            security_action,
            reason=target_status,
        )
    return record


@authority_operation
@guarded("platform.organization.deactivate", errors=(ServiceError,))
def deactivate_organization(
    session: Session,
    platform: PlatformContext,
    organization_id: int,
    *,
    expected_row_version: int,
    reason: str,
) -> Organization:
    """Deactivate an active Trust without deleting or altering tenant records."""
    return _transition_organization_status(
        session,
        platform,
        organization_id,
        target_status=INACTIVE,
        expected_row_version=expected_row_version,
        reason=reason,
        action_code="organization.deactivated",
        security_action="organization.deactivate",
        already_message="Organization is already inactive.",
    )


@authority_operation
@guarded("platform.organization.activate", errors=(ServiceError,))
def activate_organization(
    session: Session,
    platform: PlatformContext,
    organization_id: int,
    *,
    expected_row_version: int,
    reason: str,
) -> Organization:
    """Reactivate an inactive Trust without restoring revoked or expired access."""
    return _transition_organization_status(
        session,
        platform,
        organization_id,
        target_status=ACTIVE,
        expected_row_version=expected_row_version,
        reason=reason,
        action_code="organization.activated",
        security_action="organization.activate",
        already_message="Organization is already active.",
    )


@guarded("organization.update")
def update_organization(
    session: Session,
    context: AuthContext,
    *,
    expected_row_version: int,
    legal_name: str = _UNCHANGED,
    display_name: str = _UNCHANGED,
    timezone: str = _UNCHANGED,
    contact_email: str | None = _UNCHANGED,
    contact_phone: str | None = _UNCHANGED,
    contact_address: str | None = _UNCHANGED,
) -> Organization:
    _tenant(context)
    changes: dict[str, Any] = {}
    if legal_name is not _UNCHANGED:
        changes["legal_name"] = text_value(legal_name, "legal_name", 240)
    if display_name is not _UNCHANGED:
        changes["display_name"] = text_value(display_name, "display_name", 160)
    if timezone is not _UNCHANGED:
        changes["timezone"] = _timezone(timezone)
    if contact_email is not _UNCHANGED:
        changes["contact_email"] = _contact("contact_email", contact_email)
    if contact_phone is not _UNCHANGED:
        changes["contact_phone"] = _contact("contact_phone", contact_phone)
    if contact_address is not _UNCHANGED:
        changes["contact_address"] = _contact("contact_address", contact_address)
    with _tenant_change(session, context, exclusive=True) as (record, gate):
        gate().require("organization.manage")
        _require_active(record)
        _check_version(record, expected_row_version)
        changed = changes_between(record, changes)
        for name, value in changes.items():
            setattr(record, name, value)
        if changed:
            tenant_event(session, context, "organization.updated", record, changes=changed)
    return record


def update_organization_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    expected_row_version: int,
    legal_name: str = _UNCHANGED,
    display_name: str = _UNCHANGED,
    timezone: str = _UNCHANGED,
    contact_email: str | None = _UNCHANGED,
    contact_phone: str | None = _UNCHANGED,
    contact_address: str | None = _UNCHANGED,
    correlation_id: str | None = None,
) -> Organization:
    """Authorize a tenant user and apply a partial profile/contact update."""
    from app.audit.denials import record_refusal
    from app.authz.models import OrganizationMembership
    from app.platform.models import PlatformOperator

    with session.begin():
        is_operator = (
            session.scalar(select(PlatformOperator.id).where(PlatformOperator.user_id == user_id))
            is not None
        )
        org_row = session.execute(
            select(OrganizationMembership.id, Organization.status)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.membership_status == ACTIVE,
            )
            .limit(1)
        ).one_or_none()

    if is_operator:
        record_refusal(session, None, "organization.update", "PLATFORM_FORBIDDEN")
        raise AccessDenied("Platform operators cannot edit customer Trust profiles.")

    ctx_kwargs: dict[str, Any] = {
        "actor_user_id": user_id,
        "organization_id": organization_id,
        "scope": ScopeType.TENANT,
    }
    if correlation_id:
        ctx_kwargs["correlation_id"] = correlation_id
    ctx = AuthContext(**ctx_kwargs)
    if org_row is None:
        record_refusal(session, ctx, "organization.update", "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if org_row[1] != ACTIVE:
        record_refusal(session, ctx, "organization.update", "ORGANIZATION_INACTIVE")
        raise AccessDenied("Organization is not active.")

    return update_organization(
        session,
        ctx,
        expected_row_version=expected_row_version,
        legal_name=legal_name,
        display_name=display_name,
        timezone=timezone,
        contact_email=contact_email,
        contact_phone=contact_phone,
        contact_address=contact_address,
    )


# --- School and campus ---


@guarded("school.create")
def create_school(
    session: Session,
    context: AuthContext,
    *,
    school_code: str,
    legal_name: str,
    display_name: str,
) -> School:
    _tenant(context)
    values = {
        "school_code": code_value(school_code, "school_code", 40),
        "legal_name": text_value(legal_name, "legal_name", 200),
        "display_name": text_value(display_name, "display_name", 200),
    }
    with _tenant_change(session, context, exclusive=True) as (organization, gate):
        gate().require("school.create")
        _require_active(organization)
        if organization.organization_type == STANDALONE_SCHOOL_ORGANIZATION:
            has_school = (
                session.scalar(
                    select(School.id)
                    .where(School.organization_id == organization.id)
                    .limit(1)
                )
                is not None
            )
            if has_school:
                raise Conflict("A standalone school organization can have only one school.")
        record = School(
            organization_id=organization.id,
            organization_type=organization.organization_type,
            **values,
        )
        session.add(record)
        tenant_event(session, context, "school.created", record, changes=values)
    return record


@guarded("school.update")
def update_school(
    session: Session,
    context: AuthContext,
    school_id: int,
    *,
    expected_row_version: int,
    school_code: str = _UNCHANGED,
    legal_name: str = _UNCHANGED,
    display_name: str = _UNCHANGED,
    status: str = _UNCHANGED,
    contact_email: str | None = _UNCHANGED,
    contact_phone: str | None = _UNCHANGED,
    contact_address: str | None = _UNCHANGED,
) -> School:
    """Names and contact details need ``school.manage`` for that school; code and
    status are organization-level (``school.administer``)."""
    _tenant(context)
    details: dict[str, str | None] = {}
    structure: dict[str, str] = {}
    if legal_name is not _UNCHANGED:
        details["legal_name"] = text_value(legal_name, "legal_name", 200)
    if display_name is not _UNCHANGED:
        details["display_name"] = text_value(display_name, "display_name", 200)
    for name, value in (
        ("contact_email", contact_email),
        ("contact_phone", contact_phone),
        ("contact_address", contact_address),
    ):
        if value is not _UNCHANGED:
            details[name] = _contact(name, value)
    if school_code is not _UNCHANGED:
        structure["school_code"] = code_value(school_code, "school_code", 40)
    if status is not _UNCHANGED:
        structure["status"] = _status(status)
    with _tenant_change(session, context) as (organization, gate):
        access = gate()
        record = _find(session, School, organization.id, school_id)
        # A school the actor cannot see does not exist for them.
        if not (access.allows("school.view", school_id) or access.allows("school.manage", school_id)
                or access.allows("school.administer")):
            record = None
        record = _found(record, School)
        if details or not structure:
            access.require("school.manage", school_id)
        if structure:
            access.require("school.administer")
        _check_version(record, expected_row_version)
        changed = changes_between(record, details | structure)
        for name, value in (details | structure).items():
            setattr(record, name, value)
        if changed:
            tenant_event(session, context, "school.updated", record, changes=changed)
    return record


@guarded("campus.create")
def create_campus(
    session: Session,
    context: AuthContext,
    *,
    name: str,
    campus_code: str | None = None,
    address: dict[str, Any] | None = None,
) -> Campus:
    _tenant(context)
    values = {
        "campus_code": _campus_code(campus_code),
        "name": text_value(name, "name", 180),
        "address_json": _address(address),
    }
    with _tenant_change(session, context) as (organization, gate):
        gate().require("campus.manage")
        _require_active(organization)
        record = Campus(organization_id=organization.id, **values)
        session.add(record)
        tenant_event(
            session,
            context,
            "campus.created",
            record,
            changes={"campus_code": record.campus_code, "name": record.name},
        )
    return record


@guarded("campus.update")
def update_campus(
    session: Session,
    context: AuthContext,
    campus_id: int,
    *,
    expected_row_version: int,
    campus_code: str | None = _UNCHANGED,
    name: str = _UNCHANGED,
    address: dict[str, Any] | None = _UNCHANGED,
    status: str = _UNCHANGED,
) -> Campus:
    _tenant(context)
    changes: dict[str, Any] = {}
    if campus_code is not _UNCHANGED:
        changes["campus_code"] = _campus_code(campus_code)
    if name is not _UNCHANGED:
        changes["name"] = text_value(name, "name", 180)
    if address is not _UNCHANGED:
        changes["address_json"] = _address(address)
    if status is not _UNCHANGED:
        changes["status"] = _status(status)
    with _tenant_change(session, context) as (organization, gate):
        gate().require("campus.manage")
        record = _found(_find(session, Campus, organization.id, campus_id), Campus)
        _check_version(record, expected_row_version)
        changed = changes_between(record, changes)
        for field, value in changes.items():
            setattr(record, field, value)
        if changed:
            tenant_event(session, context, "campus.updated", record, changes=changed)
    return record


# --- School-campus assignment ---
#
# Every change first locks the school row. That serializes changes per school, and
# because the lock precedes the first ordinary read, the overlap query that follows
# sees whatever the previous holder committed.


@guarded("school_campus_assignment.create")
def assign_campus(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    campus_id: int,
    starts_on: date,
    ends_on: date | None = None,
) -> SchoolCampusAssignment:
    _tenant(context)
    starts_on = date_value(starts_on, "starts_on")
    if ends_on is not None and date_value(ends_on, "ends_on") <= starts_on:
        raise InvalidInput("ends_on must be after starts_on.")
    model = SchoolCampusAssignment

    with _tenant_change(session, context) as (organization, gate):
        organization_id = context.organization_id
        school = _find(session, School, organization_id, school_id, lock="update")
        campus = _find(session, Campus, organization_id, campus_id, lock="share")
        gate().require("campus_assignment.manage", school_id)
        school, campus = _found(school, School), _found(campus, Campus)
        _require_active(organization)
        if school.status != ACTIVE or campus.status != ACTIVE:
            raise Conflict("The school and the campus must both be active.")

        # Half-open periods overlap when each starts before the other ends.
        overlap = select(model.id).where(
            model.organization_id == organization_id,
            model.school_id == school_id,
            model.campus_id == campus_id,
            model.status == ACTIVE,
            or_(model.ends_on.is_(None), model.ends_on > starts_on),
        )
        if ends_on is not None:
            overlap = overlap.where(model.starts_on < ends_on)
        if session.scalar(overlap.limit(1)) is not None:
            raise Conflict("This school already uses this campus during that period.")

        record = SchoolCampusAssignment(
            organization_id=organization_id,
            school_id=school_id,
            campus_id=campus_id,
            starts_on=starts_on,
            ends_on=ends_on,
        )
        session.add(record)
        tenant_event(
            session,
            context,
            "school_campus_assignment.created",
            record,
            changes={"campus_id": campus_id, "starts_on": starts_on, "ends_on": ends_on},
        )
    return record


@contextmanager
def _assignment_change(
    session: Session, context: object, school_id: int, assignment_id: int
) -> Iterator[SchoolCampusAssignment]:
    with _tenant_change(session, context) as (_, gate):
        organization_id = context.organization_id
        school = _find(session, School, organization_id, school_id, lock="update")
        gate().require("campus_assignment.manage", school_id)
        _found(school, School)
        record = _found(
            _find(session, SchoolCampusAssignment, organization_id, assignment_id),
            SchoolCampusAssignment,
        )
        if record.school_id != school_id:
            raise NotFound("SchoolCampusAssignment not found.")
        if record.status != ACTIVE:
            raise Conflict("A cancelled assignment cannot change.")
        yield record


@guarded("school_campus_assignment.end")
def end_assignment(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    assignment_id: int,
    ends_on: date,
) -> SchoolCampusAssignment:
    """Set the first day the school no longer uses the campus.

    A period can only be shortened, so ending can never create an overlap.
    """
    _tenant(context)
    ends_on = date_value(ends_on, "ends_on")
    with _assignment_change(session, context, school_id, assignment_id) as record:
        if ends_on <= record.starts_on:
            raise InvalidInput("ends_on must be after starts_on.")
        if record.ends_on is not None and ends_on >= record.ends_on:
            raise Conflict("An end date can only be moved earlier.")
        changed = changes_between(record, {"ends_on": ends_on})
        record.ends_on = ends_on
        tenant_event(
            session, context, "school_campus_assignment.ended", record, changes=changed
        )
    return record


@guarded("school_campus_assignment.cancel")
def cancel_assignment(
    session: Session, context: AuthContext, *, school_id: int, assignment_id: int
) -> SchoolCampusAssignment:
    """Void a row recorded in error. It stays in the history."""
    with _assignment_change(session, context, school_id, assignment_id) as record:
        record.status = CANCELLED
        tenant_event(session, context, "school_campus_assignment.cancelled", record)
    return record
