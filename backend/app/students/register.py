"""Admission numbers, GR numbers and the General Register (STU-004, STU-005, STU-018, STU-019).

What this module does not do
----------------------------
It keeps no counter. A number is issued by the SCH-031 engine (``app.numbering.service``), which
owns the sequence, the format, the reset rule and the duplicate check; this module chooses the
school's effective scheme for the registry, asks the engine for the next number and records who
holds it. Admission numbers and GR numbers are different reference types, so they never share a
counter. Configuring the formats stays with ``numbering.manage`` (SCH-031 routes).

Rules held here
---------------
* One current number per registry for each school record. Asking again returns it; the request is
  idempotent because the engine key is derived from the record and the registry.
* A value is issued once per school and registry, ever. A correction ends the old row and adds the
  next one (reason required); nothing is overwritten or deleted.
* A readmission is a new school record and so a new register entry that points at the earlier
  one. The GR number of the earlier entry is reused or a new one issued only by an explicit school
  rule or an authorized decision. With neither, the register refuses (``REGISTER_DECISION_REQUIRED``).
* A finalized entry no longer changes, and neither do the numbers it holds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.numbering import service as num_service
from app.numbering.models import NumberingAllocation, NumberingScheme
from app.students._scope import begin, visible_student
from app.students.models import StudentSchoolRecord
from app.students.register_models import (
    DECISIONS,
    POLICY_RULES,
    REGISTRIES,
    GeneralRegisterEntry,
    RegisterReadmissionDecision,
    SchoolRegisterPolicy,
    StudentIdentifier,
)
from app.students.service import _clean, _school_today, _utcnow

VIEW = "student_identifier.view"
ALLOCATE = "student_identifier.allocate"
CORRECT = "student_identifier.correct"
MANAGE = "student_register.manage"
DECIDE = "student_register.decide"
EXIT_KINDS = frozenset({"WITHDRAWN", "TRANSFERRED"})
_MIN_YEAR = 1900


# --- small helpers ------------------------------------------------------------------------------


def _registry(value: str) -> str:
    cleaned = (value or "").strip().upper()
    if cleaned not in REGISTRIES:
        raise InvalidInput("registry must be ADMISSION_NO or GR_NO.")
    return cleaned


def _check_day(value: date | None, today: date, label: str) -> date:
    day = value or today
    if day > today:
        raise InvalidInput(f"{label} cannot be in the future.")
    if day.year < _MIN_YEAR:
        raise InvalidInput(f"{label} is not a plausible date.")
    return day


def _flush_unique(session: Session, message: str, reason: str) -> None:
    """Flush; a unique-key clash (a concurrent twin of this request) becomes a Conflict."""
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as error:
        raise CodedConflict(message, reason=reason) from error


def _live_record(session: Session, organization_id: int, school_id: int, student_id: int) -> StudentSchoolRecord:
    record = session.scalar(
        select(StudentSchoolRecord).where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student_id,
            StudentSchoolRecord.status == "ACTIVE",
        )
    )
    if record is None:  # visible_student(write=True) guarantees one; defensive
        raise NotFound("Student not found.")
    return record


def _entry_for_record(
    session: Session, organization_id: int, record_id: int, *, for_update: bool = False
) -> GeneralRegisterEntry | None:
    query = select(GeneralRegisterEntry).where(
        GeneralRegisterEntry.organization_id == organization_id,
        GeneralRegisterEntry.student_school_record_id == record_id,
    )
    if for_update:
        query = query.with_for_update()
    return session.scalar(query)


def _entry(
    session: Session, organization_id: int, school_id: int, student_id: int, entry_id: int, *, for_update: bool = False
) -> GeneralRegisterEntry:
    query = select(GeneralRegisterEntry).where(
        GeneralRegisterEntry.organization_id == organization_id,
        GeneralRegisterEntry.school_id == school_id,
        GeneralRegisterEntry.student_id == student_id,
        GeneralRegisterEntry.id == entry_id,
    )
    if for_update:
        query = query.with_for_update()
    entry = session.scalar(query)
    if entry is None:
        raise NotFound("Register entry not found.")
    return entry


def _identifier(
    session: Session, organization_id: int, school_id: int, student_id: int, identifier_id: int, *, for_update: bool = False
) -> StudentIdentifier:
    query = select(StudentIdentifier).where(
        StudentIdentifier.organization_id == organization_id,
        StudentIdentifier.school_id == school_id,
        StudentIdentifier.student_id == student_id,
        StudentIdentifier.id == identifier_id,
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Identifier not found.")
    return row


def _current_identifier(
    session: Session, organization_id: int, record_id: int, registry: str
) -> StudentIdentifier | None:
    return session.scalar(
        select(StudentIdentifier).where(
            StudentIdentifier.organization_id == organization_id,
            StudentIdentifier.student_school_record_id == record_id,
            StudentIdentifier.registry_type == registry,
            StudentIdentifier.status == "CURRENT",
        )
    )


def _held_by_record(
    session: Session, organization_id: int, record: StudentSchoolRecord, entry: GeneralRegisterEntry | None, registry: str
) -> StudentIdentifier | None:
    """The number the record holds. A reused GR number belongs to the earlier record but is the
    one this record's entry points at."""
    if registry == "GR_NO" and entry is not None and entry.gr_identifier_id is not None:
        return session.scalar(
            select(StudentIdentifier).where(
                StudentIdentifier.organization_id == organization_id,
                StudentIdentifier.id == entry.gr_identifier_id,
            )
        )
    return _current_identifier(session, organization_id, record.id, registry)


def _value_taken(
    session: Session, organization_id: int, school_id: int, registry: str, value: str, *, include_allocations: bool = True
) -> bool:
    held = session.scalar(
        select(StudentIdentifier.id).where(
            StudentIdentifier.organization_id == organization_id,
            StudentIdentifier.school_id == school_id,
            StudentIdentifier.registry_type == registry,
            StudentIdentifier.identifier_value == value,
        )
    )
    if not include_allocations:
        return held is not None
    issued = session.scalar(
        select(NumberingAllocation.id).where(
            NumberingAllocation.organization_id == organization_id,
            NumberingAllocation.school_id == school_id,
            NumberingAllocation.reference_type == registry,
            NumberingAllocation.allocated_value == value,
        )
    )
    return held is not None or issued is not None


def effective_scheme(
    session: Session, organization_id: int, school_id: int, registry: str, on: date
) -> NumberingScheme | None:
    return session.scalar(
        select(NumberingScheme).where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_type == "SCHOOL",
            NumberingScheme.school_id == school_id,
            NumberingScheme.reference_type == registry,
            NumberingScheme.status == "ACTIVE",
            NumberingScheme.effective_from <= on,
            or_(NumberingScheme.effective_to.is_(None), NumberingScheme.effective_to > on),
        )
    )


def _link_to_entry(entry: GeneralRegisterEntry | None, identifier: StudentIdentifier) -> None:
    if entry is None:
        return
    if identifier.registry_type == "ADMISSION_NO":
        entry.admission_identifier_id = identifier.id
    else:
        entry.gr_identifier_id = identifier.id
    entry.row_version += 1


# --- STU-004: what is configured -----------------------------------------------------------------


@dataclass
class RegistryStatus:
    registry: str
    scheme: NumberingScheme | None
    issued_count: int


def registry_status(session: Session, ctx: AuthContext, organization_id: int, school_id: int) -> list[RegistryStatus]:
    school, _ = begin(session, ctx, organization_id, school_id, VIEW)
    today = _school_today(school)
    out = []
    for registry in sorted(REGISTRIES):
        scheme = effective_scheme(session, organization_id, school_id, registry, today)
        total = session.scalar(
            select(func.count(StudentIdentifier.id)).where(
                StudentIdentifier.organization_id == organization_id,
                StudentIdentifier.school_id == school_id,
                StudentIdentifier.registry_type == registry,
            )
        )
        out.append(RegistryStatus(registry, scheme, int(total or 0)))
    return out


# --- STU-018: issuing numbers ----------------------------------------------------------------------


def allocate_identifier(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    registry: str,
    *,
    effective_on: date | None = None,
) -> tuple[StudentIdentifier, bool]:
    """Issue the school's next number of a registry to the student's live record, once."""
    registry = _registry(registry)
    school, _ = begin(session, ctx, organization_id, school_id, ALLOCATE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    record = _live_record(session, organization_id, school_id, student.id)
    day = _check_day(effective_on, _school_today(school), "effective_on")
    entry = _entry_for_record(session, organization_id, record.id, for_update=True)

    existing = _held_by_record(session, organization_id, record, entry, registry)
    if existing is not None:
        return existing, False
    if registry == "GR_NO":
        if entry is None:
            raise CodedConflict(
                "Establish the General Register entry before issuing a GR number.",
                reason="REGISTER_ENTRY_REQUIRED",
            )
        if entry.readmission_rule == "REUSE_PREVIOUS":  # linked at establishment; never re-issue
            raise CodedConflict("The earlier GR number is to be reused; it is not linked.", reason="REGISTER_INCONSISTENT")

    scheme = effective_scheme(session, organization_id, school_id, registry, day)
    if scheme is None:
        raise CodedConflict(
            f"The school has no active {registry} numbering scheme for {day.isoformat()}.",
            reason="NUMBERING_SCHEME_REQUIRED",
        )
    allocation = num_service.allocate_reference_number(
        session, ctx, organization_id, school_id,
        scheme_id=scheme.id,
        idempotency_key=f"stu-rec-{record.id}-{registry}",
        resource_kind="STUDENT_RECORD",
        resource_id=record.id,
        as_of=day,
        authorizing_permission=ALLOCATE,
    )
    if session.scalar(
        select(StudentIdentifier.id).where(StudentIdentifier.allocation_id == allocation.id)
    ) is None and _value_taken(
        session, organization_id, school_id, registry, allocation.allocated_value, include_allocations=False
    ):
        # A number issued by hand now equals the scheme's next one. Never skip silently.
        raise CodedConflict(
            f"The scheme would issue '{allocation.allocated_value}', which is already held. "
            "Activate a distinguishable scheme version.",
            reason="IDENTIFIER_VALUE_TAKEN",
        )
    row = StudentIdentifier(
        organization_id=organization_id, school_id=school_id, student_id=student.id,
        student_school_record_id=record.id, registry_type=registry, identifier_value=allocation.allocated_value,
        status="CURRENT", source="ALLOCATED", allocation_id=allocation.id, effective_on=day,
        issued_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_unique(session, "That number is already issued.", "IDENTIFIER_VALUE_TAKEN")
    _link_to_entry(entry, row)
    session.flush()
    tenant_event(
        session, ctx, "student_identifier.allocated", row,
        changes={"registry": registry, "allocation_id": allocation.id, "scheme_version": scheme.version_number},
        school_id=school_id,
    )
    return row, True


def issue_manual_identifier(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    registry: str,
    *,
    value: str,
    reason: str,
    effective_on: date | None = None,
) -> StudentIdentifier:
    """A number outside the scheme (an exception). Needs the correction authority and a reason."""
    registry = _registry(registry)
    school, _ = begin(session, ctx, organization_id, school_id, CORRECT, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    record = _live_record(session, organization_id, school_id, student.id)
    clean_value = _clean(value, "value", 120, required=True)
    clean_reason = _clean(reason, "reason", 240, required=True)
    day = _check_day(effective_on, _school_today(school), "effective_on")
    entry = _entry_for_record(session, organization_id, record.id, for_update=True)
    if _held_by_record(session, organization_id, record, entry, registry) is not None:
        raise CodedConflict("The student already holds a number in this registry; correct it instead.", reason="IDENTIFIER_EXISTS")
    if registry == "GR_NO" and entry is None:
        raise CodedConflict("Establish the General Register entry before issuing a GR number.", reason="REGISTER_ENTRY_REQUIRED")
    if _value_taken(session, organization_id, school_id, registry, clean_value):
        raise CodedConflict("That number is already issued in this registry at this school.", reason="IDENTIFIER_VALUE_TAKEN")
    row = StudentIdentifier(
        organization_id=organization_id, school_id=school_id, student_id=student.id,
        student_school_record_id=record.id, registry_type=registry, identifier_value=clean_value,
        status="CURRENT", source="MANUAL", effective_on=day, reason=clean_reason,
        issued_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_unique(session, "That number is already issued in this registry at this school.", "IDENTIFIER_VALUE_TAKEN")
    _link_to_entry(entry, row)
    session.flush()
    tenant_event(
        session, ctx, "student_identifier.issued_manually", row,
        changes={"registry": registry, "value": "set", "reason": "set"}, school_id=school_id,
    )
    return row


def correct_identifier(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    identifier_id: int,
    *,
    expected_row_version: int,
    new_value: str,
    reason: str,
) -> StudentIdentifier:
    school, _ = begin(session, ctx, organization_id, school_id, CORRECT, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    old = _identifier(session, organization_id, school_id, student.id, identifier_id, for_update=True)
    if old.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if old.status != "CURRENT":
        raise CodedConflict("Only the current number can be corrected.", reason="IDENTIFIER_SUPERSEDED")
    value = _clean(new_value, "new_value", 120, required=True)
    clean_reason = _clean(reason, "reason", 240, required=True)
    if value == old.identifier_value:
        raise InvalidInput("new_value is the same as the current number.")
    holders = session.scalars(
        select(GeneralRegisterEntry).where(
            GeneralRegisterEntry.organization_id == organization_id,
            or_(
                GeneralRegisterEntry.admission_identifier_id == old.id,
                GeneralRegisterEntry.gr_identifier_id == old.id,
            ),
        ).with_for_update()
    ).all()
    if any(entry.finalized_at is not None for entry in holders):
        raise CodedConflict("A finalized register entry holds this number; it can no longer change.", reason="REGISTER_FINALIZED")
    if _value_taken(session, organization_id, school_id, old.registry_type, value):
        raise CodedConflict("That number is already issued in this registry at this school.", reason="IDENTIFIER_VALUE_TAKEN")
    today = _school_today(school)
    old.status = "SUPERSEDED"
    old.superseded_on = max(today, old.effective_on)
    old.row_version += 1
    _flush_unique(session, "The number was changed concurrently.", "CONCURRENT_UPDATE")
    new = StudentIdentifier(
        organization_id=organization_id, school_id=school_id, student_id=student.id,
        student_school_record_id=old.student_school_record_id, registry_type=old.registry_type, identifier_value=value,
        status="CURRENT", source="CORRECTION", effective_on=old.superseded_on, replaces_identifier_id=old.id,
        reason=clean_reason, issued_by_user_id=ctx.actor_user_id,
    )
    session.add(new)
    _flush_unique(session, "That number is already issued in this registry at this school.", "IDENTIFIER_VALUE_TAKEN")
    for entry in holders:
        if old.registry_type == "ADMISSION_NO" and entry.admission_identifier_id == old.id:
            entry.admission_identifier_id = new.id
        if old.registry_type == "GR_NO" and entry.gr_identifier_id == old.id:
            entry.gr_identifier_id = new.id
        entry.row_version += 1
    session.flush()
    tenant_event(
        session, ctx, "student_identifier.corrected", new,
        changes={"registry": old.registry_type, "replaces_identifier_id": old.id, "value": "changed", "reason": "set"},
        school_id=school_id,
    )
    return new


def list_identifiers(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    include_history: bool,
    as_of: date | None,
) -> list[StudentIdentifier]:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    query = select(StudentIdentifier).where(
        StudentIdentifier.organization_id == organization_id,
        StudentIdentifier.school_id == school_id,
        StudentIdentifier.student_id == student.id,
    )
    if as_of is not None:
        query = query.where(
            StudentIdentifier.effective_on <= as_of,
            or_(StudentIdentifier.superseded_on.is_(None), StudentIdentifier.superseded_on > as_of),
        )
    elif not include_history:
        query = query.where(StudentIdentifier.status == "CURRENT")
    return list(session.scalars(query.order_by(StudentIdentifier.registry_type, StudentIdentifier.id)).all())


# --- STU-005: the General Register -----------------------------------------------------------------


@dataclass
class ReadmissionState:
    """What the gate says about the student's next register entry."""

    state: str  # NOT_A_READMISSION | NOT_APPLICABLE | RESOLVED_BY_POLICY | RESOLVED_BY_DECISION | DECISION_REQUIRED
    previous: GeneralRegisterEntry | None = None
    rule: str | None = None
    policy: SchoolRegisterPolicy | None = None
    decision: RegisterReadmissionDecision | None = None


def _active_policy(session: Session, organization_id: int, school_id: int, today: date) -> SchoolRegisterPolicy | None:
    return session.scalar(
        select(SchoolRegisterPolicy).where(
            SchoolRegisterPolicy.organization_id == organization_id,
            SchoolRegisterPolicy.school_id == school_id,
            SchoolRegisterPolicy.status == "ACTIVE",
            SchoolRegisterPolicy.effective_from <= today,
        )
    )


def _previous_entry(
    session: Session, organization_id: int, school_id: int, student_id: int, record_id: int | None
) -> GeneralRegisterEntry | None:
    query = select(GeneralRegisterEntry).where(
        GeneralRegisterEntry.organization_id == organization_id,
        GeneralRegisterEntry.school_id == school_id,
        GeneralRegisterEntry.student_id == student_id,
    )
    if record_id is not None:
        query = query.where(GeneralRegisterEntry.student_school_record_id != record_id)
    return session.scalar(
        query.order_by(GeneralRegisterEntry.registered_on.desc(), GeneralRegisterEntry.id.desc()).limit(1)
    )


def _gate(
    session: Session, organization_id: int, school_id: int, student_id: int, record_id: int | None, today: date,
    *, lock: bool = False,
) -> ReadmissionState:
    previous = _previous_entry(session, organization_id, school_id, student_id, record_id)
    if previous is None:
        return ReadmissionState("NOT_A_READMISSION")
    if previous.gr_identifier_id is None:
        return ReadmissionState("NOT_APPLICABLE", previous, "NOT_APPLICABLE")
    policy = _active_policy(session, organization_id, school_id, today)
    if policy is not None and policy.readmission_gr_rule in ("REUSE_PREVIOUS", "ALLOCATE_NEW"):
        return ReadmissionState("RESOLVED_BY_POLICY", previous, policy.readmission_gr_rule, policy=policy)
    query = select(RegisterReadmissionDecision).where(
        RegisterReadmissionDecision.organization_id == organization_id,
        RegisterReadmissionDecision.previous_entry_id == previous.id,
        RegisterReadmissionDecision.status == "ACTIVE",
        RegisterReadmissionDecision.consumed_by_entry_id.is_(None),
    )
    if lock:
        query = query.with_for_update()
    decision = session.scalar(query)
    if decision is None:
        return ReadmissionState("DECISION_REQUIRED", previous, None, policy=policy)
    return ReadmissionState("RESOLVED_BY_DECISION", previous, decision.decision, policy=policy, decision=decision)


def establish_register_entry(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    registered_on: date | None = None,
) -> GeneralRegisterEntry:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    record = _live_record(session, organization_id, school_id, student.id)
    today = _school_today(school)
    day = _check_day(registered_on, today, "registered_on")
    if day < record.started_on:
        raise InvalidInput("registered_on cannot be before the school record started.")
    if _entry_for_record(session, organization_id, record.id, for_update=True) is not None:
        raise CodedConflict("The student already has a register entry for this school record.", reason="REGISTER_ENTRY_EXISTS")

    state = _gate(session, organization_id, school_id, student.id, record.id, today, lock=True)
    if state.state == "DECISION_REQUIRED":
        raise CodedConflict(
            "This is a returning student whose earlier GR number needs an institutional decision "
            "(no school rule is set). Record the decision first.",
            reason="REGISTER_DECISION_REQUIRED",
        )
    entry = GeneralRegisterEntry(
        organization_id=organization_id, school_id=school_id, student_id=student.id,
        student_school_record_id=record.id, registered_on=day, status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    if state.previous is not None:
        entry.previous_entry_id = state.previous.id
        entry.readmission_rule = state.rule
        if state.state == "NOT_APPLICABLE":
            entry.readmission_basis = "NOT_APPLICABLE"
        elif state.state == "RESOLVED_BY_POLICY":
            entry.readmission_basis = "POLICY"
            entry.readmission_policy_id = state.policy.id
        else:
            entry.readmission_basis = "DECISION"
        if state.rule == "REUSE_PREVIOUS":
            entry.gr_identifier_id = state.previous.gr_identifier_id
    held = _current_identifier(session, organization_id, record.id, "ADMISSION_NO")
    if held is not None:
        entry.admission_identifier_id = held.id
    session.add(entry)
    _flush_unique(session, "The student already has a register entry for this school record.", "REGISTER_ENTRY_EXISTS")
    if state.decision is not None:
        state.decision.consumed_by_entry_id = entry.id
        state.decision.row_version += 1
        session.flush()
    tenant_event(
        session, ctx, "general_register_entry.created", entry,
        changes={"previous_entry_id": entry.previous_entry_id or "none",
                 "readmission_rule": entry.readmission_rule or "none"},
        school_id=school_id,
    )
    return entry


@dataclass
class EntryView:
    entry: GeneralRegisterEntry
    status: str
    admission_number: str | None
    gr_number: str | None
    previous: GeneralRegisterEntry | None = None
    extras: dict[str, Any] = field(default_factory=dict)


def _value_as_of(by_id: dict[int, StudentIdentifier], identifier_id: int | None, day: date | None) -> str | None:
    if identifier_id is None or identifier_id not in by_id:
        return None
    row = by_id[identifier_id]
    if day is None:
        return row.identifier_value
    while row.effective_on > day and row.replaces_identifier_id in by_id:
        row = by_id[row.replaces_identifier_id]
    return row.identifier_value if row.effective_on <= day else None


def entry_view(session: Session, entry: GeneralRegisterEntry) -> EntryView:
    ids = [i for i in (entry.admission_identifier_id, entry.gr_identifier_id) if i is not None]
    by_id = {
        row.id: row
        for row in session.scalars(
            select(StudentIdentifier).where(
                StudentIdentifier.organization_id == entry.organization_id, StudentIdentifier.id.in_(ids)
            )
        ).all()
    } if ids else {}
    return EntryView(
        entry, entry.status,
        _value_as_of(by_id, entry.admission_identifier_id, None),
        _value_as_of(by_id, entry.gr_identifier_id, None),
    )


def list_register(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, *, as_of: date | None
) -> list[EntryView]:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    entries = session.scalars(
        select(GeneralRegisterEntry).where(
            GeneralRegisterEntry.organization_id == organization_id,
            GeneralRegisterEntry.school_id == school_id,
            GeneralRegisterEntry.student_id == student.id,
        ).order_by(GeneralRegisterEntry.registered_on, GeneralRegisterEntry.id)
    ).all()
    by_id = {
        row.id: row
        for row in session.scalars(
            select(StudentIdentifier).where(
                StudentIdentifier.organization_id == organization_id,
                StudentIdentifier.school_id == school_id,
                StudentIdentifier.student_id == student.id,
            )
        ).all()
    }
    out = []
    for entry in entries:
        if as_of is not None and entry.registered_on > as_of:
            continue
        status = entry.status
        if as_of is not None and entry.exit_on is not None and entry.exit_on > as_of:
            status = "ACTIVE"
        out.append(
            EntryView(
                entry, status,
                _value_as_of(by_id, entry.admission_identifier_id, as_of),
                _value_as_of(by_id, entry.gr_identifier_id, as_of),
            )
        )
    return out


def record_exit_reference(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    entry_id: int,
    *,
    expected_row_version: int,
    kind: str,
    exit_on: date,
    reference: str | None,
) -> GeneralRegisterEntry:
    """Records that a later workflow ended the student's time here. It decides nothing itself."""
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    entry = _entry(session, organization_id, school_id, student.id, entry_id, for_update=True)
    if entry.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    clean_kind = (kind or "").strip().upper()
    if clean_kind not in EXIT_KINDS:
        raise InvalidInput("kind must be WITHDRAWN or TRANSFERRED.")
    if entry.status != "ACTIVE":
        raise CodedConflict("An exit has already been recorded for this entry.", reason="REGISTER_EXIT_RECORDED")
    if entry.finalized_at is not None:
        raise CodedConflict("The entry is finalized.", reason="REGISTER_FINALIZED")
    day = _check_day(exit_on, _school_today(school), "exit_on")
    if day < entry.registered_on:
        raise InvalidInput("exit_on cannot be before the registration date.")
    entry.status = clean_kind
    entry.exit_on = day
    entry.exit_reference = _clean(reference, "reference", 80)
    session.flush()
    tenant_event(
        session, ctx, "general_register_entry.exit_recorded", entry,
        changes={"status": clean_kind, "exit_on": "set", "exit_reference": "set" if entry.exit_reference else "unset"},
        school_id=school_id,
    )
    return entry


def finalize_entry(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    entry_id: int,
    *,
    expected_row_version: int,
) -> GeneralRegisterEntry:
    begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    entry = _entry(session, organization_id, school_id, student.id, entry_id, for_update=True)
    if entry.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if entry.finalized_at is not None:
        raise CodedConflict("The entry is already finalized.", reason="REGISTER_FINALIZED")
    if entry.status == "ACTIVE":
        raise CodedConflict("Only an entry with a recorded exit can be finalized.", reason="REGISTER_NOT_CLOSED")
    entry.finalized_at = _utcnow()
    entry.finalized_by_user_id = ctx.actor_user_id
    session.flush()
    tenant_event(
        session, ctx, "general_register_entry.finalized", entry, changes={"finalized": "set"}, school_id=school_id
    )
    return entry


# --- STU-019: the readmission gate ---------------------------------------------------------------


def evaluate_readmission(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> tuple[ReadmissionState, StudentSchoolRecord | None, GeneralRegisterEntry | None]:
    school, _ = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    live = session.scalar(
        select(StudentSchoolRecord).where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student.id,
            StudentSchoolRecord.status == "ACTIVE",
        )
    )
    current = _entry_for_record(session, organization_id, live.id) if live is not None else None
    state = _gate(session, organization_id, school_id, student.id, live.id if live is not None else None,
                  _school_today(school))
    return state, live, current


def get_register_policy(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, include_history: bool
) -> list[SchoolRegisterPolicy]:
    begin(session, ctx, organization_id, school_id, VIEW)
    query = select(SchoolRegisterPolicy).where(
        SchoolRegisterPolicy.organization_id == organization_id, SchoolRegisterPolicy.school_id == school_id
    )
    if not include_history:
        query = query.where(SchoolRegisterPolicy.status == "ACTIVE")
    return list(session.scalars(query.order_by(SchoolRegisterPolicy.id.desc())).all())


def set_register_policy(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    readmission_gr_rule: str,
    basis_reference: str,
    effective_from: date | None = None,
) -> SchoolRegisterPolicy:
    """Records the school's approved GR rule for returning students. The basis (the circular,
    board rule or trust resolution it rests on) is required: the system never supplies a rule."""
    school, _ = begin(session, ctx, organization_id, school_id, DECIDE, write=True, lock_school=True)
    rule = (readmission_gr_rule or "").strip().upper()
    if rule not in POLICY_RULES:
        raise InvalidInput("readmission_gr_rule must be REUSE_PREVIOUS, ALLOCATE_NEW or CASE_BY_CASE.")
    basis = _clean(basis_reference, "basis_reference", 240, required=True)
    today = _school_today(school)
    start = _check_day(effective_from, today, "effective_from")
    active = session.scalar(
        select(SchoolRegisterPolicy).where(
            SchoolRegisterPolicy.organization_id == organization_id,
            SchoolRegisterPolicy.school_id == school_id,
            SchoolRegisterPolicy.status == "ACTIVE",
        ).with_for_update()
    )
    if active is not None:
        active.status = "RETIRED"
        active.retired_on = today
        active.row_version += 1
        session.flush()
    row = SchoolRegisterPolicy(
        organization_id=organization_id, school_id=school_id, readmission_gr_rule=rule,
        basis_reference=basis, effective_from=start, status="ACTIVE", decided_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "school_register_policy.set", row,
        changes={"readmission_gr_rule": rule, "basis_reference": "set",
                 "replaced_policy_id": active.id if active is not None else "none"},
        school_id=school_id,
    )
    return row


def record_readmission_decision(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    previous_entry_id: int,
    decision: str,
    reason: str,
    basis_reference: str,
) -> RegisterReadmissionDecision:
    school, _ = begin(session, ctx, organization_id, school_id, DECIDE, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    previous = _entry(session, organization_id, school_id, student.id, previous_entry_id, for_update=True)
    chosen = (decision or "").strip().upper()
    if chosen not in DECISIONS:
        raise InvalidInput("decision must be REUSE_PREVIOUS or ALLOCATE_NEW.")
    clean_reason = _clean(reason, "reason", 500, required=True)
    basis = _clean(basis_reference, "basis_reference", 240, required=True)
    record = session.get(StudentSchoolRecord, previous.student_school_record_id)
    if record is None or record.status == "ACTIVE":
        raise CodedConflict("The earlier register entry is still current; there is no readmission to decide.", reason="REGISTER_NOT_READMISSION")
    if previous.gr_identifier_id is None:
        raise CodedConflict("The earlier entry holds no GR number, so nothing needs deciding.", reason="REGISTER_NO_DECISION_NEEDED")
    policy = _active_policy(session, organization_id, school_id, _school_today(school))
    if policy is not None and policy.readmission_gr_rule != "CASE_BY_CASE":
        raise CodedConflict(
            "The school's approved rule already settles this; a case decision cannot override it.",
            reason="REGISTER_POLICY_APPLIES",
        )
    later = session.scalar(
        select(GeneralRegisterEntry.id).where(
            GeneralRegisterEntry.organization_id == organization_id,
            GeneralRegisterEntry.previous_entry_id == previous.id,
        )
    )
    if later is not None:
        raise CodedConflict("The readmission has already been registered.", reason="REGISTER_DECISION_CONSUMED")
    active = session.scalar(
        select(RegisterReadmissionDecision).where(
            RegisterReadmissionDecision.organization_id == organization_id,
            RegisterReadmissionDecision.previous_entry_id == previous.id,
            RegisterReadmissionDecision.status == "ACTIVE",
        ).with_for_update()
    )
    if active is not None:
        active.status = "SUPERSEDED"
        active.row_version += 1
        session.flush()
    row = RegisterReadmissionDecision(
        organization_id=organization_id, school_id=school_id, student_id=student.id,
        previous_entry_id=previous.id, decision=chosen, reason=clean_reason, basis_reference=basis,
        status="ACTIVE", decided_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "register_readmission_decision.recorded", row,
        changes={"decision": chosen, "reason": "set", "basis_reference": "set",
                 "superseded_decision_id": active.id if active is not None else "none"},
        school_id=school_id,
    )
    return row


def list_readmission_decisions(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[RegisterReadmissionDecision]:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    return list(
        session.scalars(
            select(RegisterReadmissionDecision).where(
                RegisterReadmissionDecision.organization_id == organization_id,
                RegisterReadmissionDecision.school_id == school_id,
                RegisterReadmissionDecision.student_id == student.id,
            ).order_by(RegisterReadmissionDecision.id)
        ).all()
    )
