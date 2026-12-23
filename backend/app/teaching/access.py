"""What a teacher may view, decided in one place (RBAC-014-R2-S2).

A teaching assignment, or an individual record ``ALLOW``, gives a fixed read-only teacher
view. It never becomes a role permission: ``Access.allows()`` is untouched, so no existing
endpoint opens to a teacher. Everything here is evaluated afresh on every request.

* Current view: an assignment or ``ALLOW`` in force today, over a class or section of an
  ``ACTIVE`` academic year, or over one student.
* Historical view: ``CLOSED`` and ``ARCHIVED`` years, School-wide, for active staff with a
  recent teaching relationship (the rule is ``_history_eligible``). A record ``ALLOW`` does not
  give history.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import Session

from app.academics.models import AcademicYear
from app.authz.access import Access, lock_organization, resolve
from app.authz.context import AuthContext
from app.authz.models import OrganizationMembership
from app.entitlements.catalogue import STUDENT_MANAGEMENT
from app.entitlements.service import require_module_entitlement
from app.errors import AccessDenied, NotFound
from app.organizations.models import School
from app.organizations.school_scope import enforce_school_context
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.teaching.models import ACTIVE, StaffRecordAccess, StaffTeachingAssignment
from app.teaching.restrictions import (
    Grant,
    cover,
    denied_students,
    in_force,
    restriction_of,
    school_today,
)
from app.teaching.service import _active_staff

# A part of the view is removed by a DENY of the matching permission.
PROFILE = "student.view"
ENROLLMENT = "student_enrollment.view"
ROSTER = "student_roster.view"
SUBJECTS = "student_subject.view"
GUARDIANS = "student_relationship.view"
CONTACTS = "student_relationship.contact_view"

PAST_STATUSES = ("CLOSED", "ARCHIVED")


@dataclass(frozen=True)
class TeacherScope:
    school: School
    membership_id: int
    today: date
    access: Access
    current: tuple[Grant, ...] = ()
    student_ids: frozenset[int] = frozenset()
    history: bool = False
    denied: tuple[Grant, ...] = ()
    denied_student_ids: frozenset[int] = field(default_factory=frozenset)

    @property
    def school_id(self) -> int:
        return self.school.id

    @property
    def organization_id(self) -> int:
        return self.school.organization_id

    def permits(self, permission: str) -> bool:
        """False when a DENY removes this part of the view."""
        school_id = self.school.id
        if permission in self.access.denied_tenant:
            return False
        if permission in self.access.denied_schools.get(school_id, ()):
            return False
        # A department restriction cannot be confined to students, so it removes the part.
        return not self.access.resource_denied_ids(permission, "DEPARTMENT", school_id)

    def require(self, permission: str) -> None:
        if not self.permits(permission):
            raise AccessDenied(f"Not permitted: {permission}.")

    def require_current(self) -> None:
        if not (self.current or self.student_ids):
            raise AccessDenied("You have no current teaching or viewing assignment in this school.")

    def require_history(self) -> None:
        if not self.history:
            raise AccessDenied("Historical records need a teaching assignment in this school.")


def visibility_conditions(scope: TeacherScope, permission: str) -> list:
    """Conditions on the enrollment/placement join that remove restricted rows."""
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    conditions = []
    if scope.denied_student_ids:
        conditions.append(E.student_id.not_in(scope.denied_student_ids))
    if scope.denied:
        conditions.append(
            E.student_id.not_in(denied_students(scope.organization_id, scope.school_id, scope.denied))
        )
    for part in (permission, PROFILE):
        campuses = scope.access.resource_denied_ids(part, "CAMPUS", scope.school_id)
        if campuses:
            conditions.append(or_(P.campus_id.is_(None), P.campus_id.not_in(campuses)))
        years = scope.access.resource_denied_ids(part, "ACADEMIC_YEAR", scope.school_id)
        if years:
            conditions.append(E.academic_year_id.not_in(years))
    return conditions


def current_conditions(scope: TeacherScope, permission: str = ROSTER) -> list:
    """The current roster: active enrollment with a current placement inside the coverage."""
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    years = sorted({g.academic_year_id for g in scope.current})
    covered = [cover(scope.current)]
    if scope.student_ids:
        covered.append(E.student_id.in_(scope.student_ids))
    active_years = select(AcademicYear.id).where(
        AcademicYear.organization_id == scope.organization_id,
        AcademicYear.school_id == scope.school_id,
        AcademicYear.status == "ACTIVE",
    )
    return [
        E.status == "ACTIVE",
        P.status == "CURRENT",
        E.academic_year_id.in_(active_years) if years or scope.student_ids else false(),
        or_(*covered),
        *visibility_conditions(scope, permission),
    ]


def _history_eligible(session: Session, school: School, membership_id: int, today: date) -> bool:
    """The teaching eligibility rule for history. The caller has already established that this
    is active staff. They need a teaching assignment that has started, was not ended or
    cancelled by anyone, and ran into the period that began with the School's most recently
    ended academic year: so neither a year change nor a gap between assignments cuts access.
    A back-entry records the past and does not count."""
    A = StaffTeachingAssignment
    period_start = session.scalar(
        select(AcademicYear.starts_on)
        .where(
            AcademicYear.organization_id == school.organization_id,
            AcademicYear.school_id == school.id,
            AcademicYear.status != "DRAFT",
            AcademicYear.ends_on < today,
        )
        .order_by(AcademicYear.ends_on.desc(), AcademicYear.id.desc())
        .limit(1)
    )
    conditions = [
        A.organization_id == school.organization_id,
        A.school_id == school.id,
        A.membership_id == membership_id,
        A.status == ACTIVE,
        A.starts_on <= today,
    ]
    if period_start is not None:
        conditions.append(A.ends_on >= period_start)
    return session.scalar(select(A.id).where(*conditions).limit(1)) is not None


def load_scope(
    session: Session, context: AuthContext, school: School, access: Access
) -> TeacherScope | None:
    """The teacher view this actor holds in this School today, or None if not active staff."""
    organization_id = school.organization_id
    found = session.execute(
        _active_staff(session, organization_id, school.id).where(
            OrganizationMembership.user_id == context.actor_user_id
        )
    ).first()
    if found is None:
        return None
    membership = found[0]
    today = school_today(session, school)
    A, R = StaffTeachingAssignment, StaffRecordAccess
    open_years = select(AcademicYear.id).where(
        AcademicYear.organization_id == organization_id,
        AcademicYear.school_id == school.id,
        AcademicYear.status == "ACTIVE",
    )
    current = {
        Grant(r.academic_year_id, r.class_id, r.section_id)
        for r in session.scalars(
            select(A).where(
                A.organization_id == organization_id,
                A.school_id == school.id,
                A.membership_id == membership.id,
                A.status == ACTIVE,
                A.starts_on <= today,
                A.ends_on >= today,
                A.academic_year_id.in_(open_years),
            )
        )
    }
    students: set[int] = set()
    for row in session.scalars(
        select(R).where(
            R.organization_id == organization_id,
            R.school_id == school.id,
            R.membership_id == membership.id,
            R.effect == "ALLOW",
            R.revoked_at.is_(None),
            in_force(R, today),
        )
    ):
        if row.student_id is not None:
            students.add(row.student_id)
        elif session.scalar(open_years.where(AcademicYear.id == row.academic_year_id)) is not None:
            current.add(Grant(row.academic_year_id, row.class_id, row.section_id))
    restriction = restriction_of(session, organization_id, school.id, membership.id, today)
    return TeacherScope(
        school=school,
        membership_id=membership.id,
        today=today,
        access=access,
        current=tuple(sorted(current, key=lambda g: (g.academic_year_id, g.class_id, g.section_id or 0))),
        student_ids=frozenset(students),
        history=_history_eligible(session, school, membership.id, today),
        denied=restriction.grants if restriction else (),
        denied_student_ids=restriction.student_ids if restriction else frozenset(),
    )


def teacher_scope(
    session: Session, context: object, organization_id: int, school_id: int
) -> TeacherScope:
    """Lock, check workspace, staff status and entitlement. Call inside a transaction."""
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can use the teacher view.")
    organization = lock_organization(session, organization_id, exclusive=False)
    if organization is None or context.organization_id != organization_id:
        raise AccessDenied("Not permitted.")
    enforce_school_context(context, school_id)
    school = session.scalar(
        select(School).where(School.organization_id == organization_id, School.id == school_id)
    )
    if school is None:
        raise NotFound("School not found.")
    if school.status != "ACTIVE":
        raise AccessDenied("The school is not active.")
    require_module_entitlement(
        session, organization_id, STUDENT_MANAGEMENT, school_id=school_id, write=False
    )
    scope = load_scope(session, context, school, resolve(session, context))
    if scope is None:
        raise AccessDenied("Not permitted.")
    return scope


def teaching_school_ids(session: Session, context: AuthContext) -> set[int]:
    """Active Schools where the actor has a teacher view, so a workspace can be offered."""
    access = resolve(session, context)
    found: set[int] = set()
    A, R = StaffTeachingAssignment, StaffRecordAccess
    candidates = select(A.school_id).join(
        OrganizationMembership,
        and_(
            OrganizationMembership.organization_id == A.organization_id,
            OrganizationMembership.id == A.membership_id,
        ),
    ).where(
        A.organization_id == context.organization_id,
        OrganizationMembership.user_id == context.actor_user_id,
        A.status == ACTIVE,
    ).union(
        select(R.school_id).join(
            OrganizationMembership,
            and_(
                OrganizationMembership.organization_id == R.organization_id,
                OrganizationMembership.id == R.membership_id,
            ),
        ).where(
            R.organization_id == context.organization_id,
            OrganizationMembership.user_id == context.actor_user_id,
            R.effect == "ALLOW",
            R.revoked_at.is_(None),
        )
    )
    for school_id in session.scalars(candidates):
        school = session.scalar(
            select(School).where(
                School.organization_id == context.organization_id,
                School.id == school_id,
                School.status == "ACTIVE",
            )
        )
        if school is None:
            continue
        scope = load_scope(session, context, school, access)
        if scope is not None and (scope.current or scope.student_ids or scope.history):
            found.add(school.id)
    return found


def can_view_current_class(
    scope: TeacherScope, academic_year_id: int, class_id: int, section_id: int | None
) -> bool:
    """A restriction on the class or section wins over every grant."""
    covers = lambda g: (  # noqa: E731
        g.academic_year_id == academic_year_id
        and g.class_id == class_id
        and g.section_id in (None, section_id)
    )
    return (
        scope.permits(ROSTER)
        and any(covers(g) for g in scope.current)
        and not any(covers(g) for g in scope.denied)
    )


def can_view_historical_academic_record(
    session: Session, scope: TeacherScope, academic_year_id: int
) -> bool:
    if not (scope.history and scope.permits(ENROLLMENT)):
        return False
    return (
        session.scalar(
            select(func.count())
            .select_from(AcademicYear)
            .where(
                AcademicYear.organization_id == scope.organization_id,
                AcademicYear.school_id == scope.school_id,
                AcademicYear.id == academic_year_id,
                AcademicYear.status.in_(PAST_STATUSES),
            )
        )
        == 1
    )
