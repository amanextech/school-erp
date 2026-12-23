"""Leaving and Transfer Certificates (STU-012): school configuration, numbered issuance and immutable versions.

What this module asserts and does not:

* It asserts no statutory format. A school configures which of a fixed set of student and school facts a
  certificate shows and records the reference of whoever approved that format; until a configuration is active
  nothing can be issued (``CERTIFICATE_CONFIG_REQUIRED``). Jurisdiction-specific wording stays the school's own
  ``notice_text``; compliance with any regulation is not claimed.
* Numbers come from the School Foundation numbering engine (reference type ``CERTIFICATE``), never from here.
* Every issuance and every correction writes a new immutable version holding the snapshot of what was printed,
  with its SHA-256. Later changes to the student's data never alter an issued version; a correction needs a
  reason and a higher permission, and keeps all earlier versions readable.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.academics.models import AcademicClass, AcademicYear
from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.numbering import service as num_service
from app.organizations.models import School
from app.students import enrollment as enr_svc
from app.students import register as register_svc
from app.students._scope import begin, live_identity, visible_student
from app.students.enrollment_models import StudentEnrollment
from app.students.lifecycle_models import (
    StudentCertificate,
    StudentCertificateConfig,
    StudentCertificateVersion,
    StudentTransfer,
    StudentWithdrawal,
)
from app.students.models import Student, StudentSchoolRecord
from app.students.service import _clean, _school_today, _utcnow

VIEW = "student_certificate.view"
ISSUE = "student_certificate.issue"
CORRECT = "student_certificate.correct"
CONFIGURE = "student_certificate.configure"

TYPES = ("LEAVING", "TRANSFER")
REQUIRED_FIELDS = ("student_name", "school_name", "left_on")
FIELDS = (
    "student_name", "date_of_birth", "school_name", "admission_number", "gr_number", "joined_on", "left_on",
    "leaving_reason", "departure_kind", "departure_reference", "last_class", "last_academic_year",
    "destination_school_name",
)


# --- configuration ---------------------------------------------------------------------------------------------


def _config(
    session: Session, organization_id: int, school_id: int, config_id: int, *, for_update: bool = False
) -> StudentCertificateConfig:
    query = select(StudentCertificateConfig).where(
        StudentCertificateConfig.organization_id == organization_id,
        StudentCertificateConfig.school_id == school_id,
        StudentCertificateConfig.id == config_id,
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Certificate configuration not found.")
    return row


def _clean_type(value: str) -> str:
    chosen = (value or "").strip().upper()
    if chosen not in TYPES:
        raise InvalidInput("certificate_type must be LEAVING or TRANSFER.")
    return chosen


def create_config(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    certificate_type: str,
    title: str,
    field_keys: list[str],
    notice_text: str | None,
) -> StudentCertificateConfig:
    begin(session, ctx, organization_id, school_id, CONFIGURE, write=True)
    kind = _clean_type(certificate_type)
    heading = _clean(title, "title", 160, required=True)
    keys = list(dict.fromkeys(field_keys or []))
    unknown = [k for k in keys if k not in FIELDS]
    if unknown:
        raise InvalidInput(f"Unknown certificate field: {unknown[0]}.")
    missing = [k for k in REQUIRED_FIELDS if k not in keys]
    if missing:
        raise InvalidInput(f"A certificate must show: {', '.join(REQUIRED_FIELDS)}.")
    row = StudentCertificateConfig(
        organization_id=organization_id, school_id=school_id, certificate_type=kind, title=heading,
        field_keys_json=json.dumps(keys), notice_text=_clean(notice_text, "notice_text", 500), status="DRAFT",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "student_certificate_config.created", row,
        changes={"certificate_type": kind, "fields": len(keys)}, school_id=school_id,
    )
    return row


def activate_config(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    config_id: int,
    *,
    approval_reference: str,
    expected_row_version: int,
) -> StudentCertificateConfig:
    """The explicit approval gate: the school records who approved this format (reference text, never verified here)."""
    begin(session, ctx, organization_id, school_id, CONFIGURE, write=True)
    row = _config(session, organization_id, school_id, config_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    reference = _clean(approval_reference, "approval_reference", 160, required=True)
    if row.status != "DRAFT":
        raise CodedConflict("Only a draft configuration can be activated.", reason="CONFIG_NOT_DRAFT")
    current = session.scalar(
        select(StudentCertificateConfig).where(
            StudentCertificateConfig.organization_id == organization_id,
            StudentCertificateConfig.school_id == school_id,
            StudentCertificateConfig.certificate_type == row.certificate_type,
            StudentCertificateConfig.status == "ACTIVE",
        ).with_for_update()
    )
    if current is not None:
        current.status = "RETIRED"
        session.flush()
    row.status = "ACTIVE"
    row.approval_reference = reference
    row.approved_by_user_id = ctx.actor_user_id
    row.approved_at = _utcnow()
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as error:
        raise CodedConflict("Another configuration was activated at the same time.", reason="CONFIG_CONFLICT") from error
    tenant_event(
        session, ctx, "student_certificate_config.activated", row,
        changes={"certificate_type": row.certificate_type, "approval_reference": "set",
                 "retired_config_id": current.id if current is not None else "none"},
        school_id=school_id,
    )
    return row


def retire_config(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, config_id: int, *, expected_row_version: int
) -> StudentCertificateConfig:
    begin(session, ctx, organization_id, school_id, CONFIGURE, write=True)
    row = _config(session, organization_id, school_id, config_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise CodedConflict("Only an active configuration can be retired.", reason="CONFIG_NOT_ACTIVE")
    row.status = "RETIRED"
    session.flush()
    tenant_event(session, ctx, "student_certificate_config.retired", row,
                 changes={"certificate_type": row.certificate_type}, school_id=school_id)
    return row


def list_configs(session: Session, ctx: AuthContext, organization_id: int, school_id: int) -> list[StudentCertificateConfig]:
    begin(session, ctx, organization_id, school_id, VIEW)
    return list(
        session.scalars(
            select(StudentCertificateConfig).where(
                StudentCertificateConfig.organization_id == organization_id,
                StudentCertificateConfig.school_id == school_id,
            ).order_by(StudentCertificateConfig.id)
        ).all()
    )


# --- issuance ---------------------------------------------------------------------------------------------------


def _active_config(session: Session, organization_id: int, school_id: int, kind: str) -> StudentCertificateConfig:
    row = session.scalar(
        select(StudentCertificateConfig).where(
            StudentCertificateConfig.organization_id == organization_id,
            StudentCertificateConfig.school_id == school_id,
            StudentCertificateConfig.certificate_type == kind,
            StudentCertificateConfig.status == "ACTIVE",
        )
    )
    if row is None:
        raise CodedConflict(
            f"The school has no approved {kind.lower()} certificate configuration; configure and approve one first.",
            reason="CERTIFICATE_CONFIG_REQUIRED",
        )
    return row


def _departure(
    session: Session, organization_id: int, record: StudentSchoolRecord
) -> tuple[str, StudentWithdrawal | None, StudentTransfer | None]:
    withdrawal = session.scalar(
        select(StudentWithdrawal).where(
            StudentWithdrawal.organization_id == organization_id, StudentWithdrawal.record_id == record.id
        )
    )
    if withdrawal is not None:
        return "WITHDRAWAL", withdrawal, None
    transfer = session.scalar(
        select(StudentTransfer).where(
            StudentTransfer.organization_id == organization_id,
            StudentTransfer.source_record_id == record.id,
            StudentTransfer.status == "COMPLETED",
        )
    )
    if transfer is not None:
        return "TRANSFER", None, transfer
    raise CodedConflict(
        "No withdrawal or completed transfer is recorded for this school record, so there is no departure to certify.",
        reason="NO_DEPARTURE_RECORDED",
    )


def _build_snapshot(
    session: Session,
    school: School,
    student: Student,
    record: StudentSchoolRecord,
    config: StudentCertificateConfig,
    departure: tuple[str, StudentWithdrawal | None, StudentTransfer | None],
) -> dict[str, Any]:
    """The values as they are now. Only the fields the school's configuration lists are included."""
    org = record.organization_id
    kind, withdrawal, transfer = departure
    identity = live_identity(session, org, student.id)
    entry = register_svc._entry_for_record(session, org, record.id)
    shown = register_svc.entry_view(session, entry) if entry is not None else None
    admission = shown.admission_number if shown is not None else None
    if admission is None:
        held = register_svc._current_identifier(session, org, record.id, "ADMISSION_NO")
        admission = held.identifier_value if held is not None else None
    last = session.scalar(
        select(StudentEnrollment).where(
            StudentEnrollment.organization_id == org,
            StudentEnrollment.student_school_record_id == record.id,
            StudentEnrollment.status.in_(("ACTIVE", "ENDED")),
        ).order_by(StudentEnrollment.started_on.desc(), StudentEnrollment.id.desc()).limit(1)
    )
    last_class = last_year = None
    if last is not None:
        placement = enr_svc._current_placement(session, org, last.id)
        if placement is None:
            from app.students.promotion import _latest_placement

            placement = _latest_placement(session, org, last.id)
        if placement is not None:
            last_class = session.scalar(
                select(AcademicClass.name).where(
                    AcademicClass.organization_id == org, AcademicClass.school_id == record.school_id,
                    AcademicClass.config_id == last.config_id, AcademicClass.id == placement.class_id,
                )
            )
        last_year = session.scalar(
            select(AcademicYear.year_code).where(
                AcademicYear.organization_id == org, AcademicYear.school_id == record.school_id,
                AcademicYear.id == last.academic_year_id,
            )
        )
    destination_name = None
    if transfer is not None:
        destination_name = session.scalar(
            select(School.legal_name).where(School.organization_id == org, School.id == transfer.destination_school_id)
        )
    values: dict[str, Any] = {
        "student_name": identity.full_name,
        "date_of_birth": identity.date_of_birth.isoformat() if identity.date_of_birth else None,
        "school_name": school.legal_name,
        "admission_number": admission,
        "gr_number": shown.gr_number if shown is not None else None,
        "joined_on": record.started_on.isoformat(),
        "left_on": record.ended_on.isoformat() if record.ended_on else None,
        "leaving_reason": withdrawal.reason if withdrawal is not None else transfer.reason,
        "departure_kind": kind,
        "departure_reference": withdrawal.institutional_reference if withdrawal is not None else f"TRANSFER-{transfer.id}",
        "last_class": last_class,
        "last_academic_year": last_year,
        "destination_school_name": destination_name,
    }
    wanted = json.loads(config.field_keys_json)
    return {
        "certificate_type": config.certificate_type,
        "title": config.title,
        "notice_text": config.notice_text,
        "fields": {key: values[key] for key in wanted},
    }


def _hash(snapshot: dict[str, Any]) -> tuple[str, str]:
    text = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def _certificate(
    session: Session, organization_id: int, school_id: int, student_id: int, certificate_id: int, *, for_update: bool = False
) -> StudentCertificate:
    query = select(StudentCertificate).where(
        StudentCertificate.organization_id == organization_id,
        StudentCertificate.school_id == school_id,
        StudentCertificate.student_id == student_id,
        StudentCertificate.id == certificate_id,
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Certificate not found.")
    return row


def issue_certificate(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    certificate_type: str,
) -> tuple[StudentCertificate, StudentCertificateVersion]:
    school, _ = begin(session, ctx, organization_id, school_id, ISSUE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    kind = _clean_type(certificate_type)
    record = session.scalar(
        select(StudentSchoolRecord).where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student.id,
        ).order_by(StudentSchoolRecord.id.desc()).limit(1).with_for_update()
    )
    if record is None or record.status != "ENDED":
        raise CodedConflict("A certificate is issued only after the student has left the school.",
                            reason="STUDENT_NOT_DEPARTED")
    existing = session.scalar(
        select(StudentCertificate).where(
            StudentCertificate.organization_id == organization_id,
            StudentCertificate.record_id == record.id,
            StudentCertificate.certificate_type == kind,
        )
    )
    if existing is not None:
        raise CodedConflict(
            "This certificate has already been issued; correct or reissue it instead.", reason="CERTIFICATE_EXISTS"
        )
    departure = _departure(session, organization_id, record)
    config = _active_config(session, organization_id, school_id, kind)
    today = _school_today(school)
    scheme = register_svc.effective_scheme(session, organization_id, school_id, "CERTIFICATE", today)
    if scheme is None:
        raise CodedConflict(
            "The school has no active CERTIFICATE numbering scheme.", reason="NUMBERING_SCHEME_REQUIRED"
        )
    allocation = num_service.allocate_reference_number(
        session, ctx, organization_id, school_id,
        scheme_id=scheme.id, idempotency_key=f"stu-cert-{record.id}-{kind}", resource_kind="STUDENT_CERTIFICATE",
        resource_id=record.id, as_of=today, authorizing_permission=ISSUE,
    )
    snapshot = _build_snapshot(session, school, student, record, config, departure)
    snapshot["meta"] = {"certificate_number": allocation.allocated_value, "version": 1, "issued_on": today.isoformat()}
    text, digest = _hash(snapshot)
    _, withdrawal, transfer = departure
    row = StudentCertificate(
        organization_id=organization_id, school_id=school_id, student_id=student.id, record_id=record.id,
        certificate_type=kind, departure_kind=departure[0],
        withdrawal_id=withdrawal.id if withdrawal else None, transfer_id=transfer.id if transfer else None,
        config_id=config.id, allocation_id=allocation.id, certificate_number=allocation.allocated_value,
        status="ISSUED", current_version_number=1, issued_on=today, issued_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as error:
        raise CodedConflict("This certificate has already been issued.", reason="CERTIFICATE_EXISTS") from error
    version = StudentCertificateVersion(
        organization_id=organization_id, school_id=school_id, student_id=student.id, certificate_id=row.id,
        version_number=1, version_kind="ISSUE", snapshot_json=text, snapshot_sha256=digest, issued_on=today,
        issued_by_user_id=ctx.actor_user_id,
    )
    session.add(version)
    session.flush()
    tenant_event(
        session, ctx, "student_certificate.issued", row,
        changes={"certificate_type": kind, "departure_kind": departure[0], "certificate_number": row.certificate_number,
                 "version": 1, "snapshot_sha256": digest},
        school_id=school_id,
    )
    return row, version


def amend_certificate(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    certificate_id: int,
    *,
    kind: str,
    reason: str,
    expected_row_version: int,
) -> tuple[StudentCertificate, StudentCertificateVersion]:
    """Add the next version (CORRECTION or REISSUE) from the data as it stands now. Earlier versions stay."""
    school, _ = begin(session, ctx, organization_id, school_id, CORRECT, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    row = _certificate(session, organization_id, school_id, student.id, certificate_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    chosen = (kind or "").strip().upper()
    if chosen not in ("CORRECTION", "REISSUE"):
        raise InvalidInput("kind must be CORRECTION or REISSUE.")
    why = _clean(reason, "reason", 240, required=True)
    if row.status != "ISSUED":
        raise CodedConflict("A voided certificate cannot be changed.", reason="CERTIFICATE_VOIDED")
    record = session.get(StudentSchoolRecord, row.record_id)
    config = session.scalar(
        select(StudentCertificateConfig).where(
            StudentCertificateConfig.organization_id == organization_id, StudentCertificateConfig.id == row.config_id
        )
    )
    # A new version keeps the configuration the certificate was issued under, unless the school has approved a newer one.
    active = session.scalar(
        select(StudentCertificateConfig).where(
            StudentCertificateConfig.organization_id == organization_id,
            StudentCertificateConfig.school_id == school_id,
            StudentCertificateConfig.certificate_type == row.certificate_type,
            StudentCertificateConfig.status == "ACTIVE",
        )
    )
    use = active or config
    departure = _departure(session, organization_id, record)
    snapshot = _build_snapshot(session, school, student, record, use, departure)
    number = row.current_version_number + 1
    today = _school_today(school)
    snapshot["meta"] = {"certificate_number": row.certificate_number, "version": number, "issued_on": today.isoformat(),
                        "kind": chosen}
    text, digest = _hash(snapshot)
    version = StudentCertificateVersion(
        organization_id=organization_id, school_id=school_id, student_id=student.id, certificate_id=row.id,
        version_number=number, version_kind=chosen, reason=why, snapshot_json=text, snapshot_sha256=digest,
        issued_on=today, issued_by_user_id=ctx.actor_user_id,
    )
    session.add(version)
    row.current_version_number = number
    session.flush()
    tenant_event(
        session, ctx, "student_certificate.amended", row,
        changes={"kind": chosen, "version": number, "reason": "set", "snapshot_sha256": digest},
        school_id=school_id,
    )
    return row, version


def void_certificate(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    certificate_id: int,
    *,
    reason: str,
    expected_row_version: int,
) -> StudentCertificate:
    begin(session, ctx, organization_id, school_id, CORRECT, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    row = _certificate(session, organization_id, school_id, student.id, certificate_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    why = _clean(reason, "reason", 240, required=True)
    if row.status != "ISSUED":
        raise CodedConflict("The certificate is already voided.", reason="CERTIFICATE_VOIDED")
    row.status = "VOIDED"
    row.void_reason = why
    session.flush()
    tenant_event(session, ctx, "student_certificate.voided", row,
                 changes={"certificate_number": row.certificate_number, "reason": "set"}, school_id=school_id)
    return row


# --- retrieval --------------------------------------------------------------------------------------------------


def list_certificates(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[StudentCertificate]:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    return list(
        session.scalars(
            select(StudentCertificate).where(
                StudentCertificate.organization_id == organization_id,
                StudentCertificate.school_id == school_id,
                StudentCertificate.student_id == student.id,
            ).order_by(StudentCertificate.id)
        ).all()
    )


def get_certificate(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    certificate_id: int,
    *,
    version: int | None,
) -> tuple[StudentCertificate, StudentCertificateVersion, list[StudentCertificateVersion]]:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    row = _certificate(session, organization_id, school_id, student.id, certificate_id)
    versions = list(
        session.scalars(
            select(StudentCertificateVersion).where(
                StudentCertificateVersion.organization_id == organization_id,
                StudentCertificateVersion.certificate_id == row.id,
            ).order_by(StudentCertificateVersion.version_number)
        ).all()
    )
    wanted = row.current_version_number if version is None else version
    chosen = next((v for v in versions if v.version_number == wanted), None)
    if chosen is None:
        raise NotFound("Certificate version not found.")
    return row, chosen, versions
