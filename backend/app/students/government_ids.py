"""Government student identifiers (STU-021, identifier side).

Nothing here issues, generates or assumes a government identifier, and no identifier type exists until the school or
trust defines one. A student may hold none, one or several, each of a type the institution configured with its issuing
authority and the shape of a valid value (length bounds and a character class only: no free-form pattern, so no
institution-supplied expression can ever be run).

Privacy
-------
* Values are shown masked (all but the last four characters) unless the caller holds
  ``student_government_id.reveal`` *and* asks to reveal; every revealed row is audited. The value never appears in an
  audit record, a report, an export or an error message.
* There is no search by value and no listing across students: identifiers are read only through one student the
  school may see. A refusal to record a duplicate value says nothing about whose it is.
* A school sees its own identifiers and the trust-wide identifiers of a student it has a record of. A school whose
  record of the student has ended sees trust-wide identifiers recorded up to its last day (the historical-access
  cutoff used for documents and guardians), never later ones.
* A value is never edited: a correction supersedes the row (with a reason) and adds the next, which starts
  unverified. Verification is recorded on the row with a reference and by whom.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.students._scope import begin, history_cutoff, visible_student
from app.students.regulatory_models import StudentGovernmentIdentifier, StudentGovernmentIdType
from app.students.reports import ist_today
from app.students.service import _clean, _utcnow

VIEW = "student_government_id.view"
REVEAL = "student_government_id.reveal"
MANAGE = "student_government_id.manage"
CLASSES = frozenset({"NUMERIC", "ALPHANUMERIC", "ANY"})
DECISIONS = frozenset({"VERIFIED", "REJECTED"})


@dataclass
class IdentifierView:
    row: StudentGovernmentIdentifier
    type_code: str
    display_name: str
    value: str  # masked unless revealed
    revealed: bool


def mask(value: str) -> str:
    """All but the last four characters hidden; a short value is hidden entirely."""
    return "*" * len(value) if len(value) <= 4 else "*" * (len(value) - 4) + value[-4:]


def _code(value: str, label: str, max_len: int) -> str:
    code = (value or "").strip().upper()
    if not code or len(code) > max_len or not all(c.isalnum() or c in "_-." for c in code):
        raise InvalidInput(f"{label} must be 1-{max_len} letters, digits, '_', '-' or '.'.")
    return code


def _shape(kind: StudentGovernmentIdType, raw: str) -> str:
    value = (raw or "").strip()
    if kind.character_class != "ANY":
        value = value.upper()
    ok = len(value) >= kind.min_length and len(value) <= kind.max_length
    if kind.character_class == "NUMERIC":
        ok = ok and value.isascii() and value.isdigit()
    elif kind.character_class == "ALPHANUMERIC":
        ok = ok and value.isascii() and value.isalnum()
    else:
        ok = ok and all(c.isprintable() for c in value)
    if not ok:
        # Never echo the value or say which rule failed beyond the type's published shape.
        raise InvalidInput("The identifier value does not match the shape defined for its type.")
    return value


GovType = StudentGovernmentIdType


def _type(session: Session, organization_id: int, school_id: int, type_id: int, *, for_update: bool = False) -> GovType:
    query = select(GovType).where(
        GovType.organization_id == organization_id, GovType.id == type_id,
        or_(GovType.school_id == school_id, GovType.school_id.is_(None)),
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Identifier type not found.")
    return row


# --- types ----------------------------------------------------------------------------------------------------------


def create_type(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, type_code: str, display_name: str,
    authority_name: str, authority_reference: str | None, min_length: int, max_length: int, character_class: str,
    trust_wide: bool = False,
) -> GovType:
    school, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    if trust_wide and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can define a trust-wide identifier type.")
    if character_class not in CLASSES:
        raise InvalidInput("character_class must be NUMERIC, ALPHANUMERIC or ANY.")
    if not (1 <= min_length <= max_length <= 64):
        raise InvalidInput("Lengths must satisfy 1 <= min_length <= max_length <= 64.")
    row = GovType(
        organization_id=organization_id, school_id=None if trust_wide else school_id,
        type_code=_code(type_code, "type_code", 40), display_name=_clean(display_name, "display_name", 120, required=True),
        authority_name=_clean(authority_name, "authority_name", 160, required=True),
        authority_reference=_clean(authority_reference, "authority_reference", 160),
        min_length=min_length, max_length=max_length, character_class=character_class, status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise CodedConflict("An identifier type with this code already exists.", reason="TYPE_EXISTS") from exc
    tenant_event(session, ctx, "student_government_id_type.created", row, changes={"type_code": row.type_code},
                 school_id=school_id)
    return row


def list_types(session: Session, ctx: AuthContext, organization_id: int, school_id: int) -> list[GovType]:
    begin(session, ctx, organization_id, school_id, VIEW)
    return list(session.scalars(
        select(GovType).where(
            GovType.organization_id == organization_id, or_(GovType.school_id == school_id, GovType.school_id.is_(None))
        ).order_by(GovType.type_code, GovType.id)
    ))


def retire_type(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, type_id: int, *, expected_row_version: int
) -> GovType:
    """No new value can be recorded for a retired type; values already recorded stay as they are."""
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    row = _type(session, organization_id, school_id, type_id, for_update=True)
    if row.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can retire a trust-wide identifier type.")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise CodedConflict("The identifier type is already retired.", reason="TYPE_STATE")
    row.status = "RETIRED"
    tenant_event(session, ctx, "student_government_id_type.retired", row, changes={"type_code": row.type_code},
                 school_id=school_id)
    return row


# --- identifiers ----------------------------------------------------------------------------------------------------


def _own_row(session: Session, organization_id: int, school_id: int, student_id: int, identifier_id: int,
             *, for_update: bool = False) -> StudentGovernmentIdentifier:
    query = select(StudentGovernmentIdentifier).where(
        StudentGovernmentIdentifier.organization_id == organization_id,
        StudentGovernmentIdentifier.student_id == student_id,
        StudentGovernmentIdentifier.id == identifier_id,
        or_(StudentGovernmentIdentifier.school_id == school_id, StudentGovernmentIdentifier.school_id.is_(None)),
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Identifier not found.")
    return row


def record_identifier(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, *, type_id: int,
    value: str, effective_from: date | None, issuing_authority_reference: str | None,
) -> IdentifierView:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    visible_student(session, organization_id, school_id, student_id, write=True)
    kind = _type(session, organization_id, school_id, type_id)
    if kind.status != "ACTIVE":
        raise CodedConflict("The identifier type is retired.", reason="TYPE_STATE")
    if kind.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can record a trust-wide identifier.")
    clean = _shape(kind, value)
    row = StudentGovernmentIdentifier(
        organization_id=organization_id, school_id=kind.school_id, student_id=student_id, type_id=kind.id,
        identifier_value=clean, status="CURRENT", verification_status="UNVERIFIED",
        effective_from=effective_from or ist_today(),
        issuing_authority_reference=_clean(issuing_authority_reference, "issuing_authority_reference", 160),
        recorded_by_user_id=ctx.actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise CodedConflict(
            "This identifier cannot be recorded. Correct the existing value, or check the value.", reason="ID_CONFLICT"
        ) from exc
    tenant_event(session, ctx, "student_government_identifier.recorded", row,
                 changes={"type_code": kind.type_code}, school_id=school_id)
    return IdentifierView(row, kind.type_code, kind.display_name, mask(clean), False)


def list_identifiers(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int,
    *, reveal: bool = False, include_history: bool = False,
) -> list[IdentifierView]:
    _, access = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    if reveal:
        access.require(REVEAL, school_id)
    visible_student(session, organization_id, school_id, student_id)
    cutoff = history_cutoff(session, organization_id, school_id, student_id)
    query = (
        select(StudentGovernmentIdentifier, GovType)
        .join(GovType, (GovType.organization_id == StudentGovernmentIdentifier.organization_id)
              & (GovType.id == StudentGovernmentIdentifier.type_id))
        .where(
            StudentGovernmentIdentifier.organization_id == organization_id,
            StudentGovernmentIdentifier.student_id == student_id,
            or_(StudentGovernmentIdentifier.school_id == school_id, StudentGovernmentIdentifier.school_id.is_(None)),
        )
        .order_by(GovType.type_code, StudentGovernmentIdentifier.id)
    )
    if not include_history:
        query = query.where(StudentGovernmentIdentifier.status == "CURRENT")
    if cutoff is not None:  # a school whose record ended sees what was recorded up to its last day
        query = query.where(StudentGovernmentIdentifier.created_at < cutoff)
    views = [
        IdentifierView(row, kind.type_code, kind.display_name, row.identifier_value if reveal else mask(row.identifier_value), reveal)
        for row, kind in session.execute(query).all()
    ]
    if reveal:
        for v in views:
            tenant_event(session, ctx, "student_government_identifier.revealed", v.row,
                         changes={"type_code": v.type_code}, school_id=school_id)
    return views


def correct_identifier(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, identifier_id: int,
    *, new_value: str, reason: str, expected_row_version: int, issuing_authority_reference: str | None,
) -> IdentifierView:
    """Supersede the current value with the next one. The old row stays, with the reason on the new one."""
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    visible_student(session, organization_id, school_id, student_id, write=True)
    old = _own_row(session, organization_id, school_id, student_id, identifier_id, for_update=True)
    kind = _type(session, organization_id, school_id, old.type_id)
    if old.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can correct a trust-wide identifier.")
    if old.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if old.status != "CURRENT":
        raise CodedConflict("Only the current value can be corrected.", reason="ID_STATE")
    if kind.status != "ACTIVE":
        raise CodedConflict("The identifier type is retired.", reason="TYPE_STATE")
    clean = _shape(kind, new_value)
    why = _clean(reason, "reason", 240, required=True)
    today = ist_today()
    old.status = "SUPERSEDED"
    old.superseded_on = max(today, old.effective_from)
    session.flush()
    row = StudentGovernmentIdentifier(
        organization_id=organization_id, school_id=old.school_id, student_id=student_id, type_id=old.type_id,
        identifier_value=clean, status="CURRENT", verification_status="UNVERIFIED", effective_from=old.superseded_on,
        issuing_authority_reference=_clean(issuing_authority_reference, "issuing_authority_reference", 160),
        replaces_identifier_id=old.id, reason=why, recorded_by_user_id=ctx.actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise CodedConflict("This identifier cannot be recorded. Check the value.", reason="ID_CONFLICT") from exc
    tenant_event(session, ctx, "student_government_identifier.corrected", row,
                 changes={"type_code": kind.type_code, "replaces": old.id}, school_id=school_id)
    return IdentifierView(row, kind.type_code, kind.display_name, mask(clean), False)


def verify_identifier(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, identifier_id: int,
    *, decision: str, reference: str | None, expected_row_version: int,
) -> IdentifierView:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    visible_student(session, organization_id, school_id, student_id, write=True)
    row = _own_row(session, organization_id, school_id, student_id, identifier_id, for_update=True)
    kind = _type(session, organization_id, school_id, row.type_id)
    if decision not in DECISIONS:
        raise InvalidInput("decision must be VERIFIED or REJECTED.")
    if row.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can verify a trust-wide identifier.")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "CURRENT" or row.verification_status != "UNVERIFIED":
        raise CodedConflict("Only a current, unverified value can be verified or rejected.", reason="ID_STATE")
    ref = _clean(reference, "reference", 160, required=(decision == "VERIFIED"))
    row.verification_status = decision
    row.verification_reference = ref
    row.verified_by_user_id = ctx.actor_user_id
    row.verified_at = _utcnow()
    tenant_event(session, ctx, "student_government_identifier.verified", row,
                 changes={"type_code": kind.type_code, "decision": decision}, school_id=school_id)
    return IdentifierView(row, kind.type_code, kind.display_name, mask(row.identifier_value), False)
