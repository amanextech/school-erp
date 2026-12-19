"""TRUST-017 services: the Trust institutional document and compliance register.

Reuses the SCH-029 tables (document, version, link), the storage and scanning abstraction and the renewal
state rules at Trust (``TENANT``) scope. The School services are untouched. A document record may hold no
file yet; versions are append-only; renewals and corrections keep the details they replace; nothing is
ever deleted, and no record here changes a legal profile, an appointment, a role or a School.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, literal, or_, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership
from app.documents.models import (
    LINK_ROLES,
    TRUST_DOCUMENT_CATEGORIES,
    TRUST_LINK_KINDS,
    InstitutionalDocument,
    InstitutionalDocumentLink,
    InstitutionalDocumentValidity,
    InstitutionalDocumentVersion,
)
from app.documents.service import compute_renewal_state
from app.documents.storage import (
    compensate_object,
    generate_opaque_storage_key,
    get_malware_scanner,
    get_storage_backend,
    require_consumable_version,
    track_new_object,
    validate_upload_content,
)
from app.documents.service import reset_verification_if_material
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.governance.models import InstitutionalAppointment, InstitutionalBody, InstitutionalPerson
from app.legal_entity.models import OrganizationLegalProfile
from app.organizations.models import ACTIVE as ORG_ACTIVE, Organization
from app.organizations.timezones import local_date_for_timezone

VALIDITY_STATES = ("VALID", "UPCOMING_RENEWAL", "RENEWAL_DUE", "EXPIRED", "NO_EXPIRY")
LIST_STATUSES = ("ACTIVE", "RETIRED", "ALL")
# The registration and validity details whose change is kept as history and needs a reason.
VALIDITY_FIELDS = ("reference_number", "issue_date", "effective_from", "expiry_date", "renewal_due_on")
_PLAIN_TEXT = {
    "title": 200,
    "category_label": 80,
    "description": 500,
    "issuing_authority": 160,
    "conditions_text": 1000,
    "retention_classification": 40,
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_EARLIEST = date(1900, 1, 1)


def _authorize(session: Session, ctx: AuthContext, permission: str) -> None:
    """Trust-level authority only: a School workspace and the School document permissions never reach here."""
    if ctx.scope is ScopeType.SCHOOL:
        raise AccessDenied("A School workspace cannot use the Trust document register.")
    resolve(session, ctx).require(permission, None)


def today_for(session: Session, organization_id: int) -> date:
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


def _category(value: str, label: str | None) -> tuple[str, str | None]:
    clean = (value or "").strip().upper()
    if clean not in TRUST_DOCUMENT_CATEGORIES:
        raise InvalidInput("Invalid document category.")
    clean_label = _text(label, "category_label", 80)
    if clean == "CUSTOM" and clean_label is None:
        raise InvalidInput("category_label is required for a CUSTOM category.")
    return clean, clean_label


def _validate_dates(
    issue_date: date | None, effective_from: date | None, expiry_date: date | None, renewal_due_on: date | None
) -> None:
    for name, value in (
        ("issue_date", issue_date), ("effective_from", effective_from),
        ("expiry_date", expiry_date), ("renewal_due_on", renewal_due_on),
    ):
        if value is not None and value < _EARLIEST:
            raise InvalidInput(f"{name} is implausibly early.")
    if expiry_date is not None:
        if effective_from is not None and expiry_date < effective_from:
            raise InvalidInput("expiry_date must be on or after effective_from.")
        if issue_date is not None and expiry_date < issue_date:
            raise InvalidInput("expiry_date must be on or after issue_date.")
    if renewal_due_on is not None:
        if expiry_date is not None and renewal_due_on > expiry_date:
            raise InvalidInput("renewal_due_on must be on or before expiry_date.")
        if issue_date is not None and renewal_due_on < issue_date:
            raise InvalidInput("renewal_due_on must be on or after issue_date.")


def _responsible(session: Session, organization_id: int, membership_id: int | None) -> None:
    if membership_id is None:
        return
    member = session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.id == membership_id,
        )
    )
    if member is None or member.membership_status != ORG_ACTIVE:
        raise InvalidInput("The responsible officer must be an active member of this organization.")


def _document(session: Session, organization_id: int, document_id: int, *, lock: bool = False) -> InstitutionalDocument:
    stmt = select(InstitutionalDocument).where(
        InstitutionalDocument.organization_id == organization_id,
        InstitutionalDocument.scope_type == ScopeType.TENANT.value,
        InstitutionalDocument.id == document_id,
    )
    row = session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise NotFound("Document not found.")
    return row


def _versions(session: Session, organization_id: int, document_id: int) -> list[InstitutionalDocumentVersion]:
    return list(
        session.scalars(
            select(InstitutionalDocumentVersion)
            .where(
                InstitutionalDocumentVersion.organization_id == organization_id,
                InstitutionalDocumentVersion.document_id == document_id,
            )
            .order_by(InstitutionalDocumentVersion.version_number.desc())
        ).all()
    )


# ── Create, update, retire ───────────────────────────────────────────────────────────────────


def create_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    category: str,
    title: str,
    category_label: str | None = None,
    description: str | None = None,
    issuing_authority: str | None = None,
    reference_number: str | None = None,
    issue_date: date | None = None,
    effective_from: date | None = None,
    expiry_date: date | None = None,
    renewal_due_on: date | None = None,
    renewal_reminder_days: int | None = None,
    responsible_membership_id: int | None = None,
    retention_classification: str = "STANDARD_INSTITUTIONAL",
    conditions_text: str | None = None,
    permission: str = "trust_document.manage",
) -> InstitutionalDocument:
    """A document record. It needs no file and no expiry; those are added when they exist.

    ``permission`` lets another Trust module (TRUST-019 branding) reuse this service under its own authority."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, permission)
    clean_category, clean_label = _category(category, category_label)
    _validate_dates(issue_date, effective_from, expiry_date, renewal_due_on)
    if renewal_reminder_days is not None and not 0 <= renewal_reminder_days <= 3650:
        raise InvalidInput("renewal_reminder_days must be between 0 and 3650.")
    _responsible(session, organization_id, responsible_membership_id)
    row = InstitutionalDocument(
        organization_id=organization_id,
        scope_type=ScopeType.TENANT.value,
        school_id=None,
        category=clean_category,
        category_label=clean_label,
        title=_text(title, "title", 200, required=True),
        description=_text(description, "description", 500),
        issuing_authority=_text(issuing_authority, "issuing_authority", 160),
        reference_number=_text(reference_number, "reference_number", 100),
        issue_date=issue_date,
        effective_from=effective_from,
        expiry_date=expiry_date,
        renewal_due_on=renewal_due_on,
        renewal_reminder_days=renewal_reminder_days,
        responsible_membership_id=responsible_membership_id,
        retention_classification=_text(retention_classification, "retention_classification", 40)
        or "STANDARD_INSTITUTIONAL",
        conditions_text=_text(conditions_text, "conditions_text", 1000),
        current_version_id=None,
        current_version_number=0,
        verification_status="INSTITUTION_PROVIDED",
        status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "institutional_document.created", row,
        changes={"category": clean_category, "scope": "TRUST", "version": 0},
    )
    return row


def _snapshot(doc: InstitutionalDocument) -> dict[str, Any]:
    return {name: getattr(doc, name) for name in VALIDITY_FIELDS}


def _next_entry_no(session: Session, organization_id: int, document_id: int) -> int:
    last = session.scalar(
        select(func.max(InstitutionalDocumentValidity.entry_no)).where(
            InstitutionalDocumentValidity.organization_id == organization_id,
            InstitutionalDocumentValidity.document_id == document_id,
        )
    )
    return (last or 0) + 1


def _record_validity(
    session: Session,
    ctx: AuthContext,
    doc: InstitutionalDocument,
    *,
    kind: str,
    before: dict[str, Any],
    reason: str,
    today: date,
    previous_version_id: int | None,
    new_version_id: int | None = None,
    renewed_on: date | None = None,
    renewal_reference: str | None = None,
) -> InstitutionalDocumentValidity:
    entry = InstitutionalDocumentValidity(
        organization_id=doc.organization_id,
        document_id=doc.id,
        entry_no=_next_entry_no(session, doc.organization_id, doc.id),
        entry_kind=kind,
        recorded_on=today,
        renewed_on=renewed_on,
        renewal_reference=renewal_reference,
        reason=reason,
        previous_reference_number=before["reference_number"],
        previous_issue_date=before["issue_date"],
        previous_effective_from=before["effective_from"],
        previous_expiry_date=before["expiry_date"],
        previous_renewal_due_on=before["renewal_due_on"],
        previous_version_id=previous_version_id,
        new_reference_number=doc.reference_number,
        new_issue_date=doc.issue_date,
        new_effective_from=doc.effective_from,
        new_expiry_date=doc.expiry_date,
        new_renewal_due_on=doc.renewal_due_on,
        new_version_id=new_version_id,
        recorded_by_user_id=ctx.actor_user_id,
    )
    session.add(entry)
    session.flush()
    return entry


def update_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    changes: dict[str, Any],
    change_reason: str | None = None,
) -> InstitutionalDocument:
    """Descriptive details change freely. A change to the reference number or any validity date needs a
    reason and is kept as a CORRECTION entry holding the earlier details; use a renewal for a renewal."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_document.manage")
    doc = _document(session, organization_id, document_id, lock=True)
    if doc.row_version != expected_row_version:
        raise Conflict("The document was modified concurrently.")
    if doc.status != "ACTIVE":
        raise Conflict("A retired document is a closed record.")
    changed: list[str] = []
    for name, limit in _PLAIN_TEXT.items():
        if name in changes:
            value = _text(changes[name], name, limit, required=name == "title")
            if name == "retention_classification" and value is None:
                raise InvalidInput("retention_classification cannot be cleared.")
            if value != getattr(doc, name):
                setattr(doc, name, value)
                changed.append(name)
    if "category" in changes or "category_label" in changes:
        category, label = _category(changes.get("category", doc.category), changes.get("category_label", doc.category_label))
        if category != doc.category:
            doc.category = category
            changed.append("category")
        if label != doc.category_label:
            doc.category_label = label
            if "category_label" not in changed:
                changed.append("category_label")
    if "renewal_reminder_days" in changes:
        days = changes["renewal_reminder_days"]
        if days is not None and not 0 <= days <= 3650:
            raise InvalidInput("renewal_reminder_days must be between 0 and 3650.")
        if days != doc.renewal_reminder_days:
            doc.renewal_reminder_days = days
            changed.append("renewal_reminder_days")
    if "responsible_membership_id" in changes:
        _responsible(session, organization_id, changes["responsible_membership_id"])
        if changes["responsible_membership_id"] != doc.responsible_membership_id:
            doc.responsible_membership_id = changes["responsible_membership_id"]
            changed.append("responsible_membership_id")
    before = _snapshot(doc)
    new = dict(before)
    if "reference_number" in changes:
        new["reference_number"] = _text(changes["reference_number"], "reference_number", 100)
    for name in ("issue_date", "effective_from", "expiry_date", "renewal_due_on"):
        if name in changes:
            new[name] = changes[name]
    validity_changed = [name for name in VALIDITY_FIELDS if new[name] != before[name]]
    if validity_changed:
        reason = _text(change_reason, "change_reason", 500)
        if reason is None:
            raise InvalidInput("change_reason is required to change the reference number or validity dates.")
        _validate_dates(new["issue_date"], new["effective_from"], new["expiry_date"], new["renewal_due_on"])
        for name in validity_changed:
            setattr(doc, name, new[name])
        _record_validity(
            session, ctx, doc, kind="CORRECTION", before=before, reason=reason,
            today=today_for(session, organization_id), previous_version_id=doc.current_version_id,
        )
        changed.extend(validity_changed)
    if not changed:
        raise InvalidInput("Nothing to change.")
    recorded = reset_verification_if_material(doc, changed)
    doc.row_version += 1
    session.flush()
    tenant_event(session, ctx, "institutional_document.updated", doc, changes={"fields": changed, **recorded})
    return doc


def retire_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    change_reason: str,
) -> InstitutionalDocument:
    """Retire a record: it leaves active listings and accepts no change, but its versions, bytes, links and
    history stay available to authorized readers."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_document.manage")
    reason = _text(change_reason, "change_reason", 500, required=True)
    doc = _document(session, organization_id, document_id, lock=True)
    if doc.row_version != expected_row_version:
        raise Conflict("The document was modified concurrently.")
    if doc.status == "RETIRED":
        raise Conflict("The document is already retired.")
    doc.status = "RETIRED"
    doc.row_version += 1
    session.flush()
    tenant_event(session, ctx, "institutional_document.retired", doc, changes={"status": "RETIRED", "change_reason": reason})
    return doc


# ── Files: first upload, replacement, renewal with a file, download ──────────────────────────


def _store_version(
    session: Session,
    ctx: AuthContext,
    doc: InstitutionalDocument,
    *,
    filename: str,
    media_type: str,
    data: bytes,
    change_reason: str,
) -> InstitutionalDocumentVersion:
    """Validate, store and record the next version. The earlier current version is never touched, and a
    failure after the bytes were written removes only the new object."""
    safe_name, validated_media, sha256_hex = validate_upload_content(filename, media_type, data)
    scan_status = get_malware_scanner().scan(data, validated_media)
    storage = get_storage_backend()
    storage_key = generate_opaque_storage_key(doc.organization_id)
    number = doc.current_version_number + 1
    storage.put_object(storage_key, data)
    track_new_object(session, storage, storage_key)
    try:
        version = InstitutionalDocumentVersion(
            organization_id=doc.organization_id,
            document_id=doc.id,
            version_number=number,
            original_filename=filename[:255],
            display_filename=safe_name,
            storage_key=storage_key,
            media_type=validated_media,
            file_size_bytes=len(data),
            sha256_hex=sha256_hex,
            scan_status=scan_status,
            verification_status="INSTITUTION_PROVIDED",
            change_reason=change_reason,
            uploaded_by_user_id=ctx.actor_user_id,
        )
        session.add(version)
        session.flush()
        doc.current_version_id = version.id
        doc.current_version_number = number
        doc.verification_status = "INSTITUTION_PROVIDED"  # a new file never inherits an earlier verification
        doc.verified_by_user_id = None
        doc.verified_at = None
        session.flush()
        return version
    except Exception:
        compensate_object(storage, storage_key)
        raise


def upload_version(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    filename: str,
    media_type: str,
    data: bytes,
    change_reason: str,
    permission: str = "trust_document.manage",
) -> tuple[InstitutionalDocument, InstitutionalDocumentVersion]:
    """Attach the first file, or replace the current one. Validity details are not touched: use a renewal."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, permission)
    reason = _text(change_reason, "change_reason", 500, required=True)
    doc = _document(session, organization_id, document_id, lock=True)
    if doc.row_version != expected_row_version:
        raise Conflict("The document was modified concurrently.")
    if doc.status != "ACTIVE":
        raise Conflict("Only an active document can receive a file.")
    version = _store_version(
        session, ctx, doc, filename=filename, media_type=media_type, data=data, change_reason=reason
    )
    doc.row_version += 1
    session.flush()
    tenant_event(
        session, ctx, "institutional_document_version.created", version,
        changes={"document_id": doc.id, "version_number": version.version_number},
    )
    return doc, version


def record_renewal(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    renewed_on: date,
    reason: str,
    renewal_reference: str | None = None,
    reference_number: str | None = None,
    issue_date: date | None = None,
    effective_from: date | None = None,
    expiry_date: date | None = None,
    renewal_due_on: date | None = None,
    file: tuple[str, str, bytes] | None = None,
) -> tuple[InstitutionalDocument, InstitutionalDocumentValidity, InstitutionalDocumentVersion | None]:
    """Record a renewal: the new registration and validity details, optionally with the renewed file. The
    details and the file version they replace are kept in the history, and nothing is rewritten."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_document.manage")
    clean_reason = _text(reason, "reason", 500, required=True)
    doc = _document(session, organization_id, document_id, lock=True)
    if doc.row_version != expected_row_version:
        raise Conflict("The document was modified concurrently.")
    if doc.status != "ACTIVE":
        raise Conflict("A retired document cannot be renewed.")
    today = today_for(session, organization_id)
    if renewed_on > today:
        raise InvalidInput("renewed_on cannot be in the future.")
    if renewed_on < _EARLIEST:
        raise InvalidInput("renewed_on is implausibly early.")
    supplied = {
        "reference_number": _text(reference_number, "reference_number", 100),
        "issue_date": issue_date,
        "effective_from": effective_from,
        "expiry_date": expiry_date,
        "renewal_due_on": renewal_due_on,
    }
    if all(value is None for value in supplied.values()) and file is None:
        raise InvalidInput("A renewal must supply new validity details or a renewed file.")
    before = _snapshot(doc)
    new = {name: (supplied[name] if supplied[name] is not None else before[name]) for name in VALIDITY_FIELDS}
    if supplied["expiry_date"] is not None and before["expiry_date"] is not None and supplied["expiry_date"] <= before["expiry_date"]:
        raise InvalidInput("A renewal must extend the validity: expiry_date must be later than the current expiry.")
    _validate_dates(new["issue_date"], new["effective_from"], new["expiry_date"], new["renewal_due_on"])
    previous_version_id = doc.current_version_id
    previous_verification = doc.verification_status
    version = None
    if file is not None:
        filename, media_type, data = file
        version = _store_version(
            session, ctx, doc, filename=filename, media_type=media_type, data=data,
            change_reason=f"Renewal: {clean_reason}"[:500],
        )
    for name in VALIDITY_FIELDS:
        setattr(doc, name, new[name])
    reset_verification_if_material(doc, [name for name in VALIDITY_FIELDS if new[name] != before[name]])
    verification_reset = (
        {"verification_status": {"from": previous_verification, "to": doc.verification_status}}
        if previous_verification != doc.verification_status
        else {}
    )
    entry = _record_validity(
        session, ctx, doc, kind="RENEWAL", before=before, reason=clean_reason, today=today,
        previous_version_id=previous_version_id, new_version_id=version.id if version else None,
        renewed_on=renewed_on, renewal_reference=_text(renewal_reference, "renewal_reference", 120),
    )
    doc.row_version += 1
    session.flush()
    tenant_event(
        session, ctx, "institutional_document.renewed", doc,
        changes={
            "entry_no": entry.entry_no,
            "renewed_on": renewed_on.isoformat(),
            "expiry_date": {
                "from": before["expiry_date"].isoformat() if before["expiry_date"] else None,
                "to": doc.expiry_date.isoformat() if doc.expiry_date else None,
            },
            "new_version": version.version_number if version else None,
            **verification_reset,
        },
    )
    return doc, entry, version


def download(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    document_id: int,
    *,
    version_id: int | None = None,
    permission: str = "trust_document.download",
) -> tuple[InstitutionalDocumentVersion, bytes]:
    """File bytes of the current or a chosen earlier version. Needs its own permission; metadata access alone
    never reaches the content. A retired document stays downloadable for historical access."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, permission)
    doc = _document(session, organization_id, document_id)
    target = version_id or doc.current_version_id
    if target is None:
        raise NotFound("The document has no file.")
    version = session.scalar(
        select(InstitutionalDocumentVersion).where(
            InstitutionalDocumentVersion.organization_id == organization_id,
            InstitutionalDocumentVersion.document_id == doc.id,
            InstitutionalDocumentVersion.id == target,
        )
    )
    if version is None:
        raise NotFound("Document version not found.")
    require_consumable_version(version.scan_status, purpose="download")
    raw = get_storage_backend().get_object(version.storage_key)
    if hashlib.sha256(raw).hexdigest() != version.sha256_hex:
        raise Conflict("Stored document failed integrity checksum verification.")
    tenant_event(
        session, ctx, "institutional_document.downloaded", doc,
        changes={"version_number": version.version_number},
    )
    return version, raw


# ── Links to legal profile revisions, bodies, members and appointments ───────────────────────


def link_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    document_id: int,
    *,
    resource_kind: str,
    target_id: int,
    document_version_id: int | None = None,
    link_role: str = "EVIDENCE",
) -> InstitutionalDocumentLink:
    """Associate a document (optionally one pinned version) with a record of the same Trust. The record is
    only referenced: nothing about it, or about its own lifecycle, changes."""
    # Exclusive, before any read: the duplicate check must see a link just committed.
    lock_organization(session, organization_id, exclusive=True)
    _authorize(session, ctx, "trust_document.manage")
    doc = session.scalar(
        select(InstitutionalDocument)
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.TENANT.value,
            InstitutionalDocument.id == document_id,
        )
        .with_for_update(read=True)  # a link and a retirement cannot both commit
    )
    if doc is None:
        raise NotFound("Document not found.")
    kind = (resource_kind or "").strip().upper()
    if kind not in TRUST_LINK_KINDS:
        raise InvalidInput("resource_kind must be LEGAL_PROFILE, GOVERNING_BODY, GOVERNANCE_MEMBER or INSTITUTIONAL_APPOINTMENT.")
    role = (link_role or "").strip().upper()
    if role not in LINK_ROLES:
        raise InvalidInput("Invalid link_role.")
    if doc.status != "ACTIVE":
        raise Conflict("Only an active document can be linked.")
    if kind == "LEGAL_PROFILE":
        found = session.scalar(
            select(OrganizationLegalProfile.id).where(
                OrganizationLegalProfile.organization_id == organization_id, OrganizationLegalProfile.id == target_id
            )
        )
        column = "legal_profile_id"
    elif kind == "GOVERNING_BODY":
        found = session.scalar(
            select(InstitutionalBody.id).where(
                InstitutionalBody.organization_id == organization_id,
                InstitutionalBody.id == target_id,
                InstitutionalBody.scope_type == ScopeType.TENANT.value,
            )
        )
        column = "body_id"
    elif kind == "GOVERNANCE_MEMBER":
        found = session.scalar(
            select(InstitutionalPerson.id).where(
                InstitutionalPerson.organization_id == organization_id,
                InstitutionalPerson.id == target_id,
                InstitutionalPerson.scope_type == ScopeType.TENANT.value,
            )
        )
        column = "person_id"
    else:
        found = session.scalar(
            select(InstitutionalAppointment.id)
            .join(
                InstitutionalBody,
                and_(
                    InstitutionalBody.organization_id == InstitutionalAppointment.organization_id,
                    InstitutionalBody.id == InstitutionalAppointment.body_id,
                ),
            )
            .where(
                InstitutionalAppointment.organization_id == organization_id,
                InstitutionalAppointment.id == target_id,
                InstitutionalBody.scope_type == ScopeType.TENANT.value,
            )
        )
        column = "appointment_id"
    if found is None:
        raise NotFound("The record to link was not found in this Trust.")
    version_id = None
    if document_version_id is not None:
        version = session.scalar(
            select(InstitutionalDocumentVersion).where(
                InstitutionalDocumentVersion.organization_id == organization_id,
                InstitutionalDocumentVersion.document_id == doc.id,
                InstitutionalDocumentVersion.id == document_version_id,
            )
        )
        if version is None:
            raise NotFound("Document version not found.")
        require_consumable_version(version.scan_status, purpose="evidence linking")
        version_id = version.id
    duplicate = session.scalar(
        select(InstitutionalDocumentLink.id).where(
            InstitutionalDocumentLink.organization_id == organization_id,
            InstitutionalDocumentLink.document_id == doc.id,
            InstitutionalDocumentLink.resource_kind == kind,
            getattr(InstitutionalDocumentLink, column) == target_id,
            InstitutionalDocumentLink.document_version_id.is_(None)
            if version_id is None
            else InstitutionalDocumentLink.document_version_id == version_id,
        )
    )
    if duplicate is not None:
        raise Conflict("The document is already linked to that record.")
    link = InstitutionalDocumentLink(
        organization_id=organization_id,
        school_id=None,
        document_id=doc.id,
        document_version_id=version_id,
        resource_kind=kind,
        link_role=role,
        created_by_user_id=ctx.actor_user_id,
        **{column: target_id},
    )
    session.add(link)
    session.flush()
    tenant_event(
        session, ctx, "institutional_document_link.created", link,
        changes={"resource_kind": kind, column: target_id, "document_id": doc.id},
    )
    return link


# ── Reads ────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DocumentDetail:
    document: InstitutionalDocument
    renewal_state: str
    versions: list[InstitutionalDocumentVersion]
    links: list[InstitutionalDocumentLink]
    history: list[InstitutionalDocumentValidity]


def get_detail(session: Session, ctx: AuthContext, organization_id: int, document_id: int) -> DocumentDetail:
    _authorize(session, ctx, "trust_document.view")
    doc = _document(session, organization_id, document_id)
    links = list(
        session.scalars(
            select(InstitutionalDocumentLink)
            .where(
                InstitutionalDocumentLink.organization_id == organization_id,
                InstitutionalDocumentLink.document_id == doc.id,
            )
            .order_by(InstitutionalDocumentLink.id)
        ).all()
    )
    history = list(
        session.scalars(
            select(InstitutionalDocumentValidity)
            .where(
                InstitutionalDocumentValidity.organization_id == organization_id,
                InstitutionalDocumentValidity.document_id == doc.id,
            )
            .order_by(InstitutionalDocumentValidity.entry_no.desc())
        ).all()
    )
    return DocumentDetail(
        document=doc,
        renewal_state=compute_renewal_state(doc, today_for(session, organization_id)),
        versions=_versions(session, organization_id, doc.id),
        links=links,
        history=history,
    )


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _validity_clause(state: str, today: date):
    D = InstitutionalDocument
    due = and_(D.renewal_due_on.is_not(None), D.renewal_due_on <= today)
    upcoming = and_(
        D.renewal_reminder_days.is_not(None),
        func.datediff(D.expiry_date, literal(today)) <= D.renewal_reminder_days,
    )
    live = and_(D.status == "ACTIVE", D.expiry_date.is_not(None), D.expiry_date >= today)
    if state == "NO_EXPIRY":
        return and_(D.status == "ACTIVE", D.expiry_date.is_(None))
    if state == "EXPIRED":
        return and_(D.status == "ACTIVE", D.expiry_date.is_not(None), D.expiry_date < today)
    if state == "RENEWAL_DUE":
        return and_(live, due)
    if state == "UPCOMING_RENEWAL":
        return and_(live, ~due, upcoming)
    return and_(live, ~due, ~upcoming)  # VALID


def list_documents(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    category: str | None = None,
    status: str = "ACTIVE",
    validity: str | None = None,
    attention: bool = False,
    expiring_within_days: int | None = None,
    expiry_from: date | None = None,
    expiry_to: date | None = None,
    renewal_due_from: date | None = None,
    renewal_due_to: date | None = None,
    q: str | None = None,
    has_file: bool | None = None,
    legal_profile_id: int | None = None,
    body_id: int | None = None,
    person_id: int | None = None,
    appointment_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[InstitutionalDocument], int, date]:
    """Filtered, paginated documents of this Trust. Validity is resolved from the dates and today's
    organization-local date; nothing is stored or scheduled."""
    _authorize(session, ctx, "trust_document.view")
    today = today_for(session, organization_id)
    D = InstitutionalDocument
    conditions = [D.organization_id == organization_id, D.scope_type == ScopeType.TENANT.value]
    clean_status = (status or "ACTIVE").strip().upper()
    if clean_status not in LIST_STATUSES:
        raise InvalidInput("status must be ACTIVE, RETIRED or ALL.")
    if clean_status != "ALL":
        conditions.append(D.status == clean_status)
    if category is not None:
        conditions.append(D.category == category.strip().upper())
    if validity is not None:
        wanted = validity.strip().upper()
        if wanted not in VALIDITY_STATES:
            raise InvalidInput("validity must be one of " + ", ".join(VALIDITY_STATES) + ".")
        conditions.append(_validity_clause(wanted, today))
    if attention:
        conditions.append(
            or_(*(_validity_clause(s, today) for s in ("EXPIRED", "RENEWAL_DUE", "UPCOMING_RENEWAL")))
        )
    if expiring_within_days is not None:
        if not 0 <= expiring_within_days <= 3650:
            raise InvalidInput("expiring_within_days must be between 0 and 3650.")
        conditions.append(and_(D.expiry_date >= today, D.expiry_date <= today + timedelta(days=expiring_within_days)))
    for column, low, high in ((D.expiry_date, expiry_from, expiry_to), (D.renewal_due_on, renewal_due_from, renewal_due_to)):
        if low is not None:
            conditions.append(column >= low)
        if high is not None:
            conditions.append(column <= high)
    if q is not None and q.strip():
        pattern = _like(q.strip())
        conditions.append(or_(D.title.like(pattern, escape="\\"), D.reference_number.like(pattern, escape="\\")))
    if has_file is not None:
        conditions.append(D.current_version_id.is_not(None) if has_file else D.current_version_id.is_(None))
    L = InstitutionalDocumentLink
    for column, value in (
        (L.legal_profile_id, legal_profile_id), (L.body_id, body_id),
        (L.person_id, person_id), (L.appointment_id, appointment_id),
    ):
        if value is not None:
            conditions.append(
                exists().where(L.organization_id == D.organization_id, L.document_id == D.id, column == value)
            )
    if not 1 <= limit <= 100 or offset < 0:
        raise InvalidInput("limit must be 1 to 100 and offset 0 or more.")
    total = session.scalar(select(func.count()).select_from(D).where(*conditions)) or 0
    rows = list(session.scalars(select(D).where(*conditions).order_by(D.id.desc()).limit(limit).offset(offset)).all())
    return rows, total, today
