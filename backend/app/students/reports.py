"""Student reports, exports and the dashboard summary (STU-015).

There is no reporting table and no copy of student data. Every report is a query over the authoritative rows
(school records, identity versions, enrollments, placements, withdrawals, transfers, register identifiers), run on
every request, so a report can never disagree with the record it describes. The detail rows, the pagination total
and an export all come from the same ``_build`` statement, so their totals reflect the same authorized rows.

Rules held here
---------------
* ``student_report.view`` opens reports and the dashboard; each report kind also needs the permission that guards
  the same data elsewhere (roster, enrollment, lifecycle, transfer, student view). A column is included only when
  the caller holds the permission that guards it: names, gender and date of birth need ``student.view``; admission
  and General Register numbers need ``student_identifier.view``. Nothing is blanked in place and no hidden value
  decides an ordering.
* Government identifiers, contact details, documents and sensitive details are not report columns. They cannot
  reach a report or an export by any filter.
* An export needs ``student_report.export`` on top, is bounded (``MAX_EXPORT_ROWS``), protects every text cell
  against spreadsheet formulas, and leaves an audit record naming the report, filters, columns and row count (never
  a value).
* Dates are Gujarat-MVP calendar dates (Asia/Kolkata). A report as of a past date is history and needs
  ``student_enrollment.history``.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, case, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.academics.models import AcademicClass, AcademicSection, AcademicStream, AcademicYear
from app.audit.events import tenant_event
from app.authz.access import Access
from app.authz.context import AuthContext
from app.errors import InvalidInput, NotFound
from app.organizations.models import Campus, School
from app.students._scope import MVP_TIMEZONE, begin
from app.students.enrollment import HISTORY, MAX_PAGE
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.lifecycle_models import StudentTransfer, StudentWithdrawal
from app.students.models import StudentIdentityVersion, StudentPersonalDetail, StudentSchoolRecord
from app.students.register_models import GeneralRegisterEntry, StudentIdentifier

VIEW = "student_report.view"
EXPORT = "student_report.export"
MAX_EXPORT_ROWS = 5000

ENROLLMENT_STATUSES = frozenset({"PLANNED", "ACTIVE", "ENDED", "CANCELLED"})
EFFECTIVE_STATUSES = frozenset({"ACTIVE", "ENDED"})
RECORD_STATUSES = frozenset({"ACTIVE", "ENDED"})
TRANSFER_STATUSES = frozenset({"REQUESTED", "ACCEPTED", "REJECTED", "COMPLETED", "CANCELLED"})

# kind -> (description, permissions the caller needs besides student_report.view, needs academic year, status values)
KINDS: dict[str, tuple[str, tuple[str, ...], bool, frozenset[str] | None]] = {
    "REGISTER": ("Student register: every school record, current and ended", ("student.view",), False, RECORD_STATUSES),
    "ENROLLMENT": ("Students enrolled on a date in an academic year", ("student_roster.view",), True, EFFECTIVE_STATUSES),
    "CLASS_LIST": ("Class-wise student list for an academic year", ("student_roster.view",), True, EFFECTIVE_STATUSES),
    "SECTION_LIST": ("Section-wise student list for an academic year", ("student_roster.view",), True, EFFECTIVE_STATUSES),
    "YEAR_ENROLLMENT": ("Every enrollment of an academic year, whatever its state", ("student_enrollment.view",), True, ENROLLMENT_STATUSES),
    "PLANNED": ("Planned enrollments of an academic year", ("student_roster.view",), True, None),
    "WITHDRAWN": ("Students withdrawn from the school", ("student_lifecycle.view",), False, None),
    "TRANSFERS": ("Transfers out of and into the school", ("student_transfer.view",), False, TRANSFER_STATUSES),
    "DEMOGRAPHICS": ("Enrolled students by class and gender (counts only)", ("student_roster.view",), True, EFFECTIVE_STATUSES),
}
_NEEDS_CAMPUS_FILTERS = frozenset({"ENROLLMENT", "CLASS_LIST", "SECTION_LIST", "YEAR_ENROLLMENT", "PLANNED", "DEMOGRAPHICS"})


@dataclass(frozen=True)
class Filters:
    academic_year_id: int | None = None
    class_id: int | None = None
    stream_id: int | None = None
    section_id: int | None = None
    campus_id: int | None = None
    status: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    as_of: date | None = None

    def given(self) -> dict[str, Any]:
        return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in self.__dict__.items() if v is not None}


@dataclass
class ReportResult:
    kind: str
    columns: list[str]
    rows: list[dict[str, Any]]
    total: int
    limit: int
    offset: int
    as_of: date | None = None
    summary: dict[str, Any] = field(default_factory=dict)


def ist_today() -> date:
    """Today's date in the Gujarat-MVP calendar."""
    return datetime.now(MVP_TIMEZONE).date()


def _clamp(value: date, low: date, high: date) -> date:
    return max(low, min(value, high))


def list_kinds(session: Session, ctx: AuthContext, organization_id: int, school_id: int) -> list[dict[str, Any]]:
    """The report catalogue: no student data, but open only to those who may open this school's reports."""
    begin(session, ctx, organization_id, school_id, VIEW)
    return [
        {"kind": k, "description": d, "needs_academic_year": y, "statuses": sorted(s) if s else []}
        for k, (d, _p, y, s) in KINDS.items()
    ]


def _year(session: Session, organization_id: int, school_id: int, year_id: int) -> AcademicYear:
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


def _check(kind: str, f: Filters, access: Access, school_id: int) -> tuple[bool, date | None]:
    """Validate the request against the kind; returns (needs names, resolved as_of placeholder)."""
    if kind not in KINDS:
        raise InvalidInput("Unknown report kind.")
    _desc, perms, needs_year, statuses = KINDS[kind]
    for code in perms:
        access.require(code, school_id)
    if needs_year and f.academic_year_id is None:
        raise InvalidInput("academic_year_id is required for this report.")
    if not needs_year and f.academic_year_id is not None and kind not in ("WITHDRAWN",):
        raise InvalidInput("academic_year_id does not apply to this report.")
    if f.status is not None and (statuses is None or f.status not in statuses):
        raise InvalidInput("status is not valid for this report.")
    if kind not in _NEEDS_CAMPUS_FILTERS and any(
        v is not None for v in (f.class_id, f.stream_id, f.section_id, f.campus_id)
    ):
        raise InvalidInput("Class, stream, section and campus filters do not apply to this report.")
    if f.section_id is not None and f.class_id is None:
        raise InvalidInput("class_id is required with section_id.")
    if f.date_from and f.date_to and f.date_to < f.date_from:
        raise InvalidInput("date_to cannot be before date_from.")
    if f.as_of is not None and kind not in ("ENROLLMENT", "CLASS_LIST", "SECTION_LIST", "DEMOGRAPHICS"):
        raise InvalidInput("as_of applies to enrolment-on-a-date reports only.")
    return access.allows("student.view", school_id), None


def _identity_join(model, stmt: Select, student_col) -> Select:
    return stmt.join(
        StudentIdentityVersion,
        and_(
            StudentIdentityVersion.organization_id == model.organization_id,
            StudentIdentityVersion.student_id == student_col,
            StudentIdentityVersion.superseded_at.is_(None),
        ),
    )


def _numbers(stmt: Select, record_col, org_col) -> tuple[Select, Any, Any]:
    adm, gr = aliased(StudentIdentifier), aliased(StudentIdentifier)
    for alias, registry in ((adm, "ADMISSION_NO"), (gr, "GR_NO")):
        stmt = stmt.outerjoin(
            alias,
            and_(
                alias.organization_id == org_col,
                alias.student_school_record_id == record_col,
                alias.registry_type == registry,
                alias.status == "CURRENT",
            ),
        )
    return stmt, adm.identifier_value.label("admission_number"), gr.identifier_value.label("gr_number")


def _build(
    session: Session, kind: str, organization_id: int, school_id: int, f: Filters, access: Access, school: School, day: date | None
) -> tuple[Select, list[str], dict[str, Any]]:
    """The statement of one report, its column keys in order, and any summary. No paging here."""
    names = access.allows("student.view", school_id)
    numbers = access.allows("student_identifier.view", school_id)
    IV, PD = StudentIdentityVersion, StudentPersonalDetail
    summary: dict[str, Any] = {}

    if kind == "REGISTER":
        R = StudentSchoolRecord
        cols = [R.student_id.label("student_id"), R.id.label("record_id"), R.status.label("record_status"),
                R.origin.label("record_origin"), R.started_on.label("started_on"), R.ended_on.label("ended_on"),
                GeneralRegisterEntry.status.label("register_status")]
        keys = ["student_id", "record_id", "record_status", "record_origin", "started_on", "ended_on", "register_status"]
        stmt = select(*cols).select_from(R).outerjoin(
            GeneralRegisterEntry,
            and_(GeneralRegisterEntry.organization_id == R.organization_id,
                 GeneralRegisterEntry.student_school_record_id == R.id),
        )
        stmt = _identity_join(R, stmt, R.student_id).outerjoin(
            PD, and_(PD.organization_id == R.organization_id, PD.student_id == R.student_id))
        stmt = stmt.add_columns(IV.full_name.label("full_name"), IV.date_of_birth.label("date_of_birth"),
                                PD.gender.label("gender"))
        keys += ["full_name", "date_of_birth", "gender"]
        if numbers:
            stmt, adm, gr = _numbers(stmt, R.id, R.organization_id)
            stmt = stmt.add_columns(adm, gr)
            keys += ["admission_number", "gr_number"]
        stmt = stmt.where(R.organization_id == organization_id, R.school_id == school_id)
        if f.status:
            stmt = stmt.where(R.status == f.status)
        if f.date_from:
            stmt = stmt.where(R.started_on >= f.date_from)
        if f.date_to:
            stmt = stmt.where(R.started_on <= f.date_to)
        return stmt.order_by(IV.full_name, R.id), keys, summary

    if kind == "WITHDRAWN":
        W, R = StudentWithdrawal, StudentSchoolRecord
        stmt = select(W.student_id.label("student_id"), W.id.label("withdrawal_id"), W.record_id.label("record_id"),
                      W.leaving_on.label("leaving_on"), W.reason.label("reason"),
                      W.institutional_reference.label("institutional_reference"))
        keys = ["student_id", "withdrawal_id", "record_id", "leaving_on", "reason", "institutional_reference"]
        if names:
            stmt = _identity_join(W, stmt, W.student_id).add_columns(IV.full_name.label("full_name"))
            keys.append("full_name")
        if numbers:
            stmt, adm, gr = _numbers(stmt, W.record_id, W.organization_id)
            stmt = stmt.add_columns(adm, gr)
            keys += ["admission_number", "gr_number"]
        stmt = stmt.where(W.organization_id == organization_id, W.school_id == school_id)
        if f.date_from:
            stmt = stmt.where(W.leaving_on >= f.date_from)
        if f.date_to:
            stmt = stmt.where(W.leaving_on <= f.date_to)
        return stmt.order_by(W.leaving_on.desc(), W.id.desc()), keys, summary

    if kind == "TRANSFERS":
        T = StudentTransfer
        other_id = case((T.source_school_id == school_id, T.destination_school_id), else_=T.source_school_id)
        other = aliased(School)
        direction = case((T.source_school_id == school_id, "OUTGOING"), else_="INCOMING")
        stmt = select(T.id.label("transfer_id"), T.student_id.label("student_id"), direction.label("direction"),
                      T.status.label("status"), T.effective_on.label("effective_on"), T.reason.label("reason"),
                      other_id.label("counterpart_school_id"), other.display_name.label("counterpart_school_name"))
        keys = ["transfer_id", "student_id", "direction", "status", "effective_on", "reason",
                "counterpart_school_id", "counterpart_school_name"]
        stmt = stmt.join(other, and_(other.organization_id == T.organization_id, other.id == other_id))
        if names:
            # A school sees a student's name only once it holds a record of the student: an incoming request that
            # has not been completed must not disclose another school's student.
            held = exists().where(
                StudentSchoolRecord.organization_id == T.organization_id,
                StudentSchoolRecord.student_id == T.student_id,
                StudentSchoolRecord.school_id == school_id,
            )
            stmt = _identity_join(T, stmt, T.student_id).add_columns(case((held, IV.full_name), else_=None).label("full_name"))
            keys.append("full_name")
        stmt = stmt.where(T.organization_id == organization_id,
                          or_(T.source_school_id == school_id, T.destination_school_id == school_id))
        if f.status:
            stmt = stmt.where(T.status == f.status)
        if f.date_from:
            stmt = stmt.where(T.effective_on >= f.date_from)
        if f.date_to:
            stmt = stmt.where(T.effective_on <= f.date_to)
        return stmt.order_by(T.effective_on.desc(), T.id.desc()), keys, summary

    # Everything left reads enrollments with a placement.
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    AC, AS, ST, CP = AcademicClass, AcademicSection, AcademicStream, Campus
    year = _year(session, organization_id, school_id, f.academic_year_id)
    conditions = [E.organization_id == organization_id, E.school_id == school_id, E.academic_year_id == year.id]
    if kind == "YEAR_ENROLLMENT":
        # The placement that stands for the enrollment: its current one, else its latest closed one.
        rep = (
            select(StudentEnrollmentPlacement.id)
            .where(
                StudentEnrollmentPlacement.organization_id == E.organization_id,
                StudentEnrollmentPlacement.enrollment_id == E.id,
                StudentEnrollmentPlacement.status.in_(("CURRENT", "HISTORICAL")),
            )
            .order_by(
                (StudentEnrollmentPlacement.status == "CURRENT").desc(),
                StudentEnrollmentPlacement.effective_from.desc(),
                StudentEnrollmentPlacement.id.desc(),
            )
            .limit(1)
            .correlate(E)
            .scalar_subquery()
        )
        join = and_(P.organization_id == E.organization_id, P.id == rep)
        outer = True
        if f.status:
            conditions.append(E.status == f.status)
    elif kind == "PLANNED":
        join = and_(P.organization_id == E.organization_id, P.enrollment_id == E.id, P.status == "CURRENT")
        outer = False
        conditions.append(E.status == "PLANNED")
    else:
        today = ist_today()
        day = f.as_of or _clamp(today, year.starts_on, year.ends_on)
        if day < year.starts_on or day > year.ends_on:
            raise InvalidInput("as_of must fall within the academic year.")
        if f.as_of is not None and day < today:
            access.require(HISTORY, school_id)
        join = and_(
            P.organization_id == E.organization_id, P.enrollment_id == E.id,
            P.status.in_(("CURRENT", "HISTORICAL")), P.effective_from <= day,
            or_(P.effective_to.is_(None), P.effective_to >= day),
        )
        outer = False
        conditions += [
            E.status.in_(tuple(EFFECTIVE_STATUSES)), E.started_on <= day,
            or_(E.ended_on.is_(None), E.ended_on >= day),
        ]
        if f.status:
            conditions.append(E.status == f.status)
        summary["as_of"] = day.isoformat()
    stmt = select(E.student_id.label("student_id"), E.id.label("enrollment_id"), E.status.label("enrollment_status"),
                  E.academic_year_id.label("academic_year_id"), E.started_on.label("enrolled_on"),
                  E.ended_on.label("ended_on"))
    keys = ["student_id", "enrollment_id", "enrollment_status", "academic_year_id", "enrolled_on", "ended_on"]
    stmt = stmt.select_from(E)
    stmt = stmt.outerjoin(P, join) if outer else stmt.join(P, join)
    stmt = stmt.outerjoin(AC, and_(AC.organization_id == P.organization_id, AC.id == P.class_id))
    stmt = stmt.outerjoin(AS, and_(AS.organization_id == P.organization_id, AS.id == P.section_id))
    stmt = stmt.outerjoin(ST, and_(ST.organization_id == P.organization_id, ST.id == P.stream_id))
    stmt = stmt.outerjoin(CP, and_(CP.organization_id == P.organization_id, CP.id == P.campus_id))
    stmt = stmt.add_columns(
        P.class_id.label("class_id"), AC.name.label("class_name"), P.stream_id.label("stream_id"),
        ST.name.label("stream_name"), P.section_id.label("section_id"), AS.name.label("section_name"),
        P.campus_id.label("campus_id"), CP.name.label("campus_name"), P.effective_from.label("placement_from"),
        P.effective_to.label("placement_to"),
    )
    keys += ["class_id", "class_name", "stream_id", "stream_name", "section_id", "section_name", "campus_id",
             "campus_name", "placement_from", "placement_to"]
    for column, value in ((P.class_id, f.class_id), (P.stream_id, f.stream_id), (P.section_id, f.section_id),
                          (P.campus_id, f.campus_id)):
        if value is not None:
            conditions.append(column == value)
    if f.date_from:
        conditions.append(E.started_on >= f.date_from)
    if f.date_to:
        conditions.append(E.started_on <= f.date_to)
    if names:
        stmt = _identity_join(E, stmt, E.student_id).outerjoin(
            PD, and_(PD.organization_id == E.organization_id, PD.student_id == E.student_id))
        stmt = stmt.add_columns(IV.full_name.label("full_name"), IV.date_of_birth.label("date_of_birth"),
                                PD.gender.label("gender"))
        keys += ["full_name", "date_of_birth", "gender"]
    if numbers:
        stmt, adm, gr = _numbers(stmt, E.student_school_record_id, E.organization_id)
        stmt = stmt.add_columns(adm, gr)
        keys += ["admission_number", "gr_number"]
    stmt = stmt.where(*conditions)

    if kind == "DEMOGRAPHICS":
        # Counts only: no student, name or number appears. Gender is aggregated, never listed per student.
        base = (
            select(E.id.label("eid"), P.class_id.label("class_id"), AC.name.label("class_name"),
                   func.coalesce(PD.gender, "NOT_RECORDED").label("gender"))
            .select_from(E)
            .join(P, join)
            .outerjoin(AC, and_(AC.organization_id == P.organization_id, AC.id == P.class_id))
            .outerjoin(PD, and_(PD.organization_id == E.organization_id, PD.student_id == E.student_id))
        )
        base = base.where(*conditions)
        sub = base.subquery()
        agg = (
            select(sub.c.class_id, sub.c.class_name, sub.c.gender, func.count().label("student_count"))
            .group_by(sub.c.class_id, sub.c.class_name, sub.c.gender)
            .order_by(sub.c.class_id, sub.c.gender)
        )
        return agg, ["class_id", "class_name", "gender", "student_count"], summary

    if kind == "CLASS_LIST":
        order = [AC.display_order, AC.id]
    elif kind == "SECTION_LIST":
        order = [AC.display_order, AC.id, AS.display_order, AS.id]
    else:
        order = [P.class_id, P.section_id]
    order += [IV.full_name] if names else []
    return stmt.order_by(*order, E.id), keys, summary


def _jsonable(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def run_report(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    kind: str,
    f: Filters,
    *,
    limit: int = 50,
    offset: int = 0,
) -> ReportResult:
    school, access = begin(session, ctx, organization_id, school_id, VIEW)
    _check(kind, f, access, school_id)
    stmt, keys, summary = _build(session, kind, organization_id, school_id, f, access, school, None)
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    limit = max(1, min(limit, MAX_PAGE))
    rows = session.execute(stmt.limit(limit).offset(max(0, offset))).mappings().all()
    if kind == "DEMOGRAPHICS":
        summary["students"] = int(sum(r["student_count"] for r in session.execute(stmt).mappings().all()))
    return ReportResult(
        kind=kind, columns=keys, rows=[{k: _jsonable(r[k]) for k in keys} for r in rows], total=int(total),
        limit=limit, offset=max(0, offset), as_of=None, summary=summary,
    )


# --- export ---------------------------------------------------------------------------------------------------------

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n")


def csv_cell(value: Any) -> str:
    """One CSV cell. Text that a spreadsheet could read as a formula is made inert; numbers are left alone."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = value.isoformat() if isinstance(value, (date, datetime)) else str(value)
    if text.lstrip(" ")[:1] in _FORMULA_STARTS or text[:1] in _FORMULA_STARTS:
        return "'" + text
    return text


def export_csv(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    kind: str,
    f: Filters,
) -> tuple[bytes, str, int]:
    """The report as CSV bytes, a file name and the row count. Needs ``student_report.export`` as well."""
    school, access = begin(session, ctx, organization_id, school_id, VIEW)
    access.require(EXPORT, school_id)
    _check(kind, f, access, school_id)
    stmt, keys, summary = _build(session, kind, organization_id, school_id, f, access, school, None)
    rows = session.execute(stmt.limit(MAX_EXPORT_ROWS + 1)).mappings().all()
    if len(rows) > MAX_EXPORT_ROWS:
        raise InvalidInput(f"The export would exceed {MAX_EXPORT_ROWS} rows. Narrow the filters.")
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([csv_cell(k) for k in keys])
    for row in rows:
        writer.writerow([csv_cell(row[k]) for k in keys])
    tenant_event(
        session, ctx, "student_report.exported", school,
        changes={"kind": kind, "rows": len(rows), "columns": keys, "filters": f.given()}, school_id=school_id,
    )
    name = f"student-report-{kind.lower().replace('_', '-')}-{ist_today().isoformat()}.csv"
    return ("\ufeff" + buffer.getvalue()).encode("utf-8"), name, len(rows)


# --- dashboard ------------------------------------------------------------------------------------------------------


def dashboard(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    academic_year_id: int | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Lightweight school-level counts. Aggregates only: no student, name or number appears."""
    school, access = begin(session, ctx, organization_id, school_id, VIEW)
    R, E, P = StudentSchoolRecord, StudentEnrollment, StudentEnrollmentPlacement
    today = ist_today()
    out: dict[str, Any] = {"school_id": school_id, "generated_on": today.isoformat()}
    counts = dict(
        session.execute(
            select(R.status, func.count()).where(R.organization_id == organization_id, R.school_id == school_id)
            .group_by(R.status)
        ).all()
    )
    out["students"] = {"with_active_record": int(counts.get("ACTIVE", 0)), "with_ended_record": int(counts.get("ENDED", 0)),
                       "records": int(sum(counts.values()))}
    if academic_year_id is None:
        academic_year_id = session.scalar(
            select(AcademicYear.id).where(
                AcademicYear.organization_id == organization_id, AcademicYear.school_id == school_id,
                AcademicYear.status == "ACTIVE",
            ).order_by(AcademicYear.starts_on.desc()).limit(1)
        )
    out["academic_year_id"] = academic_year_id
    out["enrollment"] = None
    if academic_year_id is not None:
        year = _year(session, organization_id, school_id, academic_year_id)
        day = as_of or _clamp(today, year.starts_on, year.ends_on)
        if day < year.starts_on or day > year.ends_on:
            raise InvalidInput("as_of must fall within the academic year.")
        if day < today and as_of is not None:
            access.require(HISTORY, school_id)
        by_status = dict(
            session.execute(
                select(E.status, func.count()).where(
                    E.organization_id == organization_id, E.school_id == school_id, E.academic_year_id == year.id
                ).group_by(E.status)
            ).all()
        )
        effective = and_(
            E.status.in_(tuple(EFFECTIVE_STATUSES)), E.started_on <= day, or_(E.ended_on.is_(None), E.ended_on >= day),
            P.status.in_(("CURRENT", "HISTORICAL")), P.effective_from <= day,
            or_(P.effective_to.is_(None), P.effective_to >= day),
        )
        base = (
            select(E.id.label("eid"), P.class_id, P.section_id, P.campus_id)
            .join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id))
            .where(E.organization_id == organization_id, E.school_id == school_id, E.academic_year_id == year.id, effective)
            .subquery()
        )
        def distribution(column, model, label):
            rows = session.execute(
                select(column, model.name, func.count())
                .select_from(base)
                .outerjoin(model, and_(model.organization_id == organization_id, model.id == column))
                .group_by(column, model.name).order_by(column)
            ).all()
            return [{label: r[0], "name": r[1], "students": int(r[2])} for r in rows]
        out["enrollment"] = {
            "as_of": day.isoformat(),
            "effective": int(session.scalar(select(func.count()).select_from(base)) or 0),
            "by_status": {k: int(by_status.get(k, 0)) for k in sorted(ENROLLMENT_STATUSES)},
            "planned": int(by_status.get("PLANNED", 0)),
            "by_class": distribution(base.c.class_id, AcademicClass, "class_id"),
            "by_section": distribution(base.c.section_id, AcademicSection, "section_id"),
            "by_campus": distribution(base.c.campus_id, Campus, "campus_id"),
        }
    since = today - timedelta(days=30)
    out["last_30_days"] = {
        "from": since.isoformat(),
        "withdrawals": int(session.scalar(
            select(func.count()).where(StudentWithdrawal.organization_id == organization_id,
                                       StudentWithdrawal.school_id == school_id, StudentWithdrawal.leaving_on >= since)
        ) or 0),
        "transfers_out": int(session.scalar(
            select(func.count()).where(StudentTransfer.organization_id == organization_id,
                                       StudentTransfer.source_school_id == school_id, StudentTransfer.effective_on >= since)
        ) or 0),
        "transfers_in": int(session.scalar(
            select(func.count()).where(StudentTransfer.organization_id == organization_id,
                                       StudentTransfer.destination_school_id == school_id,
                                       StudentTransfer.effective_on >= since)
        ) or 0),
    }
    first = date(today.year - 1, today.month, 1)
    trend = session.execute(
        select(func.extract("year", R.started_on), func.extract("month", R.started_on), func.count())
        .where(R.organization_id == organization_id, R.school_id == school_id, R.started_on >= first)
        .group_by(func.extract("year", R.started_on), func.extract("month", R.started_on))
        .order_by(func.extract("year", R.started_on), func.extract("month", R.started_on))
    ).all()
    out["admissions_by_month"] = [{"month": f"{int(y):04d}-{int(m):02d}", "records_started": int(c)} for y, m, c in trend]
    return out
