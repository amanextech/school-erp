"""Academic enrollment, placement and year history (STU-006).

What this module does not do
----------------------------
It defines no academic structure and promotes, numbers and transfers nobody. Years, classes,
streams, sections and campuses are the School Foundation's rows; a student is enrolled in a
year of the school that holds the student's live record, and placed in structures of that
year's academic configuration. Withdrawal, promotion, readmission and transfer are later
workflows that can read and extend these rows.

Lifecycle (STU-006-R1)
----------------------
PLANNED -> ACTIVE -> ENDED, and PLANNED -> CANCELLED. ``ACTIVE`` is a *lifecycle state*: the enrollment
has been activated and not ended. An enrollment is *effective on a date* only when it is ACTIVE or
ENDED and ``started_on <= date <= ended_on`` (open end for ACTIVE); a PLANNED or CANCELLED enrollment is
never effective. Every query and constraint uses exactly this: the database keeps one ACTIVE enrollment
per record and one PLANNED-or-ACTIVE enrollment per record and year; rosters derive effectiveness from
dates and the lifecycle state together. A PLANNED enrollment never becomes ACTIVE by itself: activation is an
explicit, authorized operation that re-runs eligibility and capacity under lock.

Rules held here
---------------
* One ACTIVE enrollment per school record (database rule). Asking again is a conflict, never a
  second row. Ending keeps the row; an ended enrollment is final. A student may hold an ACTIVE
  enrollment in the current year and a PLANNED one in each other year; planning closes nothing.
* Dates: an enrollment starts inside its year and not before the record; ``ended_on`` is the last
  day (inclusive) and not after the year's end, nor after an ended record; two enrollments of
  one record never overlap.
* Years in DRAFT or ACTIVE accept enrollments and placements; a CLOSED or ARCHIVED year is history.
* A placement names a class of the year's configuration, an optional stream (only for a class that
  allows streams) and section (of that class; a section with a stream fixes the stream) and an
  optional campus (assigned to the school on the date, and one of the node's campuses when the
  school has configured some). Anything not part of the year gives one refusal, whatever the cause.
* A change closes the current placement the day before the new one starts and adds the next
  (one current placement per enrollment, database rule). Closed placements are never edited.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.academics.models import (
    AcademicClass,
    AcademicSection,
    AcademicStream,
    AcademicYear,
)
from app.academics.planning_models import AcademicCampusAssociation
from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.organizations.models import Campus, SchoolCampusAssignment
from app.students._scope import begin, restriction_conditions, visible_student
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.models import StudentSchoolRecord
from app.students.service import _clean, _school_today, _utcnow

VIEW = "student_enrollment.view"
MANAGE = "student_enrollment.manage"
HISTORY = "student_enrollment.history"
PLACE = "student_placement.manage"

OPEN_YEAR_STATUSES = frozenset({"DRAFT", "ACTIVE"})
STATUS_FILTERS = frozenset({"ACTIVE", "PLANNED", "ENDED", "CANCELLED", "ALL"})
HISTORICAL_STATUSES = frozenset({"ENDED", "CANCELLED"})
MAX_PAGE = 200


@dataclass(frozen=True)
class PlacementInput:
    class_id: int
    stream_id: int | None = None
    section_id: int | None = None
    campus_id: int | None = None
    effective_from: date | None = None
    reason: str | None = None
    reserve_capacity: bool = False


@dataclass
class EnrollmentView:
    enrollment: StudentEnrollment
    placement: StudentEnrollmentPlacement | None


@dataclass
class YearPage:
    total: int
    items: list[EnrollmentView]


def _flush_unique(session: Session, message: str, reason: str) -> None:
    """Flush; a unique-key clash (a concurrent twin of this request) becomes a Conflict."""
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as error:
        raise CodedConflict(message, reason=reason) from error


def _record(session: Session, organization_id: int, school_id: int, student_id: int, *, live: bool) -> StudentSchoolRecord:
    """The student's live record at the school; for reading, the latest one."""
    query = select(StudentSchoolRecord).where(
        StudentSchoolRecord.organization_id == organization_id,
        StudentSchoolRecord.school_id == school_id,
        StudentSchoolRecord.student_id == student_id,
    )
    if live:
        query = query.where(StudentSchoolRecord.status == "ACTIVE")
    record = session.scalar(query.order_by(StudentSchoolRecord.id.desc()).limit(1))
    if record is None:
        raise NotFound("Student not found.")
    return record


def _year(session: Session, organization_id: int, school_id: int, year_id: int) -> AcademicYear:
    """One refusal for a year that does not exist and for one that belongs to another school."""
    year = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.id == year_id,
        )
    )
    if year is None:
        raise NotFound("Academic year not found.")
    return year


def _enrollment(
    session: Session, organization_id: int, school_id: int, student_id: int, enrollment_id: int, *, for_update: bool = False
) -> StudentEnrollment:
    query = select(StudentEnrollment).where(
        StudentEnrollment.organization_id == organization_id,
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.student_id == student_id,
        StudentEnrollment.id == enrollment_id,
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Enrollment not found.")
    return row


def _current_placement(
    session: Session, organization_id: int, enrollment_id: int, *, for_update: bool = False
) -> StudentEnrollmentPlacement | None:
    query = select(StudentEnrollmentPlacement).where(
        StudentEnrollmentPlacement.organization_id == organization_id,
        StudentEnrollmentPlacement.enrollment_id == enrollment_id,
        StudentEnrollmentPlacement.status == "CURRENT",
    )
    if for_update:
        query = query.with_for_update()
    return session.scalar(query)


def _clamp(value: date, low: date, high: date) -> date:
    return min(max(value, low), high)


# --- placement validation -----------------------------------------------------------------------------


def _within(day: date, start: date | None, end: date | None) -> bool:
    return (start is None or day >= start) and (end is None or day <= end)


def _not_available(what: str) -> InvalidInput:
    return InvalidInput(f"The {what} is not available in this academic year.")


def _campuses_configured(
    session: Session, organization_id: int, school_id: int, config_id: int, kind: str, column, ref_id: int, day: date
) -> set[int]:
    rows = session.scalars(
        select(AcademicCampusAssociation.campus_id).where(
            AcademicCampusAssociation.organization_id == organization_id,
            AcademicCampusAssociation.school_id == school_id,
            AcademicCampusAssociation.config_id == config_id,
            AcademicCampusAssociation.target_kind == kind,
            column == ref_id,
            AcademicCampusAssociation.status == "ACTIVE",
            AcademicCampusAssociation.effective_from <= day,
            or_(AcademicCampusAssociation.effective_to.is_(None), AcademicCampusAssociation.effective_to > day),
        )
    ).all()
    return set(rows)


def _validate_structure(
    session: Session, org: int, school: int, config: int, body: PlacementInput, day: date
) -> tuple[int, int | None, int | None, int | None]:
    klass = session.scalar(
        select(AcademicClass).where(
            AcademicClass.organization_id == org,
            AcademicClass.school_id == school,
            AcademicClass.config_id == config,
            AcademicClass.id == body.class_id,
        )
    )
    if klass is None or klass.status != "ACTIVE" or not _within(day, klass.effective_from, klass.effective_to):
        raise _not_available("class")
    stream = section = None
    stream_id = body.stream_id
    if body.section_id is not None:
        section = session.scalar(
            select(AcademicSection).where(
                AcademicSection.organization_id == org,
                AcademicSection.school_id == school,
                AcademicSection.config_id == config,
                AcademicSection.id == body.section_id,
                AcademicSection.class_id == klass.id,
            )
        )
        if section is None or section.status != "ACTIVE" or not _within(day, section.effective_from, section.effective_to):
            raise _not_available("section")
        if section.stream_id is not None:
            if stream_id is not None and stream_id != section.stream_id:
                raise _not_available("stream")
            stream_id = section.stream_id
    if stream_id is not None:
        stream = session.scalar(
            select(AcademicStream).where(
                AcademicStream.organization_id == org,
                AcademicStream.school_id == school,
                AcademicStream.config_id == config,
                AcademicStream.id == stream_id,
            )
        )
        if stream is None or stream.status != "ACTIVE" or not klass.allows_streams:
            raise _not_available("stream")
    campus_id = body.campus_id
    if campus_id is not None:
        campus = session.scalar(
            select(Campus).where(Campus.organization_id == org, Campus.id == campus_id, Campus.status == "ACTIVE")
        )
        assigned = session.scalar(
            select(SchoolCampusAssignment.id).where(
                SchoolCampusAssignment.organization_id == org,
                SchoolCampusAssignment.school_id == school,
                SchoolCampusAssignment.campus_id == campus_id,
                SchoolCampusAssignment.status == "ACTIVE",
                SchoolCampusAssignment.starts_on <= day,
                or_(SchoolCampusAssignment.ends_on.is_(None), SchoolCampusAssignment.ends_on > day),
            ).limit(1)
        )
        if campus is None or assigned is None:
            raise _not_available("campus")
        # The most specific node that has campuses configured decides; none configured means free.
        for kind, column, node in (
            ("SECTION", AcademicCampusAssociation.section_id, section),
            ("STREAM", AcademicCampusAssociation.stream_id, stream),
            ("CLASS", AcademicCampusAssociation.class_id, klass),
        ):
            if node is None:
                continue
            allowed = _campuses_configured(session, org, school, config, kind, column, node.id, day)
            if allowed:
                if campus_id not in allowed:
                    raise _not_available("campus")
                break
    return klass.id, stream_id, body.section_id, campus_id


def _place(
    session: Session,
    ctx: AuthContext,
    enrollment: StudentEnrollment,
    year: AcademicYear,
    body: PlacementInput,
    *,
    school,
    expected_version: int | None,
    school_id: int,
) -> StudentEnrollmentPlacement:
    """Add a placement to a locked PLANNED or ACTIVE enrollment, closing (ACTIVE) or withdrawing (PLANNED) the current one.

    A PLANNED enrollment's placement starts on its planned start date, touches nothing of any current
    year, and is corrected by withdrawing the old row. An ACTIVE one is changed from a later date and
    the old row becomes history. Seats are taken under the year lock: always for ACTIVE, and for a
    PLANNED placement only when it asks to reserve (and an approved capacity plan applies).
    """
    from app.students import capacity as seats

    planned = enrollment.status == "PLANNED"
    if year.status not in OPEN_YEAR_STATUSES:
        raise CodedConflict("The academic year is closed; its placements are history.", reason="YEAR_NOT_OPEN")
    current = _current_placement(session, enrollment.organization_id, enrollment.id, for_update=True)
    if current is not None and expected_version != current.row_version:
        raise ConcurrentUpdate("The placement was changed by someone else.")
    if current is None and expected_version is not None:
        raise ConcurrentUpdate("The placement was changed by someone else.")
    if planned:
        if body.effective_from is not None and body.effective_from != enrollment.started_on:
            raise InvalidInput("A planned placement starts on the enrollment's planned start date.")
        effective_from = enrollment.started_on
    else:
        today = max(_school_today(school), enrollment.started_on)
        default_from = enrollment.started_on if current is None else _clamp(today, current.effective_from + timedelta(days=1), year.ends_on)
        effective_from = body.effective_from or default_from
        if effective_from < enrollment.started_on or effective_from > year.ends_on:
            raise InvalidInput("effective_from must fall within the enrollment and the academic year.")
        if current is not None and effective_from <= current.effective_from:
            raise CodedConflict(
                "A placement change must start after the current placement began; earlier history is not rewritten.",
                reason="PLACEMENT_DATE_CONFLICT",
            )
    class_id, stream_id, section_id, campus_id = _validate_structure(
        session, enrollment.organization_id, enrollment.school_id, enrollment.config_id, body, effective_from
    )
    reason = _clean(body.reason, "reason", 240, required=current is not None)
    reserves = 1 if (planned and body.reserve_capacity) else 0
    if body.reserve_capacity and not planned:
        raise InvalidInput("Only a planned enrollment can reserve capacity; an active one occupies it.")
    if not planned or reserves:
        lines = seats.require_seat(
            session, year, class_id=class_id, stream_id=stream_id, section_id=section_id, campus_id=campus_id,
            day=effective_from, exclude_enrollment_id=enrollment.id,
        )
        if reserves and not lines:
            raise CodedConflict(
                "No approved capacity plan applies to this placement, so a seat cannot be reserved.",
                reason="CAPACITY_NOT_CONFIGURED",
            )
    previous_id = None
    if current is not None:
        previous_id = current.id
        if planned:
            current.status = "WITHDRAWN"
            current.effective_to = current.effective_from
        else:
            current.effective_to = effective_from - timedelta(days=1)
            current.status = "HISTORICAL"
        session.flush()  # free the "current" slot (and a withdrawn start date) before the next row takes it
    row = StudentEnrollmentPlacement(
        organization_id=enrollment.organization_id, school_id=enrollment.school_id,
        student_id=enrollment.student_id, enrollment_id=enrollment.id, config_id=enrollment.config_id,
        class_id=class_id, stream_id=stream_id, section_id=section_id, campus_id=campus_id,
        effective_from=effective_from, status="CURRENT", reason=reason, placed_by_user_id=ctx.actor_user_id,
        reserves_capacity=reserves,
    )
    session.add(row)
    _flush_unique(session, "A placement already starts on that date.", "PLACEMENT_DATE_CONFLICT")
    if previous_id is not None:
        # Versions only ever grow along an enrollment's placements. A fresh row would otherwise start at 1 again
        # and a stale client holding "1" could pass the check against the replacement of the row it saw.
        session.execute(
            update(StudentEnrollmentPlacement)
            .where(StudentEnrollmentPlacement.organization_id == row.organization_id, StudentEnrollmentPlacement.id == row.id)
            .values(row_version=expected_version + 2)
        )
        session.refresh(row)
    tenant_event(
        session, ctx,
        "student_enrollment_placement.created" if previous_id is None else "student_enrollment_placement.changed",
        row,
        changes={
            "enrollment_id": enrollment.id, "previous_placement_id": previous_id, "class_id": class_id,
            "stream_id": stream_id, "section_id": section_id, "campus_id": campus_id,
            "effective_from": effective_from.isoformat(), "reason": "set" if reason else "none",
            "enrollment_status": enrollment.status, "reserves_capacity": bool(reserves),
        },
        school_id=school_id,
    )
    return row


# --- enrollment lifecycle -----------------------------------------------------------------------------


def create_enrollment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    academic_year_id: int,
    started_on: date | None,
    enrollment_reference: str | None,
    remarks: str | None,
    placement: PlacementInput | None,
    lifecycle: str = "ACTIVE",
) -> EnrollmentView:
    """Enrol directly (ACTIVE) or plan (PLANNED). Planning never touches the student's current enrollment."""
    from app.students import eligibility

    if lifecycle not in ("ACTIVE", "PLANNED"):
        raise InvalidInput("status must be ACTIVE or PLANNED.")
    planned = lifecycle == "PLANNED"
    school, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    if placement is not None:
        access.require(PLACE, school_id)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    record = _record(session, organization_id, school_id, student.id, live=True)
    year = _year(session, organization_id, school_id, academic_year_id)
    if year.status not in OPEN_YEAR_STATUSES:
        raise CodedConflict("The academic year is closed; it no longer accepts enrollments.", reason="YEAR_NOT_OPEN")
    if year.academic_config_id is None:
        raise CodedConflict("The academic year has no academic configuration yet.", reason="YEAR_NOT_CONFIGURED")
    low = max(year.starts_on, record.started_on)
    if planned:
        day = started_on or low
    else:
        day = started_on or _clamp(_school_today(school), low, year.ends_on)
    if day < year.starts_on or day > year.ends_on:
        raise InvalidInput("started_on must fall within the academic year.")
    if day < record.started_on:
        raise InvalidInput("started_on cannot precede the student's record at this school.")
    reference = _clean(enrollment_reference, "enrollment_reference", 60)
    remarks = _clean(remarks, "remarks", 240)
    if planned:
        taken = session.scalar(
            select(StudentEnrollment.id).where(
                StudentEnrollment.organization_id == organization_id,
                StudentEnrollment.student_school_record_id == record.id,
                StudentEnrollment.academic_year_id == year.id,
                StudentEnrollment.status.in_(("PLANNED", "ACTIVE")),
            )
        )
        if taken is not None:
            raise CodedConflict(
                "The student already has an open enrollment in this academic year.", reason="ENROLLMENT_EXISTS_FOR_YEAR"
            )
    else:
        if session.scalar(
            select(StudentEnrollment.id).where(
                StudentEnrollment.organization_id == organization_id,
                StudentEnrollment.student_school_record_id == record.id,
                StudentEnrollment.status == "ACTIVE",
            )
        ) is not None:
            raise CodedConflict(
                "The student already has an active enrollment; end it before enrolling again.", reason="ENROLLMENT_EXISTS"
            )
        if session.scalar(
            select(StudentEnrollment.id).where(
                StudentEnrollment.organization_id == organization_id,
                StudentEnrollment.student_school_record_id == record.id,
                StudentEnrollment.status == "PLANNED",
                StudentEnrollment.academic_year_id == year.id,
            )
        ) is not None:
            raise CodedConflict(
                "The student already has a planned enrollment in this academic year; activate it instead.",
                reason="ENROLLMENT_EXISTS_FOR_YEAR",
            )
        overlap = session.scalar(
            select(StudentEnrollment.id).where(
                StudentEnrollment.organization_id == organization_id,
                StudentEnrollment.student_school_record_id == record.id,
                StudentEnrollment.status == "ENDED",
                StudentEnrollment.ended_on >= day,
            ).limit(1)
        )
        if overlap is not None:
            raise CodedConflict("The enrollment would overlap an earlier one of this student.", reason="ENROLLMENT_OVERLAP")
    if reference is not None and session.scalar(
        select(StudentEnrollment.id).where(
            StudentEnrollment.organization_id == organization_id,
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.academic_year_id == year.id,
            StudentEnrollment.enrollment_reference == reference,
        )
    ) is not None:
        raise CodedConflict("That enrollment reference is already used in this year.", reason="ENROLLMENT_REFERENCE_TAKEN")
    snapshot = None
    if not planned:
        verdict = eligibility.evaluate(
            session, school, student.id, year, purpose="ENROLL", day=day, placement=placement
        )
        eligibility.require_clear(verdict)
        snapshot = verdict.snapshot()
    row = StudentEnrollment(
        organization_id=organization_id, school_id=school_id, student_id=student.id,
        student_school_record_id=record.id, academic_year_id=year.id, config_id=year.academic_config_id,
        status=lifecycle, started_on=day, enrollment_reference=reference, remarks=remarks,
        created_by_user_id=ctx.actor_user_id,
    )
    if not planned:
        row.activated_at = _utcnow()
        row.activated_by_user_id = ctx.actor_user_id
        row.eligibility_snapshot_json = snapshot
    session.add(row)
    _flush_unique(
        session,
        "The student already has an open enrollment." if planned else "The student already has an active enrollment.",
        "ENROLLMENT_EXISTS_FOR_YEAR" if planned else "ENROLLMENT_EXISTS",
    )
    tenant_event(
        session, ctx, "student_enrollment.planned" if planned else "student_enrollment.created", row,
        changes={"student_id": student.id, "academic_year_id": year.id, "started_on": day.isoformat(),
                 "status": lifecycle},
        school_id=school_id,
    )
    placed = _place(session, ctx, row, year, placement, school=school, expected_version=None, school_id=school_id) if placement else None
    return EnrollmentView(row, placed)


def activate_enrollment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    enrollment_id: int,
    *,
    expected_row_version: int,
    started_on: date | None,
) -> EnrollmentView:
    """PLANNED -> ACTIVE: eligibility and capacity are decided again, under the year's seat lock."""
    from app.students import eligibility, subjects

    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    row = _enrollment(session, organization_id, school_id, student.id, enrollment_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "PLANNED":
        raise CodedConflict("Only a planned enrollment can be activated.", reason="ENROLLMENT_NOT_PLANNED")
    year = _year(session, organization_id, school_id, row.academic_year_id)
    record = _record(session, organization_id, school_id, student.id, live=True)
    low = max(year.starts_on, record.started_on)
    day = started_on or _clamp(_school_today(school), low, year.ends_on)
    if day < year.starts_on or day > year.ends_on:
        raise InvalidInput("started_on must fall within the academic year.")
    if day < record.started_on:
        raise InvalidInput("started_on cannot precede the student's record at this school.")
    verdict = eligibility.evaluate(
        session, school, student.id, year, purpose="ACTIVATE", day=day, enrollment=row, lock_seats=True
    )
    eligibility.require_clear(verdict)
    current = _current_placement(session, organization_id, row.id, for_update=True)
    if current.effective_from != day:
        current.effective_from = day
    for subject in subjects.live_subjects(session, row):
        if subject.effective_from < day:
            subject.effective_from = day
    row.status = "ACTIVE"
    row.started_on = day
    row.activated_at = _utcnow()
    row.activated_by_user_id = ctx.actor_user_id
    row.eligibility_snapshot_json = verdict.snapshot()
    _flush_unique(session, "The student already has an active enrollment.", "ACTIVE_ENROLLMENT_EXISTS")
    tenant_event(
        session, ctx, "student_enrollment.activated", row,
        changes={"status": "changed", "started_on": day.isoformat(), "disposition": verdict.disposition,
                 "unverified": verdict.unverified,
                 "waived_rules": [c.rule_ref for c in verdict.checks if c.outcome == "WAIVED"]},
        school_id=school_id,
    )
    return EnrollmentView(row, current)


def cancel_enrollment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    enrollment_id: int,
    *,
    expected_row_version: int,
    reason: str,
) -> EnrollmentView:
    """PLANNED -> CANCELLED. The row, its placements and subjects stay as history; any reservation is released."""
    begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    row = _enrollment(session, organization_id, school_id, student.id, enrollment_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "PLANNED":
        raise CodedConflict("Only a planned enrollment can be cancelled; end an active one.", reason="ENROLLMENT_NOT_PLANNED")
    why = _clean(reason, "reason", 240, required=True)
    cancel_planned(session, ctx, row, why, school_id=school_id)
    return EnrollmentView(row, None)


def cancel_planned(session: Session, ctx: AuthContext, row: StudentEnrollment, why: str, *, school_id: int) -> None:
    """PLANNED -> CANCELLED on a locked row (see ``close_active``)."""
    from app.students import subjects

    current = _current_placement(session, row.organization_id, row.id, for_update=True)
    if current is not None:
        current.status = "WITHDRAWN"
        current.effective_to = current.effective_from
    closed = subjects.close_for_enrollment(session, row, row.started_on, "Enrollment cancelled", ctx.actor_user_id)
    row.status = "CANCELLED"
    row.end_reason = why
    row.ended_by_user_id = ctx.actor_user_id
    session.flush()
    tenant_event(
        session, ctx, "student_enrollment.cancelled", row,
        changes={"status": "changed", "reason": "set", "released_placement_id": current.id if current else None,
                 "closed_subjects": closed},
        school_id=school_id,
    )


def update_enrollment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    enrollment_id: int,
    *,
    expected_row_version: int,
    fields: dict,
) -> EnrollmentView:
    begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    visible_student(session, organization_id, school_id, student_id)
    row = _enrollment(session, organization_id, school_id, student_id, enrollment_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status in ("ENDED", "CANCELLED"):
        raise CodedConflict("An ended or cancelled enrollment is final.", reason="ENROLLMENT_ENDED")
    changed: dict[str, str] = {}
    if "started_on" in fields and fields["started_on"] is not None:
        if row.status != "PLANNED":
            raise CodedConflict("Only a planned enrollment's start date can be corrected.", reason="ENROLLMENT_NOT_PLANNED")
        year = _year(session, organization_id, school_id, row.academic_year_id)
        record = session.get(StudentSchoolRecord, row.student_school_record_id)
        new_day = fields["started_on"]
        if new_day < max(year.starts_on, record.started_on) or new_day > year.ends_on:
            raise InvalidInput("started_on must fall within the academic year and not precede the record.")
        placed = _current_placement(session, organization_id, row.id, for_update=True)
        if placed is not None:
            placed.effective_from = new_day
        row.started_on = new_day
        changed["started_on"] = "changed"
    if "enrollment_reference" in fields:
        reference = _clean(fields["enrollment_reference"], "enrollment_reference", 60)
        if reference is not None and session.scalar(
            select(StudentEnrollment.id).where(
                StudentEnrollment.organization_id == organization_id,
                StudentEnrollment.school_id == school_id,
                StudentEnrollment.academic_year_id == row.academic_year_id,
                StudentEnrollment.enrollment_reference == reference,
                StudentEnrollment.id != row.id,
            )
        ) is not None:
            raise CodedConflict("That enrollment reference is already used in this year.", reason="ENROLLMENT_REFERENCE_TAKEN")
        row.enrollment_reference = reference
        changed["enrollment_reference"] = "changed"
    if "remarks" in fields:
        row.remarks = _clean(fields["remarks"], "remarks", 240)
        changed["remarks"] = "changed"
    if not changed:
        raise InvalidInput("Nothing to change.")
    _flush_unique(session, "That enrollment reference is already used in this year.", "ENROLLMENT_REFERENCE_TAKEN")
    tenant_event(session, ctx, "student_enrollment.updated", row, changes=changed, school_id=school_id)
    return EnrollmentView(row, _current_placement(session, organization_id, row.id))


def end_enrollment(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    enrollment_id: int,
    *,
    expected_row_version: int,
    ended_on: date | None,
    reason: str,
) -> EnrollmentView:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    # Ending is allowed after the school record has ended: the record cannot end while this is active,
    # but a record that ended some other way must never leave an enrollment stuck open.
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    row = _enrollment(session, organization_id, school_id, student.id, enrollment_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status == "PLANNED":
        raise CodedConflict("A planned enrollment is cancelled, not ended.", reason="ENROLLMENT_NOT_ACTIVE")
    if row.status != "ACTIVE":
        raise CodedConflict("The enrollment has already ended.", reason="ENROLLMENT_ENDED")
    why = _clean(reason, "reason", 240, required=True)
    year = _year(session, organization_id, school_id, row.academic_year_id)
    record = session.get(StudentSchoolRecord, row.student_school_record_id)
    high = year.ends_on if record.ended_on is None else min(year.ends_on, record.ended_on)
    current = _current_placement(session, organization_id, row.id, for_update=True)
    low = row.started_on if current is None else max(row.started_on, current.effective_from)
    day = ended_on or _clamp(_school_today(school), low, high)
    if day < low:
        raise InvalidInput("ended_on cannot precede the enrollment or its current placement.")
    if day > high:
        raise InvalidInput("ended_on cannot fall after the academic year or the school record.")
    close_active(session, ctx, row, current, day, why, school_id=school_id)
    return EnrollmentView(row, None)


def close_active(
    session: Session, ctx: AuthContext, row: StudentEnrollment, current: StudentEnrollmentPlacement | None,
    day: date, why: str, *, school_id: int,
) -> None:
    """ACTIVE -> ENDED on a locked row whose date was already validated. Shared by an explicit end and by the
    lifecycle operations (withdrawal, transfer) so that one code path closes placements and subjects."""
    if current is not None:
        current.effective_to = day
        current.status = "HISTORICAL"
        session.flush()
    from app.students import subjects

    subjects.close_for_enrollment(session, row, day, "Enrollment ended", ctx.actor_user_id)
    row.status = "ENDED"
    row.ended_on = day
    row.end_reason = why
    row.ended_by_user_id = ctx.actor_user_id
    session.flush()
    tenant_event(
        session, ctx, "student_enrollment.ended", row,
        changes={"status": "changed", "ended_on": day.isoformat(), "reason": "set",
                 "closed_placement_id": current.id if current else None},
        school_id=school_id,
    )


def place_student(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    enrollment_id: int,
    body: PlacementInput,
    *,
    expected_placement_version: int | None,
) -> StudentEnrollmentPlacement:
    school, _ = begin(session, ctx, organization_id, school_id, PLACE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    enrollment = _enrollment(session, organization_id, school_id, student.id, enrollment_id, for_update=True)
    if enrollment.status not in ("PLANNED", "ACTIVE"):
        raise CodedConflict("An ended or cancelled enrollment cannot be placed.", reason="ENROLLMENT_ENDED")
    year = _year(session, organization_id, school_id, enrollment.academic_year_id)
    return _place(
        session, ctx, enrollment, year, body, school=school, expected_version=expected_placement_version, school_id=school_id
    )


# --- reading ------------------------------------------------------------------------------------------


def get_enrollment(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int
) -> EnrollmentView:
    _, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    visible_student(session, organization_id, school_id, student_id)
    row = _enrollment(session, organization_id, school_id, student_id, enrollment_id)
    if row.status in HISTORICAL_STATUSES:
        access.require(HISTORY, school_id)
    return EnrollmentView(row, _current_placement(session, organization_id, row.id))


def current_enrollment(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> EnrollmentView:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    visible_student(session, organization_id, school_id, student_id)
    row = session.scalar(
        select(StudentEnrollment).where(
            StudentEnrollment.organization_id == organization_id,
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.student_id == student_id,
            StudentEnrollment.status == "ACTIVE",
        )
    )
    if row is None:
        raise NotFound("The student has no active enrollment.")
    return EnrollmentView(row, _current_placement(session, organization_id, row.id))


def list_enrollments(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    include_history: bool,
    academic_year_id: int | None = None,
) -> list[EnrollmentView]:
    _, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    if include_history:
        access.require(HISTORY, school_id)
    visible_student(session, organization_id, school_id, student_id)
    query = select(StudentEnrollment).where(
        StudentEnrollment.organization_id == organization_id,
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.student_id == student_id,
    )
    if not include_history:
        query = query.where(StudentEnrollment.status.in_(("ACTIVE", "PLANNED")))
    if academic_year_id is not None:
        query = query.where(StudentEnrollment.academic_year_id == academic_year_id)
    rows = session.scalars(query.order_by(StudentEnrollment.started_on, StudentEnrollment.id)).all()
    return [EnrollmentView(r, _current_placement(session, organization_id, r.id)) for r in rows]


def list_placements(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int
) -> list[StudentEnrollmentPlacement]:
    _, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    access.require(HISTORY, school_id)
    visible_student(session, organization_id, school_id, student_id)
    _enrollment(session, organization_id, school_id, student_id, enrollment_id)
    return list(
        session.scalars(
            select(StudentEnrollmentPlacement)
            .where(
                StudentEnrollmentPlacement.organization_id == organization_id,
                StudentEnrollmentPlacement.enrollment_id == enrollment_id,
            )
            .order_by(StudentEnrollmentPlacement.effective_from, StudentEnrollmentPlacement.id)
        ).all()
    )


def list_year_enrollments(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    status: str = "ACTIVE",
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> YearPage:
    _, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    if status not in STATUS_FILTERS:
        raise InvalidInput("status must be ACTIVE, PLANNED, ENDED, CANCELLED or ALL.")
    if status not in ("ACTIVE", "PLANNED"):
        access.require(HISTORY, school_id)
    limit = max(1, min(limit, MAX_PAGE))
    offset = max(0, offset)
    year = _year(session, organization_id, school_id, year_id)
    conditions = [
        StudentEnrollment.organization_id == organization_id,
        StudentEnrollment.school_id == school_id,
        StudentEnrollment.academic_year_id == year.id,
        *restriction_conditions(session, organization_id, school_id, StudentEnrollment.student_id),
    ]
    if status != "ALL":
        conditions.append(StudentEnrollment.status == status)
    query = select(StudentEnrollment, StudentEnrollmentPlacement).outerjoin(
        StudentEnrollmentPlacement,
        and_(
            StudentEnrollmentPlacement.organization_id == StudentEnrollment.organization_id,
            StudentEnrollmentPlacement.enrollment_id == StudentEnrollment.id,
            StudentEnrollmentPlacement.status == "CURRENT",
        ),
    ).where(*conditions)
    for column, value in (
        (StudentEnrollmentPlacement.class_id, class_id),
        (StudentEnrollmentPlacement.stream_id, stream_id),
        (StudentEnrollmentPlacement.section_id, section_id),
    ):
        if value is not None:
            query = query.where(column == value)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.execute(query.order_by(StudentEnrollment.id).limit(limit).offset(offset)).all()
    return YearPage(total=total or 0, items=[EnrollmentView(e, p) for e, p in rows])
