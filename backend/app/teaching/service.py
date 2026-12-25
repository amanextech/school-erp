"""Teaching assignments: who teaches which class and subject, for which part of a year.

An assignment records responsibility only. It grants no permission and opens no student
record; a later stage derives viewing access from the rows that are live and whose holder
is still active staff of the School.

Writing needs ``teaching_assignment.manage`` held independently (not by temporary
delegation) at the School. The assigner need not hold the viewing permissions the teacher
will receive, and cannot assign themself.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.academics.extended_models import AcademicSubject, CurriculumOffering
from app.academics.models import AcademicClass, AcademicSection, AcademicYear
from app.audit.denials import guarded
from app.audit.events import tenant_event
from app.authz.access import (
    Access,
    current_school_memberships,
    lock_organization,
    not_suspended,
    resolve,
)
from app.authz.clock import current_marks
from app.authz.context import AuthContext
from app.authz.models import OrganizationMembership, RoleAssignment, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.organizations.models import Organization, School
from app.organizations.school_scope import enforce_school_context
from app.organizations.timezones import local_date_for_timezone
from app.students.subjects import _offering_applies
from app.teaching.models import (
    ACTIVE,
    CANCELLED,
    CLASS_TEACHER,
    END_ADMINISTRATIVE,
    END_BACK_ENTRY,
    END_LEFT_SCHOOL,
    ENDED,
    RESPONSIBILITIES,
    SUBJECT_TEACHER,
    StaffTeachingAssignment,
)
from app.validation import text_value

VIEW = "teaching_assignment.view"
MANAGE = "teaching_assignment.manage"

_OPEN_YEARS = ("DRAFT", "ACTIVE")
_PAST_YEARS = ("ACTIVE", "CLOSED", "ARCHIVED")


def _user(context: object) -> AuthContext:
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can work with teaching assignments.")
    return context


@contextmanager
def _school_call(
    session: Session, context: object, school_id: int, *, write: bool
) -> Iterator[tuple[School, Access]]:
    context = _user(context)
    with service_transaction(session):
        organization = lock_organization(session, context.organization_id, exclusive=write)
        if organization is None:
            raise AccessDenied("Not permitted.")
        enforce_school_context(context, school_id)
        access = resolve(session, context)
        if write:
            if not access.independent_allows(MANAGE, school_id):
                raise AccessDenied(f"Not permitted: {MANAGE}.")
        elif not (access.allows(VIEW, school_id) or access.independent_allows(MANAGE, school_id)):
            raise AccessDenied(f"Not permitted: {VIEW}.")
        school = session.scalar(
            select(School).where(School.organization_id == context.organization_id, School.id == school_id)
        )
        if school is None:
            raise NotFound("School not found.")
        if write and school.status != "ACTIVE":
            raise Conflict("The school is not active.")
        yield school, access


def school_today(session: Session, school: School) -> date:
    zone = school.timezone
    if zone is None:
        zone = session.get(Organization, school.organization_id).timezone
    return local_date_for_timezone(zone or "Asia/Kolkata")


def _active_staff(session: Session, organization_id: int, school_id: int):
    """Active members, with an active account, currently linked to the School."""
    links = current_school_memberships(current_marks(session), organization_id, school_id)
    return (
        select(OrganizationMembership, UserAccount)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status == "ACTIVE",
            UserAccount.account_status == "ACTIVE",
            not_suspended(UserAccount.id),
            OrganizationMembership.id.in_(links),
        )
    )


def _account_name(user: UserAccount) -> str:
    """The recorded personal name. Sign-in identifiers are never used as a name."""
    return " ".join(part.strip() for part in (user.first_name, user.last_name) if part and part.strip())


def _snapshot(name_from_account: str, supplied: str | None) -> str:
    if name_from_account:
        if supplied is not None and supplied.strip() != name_from_account:
            raise InvalidInput("teacher_name is taken from the member's account and cannot be replaced.")
        return name_from_account
    if supplied is None:
        raise InvalidInput("The member has no recorded name; give teacher_name.")
    return text_value(supplied, "teacher_name", 201)


def _year(session: Session, school: School, year_id: int, statuses: tuple[str, ...]) -> AcademicYear:
    year = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == school.organization_id,
            AcademicYear.school_id == school.id,
            AcademicYear.id == year_id,
        )
    )
    if year is None:
        raise NotFound("Academic year not found.")
    if year.status not in statuses:
        raise Conflict(f"Teaching cannot be recorded this way for a {year.status} academic year.")
    if year.academic_config_id is None:
        raise Conflict("The academic year has no academic configuration.")
    return year


def _in_config(session: Session, model, school: School, config_id: int, record_id: int):
    return session.scalar(
        select(model).where(
            model.organization_id == school.organization_id,
            model.school_id == school.id,
            model.config_id == config_id,
            model.id == record_id,
        )
    )


def _placement(
    session: Session,
    school: School,
    year: AcademicYear,
    responsibility: str,
    class_id: int,
    section_id: int | None,
    subject_id: int | None,
    *,
    live: bool,
) -> None:
    """The class, section and subject belong to the year's configuration and fit together."""
    config_id = year.academic_config_id
    klass = _in_config(session, AcademicClass, school, config_id, class_id)
    if klass is None:
        raise NotFound("Class not found in the academic year's configuration.")
    section = None
    if section_id is not None:
        section = _in_config(session, AcademicSection, school, config_id, section_id)
        if section is None or section.class_id != klass.id:
            raise NotFound("Section not found in this class.")
    if live and (klass.status != "ACTIVE" or (section is not None and section.status != "ACTIVE")):
        raise Conflict("The class or section is not active.")
    if responsibility == CLASS_TEACHER:
        if subject_id is not None:
            raise InvalidInput("A class teacher assignment takes no subject.")
        return
    if subject_id is None:
        raise InvalidInput("A subject teacher assignment needs a subject.")
    query = (
        select(CurriculumOffering)
        .join(
            AcademicSubject,
            (AcademicSubject.organization_id == CurriculumOffering.organization_id)
            & (AcademicSubject.school_id == CurriculumOffering.school_id)
            & (AcademicSubject.id == CurriculumOffering.subject_id),
        )
        .where(
            CurriculumOffering.organization_id == school.organization_id,
            CurriculumOffering.school_id == school.id,
            CurriculumOffering.config_id == config_id,
            CurriculumOffering.subject_id == subject_id,
        )
    )
    if live:
        query = query.where(CurriculumOffering.status == "ACTIVE", AcademicSubject.status == "ACTIVE")
    # The same applicability rule students' subjects use. A whole-class assignment is matched
    # only by offerings that are not limited to one stream or section.
    target = SimpleNamespace(
        class_id=klass.id,
        section_id=section.id if section else None,
        stream_id=section.stream_id if section else None,
    )
    if not any(_offering_applies(offering, klass, target) for offering in session.scalars(query)):
        raise Conflict("The subject is not offered to this class or section.")


def _refuse_overlap(
    session: Session,
    school: School,
    year_id: int,
    *,
    membership_id: int | None,
    teacher_name: str,
    responsibility: str,
    class_id: int,
    section_id: int | None,
    subject_id: int | None,
    starts_on: date,
    ends_on: date,
    statuses: tuple[str, ...],
) -> None:
    """Call under the exclusive organization lock. A whole-class row covers every section."""
    row = StaffTeachingAssignment
    query = select(row.id).where(
        row.organization_id == school.organization_id,
        row.school_id == school.id,
        row.academic_year_id == year_id,
        row.responsibility == responsibility,
        row.class_id == class_id,
        row.status.in_(statuses),
        row.starts_on <= ends_on,
        row.ends_on >= starts_on,
    )
    if membership_id is None:
        query = query.where(row.membership_id.is_(None), row.teacher_name_snapshot == teacher_name)
    else:
        query = query.where(row.membership_id == membership_id)
    if subject_id is not None:
        query = query.where(row.subject_id == subject_id)
    if section_id is not None:
        query = query.where(or_(row.section_id.is_(None), row.section_id == section_id))
    if session.scalar(query.limit(1)) is not None:
        raise Conflict("This teacher already has this responsibility in that period.")


def _facts(row: StaffTeachingAssignment) -> dict[str, Any]:
    return {
        name: getattr(row, name)
        for name in (
            "membership_id", "academic_year_id", "responsibility", "class_id",
            "section_id", "subject_id", "starts_on", "ends_on", "status",
        )
    }


def _out(row: StaffTeachingAssignment, today: date, staff: set[int]) -> dict[str, Any]:
    if row.status != ACTIVE:
        state = row.status
    elif row.starts_on > today:
        state = "SCHEDULED"
    elif row.ends_on < today:
        state = "EXPIRED"
    else:
        state = "CURRENT"
    return {
        **_facts(row),
        "id": row.id,
        "school_id": row.school_id,
        "teacher_name": row.teacher_name_snapshot,
        "staff_active": row.membership_id in staff,
        "state": state,
        "reason": row.reason,
        "end_code": row.end_code,
        "end_reason": row.end_reason,
        "row_version": row.row_version,
    }


def _staff_ids(session: Session, organization_id: int, school_id: int) -> set[int]:
    return {membership.id for membership, _ in session.execute(_active_staff(session, organization_id, school_id))}


def _render(session: Session, school: School, rows: list[StaffTeachingAssignment]) -> list[dict[str, Any]]:
    today = school_today(session, school)
    staff = _staff_ids(session, school.organization_id, school.id)
    return [_out(row, today, staff) for row in rows]


@authority_operation
@guarded("teaching_assignment.create")
def create_assignment(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    membership_id: int,
    academic_year_id: int,
    responsibility: str,
    class_id: int,
    reason: str,
    section_id: int | None = None,
    subject_id: int | None = None,
    starts_on: date | None = None,
    ends_on: date | None = None,
    teacher_name: str | None = None,
) -> dict[str, Any]:
    """Record a current or future responsibility of an active staff member."""
    if responsibility not in RESPONSIBILITIES:
        raise InvalidInput("responsibility must be CLASS_TEACHER or SUBJECT_TEACHER.")
    reason = text_value(reason, "reason", 500)
    with _school_call(session, context, school_id, write=True) as (school, _):
        found = session.execute(
            _active_staff(session, school.organization_id, school.id).where(
                OrganizationMembership.id == membership_id
            )
        ).first()
        if found is None:
            raise NotFound("Active staff member not found at this school.")
        membership, user = found
        if membership.user_id == context.actor_user_id:
            raise AccessDenied("You cannot assign teaching to yourself.", reason="SELF_ASSIGNMENT")
        year = _year(session, school, academic_year_id, _OPEN_YEARS)
        today = school_today(session, school)
        starts = starts_on or max(today, year.starts_on)
        ends = ends_on or year.ends_on
        if not (year.starts_on <= starts <= ends <= year.ends_on):
            raise InvalidInput("The period must lie inside the academic year and end after it starts.")
        if ends < today:
            raise InvalidInput("A period that is already over is recorded as history.")
        _placement(session, school, year, responsibility, class_id, section_id, subject_id, live=True)
        name = _snapshot(_account_name(user), teacher_name)
        _refuse_overlap(
            session, school, year.id,
            membership_id=membership.id, teacher_name=name, responsibility=responsibility,
            class_id=class_id, section_id=section_id, subject_id=subject_id,
            starts_on=starts, ends_on=ends, statuses=(ACTIVE,),
        )
        row = StaffTeachingAssignment(
            organization_id=school.organization_id,
            school_id=school.id,
            membership_id=membership.id,
            teacher_name_snapshot=name,
            academic_year_id=year.id,
            academic_config_id=year.academic_config_id,
            responsibility=responsibility,
            class_id=class_id,
            section_id=section_id,
            subject_id=subject_id,
            starts_on=starts,
            ends_on=ends,
            status=ACTIVE,
            reason=reason,
            created_by_user_id=context.actor_user_id,
        )
        session.add(row)
        tenant_event(session, context, "teaching_assignment.created", row, changes=_facts(row))
        return _render(session, school, [row])[0]


@authority_operation
@guarded("teaching_assignment.back_entry")
def record_history(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    academic_year_id: int,
    responsibility: str,
    class_id: int,
    starts_on: date,
    ends_on: date,
    reason: str,
    membership_id: int | None = None,
    section_id: int | None = None,
    subject_id: int | None = None,
    teacher_name: str | None = None,
) -> dict[str, Any]:
    """Record teaching that is already over, for a member or for someone without an account.
    The row is born ended and can never confer access."""
    if responsibility not in RESPONSIBILITIES:
        raise InvalidInput("responsibility must be CLASS_TEACHER or SUBJECT_TEACHER.")
    reason = text_value(reason, "reason", 500)
    with _school_call(session, context, school_id, write=True) as (school, _):
        year = _year(session, school, academic_year_id, _PAST_YEARS)
        if not (year.starts_on <= starts_on <= ends_on <= year.ends_on):
            raise InvalidInput("The period must lie inside the academic year and end after it starts.")
        if ends_on >= school_today(session, school):
            raise InvalidInput("History must have ended before today.")
        if membership_id is None:
            if teacher_name is None:
                raise InvalidInput("Give membership_id or teacher_name.")
            name = text_value(teacher_name, "teacher_name", 201)
        else:
            found = session.execute(
                select(OrganizationMembership, UserAccount)
                .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == school.organization_id,
                    OrganizationMembership.id == membership_id,
                )
            ).first()
            if found is None:
                raise NotFound("Member not found.")
            membership, user = found
            if membership.user_id == context.actor_user_id:
                raise AccessDenied("You cannot assign teaching to yourself.", reason="SELF_ASSIGNMENT")
            # A member who has only ever worked at another School is not this School's history.
            if not _linked_ever(session, school, membership.id):
                raise NotFound("Member not found at this school.")
            name = _snapshot(_account_name(user), teacher_name)
        _placement(session, school, year, responsibility, class_id, section_id, subject_id, live=False)
        _refuse_overlap(
            session, school, year.id,
            membership_id=membership_id, teacher_name=name, responsibility=responsibility,
            class_id=class_id, section_id=section_id, subject_id=subject_id,
            starts_on=starts_on, ends_on=ends_on, statuses=(ACTIVE, ENDED),
        )
        row = StaffTeachingAssignment(
            organization_id=school.organization_id,
            school_id=school.id,
            membership_id=membership_id,
            teacher_name_snapshot=name,
            academic_year_id=year.id,
            academic_config_id=year.academic_config_id,
            responsibility=responsibility,
            class_id=class_id,
            section_id=section_id,
            subject_id=subject_id,
            starts_on=starts_on,
            ends_on=ends_on,
            status=ENDED,
            reason=reason,
            end_code=END_BACK_ENTRY,
            ended_at=session.scalar(select(UTC_NOW)),
            ended_by_user_id=context.actor_user_id,
            created_by_user_id=context.actor_user_id,
        )
        session.add(row)
        tenant_event(session, context, "teaching_assignment.history_recorded", row, changes=_facts(row))
        return _render(session, school, [row])[0]


def _linked_ever(session: Session, school: School, membership_id: int) -> bool:
    return (
        session.scalar(
            select(RoleAssignment.id)
            .where(
                RoleAssignment.organization_id == school.organization_id,
                RoleAssignment.membership_id == membership_id,
                RoleAssignment.school_id == school.id,
            )
            .limit(1)
        )
        is not None
    )


def _owned(session: Session, school: School, assignment_id: int) -> StaffTeachingAssignment:
    row = session.scalar(
        select(StaffTeachingAssignment)
        .where(
            StaffTeachingAssignment.organization_id == school.organization_id,
            StaffTeachingAssignment.school_id == school.id,
            StaffTeachingAssignment.id == assignment_id,
        )
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFound("Teaching assignment not found.")
    return row


def _close(
    session: Session,
    context: AuthContext,
    row: StaffTeachingAssignment,
    *,
    status: str,
    ends_on: date,
    end_code: str,
    end_reason: str,
    now,
    action: str,
) -> None:
    before = {"status": row.status, "ends_on": row.ends_on}
    row.status = status
    row.ends_on = ends_on
    row.end_code = end_code
    row.end_reason = end_reason
    row.ended_at = now
    row.ended_by_user_id = context.actor_user_id
    tenant_event(
        session,
        context,
        action,
        row,
        changes={
            "membership_id": row.membership_id,
            "status": {"from": before["status"], "to": status},
            "ends_on": {"from": before["ends_on"].isoformat(), "to": ends_on.isoformat()},
            "end_code": end_code,
        },
    )


def _withdraw(
    session: Session,
    context: object,
    school_id: int,
    assignment_id: int,
    expected_row_version: int,
    reason: str,
    *,
    cancel: bool,
) -> dict[str, Any]:
    reason = text_value(reason, "reason", 500)
    with _school_call(session, context, school_id, write=True) as (school, _):
        row = _owned(session, school, assignment_id)
        if row.row_version != expected_row_version:
            raise ConcurrentUpdate("The record was changed by someone else.")
        if row.status != ACTIVE:
            raise Conflict("The assignment has already been ended or cancelled.")
        today = school_today(session, school)
        if cancel and row.starts_on <= today:
            raise Conflict("An assignment that has started is ended, not cancelled.")
        if not cancel and row.starts_on > today:
            raise Conflict("An assignment that has not started is cancelled, not ended.")
        if not cancel and row.ends_on < today:
            raise Conflict("The assignment period is already over.")
        _close(
            session, context, row,
            status=CANCELLED if cancel else ENDED,
            ends_on=row.ends_on if cancel else today,
            end_code=END_ADMINISTRATIVE,
            end_reason=reason,
            now=session.scalar(select(UTC_NOW)),
            action="teaching_assignment.cancelled" if cancel else "teaching_assignment.ended",
        )
        session.flush()
        return _render(session, school, [row])[0]


@authority_operation
@guarded("teaching_assignment.end")
def end_assignment(
    session: Session, context: AuthContext, *, school_id: int, assignment_id: int,
    expected_row_version: int, reason: str,
) -> dict[str, Any]:
    """Stop a started assignment now. Anything derived from it stops with it."""
    return _withdraw(session, context, school_id, assignment_id, expected_row_version, reason, cancel=False)


@authority_operation
@guarded("teaching_assignment.cancel")
def cancel_assignment(
    session: Session, context: AuthContext, *, school_id: int, assignment_id: int,
    expected_row_version: int, reason: str,
) -> dict[str, Any]:
    """Withdraw an assignment before it starts."""
    return _withdraw(session, context, school_id, assignment_id, expected_row_version, reason, cancel=True)


@guarded("teaching_assignment.get", read=True)
def get_assignment(session: Session, context: AuthContext, *, school_id: int, assignment_id: int) -> dict[str, Any]:
    with _school_call(session, context, school_id, write=False) as (school, _):
        return _render(session, school, [_owned(session, school, assignment_id)])[0]


@guarded("teaching_assignment.list", read=True)
def list_assignments(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    academic_year_id: int | None = None,
    class_id: int | None = None,
    membership_id: int | None = None,
    include_closed: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """A page of the School's assignments and the total matching."""
    row = StaffTeachingAssignment
    with _school_call(session, context, school_id, write=False) as (school, _):
        filters = [row.organization_id == school.organization_id, row.school_id == school.id]
        if academic_year_id is not None:
            filters.append(row.academic_year_id == academic_year_id)
        if class_id is not None:
            filters.append(row.class_id == class_id)
        if membership_id is not None:
            filters.append(row.membership_id == membership_id)
        if not include_closed:
            filters.append(row.status == ACTIVE)
        total = session.scalar(select(func.count()).select_from(row).where(*filters))
        rows = list(
            session.scalars(
                select(row).where(*filters).order_by(row.starts_on.desc(), row.id.desc()).limit(limit).offset(offset)
            )
        )
        return _render(session, school, rows), total


@guarded("teaching_assignment.staff", read=True)
def eligible_staff(session: Session, context: AuthContext, *, school_id: int) -> list[dict[str, Any]]:
    """Who can be assigned: names and membership numbers only, so that an assigner needs no
    wider membership permission. The caller is left out."""
    context = _user(context)
    with _school_call(session, context, school_id, write=False) as (school, access):
        if not access.independent_allows(MANAGE, school.id):
            raise AccessDenied(f"Not permitted: {MANAGE}.")
        rows = session.execute(
            _active_staff(session, school.organization_id, school.id).where(
                OrganizationMembership.user_id != context.actor_user_id
            )
        )
        people = [{"membership_id": m.id, "teacher_name": _account_name(u) or None} for m, u in rows]
        return sorted(people, key=lambda p: (p["teacher_name"] or "", p["membership_id"]))


def end_for_departure(
    session: Session,
    context: AuthContext,
    organization_id: int,
    membership_id: int,
    *,
    school_id: int | None = None,
) -> list[int]:
    """Close a departing member's live assignments, inside the caller's transaction and lock.

    Only ``membership.set_status`` (to REVOKED) and School staff removal call this; both have
    already authorized the departure. Periods already over are left as they are.
    """
    row = StaffTeachingAssignment
    query = select(row).where(
        row.organization_id == organization_id,
        row.membership_id == membership_id,
        row.status == ACTIVE,
    )
    if school_id is not None:
        query = query.where(row.school_id == school_id)
    rows = list(session.scalars(query.order_by(row.id).execution_options(populate_existing=True)))
    if not rows:
        return []
    now = session.scalar(select(UTC_NOW))
    schools: dict[int, date] = {}
    closed = []
    for item in rows:
        if item.school_id not in schools:
            school = session.scalar(
                select(School).where(School.organization_id == organization_id, School.id == item.school_id)
            )
            schools[item.school_id] = school_today(session, school)
        today = schools[item.school_id]
        if item.ends_on < today:
            continue
        started = item.starts_on <= today
        _close(
            session, context, item,
            status=ENDED if started else CANCELLED,
            ends_on=today if started else item.ends_on,
            end_code=END_LEFT_SCHOOL,
            end_reason="Left the school",
            now=now,
            action="teaching_assignment.ended" if started else "teaching_assignment.cancelled",
        )
        closed.append(item.id)
    return closed


def assignments_ending_on_departure(
    session: Session, organization_id: int, membership_id: int, school_id: int | None = None
) -> list[int]:
    """The assignments ``end_for_departure`` would close now. Changes nothing."""
    row = StaffTeachingAssignment
    query = select(row).where(
        row.organization_id == organization_id,
        row.membership_id == membership_id,
        row.status == ACTIVE,
    )
    if school_id is not None:
        query = query.where(row.school_id == school_id)
    today: dict[int, date] = {}
    ending = []
    for item in session.scalars(query.order_by(row.id)):
        if item.school_id not in today:
            school = session.scalar(
                select(School).where(School.organization_id == organization_id, School.id == item.school_id)
            )
            today[item.school_id] = school_today(session, school)
        if item.ends_on >= today[item.school_id]:
            ending.append(item.id)
    return ending
