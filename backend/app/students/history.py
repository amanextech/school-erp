"""A student's consolidated, bounded history at one school (STU-014).

This is a read model over the records that already own each fact; it creates no history table of its own and
offers no way to rewrite finalized history. A correction is always a new row in the record that owns it (a new
identity version holding the previous value, the reason and the actor; a new certificate version; a superseded
identifier), and each shows here as an event with those details.

The view is school-scoped: it reads this school's own records and the transfers this school is a party to. Another
school's records, enrollments or numbers are never read. Identity values (names, date of birth) are included only
for a caller who may also view students; everyone else sees that a version exists and when it was superseded.

Authorization rule (one, for every event): ``student_history.view`` opens the interface and nothing else. Each event
category is then shown only to a caller holding the permission that already governs that category elsewhere:

* identity versions, correction reasons and the actors who corrected: ``student.view`` (otherwise only that a version
  exists); school-record import provenance: ``student_import.view``;
* admission / GR numbers and number decisions: ``student_identifier.view``;
* enrollments, placements, subject enrollments and promotions (academic history): ``student_enrollment.view``;
* transfers, withdrawals and readmissions (and their reasons): ``student_lifecycle.view``;
* certificates and their versions: ``student_certificate.view``.

An event of a category the caller may not see is omitted, never blanked, and is not counted in ``total``.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.authz.context import AuthContext
from app.students import importer
from app.students._scope import begin, visible_student
from app.students.academic_ops_models import StudentSubjectEnrollment
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.lifecycle_models import (
    StudentCertificate,
    StudentCertificateVersion,
    StudentReadmission,
    StudentTransfer,
    StudentWithdrawal,
)
from app.students.models import StudentIdentityVersion, StudentSchoolRecord
from app.students.register_models import StudentIdentifier

VIEW = "student_history.view"
CATEGORY_PERMISSION = {
    "IDENTIFIER": "student_identifier.view",
    "ENROLLMENT": "student_enrollment.view",
    "PLACEMENT": "student_enrollment.view",
    "SUBJECT_ENROLLMENT": "student_enrollment.view",
    "PROMOTION": "student_enrollment.view",
    "TRANSFER": "student_lifecycle.view",
    "WITHDRAWAL": "student_lifecycle.view",
    "READMISSION": "student_lifecycle.view",
    "CERTIFICATE": "student_certificate.view",
    "CERTIFICATE_VERSION": "student_certificate.view",
}
MAX_LIMIT = 200
KINDS = (
    "IDENTITY_VERSION", "SCHOOL_RECORD", "ENROLLMENT", "PLACEMENT", "SUBJECT_ENROLLMENT", "IDENTIFIER", "TRANSFER",
    "PROMOTION", "WITHDRAWAL", "CERTIFICATE", "CERTIFICATE_VERSION", "READMISSION",
)


def _at(value: datetime | date | None) -> datetime:
    if value is None:
        return datetime.min
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, time.min)


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _event(kind: str, ref: int, at, school_id: int | None, **detail: Any) -> dict[str, Any]:
    return {
        "kind": kind, "id": ref, "at": _at(at), "school_id": school_id,
        "detail": {k: _iso(v) for k, v in detail.items()},
    }


def student_history(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    kinds: frozenset[str] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """(events oldest first, total). ``limit`` is capped; reading is always bounded."""
    _, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    show_identity = access.allows("student.view", school_id)
    limit = max(1, min(limit, MAX_LIMIT))
    org, sid = organization_id, student.id
    out: list[dict[str, Any]] = []

    def want(kind: str) -> bool:
        needed = CATEGORY_PERMISSION.get(kind)
        if needed is not None and not access.allows(needed, school_id):
            return False
        return kinds is None or kind in kinds

    show_provenance = access.allows("student_import.view", school_id)
    show_numbers = access.allows("student_identifier.view", school_id)

    if want("IDENTITY_VERSION"):
        for v in session.scalars(
            select(StudentIdentityVersion).where(
                StudentIdentityVersion.organization_id == org, StudentIdentityVersion.student_id == sid
            )
        ):
            detail: dict[str, Any] = {
                "version_number": v.version_number, "change_kind": v.change_kind,
                "superseded_at": v.superseded_at,
            }
            if show_identity:
                detail.update(
                    correction_reason=v.correction_reason, changed_by_user_id=v.changed_by_user_id,
                    full_name=v.full_name, date_of_birth=v.date_of_birth,
                )
            out.append(_event("IDENTITY_VERSION", v.id, v.created_at, None, **detail))
    if want("SCHOOL_RECORD"):
        records = list(
            session.scalars(
                select(StudentSchoolRecord).where(
                    StudentSchoolRecord.organization_id == org, StudentSchoolRecord.school_id == school_id,
                    StudentSchoolRecord.student_id == sid,
                )
            )
        )
        provenance = importer.import_provenance(session, org, [r.id for r in records])
        for r in records:
            job = provenance.get(r.id)
            out.append(
                _event(
                    "SCHOOL_RECORD", r.id, r.started_on, school_id, origin=r.origin, status=r.status,
                    started_on=r.started_on, ended_on=r.ended_on,
                    import_job_id=job[0] if job and show_provenance else None,
                    import_row=job[1] if job and show_provenance else None,
                )
            )
    if want("ENROLLMENT"):
        for e in session.scalars(
            select(StudentEnrollment).where(
                StudentEnrollment.organization_id == org, StudentEnrollment.school_id == school_id,
                StudentEnrollment.student_id == sid,
            )
        ):
            out.append(
                _event(
                    "ENROLLMENT", e.id, e.started_on, school_id, academic_year_id=e.academic_year_id,
                    status=e.status, started_on=e.started_on, ended_on=e.ended_on, end_reason=e.end_reason,
                )
            )
    if want("PLACEMENT"):
        for p in session.scalars(
            select(StudentEnrollmentPlacement).where(
                StudentEnrollmentPlacement.organization_id == org,
                StudentEnrollmentPlacement.school_id == school_id, StudentEnrollmentPlacement.student_id == sid,
            )
        ):
            out.append(
                _event(
                    "PLACEMENT", p.id, p.effective_from, school_id, enrollment_id=p.enrollment_id,
                    class_id=p.class_id, stream_id=p.stream_id, section_id=p.section_id, status=p.status,
                    effective_from=p.effective_from, effective_to=p.effective_to, reason=p.reason,
                )
            )
    if want("SUBJECT_ENROLLMENT"):
        for s in session.scalars(
            select(StudentSubjectEnrollment).where(
                StudentSubjectEnrollment.organization_id == org, StudentSubjectEnrollment.school_id == school_id,
                StudentSubjectEnrollment.student_id == sid,
            )
        ):
            out.append(
                _event(
                    "SUBJECT_ENROLLMENT", s.id, s.effective_from, school_id, enrollment_id=s.enrollment_id,
                    subject_id=s.subject_id, status=s.status, effective_from=s.effective_from,
                    effective_to=s.effective_to, reason=s.reason,
                )
            )
    if want("IDENTIFIER"):
        for i in session.scalars(
            select(StudentIdentifier).where(
                StudentIdentifier.organization_id == org, StudentIdentifier.school_id == school_id,
                StudentIdentifier.student_id == sid,
            )
        ):
            out.append(
                _event(
                    "IDENTIFIER", i.id, i.effective_on, school_id, registry=i.registry_type,
                    value=i.identifier_value, status=i.status, source=i.source, effective_on=i.effective_on,
                    superseded_on=i.superseded_on, replaces_identifier_id=i.replaces_identifier_id, reason=i.reason,
                    issued_by_user_id=i.issued_by_user_id,
                )
            )
    if want("TRANSFER"):
        for t in session.scalars(
            select(StudentTransfer).where(
                StudentTransfer.organization_id == org, StudentTransfer.student_id == sid,
                or_(StudentTransfer.source_school_id == school_id, StudentTransfer.destination_school_id == school_id),
            )
        ):
            out.append(
                _event(
                    "TRANSFER", t.id, t.created_at, school_id, status=t.status,
                    source_school_id=t.source_school_id, destination_school_id=t.destination_school_id,
                    effective_on=t.effective_on, reason=t.reason, decision_reason=t.decision_reason,
                )
            )
    if want("PROMOTION"):
        from app.students.lifecycle_models import StudentPromotionItem

        for p in session.scalars(
            select(StudentPromotionItem).where(
                StudentPromotionItem.organization_id == org, StudentPromotionItem.school_id == school_id,
                StudentPromotionItem.student_id == sid, StudentPromotionItem.execution_status == "PROMOTED",
            )
        ):
            out.append(
                _event(
                    "PROMOTION", p.id, p.executed_at or p.created_at, school_id, batch_id=p.batch_id,
                    source_class_id=p.source_class_id, target_class_id=p.target_class_id,
                    result_enrollment_id=p.result_enrollment_id,
                )
            )
    if want("WITHDRAWAL"):
        for w in session.scalars(
            select(StudentWithdrawal).where(
                StudentWithdrawal.organization_id == org, StudentWithdrawal.school_id == school_id,
                StudentWithdrawal.student_id == sid,
            )
        ):
            out.append(
                _event(
                    "WITHDRAWAL", w.id, w.created_at, school_id, leaving_on=w.leaving_on, reason=w.reason,
                    institutional_reference=w.institutional_reference,
                )
            )
    certificates = list(
        session.scalars(
            select(StudentCertificate).where(
                StudentCertificate.organization_id == org, StudentCertificate.school_id == school_id,
                StudentCertificate.student_id == sid,
            )
        )
    )
    if want("CERTIFICATE"):
        for c in certificates:
            out.append(
                _event(
                    "CERTIFICATE", c.id, c.created_at, school_id, certificate_type=c.certificate_type,
                    certificate_number=c.certificate_number, status=c.status,
                    current_version=c.current_version_number, void_reason=c.void_reason,
                )
            )
    if want("CERTIFICATE_VERSION") and certificates:
        for v in session.scalars(
            select(StudentCertificateVersion).where(
                StudentCertificateVersion.organization_id == org, StudentCertificateVersion.school_id == school_id,
                StudentCertificateVersion.student_id == sid,
            )
        ):
            out.append(
                _event(
                    "CERTIFICATE_VERSION", v.id, v.created_at, school_id, certificate_id=v.certificate_id,
                    version_number=v.version_number, version_kind=v.version_kind, reason=v.reason,
                    issued_by_user_id=v.issued_by_user_id, snapshot_sha256=v.snapshot_sha256,
                )
            )
    if want("READMISSION"):
        for r in session.scalars(
            select(StudentReadmission).where(
                StudentReadmission.organization_id == org, StudentReadmission.school_id == school_id,
                StudentReadmission.student_id == sid,
            )
        ):
            out.append(
                _event(
                    "READMISSION", r.id, r.created_at, school_id, previous_record_id=r.previous_record_id,
                    new_record_id=r.new_record_id, reason=r.reason,
                    admission_number_decision=r.admission_number_decision if show_numbers else None,
                )
            )
    out.sort(key=lambda e: (e["at"], e["kind"], e["id"]))
    return out[offset: offset + limit], len(out)
