"""Services for private institutional documents, SCH-029 compliance, and SCH-022/028 evidence linking."""

from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.clock import assignment_in_force, current_marks
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership, RoleAssignment
from app.documents.models import (
    DOCUMENT_CATEGORIES,
    LINK_ROLES,
    VERIFICATION_STATUSES,
    InstitutionalDocument,
    InstitutionalDocumentLink,
    InstitutionalDocumentVersion,
)
from app.documents.storage import (
    compensate_object,
    generate_opaque_storage_key,
    get_malware_scanner,
    get_storage_backend,
    require_consumable_version,
    track_new_object,
    validate_upload_content,
)
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.governance.models import InstitutionalAppointment, InstitutionalBody, SchoolAffiliation
from app.organizations.models import ACTIVE as ORG_ACTIVE, Organization
from app.organizations.school_scope import enforce_school_context as _enforce_school_ctx, require_school as _require_school


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _school_local_today(session: Session, organization_id: int, school_id: int) -> date:
    org = session.get(Organization, organization_id)
    school = _require_school(session, organization_id, school_id, require_active=False)
    tz_name = school.timezone or (org.timezone if org is not None else "Asia/Kolkata")
    return datetime.now(ZoneInfo(tz_name)).date()


def compute_renewal_state(doc: InstitutionalDocument, local_today: date) -> str:
    if doc.status != "ACTIVE":
        return doc.status
    if doc.expiry_date is None:
        return "NO_EXPIRY"
    if doc.expiry_date < local_today:
        return "EXPIRED"
    if doc.renewal_due_on is not None and doc.renewal_due_on <= local_today:
        return "RENEWAL_DUE"
    if (
        doc.renewal_reminder_days is not None
        and (doc.expiry_date - local_today).days <= doc.renewal_reminder_days
    ):
        return "UPCOMING_RENEWAL"
    return "VALID"


def _validate_responsible_member(
    session: Session, organization_id: int, school_id: int, membership_id: int | None
) -> None:
    if membership_id is None:
        return
    member = session.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.id == membership_id,
        )
    )
    if member is None or member.membership_status != ORG_ACTIVE:
        raise InvalidInput("Responsible officer must be an active member of this organization.")
    eligible = session.scalar(
        select(RoleAssignment.id).where(
            RoleAssignment.organization_id == organization_id,
            RoleAssignment.membership_id == membership_id,
            RoleAssignment.status == "ACTIVE",
            *assignment_in_force(current_marks(session)),
            (RoleAssignment.scope_type == ScopeType.TENANT.value)
            | ((RoleAssignment.scope_type == ScopeType.SCHOOL.value) & (RoleAssignment.school_id == school_id)),
        ).limit(1)
    )
    if eligible is None:
        raise AccessDenied("Responsible officer does not belong to this School.")


def list_school_documents(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    category: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("document.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)
    local_today = _school_local_today(session, organization_id, school_id)

    stmt = select(InstitutionalDocument).where(
        InstitutionalDocument.organization_id == organization_id,
        InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
        InstitutionalDocument.school_id == school_id,
    )
    if category is not None:
        stmt = stmt.where(InstitutionalDocument.category == category.strip().upper())
    if status is not None:
        stmt = stmt.where(InstitutionalDocument.status == status.strip().upper())
    rows = list(session.scalars(stmt.order_by(InstitutionalDocument.id.desc())).all())
    return [{"doc": r, "renewal_state": compute_renewal_state(r, local_today)} for r in rows]


def get_school_document_detail(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    document_id: int,
) -> dict[str, Any]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("document.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)
    doc = session.scalar(
        select(InstitutionalDocument).where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
    )
    if doc is None:
        raise NotFound("Document not found.")
    versions = list(
        session.scalars(
            select(InstitutionalDocumentVersion)
            .where(
                InstitutionalDocumentVersion.organization_id == organization_id,
                InstitutionalDocumentVersion.document_id == doc.id,
            )
            .order_by(InstitutionalDocumentVersion.version_number.desc())
        ).all()
    )
    local_today = _school_local_today(session, organization_id, school_id)
    return {
        "doc": doc,
        "renewal_state": compute_renewal_state(doc, local_today),
        "versions": versions,
    }


def upload_new_school_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    category: str,
    title: str,
    filename: str,
    media_type: str,
    data: bytes,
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
    change_reason: str = "Initial upload",
) -> tuple[InstitutionalDocument, InstitutionalDocumentVersion]:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("document.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_cat = category.strip().upper()
    if clean_cat not in DOCUMENT_CATEGORIES:
        raise InvalidInput("Invalid document category.")
    clean_title = title.strip()
    if not clean_title:
        raise InvalidInput("title is required.")
    if expiry_date is not None and effective_from is not None and expiry_date < effective_from:
        raise InvalidInput("expiry_date must be on or after effective_from.")
    if renewal_due_on is not None and expiry_date is not None and renewal_due_on > expiry_date:
        raise InvalidInput("renewal_due_on must be on or before expiry_date.")
    _validate_responsible_member(session, organization_id, school_id, responsible_membership_id)

    safe_name, validated_media, sha256_hex = validate_upload_content(filename, media_type, data)
    scan_status = get_malware_scanner().scan(data, validated_media)
    storage = get_storage_backend()
    storage_key = generate_opaque_storage_key(organization_id)

    storage.put_object(storage_key, data)
    track_new_object(session, storage, storage_key)
    try:
        doc = InstitutionalDocument(
            organization_id=organization_id,
            scope_type=ScopeType.SCHOOL.value,
            school_id=school_id,
            category=clean_cat,
            title=clean_title,
            issuing_authority=issuing_authority.strip() if issuing_authority else None,
            reference_number=reference_number.strip() if reference_number else None,
            issue_date=issue_date,
            effective_from=effective_from,
            expiry_date=expiry_date,
            renewal_due_on=renewal_due_on,
            renewal_reminder_days=renewal_reminder_days,
            responsible_membership_id=responsible_membership_id,
            retention_classification=retention_classification.strip() or "STANDARD_INSTITUTIONAL",
            current_version_number=1,
            verification_status="INSTITUTION_PROVIDED",
            conditions_text=conditions_text.strip() if conditions_text else None,
            status="ACTIVE",
            created_by_user_id=ctx.actor_user_id,
        )
        session.add(doc)
        session.flush()

        ver = InstitutionalDocumentVersion(
            organization_id=organization_id,
            document_id=doc.id,
            version_number=1,
            original_filename=filename[:255],
            display_filename=safe_name,
            storage_key=storage_key,
            media_type=validated_media,
            file_size_bytes=len(data),
            sha256_hex=sha256_hex,
            scan_status=scan_status,
            verification_status="INSTITUTION_PROVIDED",
            change_reason=change_reason.strip() or "Initial upload",
            uploaded_by_user_id=ctx.actor_user_id,
        )
        session.add(ver)
        session.flush()
        doc.current_version_id = ver.id
        session.flush()

        tenant_event(
            session,
            ctx,
            "institutional_document.created",
            doc,
            changes={"category": clean_cat, "school_id": school_id, "version": 1},
        )
        return doc, ver
    except Exception:
        # Compensating cleanup ONLY removes the newly created opaque object, never historical
        # files; a failed cleanup is logged as a recovery condition (F-36).
        compensate_object(storage, storage_key)
        raise


def upload_document_version(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    filename: str,
    media_type: str,
    data: bytes,
    change_reason: str,
    expiry_date: date | None = None,
    renewal_due_on: date | None = None,
) -> tuple[InstitutionalDocument, InstitutionalDocumentVersion]:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("document.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    doc = session.scalar(
        select(InstitutionalDocument)
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
        .with_for_update()
    )
    if doc is None:
        raise NotFound("Document not found.")
    if doc.row_version != expected_row_version:
        raise Conflict("Document was modified concurrently.")
    if doc.status != "ACTIVE":
        raise Conflict("Only ACTIVE documents can receive new versions.")
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")
    # Validate the resulting date range before any bytes are written, so an invalid range
    # is a 422 rather than a database CHECK failure (F-36).
    new_expiry = expiry_date if expiry_date is not None else doc.expiry_date
    new_due = renewal_due_on if renewal_due_on is not None else doc.renewal_due_on
    if new_expiry is not None and doc.effective_from is not None and new_expiry < doc.effective_from:
        raise InvalidInput("expiry_date must be on or after the document's effective_from.")
    if new_due is not None and new_expiry is not None and new_due > new_expiry:
        raise InvalidInput("renewal_due_on must be on or before expiry_date.")

    safe_name, validated_media, sha256_hex = validate_upload_content(filename, media_type, data)
    scan_status = get_malware_scanner().scan(data, validated_media)
    storage = get_storage_backend()
    storage_key = generate_opaque_storage_key(organization_id)
    new_ver_num = doc.current_version_number + 1

    storage.put_object(storage_key, data)
    track_new_object(session, storage, storage_key)
    try:
        ver = InstitutionalDocumentVersion(
            organization_id=organization_id,
            document_id=doc.id,
            version_number=new_ver_num,
            original_filename=filename[:255],
            display_filename=safe_name,
            storage_key=storage_key,
            media_type=validated_media,
            file_size_bytes=len(data),
            sha256_hex=sha256_hex,
            scan_status=scan_status,
            verification_status="INSTITUTION_PROVIDED",
            change_reason=clean_reason,
            uploaded_by_user_id=ctx.actor_user_id,
        )
        session.add(ver)
        session.flush()

        doc.current_version_id = ver.id
        doc.current_version_number = new_ver_num
        # New version MUST NOT silently inherit external verification from an earlier version.
        doc.verification_status = "INSTITUTION_PROVIDED"
        doc.verified_by_user_id = None
        doc.verified_at = None
        if expiry_date is not None:
            doc.expiry_date = expiry_date
        if renewal_due_on is not None:
            doc.renewal_due_on = renewal_due_on
        doc.row_version += 1
        session.flush()

        tenant_event(
            session,
            ctx,
            "institutional_document_version.created",
            ver,
            changes={"document_id": doc.id, "version_number": new_ver_num},
        )
        return doc, ver
    except Exception:
        compensate_object(storage, storage_key)
        raise


def verify_school_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    verification_status: str,
    verification_notes: str | None = None,
) -> InstitutionalDocument:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("document.verify", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_vs = verification_status.strip().upper()
    if clean_vs not in VERIFICATION_STATUSES:
        raise InvalidInput("Invalid verification_status.")
    doc = session.scalar(
        select(InstitutionalDocument)
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
        .with_for_update()
    )
    if doc is None:
        raise NotFound("Document not found.")
    if doc.row_version != expected_row_version:
        raise Conflict("Document was modified concurrently.")
    if doc.status != "ACTIVE":
        raise Conflict("Inactive or retired documents cannot be verified.")
    today = _school_local_today(session, organization_id, school_id)
    if doc.expiry_date is not None and doc.expiry_date < today:
        raise Conflict("Expired documents cannot be verified.")

    now = _utcnow()
    ver = session.scalar(
        select(InstitutionalDocumentVersion)
        .where(
            InstitutionalDocumentVersion.organization_id == organization_id,
            InstitutionalDocumentVersion.document_id == doc.id,
            InstitutionalDocumentVersion.id == doc.current_version_id,
        )
        .with_for_update()
    )
    if ver is None:
        raise Conflict("Document has no current version to verify.")
    require_consumable_version(ver.scan_status, purpose="verification")
    ver.verification_status = clean_vs
    ver.verified_by_user_id = ctx.actor_user_id
    ver.verified_at = now
    ver.row_version += 1

    doc.verification_status = clean_vs
    doc.verified_by_user_id = ctx.actor_user_id
    doc.verified_at = now
    doc.verification_notes = verification_notes.strip() if verification_notes else None
    doc.row_version += 1

    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_document.verified",
        doc,
        changes={"verification_status": clean_vs},
    )
    return doc


def download_school_document_bytes(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    document_id: int,
    *,
    version_id: int | None = None,
) -> tuple[InstitutionalDocumentVersion, bytes]:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    # Explicit separate download permission (never granted automatically via metadata/committee view).
    resolve(session, ctx).require("document.download", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    doc = session.scalar(
        select(InstitutionalDocument).where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
    )
    if doc is None:
        raise NotFound("Document not found.")

    target_ver_id = version_id or doc.current_version_id
    ver = session.scalar(
        select(InstitutionalDocumentVersion).where(
            InstitutionalDocumentVersion.organization_id == organization_id,
            InstitutionalDocumentVersion.document_id == doc.id,
            InstitutionalDocumentVersion.id == target_ver_id,
        )
    )
    if ver is None:
        raise NotFound("Document version not found.")
    require_consumable_version(ver.scan_status, purpose="download")

    raw = get_storage_backend().get_object(ver.storage_key)
    actual_sha = hashlib.sha256(raw).hexdigest()
    if actual_sha != ver.sha256_hex:
        raise Conflict("Stored document failed integrity checksum verification.")
    return ver, raw


def retire_school_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    change_reason: str,
) -> InstitutionalDocument:
    """Retire a document: it stops being current evidence, accepts no new versions and
    cannot be newly linked or verified. Versions, stored bytes, links and verification
    history are preserved unchanged (F-36)."""
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("document.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)
    clean_reason = change_reason.strip()
    if not clean_reason:
        raise InvalidInput("change_reason is required.")
    doc = session.scalar(
        select(InstitutionalDocument)
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
        .with_for_update()
    )
    if doc is None:
        raise NotFound("Document not found.")
    if doc.row_version != expected_row_version:
        raise Conflict("Document was modified concurrently.")
    if doc.status == "RETIRED":
        raise Conflict("Document is already retired.")
    doc.status = "RETIRED"
    doc.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_document.retired",
        doc,
        changes={"status": "RETIRED", "change_reason": clean_reason},
    )
    return doc


# ── SCH-022 & SCH-028 Evidence Links ────────────────────────────────────────────────────────


def link_document_to_affiliation(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    affiliation_id: int,
    *,
    document_id: int,
    document_version_id: int | None = None,
    link_role: str = "EVIDENCE",
) -> InstitutionalDocumentLink:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("school_regulatory.manage", school_id)
    access.require("document.view", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    aff = session.scalar(
        select(SchoolAffiliation).where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.id == affiliation_id,
        )
    )
    if aff is None:
        raise NotFound("School affiliation not found.")

    doc = session.scalar(
        select(InstitutionalDocument).where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
        .with_for_update(read=True)  # F-36: a link and a retirement cannot both commit
    )
    if doc is None:
        raise NotFound("Document not found in this School.")
    if doc.status != "ACTIVE":
        raise Conflict("Only ACTIVE documents can be linked.")
    ver_id = document_version_id or doc.current_version_id
    ver = session.scalar(
        select(InstitutionalDocumentVersion).where(
            InstitutionalDocumentVersion.organization_id == organization_id,
            InstitutionalDocumentVersion.document_id == doc.id,
            InstitutionalDocumentVersion.id == ver_id,
        )
    )
    if ver is None:
        raise NotFound("Document version not found.")
    require_consumable_version(ver.scan_status, purpose="evidence linking")
    clean_role = link_role.strip().upper()
    if clean_role not in LINK_ROLES:
        raise InvalidInput("Invalid link_role.")

    link = InstitutionalDocumentLink(
        organization_id=organization_id,
        school_id=school_id,
        document_id=doc.id,
        document_version_id=ver.id,
        resource_kind="SCHOOL_AFFILIATION",
        affiliation_id=aff.id,
        appointment_id=None,
        link_role=clean_role,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(link)
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_document_link.created",
        link,
        changes={"resource_kind": "SCHOOL_AFFILIATION", "affiliation_id": aff.id, "document_id": doc.id},
    )
    return link


def link_document_to_appointment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    body_id: int,
    appointment_id: int,
    *,
    document_id: int,
    document_version_id: int | None = None,
    link_role: str = "APPOINTMENT_LETTER",
) -> InstitutionalDocumentLink:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("committee.manage", school_id)
    access.require("document.view", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    body = session.scalar(
        select(InstitutionalBody).where(
            InstitutionalBody.organization_id == organization_id,
            InstitutionalBody.school_id == school_id,
            InstitutionalBody.id == body_id,
        )
    )
    if body is None:
        raise NotFound("Institutional body not found.")
    appt = session.scalar(
        select(InstitutionalAppointment).where(
            InstitutionalAppointment.organization_id == organization_id,
            InstitutionalAppointment.body_id == body_id,
            InstitutionalAppointment.id == appointment_id,
        )
    )
    if appt is None:
        raise NotFound("Appointment not found.")

    doc = session.scalar(
        select(InstitutionalDocument).where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == document_id,
        )
        .with_for_update(read=True)  # F-36: a link and a retirement cannot both commit
    )
    if doc is None:
        raise NotFound("Document not found in this School.")
    if doc.status != "ACTIVE":
        raise Conflict("Only ACTIVE documents can be linked.")
    ver_id = document_version_id or doc.current_version_id
    ver = session.scalar(
        select(InstitutionalDocumentVersion).where(
            InstitutionalDocumentVersion.organization_id == organization_id,
            InstitutionalDocumentVersion.document_id == doc.id,
            InstitutionalDocumentVersion.id == ver_id,
        )
    )
    if ver is None:
        raise NotFound("Document version not found.")
    require_consumable_version(ver.scan_status, purpose="evidence linking")
    clean_role = link_role.strip().upper()
    if clean_role not in LINK_ROLES:
        raise InvalidInput("Invalid link_role.")

    link = InstitutionalDocumentLink(
        organization_id=organization_id,
        school_id=school_id,
        document_id=doc.id,
        document_version_id=ver.id,
        resource_kind="INSTITUTIONAL_APPOINTMENT",
        affiliation_id=None,
        appointment_id=appt.id,
        link_role=clean_role,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(link)
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_document_link.created",
        link,
        changes={
            "resource_kind": "INSTITUTIONAL_APPOINTMENT",
            "appointment_id": appt.id,
            "document_id": doc.id,
        },
    )
    return link


def list_resource_document_links(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    resource_kind: str,
    affiliation_id: int | None = None,
    appointment_id: int | None = None,
    body_id: int | None = None,
) -> list[InstitutionalDocumentLink]:
    _enforce_school_ctx(ctx, school_id)
    if resource_kind == "SCHOOL_AFFILIATION":
        resolve(session, ctx).require("school_regulatory.view", school_id)
    else:
        resolve(session, ctx).require("committee.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    # The record named in the address must be this School's, or there is nothing to list.
    if resource_kind == "SCHOOL_AFFILIATION":
        parent = select(SchoolAffiliation.id).where(
            SchoolAffiliation.organization_id == organization_id,
            SchoolAffiliation.school_id == school_id,
            SchoolAffiliation.id == affiliation_id,
        )
        missing = "School affiliation not found."
    else:
        parent = (
            select(InstitutionalAppointment.id)
            .join(InstitutionalBody, InstitutionalBody.id == InstitutionalAppointment.body_id)
            .where(
                InstitutionalBody.organization_id == organization_id,
                InstitutionalBody.school_id == school_id,
                InstitutionalBody.id == body_id,
                InstitutionalAppointment.id == appointment_id,
            )
        )
        missing = "Institutional appointment not found."
    if session.scalar(parent) is None:
        raise NotFound(missing)

    stmt = select(InstitutionalDocumentLink).where(
        InstitutionalDocumentLink.organization_id == organization_id,
        InstitutionalDocumentLink.school_id == school_id,
        InstitutionalDocumentLink.resource_kind == resource_kind,
    )
    if affiliation_id is not None:
        stmt = stmt.where(InstitutionalDocumentLink.affiliation_id == affiliation_id)
    if appointment_id is not None:
        stmt = stmt.where(InstitutionalDocumentLink.appointment_id == appointment_id)
    return list(session.scalars(stmt.order_by(InstitutionalDocumentLink.id.desc())).all())
