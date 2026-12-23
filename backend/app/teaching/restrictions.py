"""Individual record ``DENY`` (RBAC-014-R2-S5): which students a person may not reach.

Kept free of service imports so the student scope guard can use it. A restriction removes
viewing and acting alike; it never adds anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, false, or_, select
from sqlalchemy.orm import Session

from app.authz.context import AuthContext
from app.authz.models import OrganizationMembership
from app.organizations.models import Organization, School
from app.organizations.timezones import local_date_for_timezone
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.teaching.models import DENY, StaffRecordAccess

PLACED = ("CURRENT", "HISTORICAL")


@dataclass(frozen=True)
class Grant:
    """One class or section of one year. ``section_id`` None means the whole class."""

    academic_year_id: int
    class_id: int
    section_id: int | None


@dataclass(frozen=True)
class Restriction:
    organization_id: int
    school_id: int
    grants: tuple[Grant, ...]
    student_ids: frozenset[int]

    def conditions(self, student_id_column) -> list:
        """SQL conditions that leave restricted students out of a query."""
        found = []
        if self.student_ids:
            found.append(student_id_column.not_in(self.student_ids))
        if self.grants:
            found.append(
                student_id_column.not_in(
                    denied_students(self.organization_id, self.school_id, self.grants)
                )
            )
        return found


def school_today(session: Session, school: School) -> date:
    zone = school.timezone
    if zone is None:
        zone = session.get(Organization, school.organization_id).timezone
    return local_date_for_timezone(zone or "Asia/Kolkata")


def cover(grants: tuple[Grant, ...]):
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    parts = []
    for grant in grants:
        part = [E.academic_year_id == grant.academic_year_id, P.class_id == grant.class_id]
        if grant.section_id is not None:
            part.append(P.section_id == grant.section_id)
        parts.append(and_(*part))
    return or_(*parts) if parts else false()


def placed(organization_id: int, school_id: int):
    """Students by enrollment and placement, for one School."""
    E, P = StudentEnrollment, StudentEnrollmentPlacement
    return (
        select(E.student_id)
        .select_from(E)
        .join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id))
        .where(E.organization_id == organization_id, E.school_id == school_id)
    )


def denied_students(organization_id: int, school_id: int, grants: tuple[Grant, ...]):
    """Students who were in a restricted class or section in that year."""
    return placed(organization_id, school_id).where(
        cover(grants), StudentEnrollmentPlacement.status.in_(PLACED)
    )


def in_force(row, today: date):
    return and_(row.starts_on <= today, or_(row.ends_on.is_(None), row.ends_on >= today))


def restriction_of(
    session: Session, organization_id: int, school_id: int, membership_id: int, today: date
) -> Restriction | None:
    R = StaffRecordAccess
    rows = session.scalars(
        select(R).where(
            R.organization_id == organization_id,
            R.school_id == school_id,
            R.membership_id == membership_id,
            R.effect == DENY,
            R.revoked_at.is_(None),
            in_force(R, today),
        )
    ).all()
    if not rows:
        return None
    return Restriction(
        organization_id,
        school_id,
        tuple(Grant(r.academic_year_id, r.class_id, r.section_id) for r in rows if r.student_id is None),
        frozenset(r.student_id for r in rows if r.student_id is not None),
    )


def actor_restriction(session: Session, context: object, school: School) -> Restriction | None:
    """The restriction in force on the signed-in member at this School, if any."""
    if type(context) is not AuthContext:
        return None
    membership_id = session.scalar(
        select(OrganizationMembership.id).where(
            OrganizationMembership.organization_id == school.organization_id,
            OrganizationMembership.user_id == context.actor_user_id,
            OrganizationMembership.membership_status != "REVOKED",
        )
    )
    if membership_id is None:
        return None
    return restriction_of(
        session, school.organization_id, school.id, membership_id, school_today(session, school)
    )
