"""TRUST-016 services: Trust governing bodies, governance members and appointments.

The rows are the shared SCH-028 ``institutional_*`` tables at Trust (``TENANT``) scope. Nothing here creates
an account, grants an application permission or implies signing authority: an appointment is a record only.
Interval convention (as in SCH-028): ``effective_to`` is the last day of tenure, so ``effective_to >=
effective_from`` and two periods overlap when they share any day.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.governance.models import (
    BODY_TYPES,
    InstitutionalAppointment,
    InstitutionalBody,
    InstitutionalPerson,
)
from app.organizations.models import ACTIVE as ORG_ACTIVE, Organization
from app.organizations.timezones import local_date_for_timezone

CESSATION_KINDS = ("RESIGNED", "REMOVED", "TENURE_COMPLETED")
TENURE_STATES = ("CURRENT", "FUTURE", "PAST", "CANCELLED")
# Suggestions only: a designation is free text so institution-specific terminology needs no migration.
SUGGESTED_DESIGNATIONS = (
    "Trustee",
    "Managing Trustee",
    "Chairperson",
    "Secretary",
    "Treasurer",
    "Governing Body Member",
    "Authorized Institutional Representative",
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_EARLIEST = date(1900, 1, 1)
_FUTURE_LIMIT_DAYS = 5 * 366


def _authorize(session: Session, ctx: AuthContext, permission: str) -> None:
    """Trust-level authority only: a School workspace never reaches the governance register."""
    if ctx.scope is ScopeType.SCHOOL:
        raise AccessDenied("A School workspace cannot use the Trust governance register.")
    resolve(session, ctx).require(permission, None)


def _today(session: Session, organization_id: int) -> date:
    org = session.get(Organization, organization_id)
    return local_date_for_timezone(getattr(org, "timezone", None) or "Asia/Kolkata")


def _text(value: str | None, label: str, limit: int, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise InvalidInput(f"{label} is required.")
        return None
    if _CONTROL.search(value.replace("\n", " ").replace("\t", " ")):
        raise InvalidInput(f"{label} contains invalid characters.")
    clean = " ".join(value.split())
    if not clean:
        if required:
            raise InvalidInput(f"{label} is required.")
        return None
    if len(clean) > limit:
        raise InvalidInput(f"{label} is longer than {limit} characters.")
    return clean


def _date_in_range(value: date, label: str, today: date) -> None:
    if value < _EARLIEST:
        raise InvalidInput(f"{label} is implausibly early.")
    if value > today + timedelta(days=_FUTURE_LIMIT_DAYS):
        raise InvalidInput(f"{label} is too far in the future.")


def tenure_state(row: InstitutionalAppointment, today: date) -> str:
    """Date-based position of an appointment relative to ``today`` (cancelled records are never in force)."""
    if row.status == "CANCELLED":
        return "CANCELLED"
    if row.effective_from > today:
        return "FUTURE"
    if row.effective_to is None or row.effective_to >= today:
        return "CURRENT"
    return "PAST"


def _overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    return (a_to is None or a_to >= b_from) and (b_to is None or b_to >= a_from)


# ── Bodies ───────────────────────────────────────────────────────────────────────────────────


def _body(session: Session, organization_id: int, body_id: int, *, lock: bool = False) -> InstitutionalBody:
    stmt = select(InstitutionalBody).where(
        InstitutionalBody.organization_id == organization_id,
        InstitutionalBody.id == body_id,
        InstitutionalBody.scope_type == ScopeType.TENANT.value,
    )
    row = session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise NotFound("Governing body not found.")
    return row


def list_bodies(
    session: Session, ctx: AuthContext, organization_id: int, *, status: str | None = None
) -> list[InstitutionalBody]:
    _authorize(session, ctx, "trust_governance.view")
    stmt = select(InstitutionalBody).where(
        InstitutionalBody.organization_id == organization_id,
        InstitutionalBody.scope_type == ScopeType.TENANT.value,
    )
    if status is not None:
        stmt = stmt.where(InstitutionalBody.status == status.strip().upper())
    return list(session.scalars(stmt.order_by(InstitutionalBody.name, InstitutionalBody.id)).all())


def get_body(session: Session, ctx: AuthContext, organization_id: int, body_id: int) -> InstitutionalBody:
    _authorize(session, ctx, "trust_governance.view")
    return _body(session, organization_id, body_id)


def create_body(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    body_code: str,
    name: str,
    body_type: str,
    description: str | None = None,
    established_on: date | None = None,
) -> InstitutionalBody:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    code = (_text(body_code, "body_code", 40, required=True) or "").upper()
    clean_name = _text(name, "name", 160, required=True)
    clean_type = (body_type or "").strip().upper()
    if clean_type not in BODY_TYPES:
        raise InvalidInput("Invalid body_type.")
    today = _today(session, organization_id)
    if established_on is not None:
        _date_in_range(established_on, "established_on", today)
    duplicate = session.scalar(
        select(InstitutionalBody.id).where(
            InstitutionalBody.organization_id == organization_id,
            InstitutionalBody.scope_key == 0,
            InstitutionalBody.body_code == code,
        )
    )
    if duplicate is not None:
        raise Conflict("body_code already exists in this Trust.")
    row = InstitutionalBody(
        organization_id=organization_id,
        scope_type=ScopeType.TENANT.value,
        school_id=None,
        body_code=code,
        name=clean_name,
        body_type=clean_type,
        description=_text(description, "description", 500),
        established_on=established_on,
        status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "governance_body.created", row, changes={"body_code": code, "body_type": clean_type}
    )
    return row


def update_body(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    body_id: int,
    *,
    expected_row_version: int,
    changes: dict[str, Any],
) -> InstitutionalBody:
    """Operational details only: name, description, body type and establishment date. The code is permanent."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    row = _body(session, organization_id, body_id, lock=True)
    if row.row_version != expected_row_version:
        raise Conflict("The governing body was modified concurrently.")
    if row.status == "RETIRED":
        raise Conflict("A retired governing body is a closed historical record.")
    changed: list[str] = []
    today = _today(session, organization_id)
    if "name" in changes:
        value = _text(changes["name"], "name", 160, required=True)
        if value != row.name:
            row.name = value
            changed.append("name")
    if "description" in changes:
        value = _text(changes["description"], "description", 500)
        if value != row.description:
            row.description = value
            changed.append("description")
    if "body_type" in changes:
        value = (changes["body_type"] or "").strip().upper()
        if value not in BODY_TYPES:
            raise InvalidInput("Invalid body_type.")
        if value != row.body_type:
            row.body_type = value
            changed.append("body_type")
    if "established_on" in changes:
        value = changes["established_on"]
        if value is not None:
            _date_in_range(value, "established_on", today)
            earliest = session.scalar(
                select(InstitutionalAppointment.effective_from)
                .where(
                    InstitutionalAppointment.organization_id == organization_id,
                    InstitutionalAppointment.body_id == row.id,
                    InstitutionalAppointment.status != "CANCELLED",
                )
                .order_by(InstitutionalAppointment.effective_from)
                .limit(1)
            )
            if earliest is not None and earliest < value:
                raise Conflict("An appointment to this body starts before that establishment date.")
        if value != row.established_on:
            row.established_on = value
            changed.append("established_on")
    if not changed:
        raise InvalidInput("Nothing to change.")
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "governance_body.updated", row, changes={"fields": changed})
    return row


def retire_body(
    session: Session, ctx: AuthContext, organization_id: int, body_id: int, *, expected_row_version: int
) -> InstitutionalBody:
    """Retire a body once no current or future appointment is unresolved. Nothing is ended automatically."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    row = _body(session, organization_id, body_id, lock=True)  # serialises with appointment recording
    if row.row_version != expected_row_version:
        raise Conflict("The governing body was modified concurrently.")
    if row.status == "RETIRED":
        raise Conflict("The governing body is already retired.")
    today = _today(session, organization_id)
    unresolved = session.scalar(
        select(InstitutionalAppointment.id)
        .where(
            InstitutionalAppointment.organization_id == organization_id,
            InstitutionalAppointment.body_id == row.id,
            InstitutionalAppointment.status == "ACTIVE",
            or_(InstitutionalAppointment.effective_to.is_(None), InstitutionalAppointment.effective_to >= today),
        )
        .limit(1)
        .with_for_update()  # a locking read: sees an appointment committed while this waited for the body lock
    )
    if unresolved is not None:
        raise Conflict("Resolve the body's current and future appointments before retiring it.")
    row.status = "RETIRED"
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "governance_body.retired", row, changes={"status": "RETIRED"})
    return row


# ── Members ──────────────────────────────────────────────────────────────────────────────────


def _member(session: Session, organization_id: int, person_id: int, *, lock: bool = False) -> InstitutionalPerson:
    stmt = select(InstitutionalPerson).where(
        InstitutionalPerson.organization_id == organization_id,
        InstitutionalPerson.id == person_id,
        InstitutionalPerson.scope_type == ScopeType.TENANT.value,
    )
    row = session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise NotFound("Governance member not found.")
    return row


def list_members(
    session: Session, ctx: AuthContext, organization_id: int, *, status: str | None = None
) -> list[InstitutionalPerson]:
    _authorize(session, ctx, "trust_governance.view")
    stmt = select(InstitutionalPerson).where(
        InstitutionalPerson.organization_id == organization_id,
        InstitutionalPerson.scope_type == ScopeType.TENANT.value,
    )
    if status is not None:
        stmt = stmt.where(InstitutionalPerson.status == status.strip().upper())
    return list(session.scalars(stmt.order_by(InstitutionalPerson.full_name, InstitutionalPerson.id)).all())


def get_member(session: Session, ctx: AuthContext, organization_id: int, person_id: int) -> InstitutionalPerson:
    _authorize(session, ctx, "trust_governance.view")
    return _member(session, organization_id, person_id)


def _linked_membership(session: Session, organization_id: int, membership_id: int) -> None:
    member = session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.id == membership_id,
        )
    )
    if member is None:
        raise NotFound("Organization membership not found.")
    if member.membership_status != ORG_ACTIVE:
        raise InvalidInput("Inactive organization membership cannot be referenced.")


def create_member(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    full_name: str,
    contact_email: str | None = None,
    contact_phone: str | None = None,
    occupation: str | None = None,
    correspondence_address: str | None = None,
    notes: str | None = None,
    membership_id: int | None = None,
) -> InstitutionalPerson:
    """A reusable member profile. An account is never required; an optional link to one grants nothing."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    if membership_id is not None:
        _linked_membership(session, organization_id, membership_id)
    row = InstitutionalPerson(
        organization_id=organization_id,
        scope_type=ScopeType.TENANT.value,
        school_id=None,
        person_type="INSTITUTIONAL_MEMBER" if membership_id is not None else "EXTERNAL_PERSON",
        membership_id=membership_id,
        full_name=_text(full_name, "full_name", 160, required=True),
        contact_email=_text(contact_email, "contact_email", 254),
        contact_phone=_text(contact_phone, "contact_phone", 32),
        occupation=_text(occupation, "occupation", 120),
        correspondence_address=_text(correspondence_address, "correspondence_address", 300),
        notes=_text(notes, "notes", 300),
        status="ACTIVE",
    )
    session.add(row)
    session.flush()
    # Names and contact details never enter the audit payload.
    tenant_event(session, ctx, "governance_member.created", row, changes={"person_type": row.person_type})
    return row


_MEMBER_FIELDS = {
    "full_name": 160,
    "contact_email": 254,
    "contact_phone": 32,
    "occupation": 120,
    "correspondence_address": 300,
    "notes": 300,
}


def update_member(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    person_id: int,
    *,
    expected_row_version: int,
    changes: dict[str, Any],
) -> InstitutionalPerson:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    row = _member(session, organization_id, person_id, lock=True)
    if row.row_version != expected_row_version:
        raise Conflict("The governance member was modified concurrently.")
    changed: list[str] = []
    for name, limit in _MEMBER_FIELDS.items():
        if name in changes:
            value = _text(changes[name], name, limit, required=name == "full_name")
            if value != getattr(row, name):
                setattr(row, name, value)
                changed.append(name)
    if "status" in changes:
        value = (changes["status"] or "").strip().upper()
        if value not in {"ACTIVE", "INACTIVE"}:
            raise InvalidInput("status must be ACTIVE or INACTIVE.")
        if value != row.status:
            if value == "INACTIVE":
                today = _today(session, organization_id)
                unresolved = session.scalar(
                    select(InstitutionalAppointment.id)
                    .where(
                        InstitutionalAppointment.organization_id == organization_id,
                        InstitutionalAppointment.person_id == row.id,
                        InstitutionalAppointment.status == "ACTIVE",
                        or_(
                            InstitutionalAppointment.effective_to.is_(None),
                            InstitutionalAppointment.effective_to >= today,
                        ),
                    )
                    .limit(1)
                    .with_for_update()
                )
                if unresolved is not None:
                    raise Conflict(
                        "Resolve the member's current and future appointments before deactivating the profile."
                    )
            row.status = value
            changed.append("status")
    if not changed:
        raise InvalidInput("Nothing to change.")
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "governance_member.updated", row, changes={"fields": changed})
    return row


# ── Appointments ─────────────────────────────────────────────────────────────────────────────


def _appointment(
    session: Session, organization_id: int, appointment_id: int, *, lock: bool = False
) -> InstitutionalAppointment:
    stmt = (
        select(InstitutionalAppointment)
        .join(
            InstitutionalBody,
            and_(
                InstitutionalBody.organization_id == InstitutionalAppointment.organization_id,
                InstitutionalBody.id == InstitutionalAppointment.body_id,
            ),
        )
        .where(
            InstitutionalAppointment.organization_id == organization_id,
            InstitutionalAppointment.id == appointment_id,
            InstitutionalBody.scope_type == ScopeType.TENANT.value,
        )
    )
    row = session.scalar(stmt)
    if row is None:
        raise NotFound("Appointment not found.")
    if lock:  # the join above proved Trust scope; re-read the row itself under a lock (no FOR UPDATE OF on MariaDB)
        row = session.scalar(
            select(InstitutionalAppointment)
            .where(
                InstitutionalAppointment.organization_id == organization_id,
                InstitutionalAppointment.id == appointment_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    return row


def _check_no_overlap(
    session: Session,
    organization_id: int,
    *,
    body_id: int,
    person_id: int,
    designation: str,
    effective_from: date,
    effective_to: date | None,
    exclude_id: int | None = None,
) -> None:
    peers = session.scalars(
        select(InstitutionalAppointment)
        .where(
            InstitutionalAppointment.organization_id == organization_id,
            InstitutionalAppointment.body_id == body_id,
            InstitutionalAppointment.person_id == person_id,
            InstitutionalAppointment.status != "CANCELLED",
        )
        .with_for_update()
    ).all()
    wanted = designation.casefold()
    for peer in peers:
        if peer.id == exclude_id or peer.designation.casefold() != wanted:
            continue
        if _overlap(peer.effective_from, peer.effective_to, effective_from, effective_to):
            raise Conflict("The member already holds this designation in this body during that period.")


def _locked_appointment(session: Session, organization_id: int, appointment_id: int) -> InstitutionalAppointment:
    """Lock the owning body first (the order every writer uses), then the appointment."""
    probe = _appointment(session, organization_id, appointment_id)
    _body(session, organization_id, probe.body_id, lock=True)
    return _appointment(session, organization_id, appointment_id, lock=True)


def create_appointment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    body_id: int,
    person_id: int,
    designation: str,
    effective_from: date,
    effective_to: date | None = None,
    appointed_on: date | None = None,
    appointment_reference: str | None = None,
    notes: str | None = None,
    tenure_label: str | None = None,
    is_office_bearer: bool = False,
    is_authorized_representative: bool = False,
    representation_purpose: str | None = None,
) -> InstitutionalAppointment:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    body = _body(session, organization_id, body_id, lock=True)  # serialises concurrent appointments to the body
    if body.status != "ACTIVE":
        raise Conflict("Appointments cannot be recorded against an inactive or retired governing body.")
    person = _member(session, organization_id, person_id, lock=True)
    if person.status != "ACTIVE":
        raise InvalidInput("An inactive member profile cannot be appointed.")
    clean_designation = _text(designation, "designation", 100, required=True) or ""
    today = _today(session, organization_id)
    _date_in_range(effective_from, "effective_from", today)
    if effective_to is not None:
        if effective_to < effective_from:
            raise InvalidInput("effective_to must be on or after effective_from.")
        _date_in_range(effective_to, "effective_to", today)
    if body.established_on is not None and effective_from < body.established_on:
        raise InvalidInput("effective_from is before the governing body's establishment date.")
    decided = appointed_on or effective_from
    if decided > effective_from:
        raise InvalidInput("appointed_on cannot be after effective_from.")
    _date_in_range(decided, "appointed_on", today)
    purpose = _text(representation_purpose, "representation_purpose", 300)
    if is_authorized_representative and purpose is None:
        raise InvalidInput("representation_purpose is required for an authorized institutional representative.")
    if not is_authorized_representative and purpose is not None:
        raise InvalidInput("representation_purpose applies only to an authorized institutional representative.")
    _check_no_overlap(
        session,
        organization_id,
        body_id=body.id,
        person_id=person.id,
        designation=clean_designation,
        effective_from=effective_from,
        effective_to=effective_to,
    )
    row = InstitutionalAppointment(
        organization_id=organization_id,
        body_id=body.id,
        person_id=person.id,
        designation=clean_designation,
        is_office_bearer=bool(is_office_bearer),
        appointed_on=decided,
        effective_from=effective_from,
        effective_to=effective_to,
        planned_effective_to=effective_to,
        tenure_label=_text(tenure_label, "tenure_label", 80),
        appointment_reference=_text(appointment_reference, "appointment_reference", 120),
        notes=_text(notes, "notes", 500),
        is_authorized_representative=bool(is_authorized_representative),
        representation_purpose=purpose,
        status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "governance_appointment.recorded",
        row,
        changes={
            "body_id": body.id,
            "person_id": person.id,
            "designation": clean_designation,
            "effective_from": effective_from.isoformat(),
            "effective_to": effective_to.isoformat() if effective_to else None,
            "representative": bool(is_authorized_representative),
        },
    )
    return row


def update_appointment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    appointment_id: int,
    *,
    expected_row_version: int,
    changes: dict[str, Any],
    change_reason: str | None = None,
) -> InstitutionalAppointment:
    """Administrative details, or a change to the recorded end of an ACTIVE tenure (extension or an earlier
    planned end) with a reason. The designation, start date, body and member are never edited."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    row = _locked_appointment(session, organization_id, appointment_id)
    if row.row_version != expected_row_version:
        raise Conflict("The appointment was modified concurrently.")
    if row.status == "CANCELLED":
        raise Conflict("A cancelled appointment is a closed record.")
    changed: list[str] = []
    for name, limit in (("appointment_reference", 120), ("notes", 500), ("tenure_label", 80)):
        if name in changes:
            value = _text(changes[name], name, limit)
            if value != getattr(row, name):
                setattr(row, name, value)
                changed.append(name)
    if "is_office_bearer" in changes and bool(changes["is_office_bearer"]) != row.is_office_bearer:
        row.is_office_bearer = bool(changes["is_office_bearer"])
        changed.append("is_office_bearer")
    if "representation_purpose" in changes:
        value = _text(changes["representation_purpose"], "representation_purpose", 300)
        if row.is_authorized_representative and value is None:
            raise InvalidInput("representation_purpose is required for an authorized institutional representative.")
        if not row.is_authorized_representative and value is not None:
            raise InvalidInput("representation_purpose applies only to an authorized institutional representative.")
        if value != row.representation_purpose:
            row.representation_purpose = value
            changed.append("representation_purpose")
    end_change: dict[str, Any] | None = None
    if "effective_to" in changes:
        new_end = changes["effective_to"]
        if row.status != "ACTIVE":
            raise Conflict("The end of a completed tenure is a historical fact and is not edited.")
        if _text(change_reason, "change_reason", 300) is None:
            raise InvalidInput("change_reason is required to change the end of a tenure.")
        today = _today(session, organization_id)
        if new_end is not None:
            if new_end < row.effective_from:
                raise InvalidInput("effective_to must be on or after effective_from.")
            _date_in_range(new_end, "effective_to", today)
        if new_end != row.effective_to:
            _check_no_overlap(
                session,
                organization_id,
                body_id=row.body_id,
                person_id=row.person_id,
                designation=row.designation,
                effective_from=row.effective_from,
                effective_to=new_end,
                exclude_id=row.id,
            )
            end_change = {
                "from": row.effective_to.isoformat() if row.effective_to else None,
                "to": new_end.isoformat() if new_end else None,
            }
            row.effective_to = new_end
            changed.append("effective_to")
    if not changed:
        raise InvalidInput("Nothing to change.")
    row.row_version += 1
    session.flush()
    payload: dict[str, Any] = {"fields": changed}
    if end_change is not None:
        payload["effective_to"] = end_change
    tenant_event(session, ctx, "governance_appointment.updated", row, changes=payload)
    return row


def end_appointment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    appointment_id: int,
    *,
    expected_row_version: int,
    cessation_kind: str,
    cessation_date: date,
    reason: str | None = None,
) -> InstitutionalAppointment:
    """Record resignation, removal or completion of tenure. ``cessation_date`` is the last day of tenure."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    row = _locked_appointment(session, organization_id, appointment_id)
    if row.row_version != expected_row_version:
        raise Conflict("The appointment was modified concurrently.")
    if row.status != "ACTIVE":
        raise Conflict("Only an ACTIVE appointment can be ended.")
    kind = (cessation_kind or "").strip().upper()
    if kind not in CESSATION_KINDS:
        raise InvalidInput("cessation_kind must be RESIGNED, REMOVED or TENURE_COMPLETED.")
    today = _today(session, organization_id)
    if cessation_date > today:
        raise InvalidInput("cessation_date cannot be in the future.")
    if cessation_date < row.effective_from:
        raise InvalidInput(
            "cessation_date cannot be before the appointment started. Cancel a future appointment instead."
        )
    if row.effective_to is not None:
        if cessation_date > row.effective_to:
            raise InvalidInput("cessation_date cannot be after the recorded end of the tenure.")
        if kind == "TENURE_COMPLETED" and cessation_date != row.effective_to:
            raise InvalidInput("Completion of tenure must fall on the recorded end of the tenure.")
    clean_reason = _text(reason, "reason", 300, required=kind != "TENURE_COMPLETED")
    row.status = "ENDED"
    row.cessation_kind = kind
    row.effective_to = cessation_date
    row.end_reason = clean_reason or "Tenure completed."
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "governance_appointment.ended",
        row,
        changes={"cessation_kind": kind, "cessation_date": cessation_date.isoformat()},
    )
    return row


def cancel_appointment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    appointment_id: int,
    *,
    expected_row_version: int,
    reason: str,
) -> InstitutionalAppointment:
    """Cancel an appointment that has not yet started. The record is kept."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_governance.manage")
    row = _locked_appointment(session, organization_id, appointment_id)
    if row.row_version != expected_row_version:
        raise Conflict("The appointment was modified concurrently.")
    if row.status != "ACTIVE":
        raise Conflict("Only an ACTIVE appointment can be cancelled.")
    if row.effective_from <= _today(session, organization_id):
        raise Conflict("Only a future appointment can be cancelled; end a started appointment instead.")
    row.status = "CANCELLED"
    row.cessation_kind = "CANCELLED"
    row.end_reason = _text(reason, "reason", 300, required=True)
    row.row_version += 1
    session.flush()
    tenant_event(session, ctx, "governance_appointment.cancelled", row, changes={"status": "CANCELLED"})
    return row


# ── Reads ────────────────────────────────────────────────────────────────────────────────────


def get_appointment(
    session: Session, ctx: AuthContext, organization_id: int, appointment_id: int
) -> InstitutionalAppointment:
    _authorize(session, ctx, "trust_governance.view")
    return _appointment(session, organization_id, appointment_id)


def list_appointments(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    body_id: int | None = None,
    person_id: int | None = None,
    state: str | None = None,
    as_of: date | None = None,
    representatives_only: bool = False,
    office_bearers_only: bool = False,
) -> list[InstitutionalAppointment]:
    """Appointments of the Trust's bodies. ``as_of`` returns who held office on that date (cancelled records
    never); ``state`` filters by CURRENT, FUTURE, PAST or CANCELLED relative to today; neither returns all."""
    _authorize(session, ctx, "trust_governance.view")
    today = _today(session, organization_id)
    stmt = (
        select(InstitutionalAppointment)
        .join(
            InstitutionalBody,
            and_(
                InstitutionalBody.organization_id == InstitutionalAppointment.organization_id,
                InstitutionalBody.id == InstitutionalAppointment.body_id,
            ),
        )
        .where(
            InstitutionalAppointment.organization_id == organization_id,
            InstitutionalBody.scope_type == ScopeType.TENANT.value,
        )
    )
    if body_id is not None:
        stmt = stmt.where(InstitutionalAppointment.body_id == body_id)
    if person_id is not None:
        stmt = stmt.where(InstitutionalAppointment.person_id == person_id)
    if representatives_only:
        stmt = stmt.where(InstitutionalAppointment.is_authorized_representative.is_(True))
    if office_bearers_only:
        stmt = stmt.where(InstitutionalAppointment.is_office_bearer.is_(True))
    if as_of is not None:
        stmt = stmt.where(
            InstitutionalAppointment.status != "CANCELLED",
            InstitutionalAppointment.effective_from <= as_of,
            or_(InstitutionalAppointment.effective_to.is_(None), InstitutionalAppointment.effective_to >= as_of),
        )
    if state is not None:
        wanted = state.strip().upper()
        if wanted not in TENURE_STATES:
            raise InvalidInput("state must be CURRENT, FUTURE, PAST or CANCELLED.")
        if wanted == "CANCELLED":
            stmt = stmt.where(InstitutionalAppointment.status == "CANCELLED")
        else:
            stmt = stmt.where(InstitutionalAppointment.status != "CANCELLED")
            if wanted == "FUTURE":
                stmt = stmt.where(InstitutionalAppointment.effective_from > today)
            elif wanted == "CURRENT":
                stmt = stmt.where(
                    InstitutionalAppointment.effective_from <= today,
                    or_(InstitutionalAppointment.effective_to.is_(None), InstitutionalAppointment.effective_to >= today),
                )
            else:
                stmt = stmt.where(InstitutionalAppointment.effective_to < today)
    return list(
        session.scalars(
            stmt.order_by(InstitutionalAppointment.effective_from.desc(), InstitutionalAppointment.id.desc())
        ).all()
    )


@dataclass(frozen=True)
class RegisterBody:
    body: InstitutionalBody
    appointments: list[InstitutionalAppointment]


def register_as_of(
    session: Session, ctx: AuthContext, organization_id: int, *, as_of: date | None = None
) -> tuple[date, date, list[RegisterBody]]:
    """Every body (retired ones too) with the appointments in force on ``as_of`` (default today)."""
    bodies = list_bodies(session, ctx, organization_id)
    today = _today(session, organization_id)
    day = as_of or today
    held = list_appointments(session, ctx, organization_id, as_of=day)
    by_body: dict[int, list[InstitutionalAppointment]] = {}
    for appointment in sorted(held, key=lambda a: (a.designation.casefold(), a.id)):
        by_body.setdefault(appointment.body_id, []).append(appointment)
    return today, day, [RegisterBody(body, by_body.get(body.id, [])) for body in bodies]
