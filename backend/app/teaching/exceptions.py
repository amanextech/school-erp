"""Administrator-configured viewing exceptions for one person (RBAC-014-R2-S5).

``ALLOW`` adds the read-only teacher view over one class, section or student; ``DENY`` removes
a student or a class from everything that person can reach. Neither grants a write, a
sensitive-data permission or history. Both need ``role.manage`` held independently at the
School; an ``ALLOW`` also needs the actor to hold every view permission it confers.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.academics.models import AcademicClass, AcademicSection, AcademicYear
from app.audit.denials import guarded
from app.audit.events import tenant_event
from app.authz.access import Access, lock_organization, resolve
from app.authz.context import AuthContext
from app.authz.models import OrganizationMembership
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.organizations.models import School
from app.organizations.school_scope import enforce_school_context
from app.students.models import StudentSchoolRecord
from app.teaching import access as view
from app.teaching.models import (
    ALLOW,
    DENY,
    TARGET_CLASS,
    TARGET_SECTION,
    TARGET_STUDENT,
    StaffRecordAccess,
)
from app.teaching.restrictions import actor_restriction, school_today
from app.teaching.service import _active_staff
from app.validation import text_value

GOVERN = "role.manage"

CONFERRED = (
    view.PROFILE, view.ENROLLMENT, view.ROSTER, view.SUBJECTS, view.GUARDIANS, view.CONTACTS,
)


@contextmanager
def school_admin_call(
    session: Session, context: object, school_id: int, permission: str, *, write: bool
) -> Iterator[tuple[School, Access]]:
    """A transaction for a School administrator holding ``permission`` independently."""
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can do this.")
    with service_transaction(session):
        organization = lock_organization(session, context.organization_id, exclusive=write)
        if organization is None:
            raise AccessDenied("Not permitted.")
        enforce_school_context(context, school_id)
        access = resolve(session, context)
        if not access.independent_allows(permission, school_id):
            raise AccessDenied(f"Not permitted: {permission}.")
        school = session.scalar(
            select(School).where(
                School.organization_id == context.organization_id, School.id == school_id
            )
        )
        if school is None:
            raise NotFound("School not found.")
        if write and school.status != "ACTIVE":
            raise Conflict("The school is not active.")
        yield school, access


def _facts(row: StaffRecordAccess) -> dict[str, Any]:
    return {
        name: getattr(row, name)
        for name in (
            "membership_id", "effect", "target_kind", "academic_year_id", "class_id",
            "section_id", "student_id", "starts_on", "ends_on",
        )
    }


def _out(row: StaffRecordAccess, today: date) -> dict[str, Any]:
    if row.revoked_at is not None:
        state = "REVOKED"
    elif row.starts_on > today:
        state = "SCHEDULED"
    elif row.ends_on is not None and row.ends_on < today:
        state = "EXPIRED"
    else:
        state = "IN_FORCE"
    return {
        **_facts(row),
        "id": row.id,
        "school_id": row.school_id,
        "state": state,
        "reason": row.reason,
        "revoke_reason": row.revoke_reason,
        "row_version": row.row_version,
    }


def _member(session: Session, school: School, membership_id: int, effect: str) -> OrganizationMembership:
    if effect == ALLOW:
        found = session.execute(
            _active_staff(session, school.organization_id, school.id).where(
                OrganizationMembership.id == membership_id
            )
        ).first()
        member = found[0] if found else None
    else:
        member = session.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == school.organization_id,
                OrganizationMembership.id == membership_id,
                OrganizationMembership.membership_status != "REVOKED",
            )
        )
    if member is None:
        raise NotFound("Member not found at this school.")
    return member


def _target(
    session: Session,
    school: School,
    effect: str,
    target_kind: str,
    *,
    academic_year_id: int | None,
    class_id: int | None,
    section_id: int | None,
    student_id: int | None,
) -> dict[str, Any]:
    """Validate the target and return the columns that identify it."""
    org = school.organization_id
    if target_kind == TARGET_STUDENT:
        if student_id is None or any(v is not None for v in (academic_year_id, class_id, section_id)):
            raise InvalidInput("A student target takes student_id only.")
        known = session.scalar(
            select(StudentSchoolRecord.id)
            .where(
                StudentSchoolRecord.organization_id == org,
                StudentSchoolRecord.school_id == school.id,
                StudentSchoolRecord.student_id == student_id,
            )
            .limit(1)
        )
        if known is None:
            raise NotFound("Student not found.")
        return {"student_id": student_id}
    if target_kind not in (TARGET_CLASS, TARGET_SECTION):
        raise InvalidInput("target_kind must be CLASS, SECTION or STUDENT.")
    if student_id is not None or academic_year_id is None or class_id is None:
        raise InvalidInput("A class or section target takes academic_year_id and class_id.")
    if (target_kind == TARGET_SECTION) != (section_id is not None):
        raise InvalidInput("Give section_id for a SECTION target only.")
    year = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == org,
            AcademicYear.school_id == school.id,
            AcademicYear.id == academic_year_id,
        )
    )
    if year is None:
        raise NotFound("Academic year not found.")
    if year.academic_config_id is None:
        raise Conflict("The academic year has no academic configuration.")
    if effect == ALLOW and year.status != "ACTIVE":
        raise Conflict("Additional viewing is given for the active academic year only.")
    config = year.academic_config_id
    scoped = lambda model, record_id: session.scalar(  # noqa: E731
        select(model).where(
            model.organization_id == org,
            model.school_id == school.id,
            model.config_id == config,
            model.id == record_id,
        )
    )
    if scoped(AcademicClass, class_id) is None:
        raise NotFound("Class not found in the academic year's configuration.")
    if section_id is not None:
        section = scoped(AcademicSection, section_id)
        if section is None or section.class_id != class_id:
            raise NotFound("Section not found in this class.")
    return {
        "academic_year_id": year.id,
        "academic_config_id": config,
        "class_id": class_id,
        "section_id": section_id,
    }


@authority_operation
@guarded("record_access.grant")
def grant_record_access(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    membership_id: int,
    effect: str,
    target_kind: str,
    reason: str,
    academic_year_id: int | None = None,
    class_id: int | None = None,
    section_id: int | None = None,
    student_id: int | None = None,
    starts_on: date | None = None,
    ends_on: date | None = None,
) -> dict[str, Any]:
    if effect not in (ALLOW, DENY):
        raise InvalidInput("effect must be ALLOW or DENY.")
    reason = text_value(reason, "reason", 500)
    with school_admin_call(session, context, school_id, GOVERN, write=True) as (school, access):
        member = _member(session, school, membership_id, effect)
        if member.user_id == context.actor_user_id:
            raise AccessDenied("You cannot change your own record access.", reason="SELF_GRANT")
        if effect == ALLOW:
            # Someone who is themself restricted cannot widen what others may see.
            if actor_restriction(session, context, school) is not None:
                raise AccessDenied(
                    "You cannot give additional viewing while your own access is restricted.",
                    reason="GRANT_CEILING",
                )
            for code in CONFERRED:
                if not access.independent_allows(code, school.id):
                    raise AccessDenied(
                        f"You cannot give viewing that you do not hold: {code}.",
                        reason="GRANT_CEILING",
                    )
        target = _target(
            session, school, effect, target_kind,
            academic_year_id=academic_year_id, class_id=class_id,
            section_id=section_id, student_id=student_id,
        )
        today = school_today(session, school)
        starts = starts_on or today
        if ends_on is not None and (ends_on < starts or ends_on < today):
            raise InvalidInput("ends_on must not be before the start date or today.")
        if effect == ALLOW and target_kind == TARGET_STUDENT and ends_on is None:
            raise InvalidInput("Access to one student needs ends_on.")
        R = StaffRecordAccess
        same = [
            R.organization_id == school.organization_id,
            R.school_id == school.id,
            R.membership_id == member.id,
            R.effect == effect,
            R.target_kind == target_kind,
            R.revoked_at.is_(None),
            or_(R.ends_on.is_(None), R.ends_on >= starts),
            *(getattr(R, name) == value for name, value in target.items() if value is not None),
        ]
        if ends_on is not None:
            same.append(R.starts_on <= ends_on)
        if session.scalar(select(R.id).where(*same).limit(1)) is not None:
            raise Conflict("This exception already exists for that period.")
        row = StaffRecordAccess(
            organization_id=school.organization_id,
            school_id=school.id,
            membership_id=member.id,
            effect=effect,
            target_kind=target_kind,
            starts_on=starts,
            ends_on=ends_on,
            reason=reason,
            granted_by_user_id=context.actor_user_id,
            **target,
        )
        session.add(row)
        tenant_event(session, context, "record_access.granted", row, changes=_facts(row))
        return _out(row, today)


@authority_operation
@guarded("record_access.revoke")
def revoke_record_access(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    record_access_id: int,
    expected_row_version: int,
    reason: str,
) -> dict[str, Any]:
    reason = text_value(reason, "reason", 500)
    with school_admin_call(session, context, school_id, GOVERN, write=True) as (school, _):
        row = session.scalar(
            select(StaffRecordAccess)
            .where(
                StaffRecordAccess.organization_id == school.organization_id,
                StaffRecordAccess.school_id == school.id,
                StaffRecordAccess.id == record_access_id,
            )
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFound("Record access exception not found.")
        owner = session.scalar(
            select(OrganizationMembership.user_id).where(
                OrganizationMembership.organization_id == school.organization_id,
                OrganizationMembership.id == row.membership_id,
            )
        )
        if owner == context.actor_user_id:
            raise AccessDenied("You cannot change your own record access.", reason="SELF_GRANT")
        if row.row_version != expected_row_version:
            raise ConcurrentUpdate("The record was changed by someone else.")
        if row.revoked_at is not None:
            raise Conflict("The exception is already revoked.")
        row.revoked_at = session.scalar(select(UTC_NOW))
        row.revoked_by_user_id = context.actor_user_id
        row.revoke_reason = reason
        tenant_event(session, context, "record_access.revoked", row, changes=_facts(row))
        return _out(row, school_today(session, school))


@guarded("record_access.list", read=True)
def list_record_access(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    membership_id: int | None = None,
    include_revoked: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    with school_admin_call(session, context, school_id, GOVERN, write=False) as (school, _):
        R = StaffRecordAccess
        conditions = [R.organization_id == school.organization_id, R.school_id == school.id]
        if membership_id is not None:
            conditions.append(R.membership_id == membership_id)
        if not include_revoked:
            conditions.append(R.revoked_at.is_(None))
        rows = session.scalars(
            select(R)
            .where(*conditions)
            .order_by(R.id.desc())
            .limit(max(1, min(limit, 200)))
            .offset(max(0, offset))
        ).all()
        today = school_today(session, school)
        return {"items": [_out(row, today) for row in rows]}
