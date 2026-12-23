"""Related persons, guardian relationships and emergency contacts (STU-003, STU-027).

Visibility and authority
------------------------
* A person is *visible* to a school if the school created it (``origin_school_id``) or the
  person is related to a student the school has a record of. Anything else is a uniform 404,
  so a school cannot enumerate or probe other schools' people.
* A student's relationships follow the student's own visibility (``_scope.visible_student``).
* Contact details of a person who is also related to a student of *another* school are shared
  information: a school-scoped caller may not change them; an organization-wide holder of
  ``student_relationship.manage`` may. Student-specific rows (relationship, primary,
  priority, verification) stay independent per student.
* Nothing here creates a login, membership or role.

History
-------
Ending a row sets its status and end date; nothing is deleted or rewritten. Re-establishing a
relationship is a new row and may not overlap an earlier period. Primary-contact moves are
recorded as audit events (names of fields only, never contact values).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import Access
from app.authz.context import AuthContext
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.students._scope import begin, history_cutoff, visible_student
from app.students.models import Student, StudentDocument, StudentSchoolRecord
from app.students.relationship_models import (
    RELATIONSHIP_TYPES,
    PERSON_STATUSES,
    RelatedPerson,
    StudentEmergencyContact,
    StudentGuardianRelationship,
)
from app.students.service import UNSET, _clean, _school_today

VIEW = "student_relationship.view"
MANAGE = "student_relationship.manage"
VERIFY = "student_relationship.verify"
_PHONE = re.compile(r"^\+?[0-9][0-9 ()-]{5,29}$")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_MIN_YEAR = 1900
VERIFICATION_OUTCOMES = frozenset({"UNVERIFIED", "VERIFIED", "REJECTED"})
MAX_PRIORITY = 99


# --- validation ---------------------------------------------------------------------------------


def _phone(value: str | None, label: str) -> str | None:
    cleaned = _clean(value, label, 32)
    if cleaned is not None and not _PHONE.fullmatch(cleaned):
        raise InvalidInput(f"{label} is not a valid phone number.")
    return cleaned


def _email(value: str | None) -> str | None:
    cleaned = _clean(value, "email", 254)
    if cleaned is not None and not _EMAIL.fullmatch(cleaned):
        raise InvalidInput("email is not a valid email address.")
    return cleaned


def _address(value: Any) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or len(str(value)) > 1000:
        raise InvalidInput("address must be a small object.")
    return value or None


def _check_date(value: date, label: str) -> date:
    if value.year < _MIN_YEAR:
        raise InvalidInput(f"{label} is outside the plausible range.")
    return value


def _relationship_type(value: str) -> str:
    if value not in RELATIONSHIP_TYPES:
        raise InvalidInput(f"relationship_type must be one of {', '.join(sorted(RELATIONSHIP_TYPES))}.")
    return value


# --- people -------------------------------------------------------------------------------------


def _linked_to_school(school_id: int):
    """True for a person related (as guardian or emergency contact) to a student this school has."""
    seen = lambda model: exists().where(  # noqa: E731
        model.organization_id == RelatedPerson.organization_id,
        model.person_id == RelatedPerson.id,
        exists().where(
            StudentSchoolRecord.organization_id == model.organization_id,
            StudentSchoolRecord.student_id == model.student_id,
            StudentSchoolRecord.school_id == school_id,
        ),
    )
    return or_(seen(StudentGuardianRelationship), seen(StudentEmergencyContact))


def _visible_people(school_id: int):
    return or_(RelatedPerson.origin_school_id == school_id, _linked_to_school(school_id))


def _visible_person(
    session: Session, organization_id: int, school_id: int, person_id: int, *, for_update: bool = False
) -> RelatedPerson:
    query = select(RelatedPerson).where(
        RelatedPerson.organization_id == organization_id,
        RelatedPerson.id == person_id,
        _visible_people(school_id),
    )
    if for_update:
        query = query.with_for_update()
    person = session.scalar(query)
    if person is None:
        raise NotFound("Person not found.")
    return person


_CONTACT_FIELDS = ("mobile_number", "email", "alternate_number", "address_json")


def _protect_person(person: RelatedPerson, cutoff: datetime | None) -> Any:
    """What an *ended* school may still see of a person. Contact details changed after its period ended were supplied
    by whoever answers for the student now; they are withheld (a transient copy, never the stored row). Name,
    status and the relationship itself stay: they are the history the school is entitled to."""
    if cutoff is None or person.updated_at < cutoff:
        return person
    data = {c.name: getattr(person, c.name) for c in RelatedPerson.__table__.columns}
    data.update({field: None for field in _CONTACT_FIELDS})
    return SimpleNamespace(**data)


def _masked_contacts(person: Any) -> Any:
    data = {c.name: getattr(person, c.name) for c in RelatedPerson.__table__.columns}
    data.update({field: None for field in _CONTACT_FIELDS})
    return SimpleNamespace(**data)


def withhold_restricted(
    session: Session, access: Access, school_id: int, person: Any, student_id: int | None = None
) -> Any:
    """RBAC-014-R2-S6: a restricted phone, email and address are absent for everyone except
    those who maintain relationships. Without ``student_id`` any restriction on the person counts."""
    if access.allows(MANAGE, school_id):
        return person
    G = StudentGuardianRelationship
    query = select(G.id).where(
        G.organization_id == person.organization_id,
        G.person_id == person.id,
        G.contact_restriction == "WITHHOLD",
    )
    if student_id is not None:
        query = query.where(G.student_id == student_id)
    return _masked_contacts(person) if session.scalar(query.limit(1)) is not None else person


def set_contact_restriction(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    *,
    expected_row_version: int,
    restriction: str,
    reason: str | None,
) -> StudentGuardianRelationship:
    """Withhold, or release, one guardian relationship's contact details."""
    from app.students.service import _utcnow

    begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    row = _guardian(session, organization_id, student.id, relationship_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if restriction not in ("NONE", "WITHHOLD"):
        raise InvalidInput("contact_restriction must be NONE or WITHHOLD.")
    withheld = restriction == "WITHHOLD"
    if withheld and not (reason and reason.strip()):
        raise InvalidInput("A reason is required to withhold contact details.")
    row.contact_restriction = restriction
    row.restriction_reason = _clean(reason, "reason", 500, required=True) if withheld else None
    row.restricted_at = _utcnow() if withheld else None
    row.restricted_by_user_id = ctx.actor_user_id if withheld else None
    session.flush()
    tenant_event(
        session, ctx, "student_guardian_relationship.contact_restriction_set", row,
        changes={"contact_restriction": restriction}, school_id=school_id,
    )
    return row


def _person_cutoff(session: Session, organization_id: int, school_id: int, person_id: int) -> datetime | None:
    """The period limit for a person, from the students they are linked to at this school (``None``: no limit)."""
    ends: list[datetime] = []
    for model in (StudentGuardianRelationship, StudentEmergencyContact):
        for student_id in session.scalars(
            select(model.student_id).where(model.organization_id == organization_id, model.person_id == person_id)
        ):
            has_record = session.scalar(
                select(StudentSchoolRecord.id).where(
                    StudentSchoolRecord.organization_id == organization_id,
                    StudentSchoolRecord.student_id == student_id,
                    StudentSchoolRecord.school_id == school_id,
                ).limit(1)
            )
            if has_record is None:
                continue
            cutoff = history_cutoff(session, organization_id, school_id, student_id)
            if cutoff is None:
                return None  # a live student of this school: the school is responsible now
            ends.append(cutoff)
    return max(ends) if ends else None


def _affects_other_schools(session: Session, person: RelatedPerson, school_id: int) -> bool:
    """Is the person related to a student that any other school has a record of?"""

    def touches(model):
        return exists().where(
            model.organization_id == person.organization_id,
            model.person_id == person.id,
            exists().where(
                StudentSchoolRecord.organization_id == model.organization_id,
                StudentSchoolRecord.student_id == model.student_id,
                StudentSchoolRecord.school_id != school_id,
            ),
        )

    return bool(
        session.scalar(select(or_(touches(StudentGuardianRelationship), touches(StudentEmergencyContact))))
    )


def _new_person(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    full_name: str,
    mobile_number: str | None = None,
    email: str | None = None,
    alternate_number: str | None = None,
    address: Any = None,
) -> RelatedPerson:
    person = RelatedPerson(
        organization_id=organization_id,
        origin_school_id=school_id,
        full_name=_clean(full_name, "full_name", 160, required=True),
        mobile_number=_phone(mobile_number, "mobile_number"),
        email=_email(email),
        alternate_number=_phone(alternate_number, "alternate_number"),
        address_json=_address(address),
        status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
        updated_by_user_id=ctx.actor_user_id,
    )
    session.add(person)
    session.flush()
    tenant_event(session, ctx, "related_person.created", person, school_id=school_id)
    return person


def create_person(session: Session, ctx: AuthContext, organization_id: int, school_id: int, **fields: Any):
    begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    return _new_person(session, ctx, organization_id, school_id, **fields)


def get_person(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, person_id: int
) -> RelatedPerson:
    _, access = begin(session, ctx, organization_id, school_id, VIEW)
    person = _visible_person(session, organization_id, school_id, person_id)
    protected = _protect_person(person, _person_cutoff(session, organization_id, school_id, person.id))
    return withhold_restricted(session, access, school_id, protected)


def list_people(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    q: str | None,
    limit: int,
    offset: int,
) -> list[RelatedPerson]:
    """Only people this school can see, searched by name alone (never by a contact number)."""
    _, access = begin(session, ctx, organization_id, school_id, VIEW)
    query = select(RelatedPerson).where(
        RelatedPerson.organization_id == organization_id, _visible_people(school_id)
    )
    if q:
        needle = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(RelatedPerson.full_name.like(f"%{needle}%", escape="\\"))
    people = list(
        session.scalars(query.order_by(RelatedPerson.full_name, RelatedPerson.id).limit(limit).offset(offset))
    )
    return [
        withhold_restricted(
            session, access, school_id,
            _protect_person(p, _person_cutoff(session, organization_id, school_id, p.id)),
        )
        for p in people
    ]


def update_person(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    person_id: int,
    *,
    expected_row_version: int,
    full_name: Any = UNSET,
    mobile_number: Any = UNSET,
    email: Any = UNSET,
    alternate_number: Any = UNSET,
    address: Any = UNSET,
    status: Any = UNSET,
) -> RelatedPerson:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    person = _visible_person(session, organization_id, school_id, person_id, for_update=True)
    if person.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    wanted: dict[str, Any] = {}
    if full_name is not UNSET:
        wanted["full_name"] = _clean(full_name, "full_name", 160, required=True)
    if mobile_number is not UNSET:
        wanted["mobile_number"] = _phone(mobile_number, "mobile_number")
    if email is not UNSET:
        wanted["email"] = _email(email)
    if alternate_number is not UNSET:
        wanted["alternate_number"] = _phone(alternate_number, "alternate_number")
    if address is not UNSET:
        wanted["address_json"] = _address(address)
    if status is not UNSET:
        if status not in PERSON_STATUSES:
            raise InvalidInput("status must be ACTIVE or INACTIVE.")
        wanted["status"] = status
    if not wanted:
        raise InvalidInput("Nothing to change.")
    changed = sorted(n for n, v in wanted.items() if getattr(person, n) != v)
    if not changed:
        return person
    # Shared information: another school's students depend on it.
    if _affects_other_schools(session, person, school_id) and MANAGE not in access.tenant:
        raise AccessDenied("This person is also related to students of another school.")
    for name in changed:
        setattr(person, name, wanted[name])
    person.updated_by_user_id = ctx.actor_user_id
    session.flush()
    tenant_event(
        session, ctx, "related_person.updated", person,
        changes={name: "changed" for name in changed}, school_id=school_id,
    )
    return person


# --- shared helpers for the two relationship kinds ---------------------------------------------


@dataclass(frozen=True)
class NewPerson:
    full_name: str
    mobile_number: str | None = None
    email: str | None = None
    alternate_number: str | None = None
    address: Any = None


def _resolve_person(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    person_id: int | None,
    new_person: NewPerson | None,
) -> RelatedPerson:
    if (person_id is None) == (new_person is None):
        raise InvalidInput("Give either person_id or new_person.")
    if new_person is not None:
        return _new_person(session, ctx, organization_id, school_id, **vars(new_person))
    person = _visible_person(session, organization_id, school_id, person_id)
    if person.status != "ACTIVE":
        raise Conflict("The person is inactive.")
    return person


def _writable_student(session: Session, organization_id: int, school_id: int, student_id: int) -> Student:
    return visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)


def is_current(row, as_of: date) -> bool:
    return row.started_on <= as_of and (row.ended_on is None or as_of <= row.ended_on)


def _current_now_or_on(row, day: date, as_of: date | None) -> bool:
    """Today: a live (ACTIVE) row that has started. On an explicit date: the dates decide."""
    if as_of is None:
        return row.status == "ACTIVE" and row.started_on <= day
    return is_current(row, as_of)


def _end_date(row, requested: date | None, today: date) -> date:
    limit = max(today, row.started_on)
    ended = requested or limit
    if ended < row.started_on or ended > limit:
        raise InvalidInput("ended_on must be between the start date and today.")
    return ended


# --- guardians ----------------------------------------------------------------------------------


def _guardian(
    session: Session, organization_id: int, student_id: int, relationship_id: int, *, for_update: bool = False
) -> StudentGuardianRelationship:
    query = select(StudentGuardianRelationship).where(
        StudentGuardianRelationship.organization_id == organization_id,
        StudentGuardianRelationship.student_id == student_id,
        StudentGuardianRelationship.id == relationship_id,
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Relationship not found.")
    return row


def _check_guardian_period(
    session: Session, row_org: int, student_id: int, person_id: int, rtype: str, started_on: date,
    *, ignore_id: int | None = None,
) -> None:
    clash = select(StudentGuardianRelationship.id).where(
        StudentGuardianRelationship.organization_id == row_org,
        StudentGuardianRelationship.student_id == student_id,
        StudentGuardianRelationship.person_id == person_id,
        StudentGuardianRelationship.relationship_type == rtype,
        or_(
            StudentGuardianRelationship.status == "ACTIVE",
            StudentGuardianRelationship.ended_on >= started_on,
        ),
    )
    if ignore_id is not None:
        clash = clash.where(StudentGuardianRelationship.id != ignore_id)
    if session.scalar(clash.limit(1)) is not None:
        raise Conflict("The person already has this relationship with the student in an overlapping period.")


def add_guardian(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    person_id: int | None,
    new_person: NewPerson | None,
    relationship_type: str,
    is_primary: bool,
    started_on: date | None,
) -> StudentGuardianRelationship:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    rtype = _relationship_type(relationship_type)
    today = _school_today(school)
    start = _check_date(started_on or today, "started_on")
    if is_primary and start > today:
        raise InvalidInput("A future-dated relationship cannot be the primary contact yet.")
    person = _resolve_person(session, ctx, organization_id, school_id, person_id, new_person)
    _check_guardian_period(session, organization_id, student.id, person.id, rtype, start)
    if is_primary and _current_primary(session, organization_id, student.id) is not None:
        raise Conflict("The student already has a primary contact; designate this one explicitly.")
    row = StudentGuardianRelationship(
        organization_id=organization_id, student_id=student.id, person_id=person.id,
        relationship_type=rtype, status="ACTIVE", is_primary=is_primary, started_on=start,
        verification_status="UNVERIFIED", created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "student_guardian_relationship.created", row,
        changes={"relationship_type": "set", "is_primary": "set" if is_primary else "unset"},
        school_id=school_id,
    )
    return row


def _current_primary(session: Session, organization_id: int, student_id: int):
    return session.scalar(
        select(StudentGuardianRelationship).where(
            StudentGuardianRelationship.organization_id == organization_id,
            StudentGuardianRelationship.student_id == student_id,
            StudentGuardianRelationship.status == "ACTIVE",
            StudentGuardianRelationship.is_primary.is_(True),
        )
    )


def list_guardians(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    as_of: date | None,
    include_history: bool,
) -> list[tuple[StudentGuardianRelationship, RelatedPerson, bool]]:
    school, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    day = as_of or _school_today(school)
    rows = session.execute(
        select(StudentGuardianRelationship, RelatedPerson)
        .join(
            RelatedPerson,
            and_(
                RelatedPerson.organization_id == StudentGuardianRelationship.organization_id,
                RelatedPerson.id == StudentGuardianRelationship.person_id,
            ),
        )
        .where(
            StudentGuardianRelationship.organization_id == organization_id,
            StudentGuardianRelationship.student_id == student.id,
        )
        .order_by(StudentGuardianRelationship.started_on, StudentGuardianRelationship.id)
    ).all()
    cutoff = history_cutoff(session, organization_id, school_id, student.id)
    out = [
        (r, withhold_restricted(session, access, school_id, _protect_person(p, cutoff), student.id), _current_now_or_on(r, day, as_of))
        for r, p in rows
        if cutoff is None or r.created_at < cutoff
    ]
    return out if include_history else [t for t in out if t[2]]


def update_guardian(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    *,
    expected_row_version: int,
    relationship_type: Any = UNSET,
    started_on: Any = UNSET,
) -> StudentGuardianRelationship:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    row = _guardian(session, organization_id, student.id, relationship_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise Conflict("An ended relationship is part of the history and cannot be changed.")
    today = _school_today(school)
    changed: list[str] = []
    new_type = row.relationship_type if relationship_type is UNSET else _relationship_type(relationship_type)
    new_start = row.started_on if started_on is UNSET else _check_date(started_on, "started_on")
    if new_type != row.relationship_type or new_start != row.started_on:
        if row.is_primary and new_start > today:
            raise InvalidInput("The primary contact must have started.")
        _check_guardian_period(
            session, organization_id, student.id, row.person_id, new_type, new_start, ignore_id=row.id
        )
    if new_type != row.relationship_type:
        row.relationship_type = new_type
        changed.append("relationship_type")
        if row.verification_status != "UNVERIFIED":  # the checked claim was about the old type
            row.verification_status = "UNVERIFIED"
            row.verified_by_user_id = None
            row.verified_at = None
            row.evidence_document_id = None
            changed.append("verification_status")
    if new_start != row.started_on:
        row.started_on = new_start
        changed.append("started_on")
    if not changed:
        return row
    session.flush()
    tenant_event(
        session, ctx, "student_guardian_relationship.updated", row,
        changes={n: "changed" for n in changed}, school_id=school_id,
    )
    return row


def verify_guardian(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    *,
    expected_row_version: int,
    outcome: str,
    evidence_document_id: int | None,
) -> StudentGuardianRelationship:
    begin(session, ctx, organization_id, school_id, VERIFY, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    row = _guardian(session, organization_id, student.id, relationship_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise Conflict("An ended relationship is part of the history and cannot be changed.")
    if outcome not in VERIFICATION_OUTCOMES:
        raise InvalidInput("outcome must be UNVERIFIED, VERIFIED or REJECTED.")
    if evidence_document_id is not None:
        doc = session.scalar(
            select(StudentDocument).where(
                StudentDocument.organization_id == organization_id,
                StudentDocument.student_id == student.id,
                StudentDocument.id == evidence_document_id,
                StudentDocument.status == "ACTIVE",
            )
        )
        if doc is None:
            raise NotFound("Evidence document not found.")
    if outcome == "UNVERIFIED":
        if evidence_document_id is not None:
            raise InvalidInput("Evidence cannot accompany an unverified outcome.")
        row.verified_by_user_id = None
        row.verified_at = None
        row.evidence_document_id = None
    else:
        from app.students.service import _utcnow

        row.verified_by_user_id = ctx.actor_user_id
        row.verified_at = _utcnow()
        row.evidence_document_id = evidence_document_id
    row.verification_status = outcome
    session.flush()
    tenant_event(
        session, ctx, "student_guardian_relationship.verification_recorded", row,
        changes={"verification_status": "changed"}, school_id=school_id,
    )
    return row


def set_primary(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    *,
    expected_row_version: int,
    primary: bool,
) -> StudentGuardianRelationship:
    """Designate (moving it from any other) or clear the student's single primary contact."""
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)  # serializes moves
    row = _guardian(session, organization_id, student.id, relationship_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise Conflict("An ended relationship is part of the history and cannot be changed.")
    if row.is_primary == primary:
        return row
    if primary:
        if row.started_on > _school_today(school):
            raise Conflict("A relationship that has not started cannot be the primary contact.")
        previous = _current_primary(session, organization_id, student.id)
        if previous is not None:
            previous.is_primary = False
            session.flush()
            tenant_event(
                session, ctx, "student_guardian_relationship.primary_cleared", previous,
                changes={"is_primary": "changed"}, school_id=school_id,
            )
    row.is_primary = primary
    session.flush()
    tenant_event(
        session, ctx,
        "student_guardian_relationship.primary_designated" if primary
        else "student_guardian_relationship.primary_cleared",
        row, changes={"is_primary": "changed"}, school_id=school_id,
    )
    return row


def end_guardian(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    relationship_id: int,
    *,
    expected_row_version: int,
    ended_on: date | None,
) -> StudentGuardianRelationship:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    row = _guardian(session, organization_id, student.id, relationship_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise Conflict("The relationship has already ended.")
    row.ended_on = _end_date(row, ended_on, _school_today(school))
    row.status = "ENDED"  # the primary marker leaves with it; the flag stays as history
    session.flush()
    tenant_event(
        session, ctx, "student_guardian_relationship.ended", row,
        changes={"status": "changed", "ended_on": "set", **({"is_primary": "ended"} if row.is_primary else {})},
        school_id=school_id,
    )
    return row


# --- emergency contacts -------------------------------------------------------------------------


def _contact(
    session: Session, organization_id: int, student_id: int, contact_id: int, *, for_update: bool = False
) -> StudentEmergencyContact:
    query = select(StudentEmergencyContact).where(
        StudentEmergencyContact.organization_id == organization_id,
        StudentEmergencyContact.student_id == student_id,
        StudentEmergencyContact.id == contact_id,
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Emergency contact not found.")
    return row


def _priority(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_PRIORITY:
        raise InvalidInput(f"priority must be a whole number from 1 to {MAX_PRIORITY}.")
    return value


def _check_priority_free(
    session: Session, organization_id: int, student_id: int, priority: int, *, ignore_id: int | None = None
) -> None:
    query = select(StudentEmergencyContact.id).where(
        StudentEmergencyContact.organization_id == organization_id,
        StudentEmergencyContact.student_id == student_id,
        StudentEmergencyContact.status == "ACTIVE",
        StudentEmergencyContact.priority == priority,
    )
    if ignore_id is not None:
        query = query.where(StudentEmergencyContact.id != ignore_id)
    if session.scalar(query.limit(1)) is not None:
        raise Conflict(f"Priority {priority} is already assigned to another active contact.")


def add_emergency_contact(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    person_id: int | None,
    new_person: NewPerson | None,
    relationship_label: str,
    priority: int,
    is_authorized_pickup: bool,
    started_on: date | None,
) -> StudentEmergencyContact:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    label = _clean(relationship_label, "relationship_label", 60, required=True)
    prio = _priority(priority)
    start = _check_date(started_on or _school_today(school), "started_on")
    _check_priority_free(session, organization_id, student.id, prio)
    person = _resolve_person(session, ctx, organization_id, school_id, person_id, new_person)
    clash = session.scalar(
        select(StudentEmergencyContact.id).where(
            StudentEmergencyContact.organization_id == organization_id,
            StudentEmergencyContact.student_id == student.id,
            StudentEmergencyContact.person_id == person.id,
            or_(StudentEmergencyContact.status == "ACTIVE", StudentEmergencyContact.ended_on >= start),
        ).limit(1)
    )
    if clash is not None:
        raise Conflict("The person is already an emergency contact of the student in an overlapping period.")
    row = StudentEmergencyContact(
        organization_id=organization_id, student_id=student.id, person_id=person.id,
        relationship_label=label, priority=prio, is_authorized_pickup=bool(is_authorized_pickup),
        status="ACTIVE", started_on=start, created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "student_emergency_contact.created", row,
        changes={"priority": "set", "relationship_label": "set",
                 "is_authorized_pickup": "set" if row.is_authorized_pickup else "unset"},
        school_id=school_id,
    )
    return row


def list_emergency_contacts(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    as_of: date | None,
    include_history: bool,
) -> list[tuple[StudentEmergencyContact, RelatedPerson, bool]]:
    school, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    day = as_of or _school_today(school)
    rows = session.execute(
        select(StudentEmergencyContact, RelatedPerson)
        .join(
            RelatedPerson,
            and_(
                RelatedPerson.organization_id == StudentEmergencyContact.organization_id,
                RelatedPerson.id == StudentEmergencyContact.person_id,
            ),
        )
        .where(
            StudentEmergencyContact.organization_id == organization_id,
            StudentEmergencyContact.student_id == student.id,
        )
        .order_by(StudentEmergencyContact.priority, StudentEmergencyContact.started_on, StudentEmergencyContact.id)
    ).all()
    cutoff = history_cutoff(session, organization_id, school_id, student.id)
    out = [
        (r, withhold_restricted(session, access, school_id, _protect_person(p, cutoff), student.id), _current_now_or_on(r, day, as_of))
        for r, p in rows
        if cutoff is None or r.created_at < cutoff
    ]
    return out if include_history else [t for t in out if t[2]]


def update_emergency_contact(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    contact_id: int,
    *,
    expected_row_version: int,
    relationship_label: Any = UNSET,
    priority: Any = UNSET,
    is_authorized_pickup: Any = UNSET,
) -> StudentEmergencyContact:
    begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    row = _contact(session, organization_id, student.id, contact_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise Conflict("An ended contact is part of the history and cannot be changed.")
    changed: list[str] = []
    if relationship_label is not UNSET:
        label = _clean(relationship_label, "relationship_label", 60, required=True)
        if label != row.relationship_label:
            row.relationship_label = label
            changed.append("relationship_label")
    if priority is not UNSET:
        prio = _priority(priority)
        if prio != row.priority:
            _check_priority_free(session, organization_id, student.id, prio, ignore_id=row.id)
            row.priority = prio
            changed.append("priority")
    if is_authorized_pickup is not UNSET and bool(is_authorized_pickup) != row.is_authorized_pickup:
        row.is_authorized_pickup = bool(is_authorized_pickup)
        changed.append("is_authorized_pickup")
    if not changed:
        return row
    session.flush()
    tenant_event(
        session, ctx, "student_emergency_contact.updated", row,
        changes={n: "changed" for n in changed}, school_id=school_id,
    )
    return row


def end_emergency_contact(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    contact_id: int,
    *,
    expected_row_version: int,
    ended_on: date | None,
) -> StudentEmergencyContact:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = _writable_student(session, organization_id, school_id, student_id)
    row = _contact(session, organization_id, student.id, contact_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise Conflict("The contact has already ended.")
    row.ended_on = _end_date(row, ended_on, _school_today(school))
    row.status = "ENDED"
    session.flush()
    tenant_event(
        session, ctx, "student_emergency_contact.ended", row,
        changes={"status": "changed", "ended_on": "set"}, school_id=school_id,
    )
    return row
