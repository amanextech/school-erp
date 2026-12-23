"""The one place that decides which students a school-scoped call may touch.

A student belongs to the organization, never to a school. A school reaches a student only
through a ``student_school_record``; a caller reaches a school only through its permissions
and workspace. Reading needs any record at the school (an ended one keeps the history
visible); changing needs a live one. A student that does not exist, belongs to another
organization or is not visible at the school gives the same ``NotFound``.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.authz.access import Access, lock_organization, resolve
from app.authz.context import AuthContext
from app.authz.permissions import GOVERNED_APPROVAL_PERMISSIONS
from app.entitlements.catalogue import STUDENT_MANAGEMENT, is_expiry_exempt_permission
from app.entitlements.service import require_module_entitlement
from app.errors import AccessDenied, Conflict, NotFound
from app.organizations.models import ACTIVE, School
from app.organizations.school_scope import enforce_school_context
from app.students.models import Student, StudentIdentityVersion, StudentSchoolRecord
from app.teaching.restrictions import actor_restriction


def begin(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    permission: str | tuple[str, ...],
    *,
    write: bool = False,
    lock_school: bool = False,
    confined: bool = False,
) -> tuple[School, Access]:
    """Lock the organization (shared), then check workspace, permission (any one of a tuple) and school.

    A person under a record restriction (RBAC-014-R2-S5) may use only operations that stay
    within the students they may still reach: those pass ``confined=True`` and either go
    through ``visible_student`` or filter their query. Everything else is refused."""
    org = lock_organization(session, organization_id, exclusive=False)
    if org is None or ctx.organization_id != organization_id:
        raise AccessDenied("Not permitted.")
    enforce_school_context(ctx, school_id)
    access = resolve(session, ctx)
    if isinstance(permission, str):
        if permission in GOVERNED_APPROVAL_PERMISSIONS:
            access.independent_require(permission, school_id)
        else:
            access.require(permission, school_id)
    elif not any(
        access.independent_allows(code, school_id)
        if code in GOVERNED_APPROVAL_PERMISSIONS
        else access.allows(code, school_id)
        for code in permission
    ):
        raise AccessDenied(f"Not permitted: one of {', '.join(permission)}.")
    query = select(School).where(School.organization_id == organization_id, School.id == school_id)
    if lock_school:
        query = query.with_for_update()
    school = session.scalar(query)
    if school is None:
        raise NotFound("School not found.")
    if write and school.status != ACTIVE:
        raise Conflict("School is not active.")
    restriction = actor_restriction(session, ctx, school)
    session.info[_RESTRICTION] = restriction
    if restriction is not None and not confined:
        raise AccessDenied(
            "Your access to some student records is restricted, so this operation is not available.",
            reason="RECORD_RESTRICTION_FAIL_CLOSED",
        )
    require_module_entitlement(
        session,
        organization_id,
        STUDENT_MANAGEMENT,
        school_id=school_id,
        write=write,
        allow_expired_write=is_expiry_exempt_permission(permission),
    )
    return school, access


_RESTRICTION = "record_restriction"


def restriction_conditions(session: Session, organization_id: int, school_id: int, column) -> list:
    """Conditions for the restriction that ``begin`` found for this School, if any."""
    found = session.info.get(_RESTRICTION)
    if found is None or (found.organization_id, found.school_id) != (organization_id, school_id):
        return []
    return found.conditions(column)


def visible_student(
    session: Session,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    write: bool = False,
    for_update: bool = False,
) -> Student:
    """The student, if this school has a record of it (a live one when ``write``)."""
    condition = [
        StudentSchoolRecord.organization_id == organization_id,
        StudentSchoolRecord.student_id == Student.id,
        StudentSchoolRecord.school_id == school_id,
    ]
    if write:
        condition.append(StudentSchoolRecord.status == "ACTIVE")
    query = select(Student).where(
        Student.organization_id == organization_id,
        Student.id == student_id,
        exists().where(*condition),
        *restriction_conditions(session, organization_id, school_id, Student.id),
    )
    if for_update:
        query = query.with_for_update()
    student = session.scalar(query)
    if student is None:
        raise NotFound("Student not found.")
    return student


def live_identity(session: Session, organization_id: int, student_id: int) -> StudentIdentityVersion:
    identity = session.scalar(
        select(StudentIdentityVersion).where(
            StudentIdentityVersion.organization_id == organization_id,
            StudentIdentityVersion.student_id == student_id,
            StudentIdentityVersion.superseded_at.is_(None),
        )
    )
    if identity is None:  # a student always has one; this is corruption, never user error
        raise RuntimeError("Student has no current identity version.")
    return identity

# The single School-calendar timezone of the Gujarat MVP (Product Owner decision, GUJARAT-MVP-001).
MVP_TIMEZONE = ZoneInfo("Asia/Kolkata")


def history_cutoff(session: Session, organization_id: int, school_id: int, student_id: int) -> datetime | None:
    """The instant after which an *ended* school may no longer see what other schools added about the student.

    ``None`` means no limit: the school holds a live record, so it is the one responsible now. Otherwise the school
    answered for the student until the end of its last record's final day (an IST calendar date), and data created after that belongs to
    whichever school is responsible later. (A student's documents and guardians are the Trust's, not a school's;
    this is the period rule that keeps a school's historical view from turning into permanent access.)"""
    live = session.scalar(
        select(StudentSchoolRecord.id).where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.student_id == student_id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.status == "ACTIVE",
        ).limit(1)
    )
    if live is not None:
        return None
    last_end = session.scalar(
        select(func.max(StudentSchoolRecord.ended_on)).where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.student_id == student_id,
            StudentSchoolRecord.school_id == school_id,
        )
    )
    if last_end is None:
        return None
    # ``ended_on`` is a calendar date in India Standard Time (the MVP serves Gujarat schools only), and its final day is
    # inclusive: the cutoff is the IST midnight that follows it, as the UTC instant creation timestamps are stored in.
    midnight = datetime.combine(last_end + timedelta(days=1), time.min, tzinfo=MVP_TIMEZONE)
    return midnight.astimezone(UTC).replace(tzinfo=None)
