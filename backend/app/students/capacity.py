"""Seats for enrollment (STU-023), measured against the School Foundation's capacity plans.

Policy (documented, deliberately conservative)
----------------------------------------------
* **Configured capacity** is an APPROVED ``academic_capacity_plan`` (or a RETIRED one for the days
  of its end-dated period) at SCHOOL, CLASS, STREAM or SECTION scope for the academic year, optionally
  for one campus. Only an approved figure is *enforced*. A draft or pending plan and a section's
  structural ``capacity`` are shown as advice and never refuse anyone. No second capacity master exists.
  Whether the approved figure should bind admissions is the Product Owner's open decision P-3 of
  SCH-026: here it binds student enrollment, and that is the only enforcement point.
* **Occupancy** is counted from enrollment and placement rows, never stored: an enrollment occupies a
  seat when it is ACTIVE and has a CURRENT placement in the scope. A broader plan counts everyone below
  it (a class plan counts all its sections).
* **Reservation**: a PLANNED enrollment holds a seat only when its CURRENT placement says
  ``reserves_capacity`` and an approved plan applies to that placement. The school has no switch to
  authorize reservation, so the safe rule is explicit and per placement: nothing is reserved by
  default, an unplaced plan never holds a seat, and a reservation is refused where no approved plan
  gives the seat a meaning. Cancelling, withdrawing the placement or activating releases or converts it.
* **Concurrency**: the academic year row is locked before any count, and the counts are locking reads
  (not the transaction's snapshot), so two requests for the last seat serialize and the second sees
  the first. Nothing is counted from a stale snapshot.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.academics.models import AcademicSection, AcademicYear
from app.academics.planning_models import AcademicCapacityPlan
from app.errors import CodedConflict
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement

RESERVATION_POLICY = (
    "A planned enrollment holds a seat only when its current placement requests a reservation and an "
    "approved capacity plan applies to that placement. Drafts and section figures are advice only."
)


@dataclass
class SeatLine:
    scope_level: str
    scope_ref_id: int
    campus_id: int | None
    plan_id: int
    approved_capacity: int
    occupied: int
    reserved: int
    enforced: bool = True

    @property
    def available(self) -> int:
        return max(0, self.approved_capacity - self.occupied - self.reserved)

    @property
    def full(self) -> bool:
        return self.occupied + self.reserved >= self.approved_capacity


@dataclass
class CapacityReport:
    academic_year_id: int
    as_of: date
    lines: list[SeatLine] = field(default_factory=list)
    advisory: list[dict] = field(default_factory=list)
    policy: str = RESERVATION_POLICY


def lock_year(session: Session, year: AcademicYear) -> None:
    """Serialize every seat decision of one academic year."""
    session.execute(select(AcademicYear.id).where(AcademicYear.id == year.id).with_for_update())


def _applies(plan: AcademicCapacityPlan, year: AcademicYear, day: date) -> bool:
    if plan.status == "RETIRED":
        if plan.approved_capacity is None:
            return False
    elif plan.status != "APPROVED":
        return False
    end = plan.effective_to if plan.effective_to is not None else year.ends_on
    return plan.effective_from <= day <= end


def _count(
    session: Session, year: AcademicYear, level: str, ref_id: int, campus_id: int | None,
    exclude_enrollment_id: int | None, locking: bool,
) -> tuple[int, int]:
    P, E = StudentEnrollmentPlacement, StudentEnrollment
    query = (
        select(
            func.coalesce(func.sum(case((E.status == "ACTIVE", 1), else_=0)), 0),
            func.coalesce(func.sum(case((and_(E.status == "PLANNED", P.reserves_capacity == 1), 1), else_=0)), 0),
        )
        .select_from(E)
        .join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id, P.status == "CURRENT"))
        .where(
            E.organization_id == year.organization_id,
            E.school_id == year.school_id,
            E.academic_year_id == year.id,
            or_(E.status == "ACTIVE", and_(E.status == "PLANNED", P.reserves_capacity == 1)),
        )
    )
    if level == "SECTION":
        query = query.where(P.section_id == ref_id)
    elif level == "STREAM":
        query = query.where(P.stream_id == ref_id)
    elif level == "CLASS":
        query = query.where(P.class_id == ref_id)
    if campus_id is not None:
        query = query.where(P.campus_id == campus_id)
    if exclude_enrollment_id is not None:
        query = query.where(E.id != exclude_enrollment_id)
    if locking:
        query = query.with_for_update(read=True)
    occupied, reserved = session.execute(query).one()
    return int(occupied), int(reserved)


def seat_lines(
    session: Session,
    year: AcademicYear,
    *,
    class_id: int | None,
    stream_id: int | None,
    section_id: int | None,
    campus_id: int | None,
    day: date,
    exclude_enrollment_id: int | None = None,
    locking: bool = False,
) -> list[SeatLine]:
    """The enforced seat counts that apply to one placement (empty when no approved plan applies)."""
    if locking:
        lock_year(session, year)
    plans = [
        p
        for p in session.scalars(
            select(AcademicCapacityPlan).where(
                AcademicCapacityPlan.organization_id == year.organization_id,
                AcademicCapacityPlan.school_id == year.school_id,
                AcademicCapacityPlan.academic_year_id == year.id,
                AcademicCapacityPlan.status.in_(("APPROVED", "RETIRED")),
            ).order_by(AcademicCapacityPlan.id)
        ).all()
        if _applies(p, year, day)
    ]
    wanted = []
    if section_id is not None:
        wanted.append(("SECTION", section_id))
    if stream_id is not None:
        wanted.append(("STREAM", stream_id))
    if class_id is not None:
        wanted.append(("CLASS", class_id))
    wanted.append(("SCHOOL", 0))
    lines: list[SeatLine] = []
    for level, ref in wanted:
        chosen = None
        for campus in ([campus_id, None] if campus_id is not None else [None]):
            chosen = next(
                (p for p in plans if p.scope_level == level and (p.scope_ref_id or 0) == ref and p.campus_id == campus),
                None,
            )
            if chosen is not None:
                break
        if chosen is None:
            continue
        occupied, reserved = _count(session, year, level, ref, chosen.campus_id, exclude_enrollment_id, locking)
        lines.append(
            SeatLine(level, ref, chosen.campus_id, chosen.id, int(chosen.approved_capacity or 0), occupied, reserved)
        )
    return lines


def require_seat(
    session: Session,
    year: AcademicYear,
    *,
    class_id: int,
    stream_id: int | None,
    section_id: int | None,
    campus_id: int | None,
    day: date,
    exclude_enrollment_id: int | None,
) -> list[SeatLine]:
    """Take the year's seat lock, then refuse when any applicable approved figure is already used up."""
    lines = seat_lines(
        session, year, class_id=class_id, stream_id=stream_id, section_id=section_id, campus_id=campus_id,
        day=day, exclude_enrollment_id=exclude_enrollment_id, locking=True,
    )
    full = [line for line in lines if line.full]
    if full:
        worst = full[0]
        raise CodedConflict(
            f"The approved capacity of this {worst.scope_level.lower()} is fully taken or reserved.",
            reason="CAPACITY_EXCEEDED",
        )
    return lines


def report(
    session: Session,
    year: AcademicYear,
    *,
    class_id: int | None,
    stream_id: int | None,
    section_id: int | None,
    campus_id: int | None,
    day: date,
) -> CapacityReport:
    lines = seat_lines(
        session, year, class_id=class_id, stream_id=stream_id, section_id=section_id, campus_id=campus_id, day=day
    )
    out = CapacityReport(academic_year_id=year.id, as_of=day, lines=lines)
    if section_id is not None:
        section = session.scalar(
            select(AcademicSection).where(
                AcademicSection.organization_id == year.organization_id,
                AcademicSection.school_id == year.school_id,
                AcademicSection.id == section_id,
            )
        )
        if section is not None and section.capacity is not None:
            out.advisory.append({"source": "STRUCTURAL_SECTION_CAPACITY", "capacity": section.capacity, "enforced": False})
    drafts = session.scalar(
        select(func.count()).select_from(AcademicCapacityPlan).where(
            AcademicCapacityPlan.organization_id == year.organization_id,
            AcademicCapacityPlan.school_id == year.school_id,
            AcademicCapacityPlan.academic_year_id == year.id,
            AcademicCapacityPlan.status.in_(("DRAFT", "PENDING_APPROVAL")),
        )
    )
    if drafts:
        out.advisory.append({"source": "UNAPPROVED_CAPACITY_PLANS", "count": int(drafts), "enforced": False})
    return out
