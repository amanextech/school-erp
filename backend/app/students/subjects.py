"""Student subject enrollment (STU-022, STU-024-style selection integrity under STU-022).

A subject assignment links one student enrollment to one ``curriculum_offering`` of the enrollment's
academic configuration. Offerings, subjects and elective groups are the School Foundation's; nothing
student-specific is a master here.

Rules held
----------
* An offering applies to a placement when each of its scope columns that is set (level, class,
  stream, section) matches the placement; an offering with none set applies to the whole configuration.
  Only ACTIVE offerings of ACTIVE subjects can be assigned, and only to a PLANNED or ACTIVE enrollment
  that has a current placement.
* One live assignment per subject per enrollment (database rule), however many offerings carry it.
* The school's own elective/mandatory groups are honoured as configured: assigning past a group's
  ``max_select`` is refused. A group's ``min_select`` is a requirement checked when the enrollment is
  activated (see ``eligibility``), because a student legitimately has fewer than the minimum while still choosing.
* **Explicitly mandatory:** a ``MANDATORY_SET`` group (the School Foundation's explicit mandatory construct) requires
  every active member before activation (``MANDATORY_SET_INCOMPLETE``) and is not capped by ``max_select``.
* **Not configured, so not invented:** the Foundation has no rule that two subjects may not be
  combined, nor one that makes a standalone MANDATORY offering (the offering_type default) compulsory. Neither is
  enforced; both are reported as unresolved policy dependencies.
* A change ends the old assignment the day before the new one starts and adds the next; ended rows are
  kept. Ending an enrollment ends its assignments with it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics.extended_models import AcademicSubject, CurriculumOffering, SubjectGroup, SubjectGroupItem
from app.academics.models import AcademicClass, AcademicYear
from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.students._scope import begin, visible_student
from app.students.academic_ops_models import StudentSubjectEnrollment
from app.students.enrollment import (
    HISTORY,
    OPEN_YEAR_STATUSES,
    _clamp,
    _current_placement,
    _enrollment,
    _flush_unique,
    _year,
)
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.service import _clean, _school_today

VIEW = "student_subject.view"
MANAGE = "student_subject.manage"


@dataclass
class GroupState:
    group_id: int
    group_code: str
    kind: str
    min_select: int
    max_select: int
    selected: int
    member_count: int = 0

    @property
    def mandatory_set(self) -> bool:
        return self.kind == "MANDATORY_SET"

    @property
    def required(self) -> int:
        """Selections needed to activate: every active member of a MANDATORY_SET, else the configured minimum."""
        return self.member_count if self.mandatory_set else self.min_select


def _offering_applies(offering: CurriculumOffering, klass: AcademicClass, placement: StudentEnrollmentPlacement) -> bool:
    return (
        (offering.level_id is None or offering.level_id == klass.level_id)
        and (offering.class_id is None or offering.class_id == placement.class_id)
        and (offering.stream_id is None or offering.stream_id == placement.stream_id)
        and (offering.section_id is None or offering.section_id == placement.section_id)
    )


def _class(session: Session, enrollment: StudentEnrollment, class_id: int) -> AcademicClass:
    return session.scalar(
        select(AcademicClass).where(
            AcademicClass.organization_id == enrollment.organization_id,
            AcademicClass.school_id == enrollment.school_id,
            AcademicClass.config_id == enrollment.config_id,
            AcademicClass.id == class_id,
        )
    )


def applicable_offerings(
    session: Session, enrollment: StudentEnrollment, placement: StudentEnrollmentPlacement
) -> list[tuple[CurriculumOffering, AcademicSubject]]:
    klass = _class(session, enrollment, placement.class_id)
    rows = session.execute(
        select(CurriculumOffering, AcademicSubject)
        .join(
            AcademicSubject,
            (AcademicSubject.organization_id == CurriculumOffering.organization_id)
            & (AcademicSubject.school_id == CurriculumOffering.school_id)
            & (AcademicSubject.id == CurriculumOffering.subject_id),
        )
        .where(
            CurriculumOffering.organization_id == enrollment.organization_id,
            CurriculumOffering.school_id == enrollment.school_id,
            CurriculumOffering.config_id == enrollment.config_id,
            CurriculumOffering.status == "ACTIVE",
            AcademicSubject.status == "ACTIVE",
        )
        .order_by(CurriculumOffering.display_order, CurriculumOffering.id)
    ).all()
    return [(o, s) for o, s in rows if _offering_applies(o, klass, placement)]


def live_subjects(session: Session, enrollment: StudentEnrollment) -> list[StudentSubjectEnrollment]:
    return list(
        session.scalars(
            select(StudentSubjectEnrollment).where(
                StudentSubjectEnrollment.organization_id == enrollment.organization_id,
                StudentSubjectEnrollment.enrollment_id == enrollment.id,
                StudentSubjectEnrollment.status == "ACTIVE",
            ).order_by(StudentSubjectEnrollment.id)
        ).all()
    )


def group_states(
    session: Session, enrollment: StudentEnrollment, placement: StudentEnrollmentPlacement,
    *, exclude_id: int | None = None, adding_offering_id: int | None = None,
) -> list[tuple[GroupState, bool]]:
    """Each active group that applies to the placement, with the live selections; the flag says the
    offering being added belongs to it."""
    groups = session.scalars(
        select(SubjectGroup).where(
            SubjectGroup.organization_id == enrollment.organization_id,
            SubjectGroup.school_id == enrollment.school_id,
            SubjectGroup.config_id == enrollment.config_id,
            SubjectGroup.status == "ACTIVE",
        ).order_by(SubjectGroup.id)
    ).all()
    live = [s for s in live_subjects(session, enrollment) if s.id != exclude_id]
    live_offerings = {s.offering_id for s in live}
    out = []
    for g in groups:
        if (g.class_id is not None and g.class_id != placement.class_id) or (
            g.stream_id is not None and g.stream_id != placement.stream_id
        ):
            continue
        members = set(
            session.scalars(
                select(SubjectGroupItem.offering_id).where(
                    SubjectGroupItem.organization_id == g.organization_id,
                    SubjectGroupItem.school_id == g.school_id,
                    SubjectGroupItem.config_id == g.config_id,
                    SubjectGroupItem.group_id == g.id,
                    SubjectGroupItem.status == "ACTIVE",
                )
            ).all()
        )
        out.append(
            (
                GroupState(g.id, g.group_code, g.group_kind, int(g.min_select), int(g.max_select), len(members & live_offerings), len(members)),
                adding_offering_id in members if adding_offering_id is not None else False,
            )
        )
    return out


def _context(session: Session, ctx, org: int, school_id: int, student_id: int, enrollment_id: int, *, perm: str):
    school, access = begin(session, ctx, org, school_id, perm, write=True)
    student = visible_student(session, org, school_id, student_id, write=True, for_update=True)
    enrollment = _enrollment(session, org, school_id, student.id, enrollment_id, for_update=True)
    if enrollment.status not in ("PLANNED", "ACTIVE"):
        raise CodedConflict("Subjects can only change on a planned or active enrollment.", reason="ENROLLMENT_NOT_OPEN")
    year = _year(session, org, school_id, enrollment.academic_year_id)
    if year.status not in OPEN_YEAR_STATUSES:
        raise CodedConflict("The academic year is closed; its subjects are history.", reason="YEAR_NOT_OPEN")
    placement = _current_placement(session, org, enrollment.id)
    if placement is None:
        raise CodedConflict("Place the student in a class before assigning subjects.", reason="PLACEMENT_REQUIRED")
    return school, enrollment, year, placement


def _offering(session: Session, enrollment: StudentEnrollment, offering_id: int):
    row = session.execute(
        select(CurriculumOffering, AcademicSubject)
        .join(
            AcademicSubject,
            (AcademicSubject.organization_id == CurriculumOffering.organization_id)
            & (AcademicSubject.school_id == CurriculumOffering.school_id)
            & (AcademicSubject.id == CurriculumOffering.subject_id),
        )
        .where(
            CurriculumOffering.organization_id == enrollment.organization_id,
            CurriculumOffering.school_id == enrollment.school_id,
            CurriculumOffering.config_id == enrollment.config_id,
            CurriculumOffering.id == offering_id,
        )
    ).first()
    if row is None or row[0].status != "ACTIVE" or row[1].status != "ACTIVE":
        raise InvalidInput("The subject offering is not available for this enrollment.")
    return row


def _day(school, enrollment: StudentEnrollment, year: AcademicYear, given: date | None) -> date:
    if enrollment.status == "PLANNED":
        if given is not None and given != enrollment.started_on:
            raise InvalidInput("A planned enrollment's subjects start on its planned start date.")
        return enrollment.started_on
    day = given or _clamp(_school_today(school), enrollment.started_on, year.ends_on)
    if day < enrollment.started_on or day > year.ends_on:
        raise InvalidInput("effective_from must fall within the enrollment and the academic year.")
    return day


def _check_groups(session, enrollment, placement, offering_id: int, *, exclude_id: int | None) -> None:
    for state, contains in group_states(
        session, enrollment, placement, exclude_id=exclude_id, adding_offering_id=offering_id
    ):
        if contains and not state.mandatory_set and state.selected + 1 > state.max_select:
            raise CodedConflict(
                "The subject group already has the most subjects the school allows.", reason="SUBJECT_GROUP_FULL"
            )


def assign_subject(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int,
    *, offering_id: int, effective_from: date | None,
) -> StudentSubjectEnrollment:
    school, enrollment, year, placement = _context(
        session, ctx, organization_id, school_id, student_id, enrollment_id, perm=MANAGE
    )
    offering, subject = _offering(session, enrollment, offering_id)
    if not _offering_applies(offering, _class(session, enrollment, placement.class_id), placement):
        raise InvalidInput("The subject offering is not available for this enrollment.")
    day = _day(school, enrollment, year, effective_from)
    if session.scalar(
        select(StudentSubjectEnrollment.id).where(
            StudentSubjectEnrollment.organization_id == organization_id,
            StudentSubjectEnrollment.enrollment_id == enrollment.id,
            StudentSubjectEnrollment.subject_id == subject.id,
            StudentSubjectEnrollment.status == "ACTIVE",
        )
    ) is not None:
        raise CodedConflict("The student already takes this subject.", reason="SUBJECT_ALREADY_ASSIGNED")
    _check_groups(session, enrollment, placement, offering.id, exclude_id=None)
    row = StudentSubjectEnrollment(
        organization_id=organization_id, school_id=school_id, student_id=enrollment.student_id,
        enrollment_id=enrollment.id, config_id=enrollment.config_id, offering_id=offering.id,
        subject_id=subject.id, selection_kind=offering.offering_type, effective_from=day, status="ACTIVE",
        assigned_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_unique(session, "The student already takes this subject.", "SUBJECT_ALREADY_ASSIGNED")
    tenant_event(
        session, ctx, "student_subject_enrollment.assigned", row,
        changes={"enrollment_id": enrollment.id, "offering_id": offering.id, "subject_id": subject.id,
                 "effective_from": day.isoformat()},
        school_id=school_id,
    )
    return row


def _subject_row(session: Session, enrollment: StudentEnrollment, subject_enrollment_id: int) -> StudentSubjectEnrollment:
    row = session.scalar(
        select(StudentSubjectEnrollment).where(
            StudentSubjectEnrollment.organization_id == enrollment.organization_id,
            StudentSubjectEnrollment.enrollment_id == enrollment.id,
            StudentSubjectEnrollment.id == subject_enrollment_id,
        ).with_for_update()
    )
    if row is None:
        raise NotFound("Subject assignment not found.")
    return row


def end_subject(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int,
    subject_enrollment_id: int, *, expected_row_version: int, effective_to: date | None, reason: str,
) -> StudentSubjectEnrollment:
    school, enrollment, year, _ = _context(
        session, ctx, organization_id, school_id, student_id, enrollment_id, perm=MANAGE
    )
    row = _subject_row(session, enrollment, subject_enrollment_id)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise CodedConflict("The subject assignment has already ended.", reason="SUBJECT_ENDED")
    why = _clean(reason, "reason", 240, required=True)
    if enrollment.status == "PLANNED":
        day = row.effective_from
    else:
        day = effective_to or _clamp(_school_today(school), row.effective_from, year.ends_on)
        if day < row.effective_from or day > year.ends_on:
            raise InvalidInput("effective_to must fall within the assignment and the academic year.")
    row.status, row.effective_to, row.reason, row.ended_by_user_id = "ENDED", day, why, ctx.actor_user_id
    session.flush()
    tenant_event(
        session, ctx, "student_subject_enrollment.ended", row,
        changes={"enrollment_id": enrollment.id, "effective_to": day.isoformat(), "reason": "set"},
        school_id=school_id,
    )
    return row


def change_subject(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int,
    subject_enrollment_id: int, *, offering_id: int, expected_row_version: int, effective_from: date | None, reason: str,
) -> StudentSubjectEnrollment:
    school, enrollment, year, placement = _context(
        session, ctx, organization_id, school_id, student_id, enrollment_id, perm=MANAGE
    )
    old = _subject_row(session, enrollment, subject_enrollment_id)
    if old.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if old.status != "ACTIVE":
        raise CodedConflict("The subject assignment has already ended.", reason="SUBJECT_ENDED")
    why = _clean(reason, "reason", 240, required=True)
    offering, subject = _offering(session, enrollment, offering_id)
    if offering.id == old.offering_id:
        raise InvalidInput("Choose a different subject offering.")
    if not _offering_applies(offering, _class(session, enrollment, placement.class_id), placement):
        raise InvalidInput("The subject offering is not available for this enrollment.")
    if enrollment.status == "PLANNED":
        day = old.effective_from
        old_end = old.effective_from
    else:
        day = effective_from or _clamp(_school_today(school), old.effective_from + timedelta(days=1), year.ends_on)
        if day <= old.effective_from:
            raise CodedConflict(
                "A subject change must start after the assignment it replaces began.", reason="SUBJECT_DATE_CONFLICT"
            )
        if day > year.ends_on:
            raise InvalidInput("effective_from must fall within the academic year.")
        old_end = day - timedelta(days=1)
    if subject.id != old.subject_id and session.scalar(
        select(StudentSubjectEnrollment.id).where(
            StudentSubjectEnrollment.organization_id == organization_id,
            StudentSubjectEnrollment.enrollment_id == enrollment.id,
            StudentSubjectEnrollment.subject_id == subject.id,
            StudentSubjectEnrollment.status == "ACTIVE",
        )
    ) is not None:
        raise CodedConflict("The student already takes this subject.", reason="SUBJECT_ALREADY_ASSIGNED")
    _check_groups(session, enrollment, placement, offering.id, exclude_id=old.id)
    old.status, old.effective_to, old.reason, old.ended_by_user_id = "ENDED", old_end, why, ctx.actor_user_id
    session.flush()  # free the live slot before the replacement takes it
    row = StudentSubjectEnrollment(
        organization_id=organization_id, school_id=school_id, student_id=enrollment.student_id,
        enrollment_id=enrollment.id, config_id=enrollment.config_id, offering_id=offering.id,
        subject_id=subject.id, selection_kind=offering.offering_type, effective_from=day, status="ACTIVE",
        reason=None, replaces_id=old.id, assigned_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_unique(session, "The student already takes this subject.", "SUBJECT_ALREADY_ASSIGNED")
    tenant_event(
        session, ctx, "student_subject_enrollment.changed", row,
        changes={"enrollment_id": enrollment.id, "replaces_id": old.id, "offering_id": offering.id,
                 "subject_id": subject.id, "effective_from": day.isoformat(), "reason": "set"},
        school_id=school_id,
    )
    return row


def close_for_enrollment(session: Session, enrollment: StudentEnrollment, day: date, reason: str, user_id: int | None) -> int:
    """End every live assignment together with its enrollment (never deletes)."""
    closed = 0
    for row in live_subjects(session, enrollment):
        row.status, row.effective_to, row.reason, row.ended_by_user_id = (
            "ENDED", max(day, row.effective_from), reason, user_id,
        )
        closed += 1
    if closed:
        session.flush()
    return closed


def list_subjects(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int,
    *, include_history: bool,
) -> list[StudentSubjectEnrollment]:
    _, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    if include_history:
        access.require(HISTORY, school_id)
    visible_student(session, organization_id, school_id, student_id)
    enrollment = _enrollment(session, organization_id, school_id, student_id, enrollment_id)
    if enrollment.status in ("ENDED", "CANCELLED"):
        access.require(HISTORY, school_id)
    query = select(StudentSubjectEnrollment).where(
        StudentSubjectEnrollment.organization_id == organization_id,
        StudentSubjectEnrollment.enrollment_id == enrollment.id,
    )
    if not include_history:
        query = query.where(StudentSubjectEnrollment.status == "ACTIVE")
    return list(session.scalars(query.order_by(StudentSubjectEnrollment.effective_from, StudentSubjectEnrollment.id)).all())


def available_subjects(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int
) -> tuple[list[tuple[CurriculumOffering, AcademicSubject]], list[GroupState]]:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    visible_student(session, organization_id, school_id, student_id)
    enrollment = _enrollment(session, organization_id, school_id, student_id, enrollment_id)
    placement = _current_placement(session, organization_id, enrollment.id)
    if placement is None:
        return [], []
    return (
        applicable_offerings(session, enrollment, placement),
        [state for state, _ in group_states(session, enrollment, placement)],
    )
