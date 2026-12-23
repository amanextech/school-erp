"""Private student documents (STU-002).

Ownership and visibility are the student's (see ``_scope``). Upload validation, malware
scanning, storage and the scan gate are the shared ones in ``app.documents.storage``; only
the metadata tables are the student's own, because the institutional document tables are
school compliance records (fixed categories, links to affiliations and appointments).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.documents.storage import (
    compensate_object,
    generate_opaque_storage_key,
    get_malware_scanner,
    get_storage_backend,
    require_consumable_version,
    track_new_object,
    validate_upload_content,
)
from app.errors import ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.students._scope import begin, history_cutoff, visible_student
from app.students.models import (
    DOCUMENT_CATEGORIES,
    Student,
    StudentDocument,
    StudentDocumentVersion,
)

VERIFICATION_STATUSES = frozenset({"INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"})


def _document(
    session: Session,
    organization_id: int,
    student: Student,
    document_id: int,
    *,
    for_update: bool = False,
    cutoff: datetime | None = None,
) -> StudentDocument:
    """The document, only if it belongs to this student: no cross-student enumeration.

    ``cutoff`` is set for a school whose record has ended: it then sees only documents created in its own period."""
    query = select(StudentDocument).where(
        StudentDocument.organization_id == organization_id,
        StudentDocument.student_id == student.id,
        StudentDocument.id == document_id,
    )
    if cutoff is not None:
        query = query.where(StudentDocument.created_at < cutoff)
    if for_update:
        query = query.with_for_update()
    doc = session.scalar(query)
    if doc is None:
        raise NotFound("Document not found.")
    return doc


def _store(
    session: Session, organization_id: int, filename: str, media_type: str, data: bytes
):
    safe_name, media, sha = validate_upload_content(filename, media_type, data)
    scan_status = get_malware_scanner().scan(data, media)
    storage = get_storage_backend()
    key = generate_opaque_storage_key(organization_id)
    storage.put_object(key, data)
    track_new_object(session, storage, key)
    return storage, key, safe_name, media, sha, scan_status


def upload_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    category: str,
    title: str,
    filename: str,
    media_type: str,
    data: bytes,
    change_reason: str = "Initial upload",
) -> tuple[StudentDocument, StudentDocumentVersion]:
    begin(session, ctx, organization_id, school_id, "student_document.manage", write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True)
    if student.status != "ACTIVE":
        raise Conflict("An inactive student's record is final.")
    cat = category.strip().upper()
    if cat not in DOCUMENT_CATEGORIES:
        raise InvalidInput("Invalid document category.")
    clean_title = " ".join(title.split())
    if not clean_title or len(clean_title) > 200:
        raise InvalidInput("title must be 1-200 characters.")
    storage, key, safe_name, media, sha, scan_status = _store(
        session, organization_id, filename, media_type, data
    )
    try:
        doc = StudentDocument(
            organization_id=organization_id,
            student_id=student.id,
            category=cat,
            title=clean_title,
            status="ACTIVE",
            current_version_number=1,
            verification_status="INSTITUTION_PROVIDED",
            created_by_user_id=ctx.actor_user_id,
        )
        session.add(doc)
        session.flush()
        version = StudentDocumentVersion(
            organization_id=organization_id,
            student_id=student.id,
            document_id=doc.id,
            version_number=1,
            original_filename=filename[:255],
            display_filename=safe_name,
            storage_key=key,
            media_type=media,
            file_size_bytes=len(data),
            sha256_hex=sha,
            scan_status=scan_status,
            change_reason=" ".join(change_reason.split()) or "Initial upload",
            uploaded_by_user_id=ctx.actor_user_id,
        )
        session.add(version)
        session.flush()
        doc.current_version_id = version.id
        session.flush()
        tenant_event(
            session, ctx, "student_document.created", doc,
            changes={"category": cat, "version": 1}, school_id=school_id,
        )
        return doc, version
    except Exception:
        compensate_object(storage, key)
        raise


def upload_version(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    filename: str,
    media_type: str,
    data: bytes,
    change_reason: str,
) -> tuple[StudentDocument, StudentDocumentVersion]:
    begin(session, ctx, organization_id, school_id, "student_document.manage", write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True)
    doc = _document(session, organization_id, student, document_id, for_update=True)
    if doc.row_version != expected_row_version:
        raise ConcurrentUpdate("The document was changed by someone else.")
    if doc.status != "ACTIVE":
        raise Conflict("A retired document cannot receive new versions.")
    reason = " ".join(change_reason.split())
    if not reason or len(reason) > 500:
        raise InvalidInput("change_reason must be 1-500 characters.")
    storage, key, safe_name, media, sha, scan_status = _store(
        session, organization_id, filename, media_type, data
    )
    try:
        number = doc.current_version_number + 1
        version = StudentDocumentVersion(
            organization_id=organization_id,
            student_id=student.id,
            document_id=doc.id,
            version_number=number,
            original_filename=filename[:255],
            display_filename=safe_name,
            storage_key=key,
            media_type=media,
            file_size_bytes=len(data),
            sha256_hex=sha,
            scan_status=scan_status,
            change_reason=reason,
            uploaded_by_user_id=ctx.actor_user_id,
        )
        session.add(version)
        session.flush()
        doc.current_version_id = version.id
        doc.current_version_number = number
        doc.verification_status = "INSTITUTION_PROVIDED"  # new content is not yet verified
        doc.verified_by_user_id = None
        doc.verified_at = None
        session.flush()
        tenant_event(
            session, ctx, "student_document.version_added", doc,
            changes={"version": number}, school_id=school_id,
        )
        return doc, version
    except Exception:
        compensate_object(storage, key)
        raise


def list_documents(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[StudentDocument]:
    begin(session, ctx, organization_id, school_id, "student_document.view", confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    cutoff = history_cutoff(session, organization_id, school_id, student.id)
    query = select(StudentDocument).where(
        StudentDocument.organization_id == organization_id,
        StudentDocument.student_id == student.id,
    )
    if cutoff is not None:
        query = query.where(StudentDocument.created_at < cutoff)
    return list(session.scalars(query.order_by(StudentDocument.id)))


def get_document(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, document_id: int
) -> tuple[StudentDocument, list[StudentDocumentVersion]]:
    begin(session, ctx, organization_id, school_id, "student_document.view", confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    cutoff = history_cutoff(session, organization_id, school_id, student.id)
    doc = _document(session, organization_id, student, document_id, cutoff=cutoff)
    query = select(StudentDocumentVersion).where(
        StudentDocumentVersion.organization_id == organization_id,
        StudentDocumentVersion.document_id == doc.id,
    )
    if cutoff is not None:
        query = query.where(StudentDocumentVersion.created_at < cutoff)
    versions = list(session.scalars(query.order_by(StudentDocumentVersion.version_number)))
    return doc, versions


def download_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    *,
    version_id: int | None = None,
) -> tuple[StudentDocumentVersion, bytes]:
    """Separate permission from viewing metadata; every download is audited."""
    begin(session, ctx, organization_id, school_id, "student_document.download", confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    cutoff = history_cutoff(session, organization_id, school_id, student.id)
    doc = _document(session, organization_id, student, document_id, cutoff=cutoff)
    target = version_id or doc.current_version_id
    version_query = select(StudentDocumentVersion).where(
        StudentDocumentVersion.organization_id == organization_id,
        StudentDocumentVersion.document_id == doc.id,
        StudentDocumentVersion.id == target,
    )
    if cutoff is not None:  # an ended school's default is the latest version it was responsible for
        if version_id is None:
            version_query = select(StudentDocumentVersion).where(
                StudentDocumentVersion.organization_id == organization_id,
                StudentDocumentVersion.document_id == doc.id,
                StudentDocumentVersion.created_at < cutoff,
            ).order_by(StudentDocumentVersion.version_number.desc()).limit(1)
        else:
            version_query = version_query.where(StudentDocumentVersion.created_at < cutoff)
    version = session.scalar(version_query)
    if version is None:
        raise NotFound("Document version not found.")
    require_consumable_version(version.scan_status, purpose="download")
    raw = get_storage_backend().get_object(version.storage_key)
    if hashlib.sha256(raw).hexdigest() != version.sha256_hex:
        raise Conflict("Stored document failed integrity checksum verification.")
    tenant_event(
        session, ctx, "student_document.downloaded", doc,
        changes={"version": version.version_number, "historical_access": cutoff is not None}, school_id=school_id,
    )
    return version, raw


def verify_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    *,
    expected_row_version: int,
    verification_status: str,
) -> StudentDocument:
    begin(session, ctx, organization_id, school_id, "student_document.verify", write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True)
    doc = _document(session, organization_id, student, document_id, for_update=True)
    if verification_status not in VERIFICATION_STATUSES:
        raise InvalidInput("Invalid verification status.")
    if doc.row_version != expected_row_version:
        raise ConcurrentUpdate("The document was changed by someone else.")
    if doc.status != "ACTIVE":
        raise Conflict("A retired document cannot be verified.")
    current = session.get(StudentDocumentVersion, doc.current_version_id)
    require_consumable_version(current.scan_status, purpose="verification")
    doc.verification_status = verification_status
    unverified = verification_status == "INSTITUTION_PROVIDED"
    doc.verified_by_user_id = None if unverified else ctx.actor_user_id
    doc.verified_at = None if unverified else datetime.now(UTC).replace(tzinfo=None)
    session.flush()
    tenant_event(
        session, ctx, "student_document.verified", doc,
        changes={"verification_status": verification_status}, school_id=school_id,
    )
    return doc


def retire_document(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    document_id: int,
    *,
    expected_row_version: int,
) -> StudentDocument:
    """Retiring hides a document from normal use. Versions and bytes are kept."""
    begin(session, ctx, organization_id, school_id, "student_document.manage", write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True)
    doc = _document(session, organization_id, student, document_id, for_update=True)
    if doc.row_version != expected_row_version:
        raise ConcurrentUpdate("The document was changed by someone else.")
    if doc.status == "RETIRED":
        raise Conflict("The document is already retired.")
    doc.status = "RETIRED"
    session.flush()
    tenant_event(session, ctx, "student_document.retired", doc, school_id=school_id)
    return doc
