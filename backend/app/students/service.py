"""Student identity, personal details, corrections and school relationships.

STU-001 (canonical identity), STU-002 (personal details), STU-024 (correction). Callers own
the transaction (``service_transaction``). Audit rows record which fields changed, never the
values: identity values live in ``student_identity_version`` behind the student permissions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, Conflict, InvalidInput
from app.organizations.timezones import INSTITUTION_TIMEZONE, local_date_for_timezone
from app.students import duplicates
from app.students._scope import begin, live_identity, restriction_conditions, visible_student
from app.students.enrollment_models import StudentEnrollment
from app.students.models import (
    GENDERS,
    Student,
    StudentIdentityVersion,
    StudentPersonalDetail,
    StudentSchoolRecord,
    StudentSensitiveDetail,
)

UNSET: Any = object()
_BLOOD_GROUPS = frozenset({"A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"})
_MIN_YEAR = 1900
_PHONE = re.compile(r"^\+?[0-9][0-9 ()-]{5,29}$")


@dataclass
class StudentView:
    student: Student
    identity: StudentIdentityVersion
    record_status: str



def _school_today(school):
    """The school's local calendar date; a school without its own zone follows Indian Standard Time."""
    return local_date_for_timezone(school.timezone or INSTITUTION_TIMEZONE)


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _clean(value: str | None, label: str, max_len: int, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise InvalidInput(f"{label} is required.")
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        if required:
            raise InvalidInput(f"{label} is required.")
        return None
    if len(cleaned) > max_len:
        raise InvalidInput(f"{label} must be at most {max_len} characters.")
    return cleaned


def _check_dob(value: date | None, school_today: date) -> date | None:
    if value is None:
        return None
    if value.year < _MIN_YEAR or value > school_today:
        raise InvalidInput("date_of_birth is outside the plausible range.")
    return value


def _view(session: Session, student: Student, school_id: int) -> StudentView:
    record_status = session.scalar(
        select(StudentSchoolRecord.status)
        .where(
            StudentSchoolRecord.organization_id == student.organization_id,
            StudentSchoolRecord.student_id == student.id,
            StudentSchoolRecord.school_id == school_id,
        )
        .order_by(StudentSchoolRecord.id.desc())
        .limit(1)
    )
    return StudentView(student, live_identity(session, student.organization_id, student.id), record_status)


# --- STU-001: creation, reading, school relationship ---


def create_student(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    full_name: str,
    given_name: str | None = None,
    family_name: str | None = None,
    preferred_name: str | None = None,
    date_of_birth: date | None = None,
    duplicate_acknowledgement_reason: str | None = None,
) -> StudentView:
    # The school row is locked so that screening and creation are one step per school.
    school, access = begin(
        session, ctx, organization_id, school_id, "student.manage", write=True, lock_school=True
    )
    today = _school_today(school)
    name = _clean(full_name, "full_name", 160, required=True)
    given = _clean(given_name, "given_name", 100)
    family = _clean(family_name, "family_name", 100)
    preferred = _clean(preferred_name, "preferred_name", 100)
    dob = _check_dob(date_of_birth, today)

    candidates = duplicates.find_candidates(session, organization_id, school_id, name, dob)
    reason = _clean(duplicate_acknowledgement_reason, "duplicate_acknowledgement_reason", 500)
    if candidates:
        if reason is None:
            raise Conflict(
                "Possible duplicate students exist at this school. Run the duplicate check "
                "and resubmit with duplicate_acknowledgement_reason."
            )
        # Saying "these are different people" is itself a review decision.
        access.require("student_duplicate.review", school_id)

    student = Student(
        organization_id=organization_id,
        origin_school_id=school_id,
        status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(student)
    session.flush()
    identity = StudentIdentityVersion(
        organization_id=organization_id,
        student_id=student.id,
        version_number=1,
        full_name=name,
        given_name=given,
        family_name=family,
        preferred_name=preferred,
        date_of_birth=dob,
        change_kind="INITIAL",
        changed_by_user_id=ctx.actor_user_id,
    )
    record = StudentSchoolRecord(
        organization_id=organization_id,
        student_id=student.id,
        school_id=school_id,
        status="ACTIVE",
        origin="CREATED",
        started_on=today,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add_all([identity, record])
    session.flush()
    if candidates:
        duplicates.record_not_duplicate(session, ctx, school_id, student, candidates, reason)
    tenant_event(
        session,
        ctx,
        "student.created",
        student,
        changes={"school_id": school_id, "identity_version": 1, "duplicate_acknowledged": bool(candidates)},
        school_id=school_id,
    )
    return StudentView(student, identity, "ACTIVE")


def get_student(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> tuple[StudentView, StudentPersonalDetail | None]:
    begin(session, ctx, organization_id, school_id, "student.view", confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    personal = session.scalar(
        select(StudentPersonalDetail).where(
            StudentPersonalDetail.organization_id == organization_id,
            StudentPersonalDetail.student_id == student.id,
        )
    )
    return _view(session, student, school_id), personal


def list_students(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    q: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[StudentView], int]:
    begin(session, ctx, organization_id, school_id, "student.view", confined=True)
    visible = (
        select(StudentSchoolRecord.student_id)
        .where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.school_id == school_id,
        )
        .distinct()
    )
    conditions = [
        Student.organization_id == organization_id,
        Student.id.in_(visible),
        *restriction_conditions(session, organization_id, school_id, Student.id),
        StudentIdentityVersion.organization_id == Student.organization_id,
        StudentIdentityVersion.student_id == Student.id,
        StudentIdentityVersion.superseded_at.is_(None),
    ]
    if status:
        conditions.append(Student.status == status)
    if q and q.strip():
        needle = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(StudentIdentityVersion.full_name.like(f"%{needle}%", escape="\\"))
    total = session.scalar(
        select(func.count()).select_from(Student, StudentIdentityVersion).where(*conditions)
    )
    rows = session.execute(
        select(Student, StudentIdentityVersion)
        .where(*conditions)
        .order_by(StudentIdentityVersion.full_name, Student.id)
        .limit(max(1, min(limit, 200)))
        .offset(max(0, offset))
    ).all()
    return [_view(session, s, school_id) for s, _ in rows], int(total or 0)


def end_school_record(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> StudentSchoolRecord:
    """The school stops having a live relationship with the student (history is kept)."""
    school, _ = begin(session, ctx, organization_id, school_id, "student.manage", write=True, confined=True)
    student = visible_student(
        session, organization_id, school_id, student_id, write=True, for_update=True
    )
    record = session.scalar(
        select(StudentSchoolRecord).where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.student_id == student.id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.status == "ACTIVE",
        )
    )
    if session.scalar(
        select(StudentEnrollment.id).where(
            StudentEnrollment.organization_id == organization_id,
            StudentEnrollment.student_school_record_id == record.id,
            StudentEnrollment.status.in_(("ACTIVE", "PLANNED")),
        )
    ) is not None:
        raise CodedConflict(
            "The student has an active academic enrollment; end it before ending the school record.",
            reason="ENROLLMENT_ACTIVE",
        )
    record.status = "ENDED"
    record.ended_on = max(record.started_on, _school_today(school))
    session.flush()
    tenant_event(
        session, ctx, "student_school_record.ended", record,
        changes={"student_id": student.id}, school_id=school_id,
    )
    return record


def readmit_student(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> StudentSchoolRecord:
    """Readmission reuses the existing identity: a new live record at a school that already
    has an ended one. Another school's student is not reachable from here (STU-016)."""
    school, _ = begin(session, ctx, organization_id, school_id, "student.manage", write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    if student.status != "ACTIVE":
        raise Conflict("An inactive student cannot be readmitted.")
    live = session.scalar(
        select(StudentSchoolRecord.id).where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.student_id == student.id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.status == "ACTIVE",
        )
    )
    if live is not None:
        raise Conflict("The student already has a live record at this school.")
    return open_record(session, ctx, school, student, origin="READMISSION", started_on=_school_today(school))


def open_record(
    session: Session, ctx: AuthContext, school, student: Student, *, origin: str, started_on: date
) -> StudentSchoolRecord:
    """A new live relationship between a school and an existing student (readmission or transfer).
    The caller has locked the student and checked that no live record exists."""
    record = StudentSchoolRecord(
        organization_id=student.organization_id,
        student_id=student.id,
        school_id=school.id,
        status="ACTIVE",
        origin=origin,
        started_on=started_on,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(record)
    session.flush()
    tenant_event(
        session, ctx, f"student_school_record.{'readmitted' if origin == 'READMISSION' else 'transferred_in'}",
        record, changes={"student_id": student.id}, school_id=school.id,
    )
    return record


# --- STU-002: personal and sensitive details ---


def update_personal_details(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    expected_row_version: int | None,
    gender: Any = UNSET,
    contact_phone: Any = UNSET,
    contact_email: Any = UNSET,
    address: Any = UNSET,
) -> StudentPersonalDetail:
    begin(session, ctx, organization_id, school_id, "student.manage", write=True, confined=True)
    student = visible_student(
        session, organization_id, school_id, student_id, write=True, for_update=True
    )
    if student.status != "ACTIVE":
        raise Conflict("An inactive student's record is final.")
    row = session.scalar(
        select(StudentPersonalDetail).where(
            StudentPersonalDetail.organization_id == organization_id,
            StudentPersonalDetail.student_id == student.id,
        )
    )
    wanted: dict[str, Any] = {}
    if gender is not UNSET:
        value = _clean(gender, "gender", 24)
        if value is not None and value not in GENDERS:
            raise InvalidInput("gender must be FEMALE, MALE, OTHER or UNDISCLOSED.")
        wanted["gender"] = value
    if contact_phone is not UNSET:
        value = _clean(contact_phone, "contact_phone", 32)
        if value is not None and not _PHONE.fullmatch(value):
            raise InvalidInput("contact_phone is not a valid phone number.")
        wanted["contact_phone"] = value
    if contact_email is not UNSET:
        value = _clean(contact_email, "contact_email", 254)
        if value is not None and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise InvalidInput("contact_email is not a valid email address.")
        wanted["contact_email"] = value
    if address is not UNSET:
        if address is not None and (not isinstance(address, dict) or len(str(address)) > 1000):
            raise InvalidInput("address must be a small object.")
        wanted["address_json"] = address or None
    if not wanted:
        raise InvalidInput("Nothing to change.")

    if row is None:
        if expected_row_version is not None:
            raise ConcurrentUpdate("The record was changed by someone else.")
        row = StudentPersonalDetail(
            organization_id=organization_id, student_id=student.id, updated_by_user_id=ctx.actor_user_id
        )
        for name, value in wanted.items():
            setattr(row, name, value)
        session.add(row)
        session.flush()
        action = "student_personal_detail.created"
        changed = sorted(wanted)
    else:
        if expected_row_version is None or row.row_version != expected_row_version:
            raise ConcurrentUpdate("The record was changed by someone else.")
        changed = sorted(n for n, v in wanted.items() if getattr(row, n) != v)
        if not changed:
            return row
        for name in changed:
            setattr(row, name, wanted[name])
        row.updated_by_user_id = ctx.actor_user_id
        session.flush()
        action = "student_personal_detail.updated"
    tenant_event(
        session, ctx, action, row,
        changes={name: "changed" for name in changed}, school_id=school_id,
    )
    return row


def read_sensitive_details(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> StudentSensitiveDetail | None:
    """Reading is recorded: an audit row is written, with no values in it."""
    begin(session, ctx, organization_id, school_id, "student_sensitive.view", confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    row = session.scalar(
        select(StudentSensitiveDetail).where(
            StudentSensitiveDetail.organization_id == organization_id,
            StudentSensitiveDetail.student_id == student.id,
        )
    )
    tenant_event(
        session, ctx, "student_sensitive_detail.viewed", student,
        changes={"present": row is not None}, school_id=school_id,
    )
    return row


def update_sensitive_details(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    expected_row_version: int | None,
    blood_group: Any = UNSET,
    special_needs_note: Any = UNSET,
) -> StudentSensitiveDetail:
    begin(session, ctx, organization_id, school_id, "student_sensitive.manage", write=True, confined=True)
    student = visible_student(
        session, organization_id, school_id, student_id, write=True, for_update=True
    )
    if student.status != "ACTIVE":
        raise Conflict("An inactive student's record is final.")
    row = session.scalar(
        select(StudentSensitiveDetail).where(
            StudentSensitiveDetail.organization_id == organization_id,
            StudentSensitiveDetail.student_id == student.id,
        )
    )
    wanted: dict[str, Any] = {}
    if blood_group is not UNSET:
        value = _clean(blood_group, "blood_group", 3)
        if value is not None and value not in _BLOOD_GROUPS:
            raise InvalidInput("blood_group is not a valid ABO/Rh group.")
        wanted["blood_group"] = value
    if special_needs_note is not UNSET:
        wanted["special_needs_note"] = _clean(special_needs_note, "special_needs_note", 500)
    if not wanted:
        raise InvalidInput("Nothing to change.")
    if row is None:
        if expected_row_version is not None:
            raise ConcurrentUpdate("The record was changed by someone else.")
        row = StudentSensitiveDetail(
            organization_id=organization_id, student_id=student.id, updated_by_user_id=ctx.actor_user_id
        )
        for name, value in wanted.items():
            setattr(row, name, value)
        session.add(row)
        session.flush()
        action, changed = "student_sensitive_detail.created", sorted(wanted)
    else:
        if expected_row_version is None or row.row_version != expected_row_version:
            raise ConcurrentUpdate("The record was changed by someone else.")
        changed = sorted(n for n, v in wanted.items() if getattr(row, n) != v)
        if not changed:
            return row
        for name in changed:
            setattr(row, name, wanted[name])
        row.updated_by_user_id = ctx.actor_user_id
        session.flush()
        action = "student_sensitive_detail.updated"
    tenant_event(
        session, ctx, action, row,
        changes={name: "changed" for name in changed}, school_id=school_id,
    )
    return row


# --- STU-024: identity correction ---


def list_identity_versions(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[StudentIdentityVersion]:
    begin(session, ctx, organization_id, school_id, "student.view", confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    return list(
        session.scalars(
            select(StudentIdentityVersion)
            .where(
                StudentIdentityVersion.organization_id == organization_id,
                StudentIdentityVersion.student_id == student.id,
            )
            .order_by(StudentIdentityVersion.version_number)
        )
    )


def correct_identity(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    expected_version_number: int,
    reason: str,
    full_name: Any = UNSET,
    given_name: Any = UNSET,
    family_name: Any = UNSET,
    preferred_name: Any = UNSET,
    date_of_birth: Any = UNSET,
) -> StudentIdentityVersion:
    """Append a corrected identity version. The previous version is kept, ended, never edited.

    A correction fixes how a person is recorded. It is not readmission (which adds a school
    record) and not creation of another student.
    """
    school, _ = begin(session, ctx, organization_id, school_id, "student_identity.correct", write=True, confined=True)
    reason_clean = _clean(reason, "reason", 500, required=True)
    student = visible_student(
        session, organization_id, school_id, student_id, write=True, for_update=True
    )
    if student.status != "ACTIVE":
        raise Conflict("An inactive student's identity is final and cannot be corrected.")
    current = live_identity(session, organization_id, student.id)
    if current.version_number != expected_version_number:
        raise ConcurrentUpdate("The identity was corrected by someone else. Reload and try again.")

    today = _school_today(school)
    values = {
        "full_name": current.full_name,
        "given_name": current.given_name,
        "family_name": current.family_name,
        "preferred_name": current.preferred_name,
        "date_of_birth": current.date_of_birth,
    }
    if full_name is not UNSET:
        values["full_name"] = _clean(full_name, "full_name", 160, required=True)
    if given_name is not UNSET:
        values["given_name"] = _clean(given_name, "given_name", 100)
    if family_name is not UNSET:
        values["family_name"] = _clean(family_name, "family_name", 100)
    if preferred_name is not UNSET:
        values["preferred_name"] = _clean(preferred_name, "preferred_name", 100)
    if date_of_birth is not UNSET:
        values["date_of_birth"] = _check_dob(date_of_birth, today)
    changed = sorted(n for n, v in values.items() if getattr(current, n) != v)
    if not changed:
        raise InvalidInput("The correction changes nothing.")

    current.superseded_at = _utcnow()
    session.flush()
    new = StudentIdentityVersion(
        organization_id=organization_id,
        student_id=student.id,
        version_number=current.version_number + 1,
        change_kind="CORRECTION",
        correction_reason=reason_clean,
        changed_by_user_id=ctx.actor_user_id,
        **values,
    )
    session.add(new)
    session.flush()
    tenant_event(
        session, ctx, "student.identity_corrected", student,
        changes={
            "from_version": current.version_number,
            "to_version": new.version_number,
            "fields": {name: "changed" for name in changed},
        },
        school_id=school_id,
    )
    return new
