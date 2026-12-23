"""Student search with academic filters (STU-007).

This extends, rather than replaces, the Student Foundation listing: visibility is the same (a student
is reachable only through a record at the school), and edits stay with the dedicated services; no
search result can be used to change identity, history or numbers.

Authorization is layered on what each filter would disclose:

* ``student.view``: required for any search (names, record status).
* ``student_identifier.view``: required to search by or see admission and GR numbers.
* ``student_academic.search``: required to filter by year, enrollment status, class, section, stream or
  campus, and to see a student's enrollment summary in the results.
* ``student_enrollment.history``: required when the filter reaches ended or cancelled enrollments (or ``ALL``).

Results carry identifiers and the minimum to recognise a student: no date of birth, contact or sensitive detail.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from app.authz.context import AuthContext
from app.errors import InvalidInput
from app.students._scope import begin, restriction_conditions
from app.students.enrollment import HISTORY, MAX_PAGE
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.models import Student, StudentIdentityVersion, StudentSchoolRecord
from app.students.register_models import StudentIdentifier

ACADEMIC = "student_academic.search"
IDENTIFIERS = "student_identifier.view"
SORTS = {"name", "admission_no", "gr_no", "student_id"}
ENROLLMENT_FILTERS = frozenset({"ACTIVE", "PLANNED", "ENDED", "CANCELLED", "ALL"})


@dataclass
class EnrollmentBrief:
    enrollment_id: int
    academic_year_id: int
    status: str
    class_id: int | None
    stream_id: int | None
    section_id: int | None
    campus_id: int | None


@dataclass
class SearchHit:
    student_id: int
    full_name: str
    student_status: str
    record_status: str
    admission_no: str | None = None
    gr_no: str | None = None
    enrollment: EnrollmentBrief | None = None


@dataclass
class SearchPage:
    total: int
    items: list[SearchHit] = field(default_factory=list)


def _escape(value: str) -> str:
    return value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_students(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    q: str | None = None,
    student_id: int | None = None,
    admission_no: str | None = None,
    gr_no: str | None = None,
    academic_year_id: int | None = None,
    enrollment_status: str | None = None,
    class_id: int | None = None,
    section_id: int | None = None,
    stream_id: int | None = None,
    campus_id: int | None = None,
    record_status: str | None = None,
    sort: str = "name",
    limit: int = 50,
    offset: int = 0,
) -> SearchPage:
    _, access = begin(session, ctx, organization_id, school_id, "student.view", confined=True)
    if sort not in SORTS:
        raise InvalidInput("sort must be name, admission_no, gr_no or student_id.")
    if record_status not in (None, "ACTIVE", "ENDED"):
        raise InvalidInput("record_status must be ACTIVE or ENDED.")
    if enrollment_status is not None and enrollment_status not in ENROLLMENT_FILTERS:
        raise InvalidInput("enrollment_status must be ACTIVE, PLANNED, ENDED, CANCELLED or ALL.")
    academic = any(v is not None for v in (academic_year_id, enrollment_status, class_id, section_id, stream_id, campus_id))
    if academic:
        access.require(ACADEMIC, school_id)
        if enrollment_status in ("ENDED", "CANCELLED", "ALL"):
            access.require(HISTORY, school_id)
    can_numbers = access.allows(IDENTIFIERS, school_id)
    wants_numbers = admission_no is not None or gr_no is not None or sort in ("admission_no", "gr_no")
    if wants_numbers:
        access.require(IDENTIFIERS, school_id)
    can_academic = access.allows(ACADEMIC, school_id)

    visible = select(StudentSchoolRecord.student_id).where(
        StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id == school_id
    )
    conditions = [
        Student.organization_id == organization_id,
        Student.id.in_(visible),
        *restriction_conditions(session, organization_id, school_id, Student.id),
        StudentIdentityVersion.organization_id == Student.organization_id,
        StudentIdentityVersion.student_id == Student.id,
        StudentIdentityVersion.superseded_at.is_(None),
    ]
    if student_id is not None:
        conditions.append(Student.id == student_id)
    if record_status is not None:
        conditions.append(
            exists().where(
                StudentSchoolRecord.organization_id == organization_id,
                StudentSchoolRecord.school_id == school_id,
                StudentSchoolRecord.student_id == Student.id,
                StudentSchoolRecord.status == record_status,
            )
        )

    def identifier_value(registry: str):
        return (
            select(StudentIdentifier.identifier_value)
            .where(
                StudentIdentifier.organization_id == organization_id,
                StudentIdentifier.school_id == school_id,
                StudentIdentifier.student_id == Student.id,
                StudentIdentifier.registry_type == registry,
                StudentIdentifier.status == "CURRENT",
            )
            .limit(1)
            .scalar_subquery()
        )

    if admission_no is not None:
        conditions.append(identifier_value("ADMISSION_NO") == admission_no.strip())
    if gr_no is not None:
        conditions.append(identifier_value("GR_NO") == gr_no.strip())
    if q and q.strip():
        text = q.strip()
        clauses = [StudentIdentityVersion.full_name.like(f"%{_escape(text)}%", escape="\\")]
        if can_numbers:
            clauses += [identifier_value("ADMISSION_NO") == text, identifier_value("GR_NO") == text]
        conditions.append(or_(*clauses))
    if academic:
        status = enrollment_status or "ACTIVE"
        E, P = StudentEnrollment, StudentEnrollmentPlacement
        match = [E.organization_id == organization_id, E.school_id == school_id, E.student_id == Student.id]
        if status == "ALL":
            pass
        else:
            match.append(E.status == status)
        if academic_year_id is not None:
            match.append(E.academic_year_id == academic_year_id)
        placement_filters = [
            (P.class_id, class_id), (P.section_id, section_id), (P.stream_id, stream_id), (P.campus_id, campus_id)
        ]
        if any(v is not None for _, v in placement_filters):
            placement_states = ("CURRENT",) if status in ("ACTIVE", "PLANNED") else ("CURRENT", "HISTORICAL")
            sub = [P.organization_id == E.organization_id, P.enrollment_id == E.id, P.status.in_(placement_states)]
            sub += [column == value for column, value in placement_filters if value is not None]
            match.append(exists().where(*sub))
        conditions.append(exists().where(*match))

    total = session.scalar(select(func.count()).select_from(Student, StudentIdentityVersion).where(*conditions)) or 0
    order = {
        "name": (StudentIdentityVersion.full_name, Student.id),
        "student_id": (Student.id,),
        "admission_no": (identifier_value("ADMISSION_NO"), Student.id),
        "gr_no": (identifier_value("GR_NO"), Student.id),
    }[sort]
    rows = session.execute(
        select(Student, StudentIdentityVersion)
        .where(*conditions)
        .order_by(*order)
        .limit(max(1, min(limit, MAX_PAGE)))
        .offset(max(0, offset))
    ).all()
    ids = [s.id for s, _ in rows]
    record_by: dict[int, str] = {}
    numbers: dict[tuple[int, str], str] = {}
    briefs: dict[int, EnrollmentBrief] = {}
    if ids:
        for sid, status_value in session.execute(
            select(StudentSchoolRecord.student_id, StudentSchoolRecord.status)
            .where(
                StudentSchoolRecord.organization_id == organization_id,
                StudentSchoolRecord.school_id == school_id,
                StudentSchoolRecord.student_id.in_(ids),
            )
            .order_by(StudentSchoolRecord.id)
        ).all():
            record_by[sid] = status_value  # the latest record wins
        if can_numbers:
            for sid, registry, value in session.execute(
                select(StudentIdentifier.student_id, StudentIdentifier.registry_type, StudentIdentifier.identifier_value)
                .where(
                    StudentIdentifier.organization_id == organization_id,
                    StudentIdentifier.school_id == school_id,
                    StudentIdentifier.student_id.in_(ids),
                    StudentIdentifier.status == "CURRENT",
                )
            ).all():
                numbers[(sid, registry)] = value
        if can_academic:
            E, P = StudentEnrollment, StudentEnrollmentPlacement
            for e, p in session.execute(
                select(E, P)
                .outerjoin(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id, P.status == "CURRENT"))
                .where(
                    E.organization_id == organization_id,
                    E.school_id == school_id,
                    E.student_id.in_(ids),
                    E.status == "ACTIVE",
                )
            ).all():
                briefs[e.student_id] = EnrollmentBrief(
                    e.id, e.academic_year_id, e.status,
                    p.class_id if p else None, p.stream_id if p else None, p.section_id if p else None,
                    p.campus_id if p else None,
                )
    items = [
        SearchHit(
            student_id=s.id, full_name=v.full_name, student_status=s.status, record_status=record_by.get(s.id, "ENDED"),
            admission_no=numbers.get((s.id, "ADMISSION_NO")), gr_no=numbers.get((s.id, "GR_NO")),
            enrollment=briefs.get(s.id),
        )
        for s, v in rows
    ]
    return SearchPage(int(total), items)
