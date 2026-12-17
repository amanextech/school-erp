"""The one place that decides which students a school-scoped call may touch.

A student belongs to the organization, never to a school. A school reaches a student only
through a ``student_school_record``; a caller reaches a school only through its permissions
and workspace. Reading needs any record at the school (an ended one keeps the history
visible); changing needs a live one. A student that does not exist, belongs to another
organization or is not visible at the school gives the same ``NotFound``.
"""

from __future__ import annotations

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.authz.access import Access, lock_organization, resolve
from app.authz.context import AuthContext
from app.errors import AccessDenied, Conflict, NotFound
from app.organizations.models import ACTIVE, School
from app.organizations.school_scope import enforce_school_context
from app.students.models import Student, StudentIdentityVersion, StudentSchoolRecord


def begin(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    permission: str | tuple[str, ...],
    *,
    write: bool = False,
    lock_school: bool = False,
) -> tuple[School, Access]:
    """Lock the organization (shared), then check workspace, permission (any one of a tuple) and school."""
    org = lock_organization(session, organization_id, exclusive=False)
    if org is None or ctx.organization_id != organization_id:
        raise AccessDenied("Not permitted.")
    enforce_school_context(ctx, school_id)
    access = resolve(session, ctx)
    if isinstance(permission, str):
        access.require(permission, school_id)
    elif not any(access.allows(code, school_id) for code in permission):
        raise AccessDenied(f"Not permitted: one of {', '.join(permission)}.")
    query = select(School).where(School.organization_id == organization_id, School.id == school_id)
    if lock_school:
        query = query.with_for_update()
    school = session.scalar(query)
    if school is None:
        raise NotFound("School not found.")
    if write and school.status != ACTIVE:
        raise Conflict("School is not active.")
    return school, access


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
