"""The teacher view: current classes (S3) and past academic years (S4).

Every response is built from an explicit list of fields, and every list is narrowed inside
the database query, before counting and paging. Nothing here writes a record except the
audit of a guardian-contact view.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.academics.extended_models import AcademicSubject
from app.academics.models import AcademicClass, AcademicSection, AcademicYear
from app.audit.denials import guarded
from app.audit.events import tenant_event
from app.authz.access import current_school_memberships
from app.authz.clock import current_marks
from app.authz.context import AuthContext
from app.authz.models import OrganizationMembership
from app.db.transaction import service_transaction
from app.errors import NotFound
from app.students._scope import MVP_TIMEZONE
from app.students.academic_ops_models import StudentSubjectEnrollment
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.models import Student, StudentIdentityVersion, StudentPersonalDetail
from app.students.register_models import StudentIdentifier
from app.students.relationship_models import RelatedPerson, StudentGuardianRelationship
from app.teaching import access as view
from app.teaching.models import (
    ACTIVE,
    CANCELLED,
    SchoolTeacherAccessSetting,
    StaffTeachingAssignment,
)

MAX_PAGE = 100
GUARDIAN_TYPES = ("MOTHER", "FATHER", "LEGAL_GUARDIAN")

E, P = StudentEnrollment, StudentEnrollmentPlacement


def _page(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, MAX_PAGE)), max(0, offset)


def _names(session: Session, scope: view.TeacherScope, model, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return dict(
        session.execute(
            select(model.id, model.name).where(
                model.organization_id == scope.organization_id,
                model.school_id == scope.school_id,
                model.id.in_(ids),
            )
        ).all()
    )


def _linked_staff(session: Session, scope: view.TeacherScope) -> set[int]:
    """Members still part of this School. Suspension is not departure."""
    links = current_school_memberships(
        current_marks(session), scope.organization_id, scope.school_id
    )
    return set(
        session.scalars(
            select(OrganizationMembership.id).where(
                OrganizationMembership.organization_id == scope.organization_id,
                OrganizationMembership.membership_status != "REVOKED",
                OrganizationMembership.id.in_(links),
            )
        )
    )


def _teachers(
    session: Session,
    scope: view.TeacherScope,
    academic_year_id: int,
    class_id: int,
    section_id: int | None,
    *,
    current: bool,
) -> list[dict[str, Any]]:
    """Who is (or was) responsible for a class or section. A professional contact is given
    only for current teachers who are still at the School."""
    A = StaffTeachingAssignment
    query = select(A).where(
        A.organization_id == scope.organization_id,
        A.school_id == scope.school_id,
        A.academic_year_id == academic_year_id,
        A.class_id == class_id,
    )
    if section_id is not None:
        query = query.where(or_(A.section_id.is_(None), A.section_id == section_id))
    if current:
        query = query.where(
            A.status == ACTIVE, A.starts_on <= scope.today, A.ends_on >= scope.today
        )
    else:
        query = query.where(A.status != CANCELLED, A.starts_on <= scope.today)
    rows = session.scalars(query.order_by(A.responsibility, A.teacher_name_snapshot, A.id)).all()
    linked = _linked_staff(session, scope)
    contacts = {}
    if current:
        ids = {r.membership_id for r in rows if r.membership_id in linked}
        if ids:
            M = OrganizationMembership
            contacts = {
                i: (email, phone)
                for i, email, phone in session.execute(
                    select(M.id, M.work_email, M.work_phone).where(
                        M.organization_id == scope.organization_id, M.id.in_(ids)
                    )
                )
            }
    subjects = _names(session, scope, AcademicSubject, {r.subject_id for r in rows if r.subject_id})
    out = []
    for row in rows:
        email, phone = contacts.get(row.membership_id, (None, None))
        out.append(
            {
                "teacher_name": row.teacher_name_snapshot,
                "responsibility": row.responsibility,
                "section_id": row.section_id,
                "subject_id": row.subject_id,
                "subject_name": subjects.get(row.subject_id),
                # None: recorded by name only, so there is no account to ask about.
                "left_school": None if row.membership_id is None else row.membership_id not in linked,
                "work_email": email,
                "work_phone": phone,
                "starts_on": row.starts_on,
                "ends_on": row.ends_on,
            }
        )
    return out


# --- current view (S3) --------------------------------------------------------------------------


@guarded("teacher_view.classes", read=True)
def my_classes(
    session: Session, context: AuthContext, organization_id: int, school_id: int
) -> list[dict[str, Any]]:
    with service_transaction(session):
        scope = view.teacher_scope(session, context, organization_id, school_id)
        scope.require_current()
        scope.require(view.ROSTER)
        grants = [
            g
            for g in scope.current
            if view.can_view_current_class(scope, g.academic_year_id, g.class_id, g.section_id)
        ]
        classes = _names(session, scope, AcademicClass, {g.class_id for g in grants})
        sections = _names(session, scope, AcademicSection, {g.section_id for g in grants if g.section_id})
        A = StaffTeachingAssignment
        mine = session.scalars(
            select(A).where(
                A.organization_id == organization_id,
                A.school_id == school_id,
                A.membership_id == scope.membership_id,
                A.status == ACTIVE,
                A.starts_on <= scope.today,
                A.ends_on >= scope.today,
            )
        ).all()
        show_teachers = scope.permits(view.SUBJECTS)
        return [
            {
                "academic_year_id": g.academic_year_id,
                "class_id": g.class_id,
                "class_name": classes.get(g.class_id),
                "section_id": g.section_id,
                "section_name": sections.get(g.section_id),
                "my_responsibilities": sorted(
                    {
                        r.responsibility
                        for r in mine
                        if (r.academic_year_id, r.class_id, r.section_id)
                        == (g.academic_year_id, g.class_id, g.section_id)
                    }
                ),
                "teachers": _teachers(
                    session, scope, g.academic_year_id, g.class_id, g.section_id, current=True
                )
                if show_teachers
                else [],
            }
            for g in grants
        ]


def _live_identity_join(organization_id: int):
    return and_(
        StudentIdentityVersion.organization_id == organization_id,
        StudentIdentityVersion.student_id == E.student_id,
        StudentIdentityVersion.superseded_at.is_(None),
    )


def _current_rows(organization_id: int, school_id: int, *columns):
    return (
        select(*columns)
        .select_from(E)
        .join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id))
        .join(StudentIdentityVersion, _live_identity_join(organization_id))
        .where(E.organization_id == organization_id, E.school_id == school_id)
    )


@guarded("teacher_view.students", read=True)
def my_students(
    session: Session,
    context: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    class_id: int | None = None,
    section_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    with service_transaction(session):
        scope = view.teacher_scope(session, context, organization_id, school_id)
        scope.require_current()
        scope.require(view.ROSTER)
        conditions = view.current_conditions(scope)
        if class_id is not None:
            conditions.append(P.class_id == class_id)
        if section_id is not None:
            conditions.append(P.section_id == section_id)
        base = _current_rows(
            organization_id,
            school_id,
            E.student_id, E.academic_year_id, P.class_id, P.section_id,
            StudentIdentityVersion.full_name,
        ).where(*conditions)
        total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
        assigned = any(
            (class_id is None or g.class_id == class_id)
            and (section_id is None or g.section_id in (None, section_id))
            for g in scope.current
        )
        if not total and (class_id is not None or section_id is not None) and not assigned:
            raise NotFound("Class not found in your assignments.")
        limit, offset = _page(limit, offset)
        rows = session.execute(
            base.order_by(P.class_id, P.section_id, StudentIdentityVersion.full_name, E.student_id)
            .limit(limit)
            .offset(offset)
        ).all()
        show_names = scope.permits(view.PROFILE)
        return {
            "total": int(total),
            "items": [
                {
                    "student_id": r.student_id,
                    "full_name": r.full_name if show_names else None,
                    "academic_year_id": r.academic_year_id,
                    "class_id": r.class_id,
                    "section_id": r.section_id,
                }
                for r in rows
            ],
        }


def _covered(session: Session, scope: view.TeacherScope, student_id: int):
    """The student's current enrollment and placement inside the actor's coverage."""
    found = session.execute(
        _current_rows(scope.organization_id, scope.school_id, E, P).where(
            E.student_id == student_id, *view.current_conditions(scope)
        )
    ).first()
    if found is None:
        raise NotFound("Student not found.")
    return found


def _subjects(
    session: Session, scope: view.TeacherScope, enrollment_id: int, *, today_only: bool
) -> list[dict[str, Any]]:
    S = StudentSubjectEnrollment
    query = select(S.subject_id).where(
        S.organization_id == scope.organization_id,
        S.school_id == scope.school_id,
        S.enrollment_id == enrollment_id,
    )
    if today_only:
        query = query.where(
            S.status == "ACTIVE",
            S.effective_from <= scope.today,
            or_(S.effective_to.is_(None), S.effective_to >= scope.today),
        )
    else:
        query = query.where(S.status != "CANCELLED")
    ids = set(session.scalars(query))
    names = _names(session, scope, AcademicSubject, ids)
    return [{"subject_id": i, "name": names.get(i)} for i in sorted(ids, key=lambda i: names.get(i) or "")]


@guarded("teacher_view.student", read=True)
def my_student(
    session: Session, context: AuthContext, organization_id: int, school_id: int, student_id: int
) -> dict[str, Any]:
    with service_transaction(session):
        scope = view.teacher_scope(session, context, organization_id, school_id)
        scope.require_current()
        scope.require(view.ROSTER)
        scope.require(view.PROFILE)
        enrollment, placement = _covered(session, scope, student_id)
        identity = session.scalar(
            select(StudentIdentityVersion).where(
                StudentIdentityVersion.organization_id == organization_id,
                StudentIdentityVersion.student_id == student_id,
                StudentIdentityVersion.superseded_at.is_(None),
            )
        )
        gender = session.scalar(
            select(StudentPersonalDetail.gender).where(
                StudentPersonalDetail.organization_id == organization_id,
                StudentPersonalDetail.student_id == student_id,
            )
        )
        admission_no = session.scalar(
            select(StudentIdentifier.identifier_value)
            .where(
                StudentIdentifier.organization_id == organization_id,
                StudentIdentifier.school_id == school_id,
                StudentIdentifier.student_id == student_id,
                StudentIdentifier.registry_type == "ADMISSION_NO",
                StudentIdentifier.status == "CURRENT",
            )
            .limit(1)
        )
        subjects_allowed = scope.permits(view.SUBJECTS)
        classes = _names(session, scope, AcademicClass, {placement.class_id})
        sections = _names(
            session, scope, AcademicSection, {placement.section_id} if placement.section_id else set()
        )
        return {
            "student_id": student_id,
            "full_name": identity.full_name,
            "preferred_name": identity.preferred_name,
            "date_of_birth": identity.date_of_birth,
            "gender": gender,
            "admission_no": admission_no,
            "academic_year_id": enrollment.academic_year_id,
            "class_id": placement.class_id,
            "class_name": classes.get(placement.class_id),
            "section_id": placement.section_id,
            "section_name": sections.get(placement.section_id),
            "subjects": _subjects(session, scope, enrollment.id, today_only=True)
            if subjects_allowed
            else [],
            "teachers": _teachers(
                session, scope, enrollment.academic_year_id, placement.class_id,
                placement.section_id, current=True,
            )
            if subjects_allowed
            else [],
        }


@guarded("teacher_view.guardians", read=True)
def my_student_guardians(
    session: Session, context: AuthContext, organization_id: int, school_id: int, student_id: int
) -> dict[str, Any]:
    """One student per call. A contact view is audited with identifiers only."""
    with service_transaction(session):
        scope = view.teacher_scope(session, context, organization_id, school_id)
        scope.require_current()
        scope.require(view.ROSTER)
        scope.require(view.GUARDIANS)
        _covered(session, scope, student_id)
        enabled = bool(
            session.scalar(
                select(SchoolTeacherAccessSetting.guardian_contacts_enabled).where(
                    SchoolTeacherAccessSetting.organization_id == organization_id,
                    SchoolTeacherAccessSetting.school_id == school_id,
                )
            )
        )
        G = StudentGuardianRelationship
        rows = session.execute(
            select(G, RelatedPerson)
            .join(
                RelatedPerson,
                and_(
                    RelatedPerson.organization_id == G.organization_id,
                    RelatedPerson.id == G.person_id,
                ),
            )
            .where(
                G.organization_id == organization_id,
                G.student_id == student_id,
                G.relationship_type.in_(GUARDIAN_TYPES),
                G.verification_status != "REJECTED",
                G.status == "ACTIVE",
                G.started_on <= scope.today,
                RelatedPerson.status == "ACTIVE",
            )
            .order_by(G.is_primary.desc(), G.relationship_type, G.id)
        ).all()
        # A restriction follows the person for this student: another or an ended relationship
        # to the same person must not reveal what one of them withholds.
        withheld = set(
            session.scalars(
                select(G.person_id).where(
                    G.organization_id == organization_id,
                    G.student_id == student_id,
                    G.contact_restriction == "WITHHOLD",
                )
            )
        )
        items, revealed = [], 0
        for relationship, person in rows:
            if person.id in withheld:
                state = "RESTRICTED"
            elif not enabled:
                state = "NOT_ENABLED"
            elif not scope.permits(view.CONTACTS):
                state = "NOT_PERMITTED"
            else:
                state = "AVAILABLE"
                revealed += 1
            open_ = state == "AVAILABLE"
            items.append(
                {
                    "name": person.full_name,
                    "relationship_type": relationship.relationship_type,
                    "mobile_number": person.mobile_number if open_ else None,
                    "email": person.email if open_ else None,
                    "contact_status": state,
                }
            )
        if revealed:
            student = session.scalar(
                select(Student).where(
                    Student.organization_id == organization_id, Student.id == student_id
                )
            )
            tenant_event(
                session, context, "teacher_view.guardian_contacts_viewed", student,
                changes={"contacts": revealed}, school_id=school_id,
            )
        return {"items": items}


# --- history (S4) -------------------------------------------------------------------------------


def _past_years(scope: view.TeacherScope):
    return (
        AcademicYear.organization_id == scope.organization_id,
        AcademicYear.school_id == scope.school_id,
        AcademicYear.status.in_(view.PAST_STATUSES),
    )


def _past_year(session: Session, scope: view.TeacherScope, academic_year_id: int) -> AcademicYear:
    year = session.scalar(
        select(AcademicYear).where(*_past_years(scope), AcademicYear.id == academic_year_id)
    )
    if year is None or not view.can_view_historical_academic_record(session, scope, academic_year_id):
        raise NotFound("Past academic year not found.")
    return year


def _history_scope(
    session: Session, context: AuthContext, organization_id: int, school_id: int
) -> view.TeacherScope:
    scope = view.teacher_scope(session, context, organization_id, school_id)
    scope.require_history()
    scope.require(view.ENROLLMENT)
    return scope


def _name_in(organization_id: int, year: AcademicYear):
    """The name as it stood when the year ended: the oldest version still live after it."""
    end = datetime.combine(year.ends_on + timedelta(days=1), time.min, tzinfo=MVP_TIMEZONE)
    boundary = end.astimezone(UTC).replace(tzinfo=None)
    V = StudentIdentityVersion
    return (
        select(V.full_name)
        .where(
            V.organization_id == organization_id,
            V.student_id == E.student_id,
            or_(V.superseded_at.is_(None), V.superseded_at > boundary),
        )
        .order_by(V.version_number)
        .limit(1)
        .correlate(E)
        .scalar_subquery()
    )


def _history_conditions(scope: view.TeacherScope, academic_year_id: int) -> list:
    return [
        E.organization_id == scope.organization_id,
        E.school_id == scope.school_id,
        E.academic_year_id == academic_year_id,
        E.status.in_(("ACTIVE", "ENDED")),
        P.status.in_(("CURRENT", "HISTORICAL")),
        *view.visibility_conditions(scope, view.ENROLLMENT),
    ]


@guarded("teacher_view.history_years", read=True)
def history_years(
    session: Session, context: AuthContext, organization_id: int, school_id: int
) -> list[dict[str, Any]]:
    with service_transaction(session):
        scope = _history_scope(session, context, organization_id, school_id)
        denied = scope.access.resource_denied_ids(view.ENROLLMENT, "ACADEMIC_YEAR", school_id)
        years = session.scalars(
            select(AcademicYear).where(*_past_years(scope)).order_by(AcademicYear.starts_on.desc())
        )
        return [
            {
                "academic_year_id": y.id,
                "year_code": y.year_code,
                "name": y.name,
                "status": y.status,
                "starts_on": y.starts_on,
                "ends_on": y.ends_on,
            }
            for y in years
            if y.id not in denied
        ]


@guarded("teacher_view.history_students", read=True)
def history_students(
    session: Session,
    context: AuthContext,
    organization_id: int,
    school_id: int,
    academic_year_id: int,
    *,
    class_id: int | None = None,
    section_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    with service_transaction(session):
        scope = _history_scope(session, context, organization_id, school_id)
        year = _past_year(session, scope, academic_year_id)
        conditions = _history_conditions(scope, year.id)
        if class_id is not None:
            conditions.append(P.class_id == class_id)
        if section_id is not None:
            conditions.append(P.section_id == section_id)
        base = (
            select(
                E.student_id,
                P.class_id,
                P.section_id,
                _name_in(organization_id, year).label("full_name"),
            )
            .select_from(E)
            .join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id))
            .where(*conditions)
            .distinct()
        ).subquery()
        total = session.scalar(select(func.count()).select_from(base)) or 0
        limit, offset = _page(limit, offset)
        rows = session.execute(
            select(base)
            .order_by(base.c.class_id, base.c.section_id, base.c.full_name, base.c.student_id)
            .limit(limit)
            .offset(offset)
        ).all()
        show_names = scope.permits(view.PROFILE)
        return {
            "total": int(total),
            "items": [
                {
                    "student_id": r.student_id,
                    "full_name": r.full_name if show_names else None,
                    "academic_year_id": year.id,
                    "class_id": r.class_id,
                    "section_id": r.section_id,
                }
                for r in rows
            ],
        }


@guarded("teacher_view.history_student", read=True)
def history_student(
    session: Session,
    context: AuthContext,
    organization_id: int,
    school_id: int,
    academic_year_id: int,
    student_id: int,
) -> dict[str, Any]:
    with service_transaction(session):
        scope = _history_scope(session, context, organization_id, school_id)
        scope.require(view.PROFILE)
        year = _past_year(session, scope, academic_year_id)
        rows = session.execute(
            select(E.id, P, _name_in(organization_id, year).label("full_name"))
            .select_from(E)
            .join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id))
            .where(*_history_conditions(scope, year.id), E.student_id == student_id)
            .order_by(P.effective_from, P.id)
        ).all()
        if not rows:
            raise NotFound("Student not found.")
        classes = _names(session, scope, AcademicClass, {r[1].class_id for r in rows})
        sections = _names(session, scope, AcademicSection, {r[1].section_id for r in rows if r[1].section_id})
        show_subjects = scope.permits(view.SUBJECTS)
        subjects: dict[int, dict[str, Any]] = {}
        teachers: list[dict[str, Any]] = []
        for enrollment_id, placement, _ in rows:
            if not show_subjects:
                break
            for subject in _subjects(session, scope, enrollment_id, today_only=False):
                subjects[subject["subject_id"]] = subject
            for teacher in _teachers(
                session, scope, year.id, placement.class_id, placement.section_id, current=False
            ):
                if teacher not in teachers:
                    teachers.append(teacher)
        return {
            "student_id": student_id,
            "full_name": rows[0].full_name,
            "academic_year_id": year.id,
            "placements": [
                {
                    "class_id": p.class_id,
                    "class_name": classes.get(p.class_id),
                    "section_id": p.section_id,
                    "section_name": sections.get(p.section_id),
                    "from_date": p.effective_from,
                    "to_date": p.effective_to,
                }
                for _, p, _ in rows
            ],
            "subjects": list(subjects.values()),
            "teachers": teachers,
        }


@guarded("teacher_view.history_teachers", read=True)
def history_teachers(
    session: Session,
    context: AuthContext,
    organization_id: int,
    school_id: int,
    academic_year_id: int,
) -> list[dict[str, Any]]:
    with service_transaction(session):
        scope = _history_scope(session, context, organization_id, school_id)
        scope.require(view.SUBJECTS)
        year = _past_year(session, scope, academic_year_id)
        A = StaffTeachingAssignment
        classes = session.scalars(
            select(A.class_id)
            .where(
                A.organization_id == organization_id,
                A.school_id == school_id,
                A.academic_year_id == year.id,
                A.status != CANCELLED,
            )
            .distinct()
            .order_by(A.class_id)
        ).all()
        return [
            {**teacher, "class_id": class_id}
            for class_id in classes
            for teacher in _teachers(session, scope, year.id, class_id, None, current=False)
        ]
