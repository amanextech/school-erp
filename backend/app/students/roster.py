"""Academic rosters and seat reports (STU-025, STU-023 read side).

There is no roster table. Membership is *derived*, on every request, from the enrollment and placement
rows, so there is no second source of roster truth to drift or to edit:

* ``EFFECTIVE`` (the default): the enrollments effective on the ``as_of`` date (ACTIVE or ENDED with
  ``started_on <= as_of <= ended_on``, an open end for ACTIVE) joined to the one placement of that
  enrollment effective on that date. Placements of an enrollment never overlap, so a student appears
  once per date and enrollment; the database's one-current-placement rule and the service's date rules
  guarantee it. A date earlier than the school's today reconstructs history from closed placements and
  needs the history permission.
* ``PLANNED``: enrollments prepared for the year and not yet active, with their planned placement and
  whether it reserves a seat. A planned student is never part of an effective roster.

Names are shown only to a caller who may also view students; ordering never leaks a name that is hidden.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.authz.context import AuthContext
from app.errors import InvalidInput
from app.students import capacity as seats
from app.students._scope import begin, restriction_conditions
from app.students.enrollment import HISTORY, MAX_PAGE, _clamp, _year
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.models import StudentIdentityVersion
from app.students.service import _school_today

VIEW = "student_roster.view"
CAPACITY_VIEW = "student_capacity.view"
LIFECYCLES = frozenset({"EFFECTIVE", "PLANNED"})


@dataclass
class RosterRow:
    student_id: int
    enrollment_id: int
    enrollment_status: str
    class_id: int
    stream_id: int | None
    section_id: int | None
    campus_id: int | None
    placement_from: date
    placement_to: date | None
    reserves_capacity: bool
    full_name: str | None


@dataclass
class RosterPage:
    academic_year_id: int
    as_of: date | None
    lifecycle: str
    total: int
    items: list[RosterRow]


def roster(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    as_of: date | None = None,
    lifecycle: str = "EFFECTIVE",
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    campus_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> RosterPage:
    school, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    if lifecycle not in LIFECYCLES:
        raise InvalidInput("lifecycle must be EFFECTIVE or PLANNED.")
    year = _year(session, organization_id, school_id, year_id)
    show_names = access.allows("student.view", school_id)
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    join = and_(P.organization_id == E.organization_id, P.enrollment_id == E.id)
    conditions = [E.organization_id == organization_id, E.school_id == school_id, E.academic_year_id == year.id]
    conditions += restriction_conditions(session, organization_id, school_id, E.student_id)
    day: date | None = None
    if lifecycle == "PLANNED":
        if as_of is not None:
            raise InvalidInput("as_of applies to an effective roster only.")
        conditions += [E.status == "PLANNED", P.status == "CURRENT"]
    else:
        today = _school_today(school)
        day = as_of or _clamp(today, year.starts_on, year.ends_on)
        if day < year.starts_on or day > year.ends_on:
            raise InvalidInput("as_of must fall within the academic year.")
        if day < today and as_of is not None:
            access.require(HISTORY, school_id)  # a past roster is history
        conditions += [
            E.status.in_(("ACTIVE", "ENDED")),
            E.started_on <= day,
            or_(E.ended_on.is_(None), E.ended_on >= day),
            P.status.in_(("CURRENT", "HISTORICAL")),
            P.effective_from <= day,
            or_(P.effective_to.is_(None), P.effective_to >= day),
        ]
    for column, value in ((P.class_id, class_id), (P.stream_id, stream_id), (P.section_id, section_id), (P.campus_id, campus_id)):
        if value is not None:
            conditions.append(column == value)
    base = select(E, P).join(P, join).where(*conditions)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    page = base
    names: dict[int, str] = {}
    if show_names:
        page = (
            page.join(
                StudentIdentityVersion,
                and_(
                    StudentIdentityVersion.organization_id == E.organization_id,
                    StudentIdentityVersion.student_id == E.student_id,
                    StudentIdentityVersion.superseded_at.is_(None),
                ),
            )
            .add_columns(StudentIdentityVersion.full_name)
            .order_by(P.class_id, P.section_id, StudentIdentityVersion.full_name, E.id)
        )
    else:
        page = page.order_by(P.class_id, P.section_id, E.id)
    limit = max(1, min(limit, MAX_PAGE))
    rows = session.execute(page.limit(limit).offset(max(0, offset))).all()
    items = []
    for row in rows:
        e, p = row[0], row[1]
        items.append(
            RosterRow(
                student_id=e.student_id, enrollment_id=e.id, enrollment_status=e.status, class_id=p.class_id,
                stream_id=p.stream_id, section_id=p.section_id, campus_id=p.campus_id, placement_from=p.effective_from,
                placement_to=p.effective_to, reserves_capacity=bool(p.reserves_capacity),
                full_name=row[2] if show_names else None,
            )
        )
    del names
    return RosterPage(year.id, day, lifecycle, int(total), items)


def capacity_report(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    year_id: int,
    *,
    class_id: int | None = None,
    stream_id: int | None = None,
    section_id: int | None = None,
    campus_id: int | None = None,
    as_of: date | None = None,
) -> seats.CapacityReport:
    school, _ = begin(session, ctx, organization_id, school_id, CAPACITY_VIEW)
    year = _year(session, organization_id, school_id, year_id)
    day = as_of or _clamp(_school_today(school), year.starts_on, year.ends_on)
    if day < year.starts_on or day > year.ends_on:
        raise InvalidInput("as_of must fall within the academic year.")
    if section_id is not None and class_id is None:
        raise InvalidInput("class_id is required with section_id.")
    return seats.report(
        session, year, class_id=class_id, stream_id=stream_id, section_id=section_id, campus_id=campus_id, day=day
    )
