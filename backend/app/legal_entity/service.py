"""TRUST-015 services: the legal-entity profile history and sensitive statutory identifiers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.legal_entity.models import (
    AMENDMENT_KINDS,
    ENTITY_TYPES,
    REGISTRATION_STATUSES,
    VERIFICATION_STATUSES,
    OrganizationLegalProfile,
)
from app.organizations.models import Organization
from app.organizations.timezones import local_date_for_timezone

# Sensitive statutory identifiers: shown masked unless the caller may manage or verify them.
SENSITIVE_IDENTIFIER_TYPES = frozenset({"TAX_PAN", "TAX_TAN", "TAX_GSTIN"})

_FORMATS = {
    "TAX_PAN": re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$"),
    "TAX_TAN": re.compile(r"^[A-Z]{4}[0-9]{5}[A-Z]$"),
    "TAX_GSTIN": re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"),
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Fields an amendment may set (everything else on a revision is system-assigned).
CONTENT_FIELDS = (
    "legal_name",
    "entity_type",
    "entity_type_other",
    "registration_status",
    "registration_number",
    "registration_date",
    "registering_authority",
    "jurisdiction",
    "registration_valid_until",
    "office_line1",
    "office_line2",
    "office_city",
    "office_state",
    "office_postal_code",
    "office_country_code",
)
_OFFICE = tuple(f for f in CONTENT_FIELDS if f.startswith("office_"))
_REGISTRATION = (
    "registration_status",
    "registration_number",
    "registration_date",
    "registering_authority",
    "jurisdiction",
    "registration_valid_until",
)
# Which fields an amendment of a given kind must have touched.
_KIND_FIELDS = {
    "NAME_CHANGE": ("legal_name",),
    "ENTITY_TYPE_CHANGE": ("entity_type", "entity_type_other"),
    "ADDRESS_CHANGE": _OFFICE,
    "REGISTRATION_UPDATE": _REGISTRATION,
    "RENEWAL": ("registration_valid_until", "registration_date", "registration_number"),
}
_LIMITS = {
    "legal_name": 240,
    "entity_type_other": 120,
    "registration_number": 120,
    "registering_authority": 160,
    "jurisdiction": 120,
    "office_line1": 200,
    "office_line2": 200,
    "office_city": 100,
    "office_state": 100,
    "office_postal_code": 16,
}


@dataclass(frozen=True)
class LegalOverview:
    current: OrganizationLegalProfile | None
    revision_count: int
    registration_state: str | None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _authorize(session: Session, ctx: AuthContext, permission: str) -> None:
    """Trust-level authority only: a School workspace never reaches the legal profile."""
    if ctx.scope is ScopeType.SCHOOL:
        raise AccessDenied("A School workspace cannot use the organization's legal profile.")
    resolve(session, ctx).require(permission, None)


def _organization(session: Session, organization_id: int, *, exclusive: bool) -> Organization:
    org = lock_organization(session, organization_id, exclusive=exclusive)
    if org is None:
        raise NotFound("Organization not found.")
    return org


def _today(org: Organization) -> date:
    return local_date_for_timezone(org.timezone or "Asia/Kolkata")


def registration_state(row: OrganizationLegalProfile, today: date) -> str:
    """Derived state: a registered entity whose validity has passed is EXPIRED, not REGISTERED."""
    if (
        row.registration_status == "REGISTERED"
        and row.registration_valid_until is not None
        and row.registration_valid_until < today
    ):
        return "EXPIRED"
    return row.registration_status


# ── reads ────────────────────────────────────────────────────────────────────────────────────


def get_legal_overview(session: Session, ctx: AuthContext, organization_id: int) -> LegalOverview:
    _authorize(session, ctx, "trust_legal.view")
    org = _organization(session, organization_id, exclusive=False)
    current = session.scalar(
        select(OrganizationLegalProfile).where(
            OrganizationLegalProfile.organization_id == organization_id,
            OrganizationLegalProfile.status == "CURRENT",
        )
    )
    count = session.scalar(
        select(func.count(OrganizationLegalProfile.id)).where(
            OrganizationLegalProfile.organization_id == organization_id
        )
    )
    state = registration_state(current, _today(org)) if current is not None else None
    return LegalOverview(current, int(count or 0), state)


def list_legal_history(
    session: Session, ctx: AuthContext, organization_id: int
) -> list[OrganizationLegalProfile]:
    _authorize(session, ctx, "trust_legal.view")
    _organization(session, organization_id, exclusive=False)
    return list(
        session.scalars(
            select(OrganizationLegalProfile)
            .where(OrganizationLegalProfile.organization_id == organization_id)
            .order_by(OrganizationLegalProfile.revision_no.desc())
        ).all()
    )


# ── validation ───────────────────────────────────────────────────────────────────────────────


def _clean_text(name: str, value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidInput(f"{name} must be text.")
    value = " ".join(value.split())
    if not value:
        return None
    if _CONTROL.search(value):
        raise InvalidInput(f"{name} contains control characters.")
    if len(value) > _LIMITS[name]:
        raise InvalidInput(f"{name} is longer than {_LIMITS[name]} characters.")
    return value


def _clean_values(values: dict[str, Any], today: date) -> dict[str, Any]:
    out = dict(values)
    for name in _LIMITS:
        out[name] = _clean_text(name, out.get(name))
    if not out["legal_name"]:
        raise InvalidInput("legal_name is required.")
    if out["entity_type"] not in ENTITY_TYPES:
        raise InvalidInput("entity_type is not a recognised legal entity type.")
    if out["entity_type"] == "OTHER":
        if not out["entity_type_other"]:
            raise InvalidInput("entity_type_other must describe an entity type of OTHER.")
    elif out["entity_type_other"]:
        raise InvalidInput("entity_type_other is only for an entity type of OTHER.")
    status = out["registration_status"]
    if status not in REGISTRATION_STATUSES:
        raise InvalidInput("registration_status is not recognised.")
    if status == "REGISTERED" and not (out["registration_number"] and out["registering_authority"]):
        raise InvalidInput("A registered entity needs a registration_number and a registering_authority.")
    if status == "NOT_REQUIRED" and (out["registration_number"] or out["registration_date"]):
        raise InvalidInput("An entity that needs no registration cannot carry a registration number or date.")
    for name in ("registration_date", "registration_valid_until"):
        if out[name] is not None and not isinstance(out[name], date):
            raise InvalidInput(f"{name} must be a date.")
    if out["registration_date"] is not None and out["registration_date"] > today:
        raise InvalidInput("registration_date cannot be in the future.")
    if (
        out["registration_valid_until"] is not None
        and out["registration_date"] is not None
        and out["registration_valid_until"] < out["registration_date"]
    ):
        raise InvalidInput("registration_valid_until cannot be before registration_date.")
    country = out.get("office_country_code")
    if country is not None:
        country = str(country).strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", country):
            raise InvalidInput("office_country_code must be a two-letter country code.")
        out["office_country_code"] = country
    return out


# ── writes ───────────────────────────────────────────────────────────────────────────────────


def record_legal_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    expected_revision_no: int | None,
    amendment_kind: str,
    effective_from: date,
    changes: dict[str, Any],
    amendment_date: date | None = None,
    amendment_reference: str | None = None,
    change_reason: str,
) -> OrganizationLegalProfile:
    """Add the next revision (the first, or an amendment). Earlier revisions are never rewritten."""
    org = _organization(session, organization_id, exclusive=True)
    _authorize(session, ctx, "trust_legal.manage")
    if org.status != "ACTIVE":
        raise Conflict("The organization is not active.")
    unknown = set(changes) - set(CONTENT_FIELDS)
    if unknown:
        raise InvalidInput(f"Unknown legal profile fields: {', '.join(sorted(unknown))}.")
    kind = (amendment_kind or "").strip().upper()
    if kind not in AMENDMENT_KINDS:
        raise InvalidInput("amendment_kind is not recognised.")
    reason = " ".join((change_reason or "").split())
    if not reason:
        raise InvalidInput("change_reason is required.")
    if len(reason) > 500:
        raise InvalidInput("change_reason is longer than 500 characters.")
    reference = _clean_reference(amendment_reference)
    today = _today(org)
    if effective_from > today:
        raise InvalidInput("effective_from cannot be in the future; record the amendment when it takes effect.")
    if amendment_date is not None and amendment_date > today:
        raise InvalidInput("amendment_date cannot be in the future.")

    current = session.scalar(
        select(OrganizationLegalProfile)
        .where(
            OrganizationLegalProfile.organization_id == organization_id,
            OrganizationLegalProfile.status == "CURRENT",
        )
        .with_for_update()
    )
    if current is None:
        if expected_revision_no is not None:
            raise Conflict("The legal profile was modified concurrently.")
        if kind != "INITIAL":
            raise InvalidInput("The first legal profile revision must have amendment_kind INITIAL.")
        base: dict[str, Any] = {
            "legal_name": org.legal_name,
            "entity_type": None,
            "entity_type_other": None,
            "registration_status": None,
            **{f: None for f in CONTENT_FIELDS if f not in ("legal_name", "entity_type", "registration_status")},
        }
        next_no = 1
    else:
        if expected_revision_no != current.revision_no:
            raise Conflict("The legal profile was modified concurrently.")
        if kind == "INITIAL":
            raise InvalidInput("A legal profile already exists; record an amendment.")
        if effective_from < current.effective_from:
            raise InvalidInput("An amendment cannot take effect before the revision it amends.")
        base = {f: getattr(current, f) for f in CONTENT_FIELDS}
        next_no = current.revision_no + 1

    values = {**base, **changes}
    if values["entity_type"] is None or values["registration_status"] is None:
        raise InvalidInput("entity_type and registration_status are required.")
    values = _clean_values(values, today)
    changed = [f for f in CONTENT_FIELDS if values[f] != base[f]]
    if current is not None and not changed:
        raise InvalidInput("The amendment changes nothing.")
    needed = _KIND_FIELDS.get(kind)
    if current is not None and needed and not set(needed) & set(changed):
        raise InvalidInput(f"An amendment of kind {kind} must change one of: {', '.join(needed)}.")

    if current is not None:
        current.status = "SUPERSEDED"
        current.effective_to = effective_from
        session.flush()
    row = OrganizationLegalProfile(
        organization_id=organization_id,
        revision_no=next_no,
        status="CURRENT",
        effective_from=effective_from,
        amendment_kind=kind,
        amendment_date=amendment_date,
        amendment_reference=reference,
        change_reason=reason,
        verification_status="INSTITUTION_PROVIDED",
        created_by_user_id=ctx.actor_user_id,
        **values,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError as error:  # a concurrent first revision or constraint refusal
        raise Conflict("The legal profile could not be recorded; reload and try again.") from error

    audit: dict[str, Any] = {
        "revision_no": next_no,
        "amendment_kind": kind,
        "effective_from": effective_from,
        "fields_changed": changed if current is not None else list(CONTENT_FIELDS),
    }
    if values["legal_name"] != org.legal_name:
        audit["legal_name"] = {"from": org.legal_name, "to": values["legal_name"]}
        org.legal_name = values["legal_name"]  # the one live name follows the current revision
        session.flush()
    tenant_event(session, ctx, "organization_legal_profile.recorded", row, changes=audit)
    return row


def _clean_reference(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    if not value:
        return None
    if len(value) > 160 or _CONTROL.search(value):
        raise InvalidInput("amendment_reference is invalid.")
    return value


def verify_legal_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    expected_row_version: int,
    verification_status: str,
    verification_notes: str | None = None,
) -> OrganizationLegalProfile:
    """Record the verification of the current revision. The recorded content is not touched."""
    org = _organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_legal.verify")
    if org.status != "ACTIVE":
        raise Conflict("The organization is not active.")
    wanted = (verification_status or "").strip().upper()
    if wanted not in VERIFICATION_STATUSES:
        raise InvalidInput("verification_status is not recognised.")
    row = session.scalar(
        select(OrganizationLegalProfile)
        .where(
            OrganizationLegalProfile.organization_id == organization_id,
            OrganizationLegalProfile.status == "CURRENT",
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("The organization has no legal profile.")
    if row.row_version != expected_row_version:
        raise Conflict("The legal profile was modified concurrently.")
    notes = " ".join(verification_notes.split()) if verification_notes else None
    if notes and (len(notes) > 500 or _CONTROL.search(notes)):
        raise InvalidInput("verification_notes is invalid.")
    row.verification_status = wanted
    row.verification_notes = notes or None
    row.verified_by_user_id = ctx.actor_user_id
    row.verified_at = _utcnow()
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "organization_legal_profile.verified",
        row,
        changes={"revision_no": row.revision_no, "verification_status": wanted},
    )
    return row


# ── statutory identifiers (reuse institutional_identifier at Trust scope) ─────────────────


def normalise_identifier(identifier_type: str, value: str) -> str:
    """Canonical form and format check for a Trust-level identifier (PAN, TAN, GSTIN)."""
    clean = "".join(value.split())
    if identifier_type in _FORMATS:
        clean = clean.upper()
        if not _FORMATS[identifier_type].fullmatch(clean):
            raise InvalidInput(f"The value is not a valid {identifier_type.removeprefix('TAX_')}.")
    elif _CONTROL.search(value):
        raise InvalidInput("identifier_value contains control characters.")
    return clean if identifier_type in _FORMATS else " ".join(value.split())


def is_sensitive_identifier(identifier_type: str, sensitivity: str | None = None) -> bool:
    """Tax identifiers always; a generic "other" identifier unless it was explicitly recorded as public."""
    if identifier_type == "OTHER_INSTITUTIONAL":
        return sensitivity != "PUBLIC"
    return identifier_type in SENSITIVE_IDENTIFIER_TYPES


def mask_identifier(identifier_type: str, value: str, sensitivity: str | None = None) -> str:
    """Hide all but the last four characters of a sensitive identifier, and the whole of a very short one."""
    if not is_sensitive_identifier(identifier_type, sensitivity):
        return value
    if len(value) <= 4:
        return "*" * len(value)
    return "*" * (len(value) - 4) + value[-4:]


def may_reveal_identifiers(session: Session, ctx: AuthContext) -> bool:
    access = resolve(session, ctx)
    return access.allows("trust_legal.manage", None) or access.allows("trust_legal.verify", None)
