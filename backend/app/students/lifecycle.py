"""Student lifecycle operations: withdrawal (STU-011), transfer within a trust (STU-009), readmission
(STU-013) and the lifecycle history (FR-16).

All of them reuse the Student Foundation services (record lifecycle, enrollment closing and planning, the
General Register gate, the numbering engine); none keeps a second copy of identity, numbers or enrollments.
Ending a student's time at a school always goes through ``depart`` so a withdrawal and a transfer can never
leave contradictory enrollment, register or record states.

Policy boundaries (documented, not invented): there is no fee-clearance check (a future module must provide
it), no mandatory school policy that blocks a withdrawal, no admission-number reuse rule, and a returning GR
number is decided only by the existing STU-019 gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.entitlements.catalogue import STUDENT_MANAGEMENT
from app.entitlements.service import require_module_entitlement
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.organizations.models import ACTIVE, School
from app.students import enrollment as enr_svc
from app.students import register as register_svc
from app.students._scope import begin, live_identity, visible_student
from app.students.enrollment_models import StudentEnrollment
from app.students.lifecycle_models import (
    LIVE_TRANSFER,
    StudentCertificate,
    StudentPromotionBatch,
    StudentPromotionItem,
    StudentReadmission,
    StudentTransfer,
    StudentWithdrawal,
)
from app.students.models import Student, StudentSchoolRecord
from app.students.service import _clean, _school_today, _utcnow, open_record

WITHDRAW = "student_withdrawal.manage"
T_VIEW = "student_transfer.view"
T_REQUEST = "student_transfer.request"
T_DECIDE = "student_transfer.decide"
T_COMPLETE = "student_transfer.complete"
READMIT = "student_readmission.manage"
HISTORY = "student_lifecycle.view"

ADMISSION_DECISIONS = ("ALLOCATE_NEW", "DEFER")


# --- shared: ending a student's time at a school --------------------------------------------------------------


def depart(
    session: Session,
    ctx: AuthContext,
    school: School,
    record: StudentSchoolRecord,
    day: date,
    *,
    reason: str,
    exit_kind: str,
    reference: str | None,
) -> tuple[int | None, int]:
    """End the live record on ``day``: close the active enrollment, cancel planned ones, record the register exit.

    The caller has locked the student and the record. Returns (ended enrollment id, cancelled planned count).
    Nothing is deleted: enrollments, placements, subjects, register entry and record all stay as history.
    """
    org = record.organization_id
    if day > _school_today(school):
        raise InvalidInput("The leaving date cannot be in the future.")
    if day < record.started_on:
        raise InvalidInput("The leaving date cannot precede the student's record at this school.")
    rows = session.scalars(
        select(StudentEnrollment)
        .where(
            StudentEnrollment.organization_id == org,
            StudentEnrollment.student_school_record_id == record.id,
            StudentEnrollment.status.in_(("ACTIVE", "PLANNED")),
        )
        .order_by(StudentEnrollment.id)
        .with_for_update()
    ).all()
    ended_id: int | None = None
    cancelled = 0
    for row in rows:
        if row.status != "ACTIVE":
            continue
        year = enr_svc._year(session, org, school.id, row.academic_year_id)
        current = enr_svc._current_placement(session, org, row.id, for_update=True)
        low = row.started_on if current is None else max(row.started_on, current.effective_from)
        if day < low:
            raise InvalidInput("The leaving date cannot precede the student's enrollment or its current placement.")
        if day > year.ends_on:
            raise InvalidInput("The leaving date falls after the academic year; end the enrollment first.")
        enr_svc.close_active(session, ctx, row, current, day, reason, school_id=school.id)
        ended_id = row.id
    for row in rows:
        if row.status == "PLANNED":
            enr_svc.cancel_planned(session, ctx, row, "The student left the school.", school_id=school.id)
            cancelled += 1
    entry = register_svc._entry_for_record(session, org, record.id, for_update=True)
    if entry is not None and entry.status == "ACTIVE":
        if day < entry.registered_on:
            raise InvalidInput("The leaving date cannot precede the General Register registration date.")
        entry.status = exit_kind
        entry.exit_on = day
        entry.exit_reference = _clean(reference, "reference", 80)
        session.flush()
        tenant_event(
            session, ctx, "general_register_entry.exit_recorded", entry,
            changes={"status": exit_kind, "exit_on": "set", "exit_reference": "set" if entry.exit_reference else "unset"},
            school_id=school.id,
        )
    record.status = "ENDED"
    record.ended_on = day
    session.flush()
    tenant_event(
        session, ctx, "student_school_record.ended", record,
        changes={"student_id": record.student_id, "via": exit_kind}, school_id=school.id,
    )
    return ended_id, cancelled


def _student_locked(session: Session, organization_id: int, student_id: int) -> Student:
    student = session.scalar(
        select(Student).where(Student.organization_id == organization_id, Student.id == student_id).with_for_update()
    )
    if student is None:
        raise NotFound("Student not found.")
    return student


def _live_record(session: Session, organization_id: int, school_id: int, student_id: int) -> StudentSchoolRecord | None:
    return session.scalar(
        select(StudentSchoolRecord)
        .where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student_id,
            StudentSchoolRecord.status == "ACTIVE",
        )
        .with_for_update()
    )


def _latest_record(session: Session, organization_id: int, school_id: int, student_id: int) -> StudentSchoolRecord | None:
    return session.scalar(
        select(StudentSchoolRecord)
        .where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student_id,
        )
        .order_by(StudentSchoolRecord.id.desc())
        .limit(1)
    )


def _live_transfer(session: Session, organization_id: int, student_id: int) -> StudentTransfer | None:
    return session.scalar(
        select(StudentTransfer).where(
            StudentTransfer.organization_id == organization_id,
            StudentTransfer.student_id == student_id,
            StudentTransfer.status.in_(LIVE_TRANSFER),
        )
    )


def _flush_conflict(session: Session, message: str, reason: str) -> None:
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as error:
        raise CodedConflict(message, reason=reason) from error


# --- STU-011: withdrawal ---------------------------------------------------------------------------------------


def withdraw_student(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    leaving_on: date | None,
    reason: str,
    institutional_reference: str | None,
    remarks: str | None,
) -> StudentWithdrawal:
    school, _ = begin(session, ctx, organization_id, school_id, WITHDRAW, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    why = _clean(reason, "reason", 240, required=True)
    reference = _clean(institutional_reference, "institutional_reference", 80)
    notes = _clean(remarks, "remarks", 240)
    record = _live_record(session, organization_id, school_id, student.id)
    if record is None:
        latest = _latest_record(session, organization_id, school_id, student.id)
        if latest is not None and session.scalar(
            select(StudentWithdrawal.id).where(
                StudentWithdrawal.organization_id == organization_id, StudentWithdrawal.record_id == latest.id
            )
        ) is not None:
            raise CodedConflict("The student has already been withdrawn from this school.", reason="ALREADY_WITHDRAWN")
        raise CodedConflict("The student has no live record at this school.", reason="RECORD_NOT_ACTIVE")
    pending = _live_transfer(session, organization_id, student.id)
    if pending is not None:
        raise CodedConflict(
            "A transfer of this student is in progress; cancel it before withdrawing the student.",
            reason="TRANSFER_IN_PROGRESS",
        )
    day = leaving_on or _school_today(school)
    ended_id, cancelled = depart(
        session, ctx, school, record, day, reason=why, exit_kind="WITHDRAWN", reference=reference
    )
    row = StudentWithdrawal(
        organization_id=organization_id, school_id=school_id, student_id=student.id, record_id=record.id,
        leaving_on=day, reason=why, institutional_reference=reference, remarks=notes,
        ended_enrollment_id=ended_id, cancelled_planned_count=cancelled, withdrawn_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_conflict(session, "The student has already been withdrawn from this school.", "ALREADY_WITHDRAWN")
    tenant_event(
        session, ctx, "student_withdrawal.recorded", row,
        changes={"student_id": student.id, "record_id": record.id, "leaving_on": day.isoformat(),
                 "reason": "set", "institutional_reference": "set" if reference else "unset",
                 "ended_enrollment_id": ended_id, "cancelled_planned": cancelled},
        school_id=school_id,
    )
    return row


def list_withdrawals(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[StudentWithdrawal]:
    begin(session, ctx, organization_id, school_id, HISTORY, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    return list(
        session.scalars(
            select(StudentWithdrawal)
            .where(
                StudentWithdrawal.organization_id == organization_id,
                StudentWithdrawal.school_id == school_id,
                StudentWithdrawal.student_id == student.id,
            )
            .order_by(StudentWithdrawal.id)
        ).all()
    )


# --- STU-009: transfer within a trust -------------------------------------------------------------------------


@dataclass
class TransferPlacement:
    """The destination academic placement requested when a transfer completes (optional)."""

    academic_year_id: int
    class_id: int
    stream_id: int | None = None
    section_id: int | None = None
    campus_id: int | None = None
    lifecycle: str = "ACTIVE"
    reserve_capacity: bool = False
    started_on: date | None = None


@dataclass
class TransferView:
    transfer: StudentTransfer
    student_name: str


def _transfer_view(session: Session, row: StudentTransfer) -> TransferView:
    return TransferView(row, live_identity(session, row.organization_id, row.student_id).full_name)


def _transfer_row(
    session: Session, organization_id: int, transfer_id: int, *, for_update: bool = False
) -> StudentTransfer:
    query = select(StudentTransfer).where(
        StudentTransfer.organization_id == organization_id, StudentTransfer.id == transfer_id
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Transfer not found.")
    return row


def _own_transfer(row: StudentTransfer, school_id: int, *, side: str | None) -> None:
    """One refusal for a transfer that does not exist and for one the school is not a party to (or the wrong party)."""
    source, destination = row.source_school_id == school_id, row.destination_school_id == school_id
    allowed = {"source": source, "destination": destination, None: source or destination}[side]
    if not allowed:
        raise NotFound("Transfer not found.")


def request_transfer(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    destination_school_id: int,
    effective_on: date,
    reason: str,
) -> TransferView:
    school, _ = begin(session, ctx, organization_id, school_id, T_REQUEST, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    why = _clean(reason, "reason", 240, required=True)
    if destination_school_id == school_id:
        raise InvalidInput("The destination must be a different school.")
    destination = session.scalar(
        select(School).where(School.organization_id == organization_id, School.id == destination_school_id)
    )
    if destination is None:  # also a school of another trust: one answer for both
        raise NotFound("Destination school not found.")
    if destination.status != ACTIVE:
        raise CodedConflict("The destination school is not active.", reason="DESTINATION_NOT_ACTIVE")
    require_module_entitlement(
        session, organization_id, STUDENT_MANAGEMENT, school_id=destination_school_id, write=True
    )
    if student.status != "ACTIVE":
        raise CodedConflict("An inactive student cannot be transferred.", reason="STUDENT_NOT_ACTIVE")
    record = _live_record(session, organization_id, school_id, student.id)
    if record is None:
        raise CodedConflict("The student has no live record at this school.", reason="RECORD_NOT_ACTIVE")
    if effective_on < record.started_on:
        raise InvalidInput("The effective date cannot precede the student's record at this school.")
    if _live_transfer(session, organization_id, student.id) is not None:
        raise CodedConflict("A transfer of this student is already in progress.", reason="TRANSFER_IN_PROGRESS")
    if _live_record(session, organization_id, destination_school_id, student.id) is not None:
        raise CodedConflict(
            "The student already has a live record at the destination school.", reason="DESTINATION_RECORD_EXISTS"
        )
    row = StudentTransfer(
        organization_id=organization_id, student_id=student.id, source_school_id=school_id,
        destination_school_id=destination_school_id, source_record_id=record.id, status="REQUESTED",
        reason=why, effective_on=effective_on, requested_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_conflict(session, "A transfer of this student is already in progress.", "TRANSFER_IN_PROGRESS")
    tenant_event(
        session, ctx, "student_transfer.requested", row,
        changes={"student_id": student.id, "source_school_id": school_id,
                 "destination_school_id": destination_school_id, "effective_on": effective_on.isoformat(),
                 "reason": "set"},
        school_id=school_id,
    )
    return _transfer_view(session, row)


def decide_transfer(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    transfer_id: int,
    *,
    accept: bool,
    reason: str,
    expected_row_version: int,
) -> TransferView:
    """The destination school accepts or rejects. Acceptance changes nothing about the student yet."""
    begin(session, ctx, organization_id, school_id, T_DECIDE, write=True)
    row = _transfer_row(session, organization_id, transfer_id, for_update=True)
    _own_transfer(row, school_id, side="destination")
    require_module_entitlement(
        session, organization_id, STUDENT_MANAGEMENT, school_id=row.source_school_id, write=True
    )
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    why = _clean(reason, "reason", 240, required=True)
    if row.status != "REQUESTED":
        raise CodedConflict("The transfer has already been decided or closed.", reason="TRANSFER_NOT_PENDING")
    if row.requested_by_user_id is not None and row.requested_by_user_id == ctx.actor_user_id:
        raise CodedConflict(
            "The destination decision must be made by someone other than the person who requested the transfer.",
            reason="SEPARATION_OF_DUTIES",
        )
    row.status = "ACCEPTED" if accept else "REJECTED"
    row.decision_reason = why
    row.decided_by_user_id = ctx.actor_user_id
    row.decided_at = _utcnow()
    session.flush()
    tenant_event(
        session, ctx, "student_transfer.accepted" if accept else "student_transfer.rejected", row,
        changes={"student_id": row.student_id, "source_school_id": row.source_school_id,
                 "destination_school_id": row.destination_school_id, "reason": "set"},
        school_id=school_id,
    )
    return _transfer_view(session, row)


def cancel_transfer(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    transfer_id: int,
    *,
    reason: str,
    expected_row_version: int,
) -> TransferView:
    """The source school withdraws its request while it is still open (REQUESTED or ACCEPTED)."""
    begin(session, ctx, organization_id, school_id, T_REQUEST, write=True)
    row = _transfer_row(session, organization_id, transfer_id, for_update=True)
    _own_transfer(row, school_id, side="source")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    why = _clean(reason, "reason", 240, required=True)
    if row.status not in LIVE_TRANSFER:
        raise CodedConflict("The transfer is no longer open.", reason="TRANSFER_NOT_OPEN")
    row.status = "CANCELLED"
    row.cancel_reason = why
    session.flush()
    tenant_event(
        session, ctx, "student_transfer.cancelled", row,
        changes={"student_id": row.student_id, "reason": "set"}, school_id=school_id,
    )
    return _transfer_view(session, row)


def complete_transfer(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    transfer_id: int,
    *,
    expected_row_version: int,
    placement: TransferPlacement | None,
) -> TransferView:
    """The destination completes an accepted transfer in one transaction: the source record, enrollments and
    register entry are closed, the destination record is opened, and (when asked) the destination enrollment is
    created under the usual eligibility and capacity rules. Any refusal rolls the whole step back."""
    destination, access = begin(session, ctx, organization_id, school_id, T_COMPLETE, write=True)
    probe = _transfer_row(session, organization_id, transfer_id)
    _own_transfer(probe, school_id, side="destination")
    student = _student_locked(session, organization_id, probe.student_id)
    row = _transfer_row(session, organization_id, transfer_id, for_update=True)
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACCEPTED":
        raise CodedConflict("Only an accepted transfer can be completed.", reason="TRANSFER_NOT_ACCEPTED")
    if student.status != "ACTIVE":
        raise CodedConflict("An inactive student cannot be transferred.", reason="STUDENT_NOT_ACTIVE")
    if placement is not None:
        access.require(enr_svc.MANAGE, school_id)
        access.require(enr_svc.PLACE, school_id)
    source = session.scalar(
        select(School).where(School.organization_id == organization_id, School.id == row.source_school_id)
    )
    require_module_entitlement(
        session, organization_id, STUDENT_MANAGEMENT, school_id=row.source_school_id, write=True
    )
    record = _live_record(session, organization_id, row.source_school_id, student.id)
    if source is None or record is None or record.id != row.source_record_id:
        raise CodedConflict("The student no longer has the source record the transfer was requested for.",
                            reason="SOURCE_RECORD_CHANGED")
    if _live_record(session, organization_id, school_id, student.id) is not None:
        raise CodedConflict("The student already has a live record at this school.", reason="DESTINATION_RECORD_EXISTS")
    if row.effective_on > _school_today(source):
        raise CodedConflict("The transfer is not effective yet.", reason="TRANSFER_NOT_EFFECTIVE")
    day = row.effective_on
    depart(session, ctx, source, record, day, reason=row.reason, exit_kind="TRANSFERRED",
           reference=f"TRANSFER-{row.id}")
    new_record = open_record(session, ctx, destination, student, origin="TRANSFER", started_on=day)
    enrollment_id = None
    if placement is not None:
        view = enr_svc.create_enrollment(
            session, ctx, organization_id, school_id, student.id,
            academic_year_id=placement.academic_year_id, started_on=placement.started_on,
            enrollment_reference=None, remarks="Created by transfer",
            placement=enr_svc.PlacementInput(
                class_id=placement.class_id, stream_id=placement.stream_id, section_id=placement.section_id,
                campus_id=placement.campus_id, reserve_capacity=placement.reserve_capacity,
            ),
            lifecycle=placement.lifecycle,
        )
        enrollment_id = view.enrollment.id
    row.status = "COMPLETED"
    row.destination_record_id = new_record.id
    row.destination_enrollment_id = enrollment_id
    row.completed_by_user_id = ctx.actor_user_id
    row.completed_at = _utcnow()
    session.flush()
    tenant_event(
        session, ctx, "student_transfer.completed", row,
        changes={"student_id": student.id, "source_school_id": row.source_school_id,
                 "destination_school_id": school_id, "source_record_id": record.id,
                 "destination_record_id": new_record.id, "destination_enrollment_id": enrollment_id,
                 "effective_on": day.isoformat()},
        school_id=school_id,
    )
    return _transfer_view(session, row)


def get_transfer(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, transfer_id: int
) -> TransferView:
    begin(session, ctx, organization_id, school_id, T_VIEW)
    row = _transfer_row(session, organization_id, transfer_id)
    _own_transfer(row, school_id, side=None)
    return _transfer_view(session, row)


def list_transfers(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    direction: str,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[int, list[TransferView]]:
    from sqlalchemy import func

    begin(session, ctx, organization_id, school_id, T_VIEW)
    side = {
        "outgoing": StudentTransfer.source_school_id == school_id,
        "incoming": StudentTransfer.destination_school_id == school_id,
        "all": or_(StudentTransfer.source_school_id == school_id, StudentTransfer.destination_school_id == school_id),
    }.get(direction)
    if side is None:
        raise InvalidInput("direction must be outgoing, incoming or all.")
    conditions = [StudentTransfer.organization_id == organization_id, side]
    if status is not None:
        conditions.append(StudentTransfer.status == status.strip().upper())
    total = session.scalar(select(func.count()).select_from(StudentTransfer).where(*conditions)) or 0
    rows = session.scalars(
        select(StudentTransfer).where(*conditions).order_by(StudentTransfer.id.desc()).limit(limit).offset(offset)
    ).all()
    return total, [_transfer_view(session, r) for r in rows]


# --- STU-013: readmission --------------------------------------------------------------------------------------


@dataclass
class ReadmissionPlacement:
    academic_year_id: int
    class_id: int
    stream_id: int | None = None
    section_id: int | None = None
    campus_id: int | None = None
    reserve_capacity: bool = False


@dataclass
class ReadmissionResult:
    readmission: StudentReadmission
    record: StudentSchoolRecord
    enrollment_id: int | None
    admission_number: str | None
    unresolved: list[str] = field(default_factory=list)


def readmit(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    reason: str,
    admission_number_decision: str | None,
    started_on: date | None,
    placement: ReadmissionPlacement | None,
) -> ReadmissionResult:
    """Take a student who left this school back, as a new record of the same student.

    Two decisions are explicit: what to do about the admission number (new allocation, or deferred), and the
    returning GR number, which stays with the STU-019 gate and must already be settled. Neither is made silently.
    """
    from app.students import eligibility

    school, access = begin(session, ctx, organization_id, school_id, READMIT, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    why = _clean(reason, "reason", 240, required=True)
    decision = (admission_number_decision or "").strip().upper()
    if not decision:
        raise CodedConflict(
            "Decide what happens to the admission number: ALLOCATE_NEW or DEFER (reuse of a previous number needs "
            "a school policy that is not defined).",
            reason="ADMISSION_NUMBER_DECISION_REQUIRED",
        )
    if decision == "REUSE_PREVIOUS":
        raise CodedConflict(
            "Reusing a previous admission number needs an approved school policy that is not defined.",
            reason="ADMISSION_REUSE_NOT_SUPPORTED",
        )
    if decision not in ADMISSION_DECISIONS:
        raise InvalidInput("admission_number_decision must be ALLOCATE_NEW or DEFER.")
    if student.status != "ACTIVE":
        raise CodedConflict("An inactive student cannot be readmitted.", reason="STUDENT_NOT_ACTIVE")
    if _live_record(session, organization_id, school_id, student.id) is not None:
        raise CodedConflict("The student already has a live record at this school.", reason="RECORD_LIVE_EXISTS")
    pending = _live_transfer(session, organization_id, student.id)
    if pending is not None and school_id in (pending.source_school_id, pending.destination_school_id):
        raise CodedConflict("A transfer of this student involving this school is in progress.",
                            reason="TRANSFER_IN_PROGRESS")
    previous = _latest_record(session, organization_id, school_id, student.id)
    if previous is None or previous.status != "ENDED":
        raise NotFound("Student not found.")
    today = _school_today(school)
    day = started_on or today
    if day > today or (previous.ended_on is not None and day < previous.ended_on):
        raise InvalidInput("started_on must fall between the end of the earlier record and today.")
    previous_entry = register_svc._entry_for_record(session, organization_id, previous.id)
    state = register_svc._gate(session, organization_id, school_id, student.id, None, day, lock=True)
    if state.state == "DECISION_REQUIRED":
        raise CodedConflict(
            "The returning student's earlier GR number needs an institutional decision first (STU-019).",
            reason="REGISTER_DECISION_REQUIRED",
        )
    previous_admission = previous_gr = None
    if previous_entry is not None:
        shown = register_svc.entry_view(session, previous_entry)
        previous_admission, previous_gr = shown.admission_number, shown.gr_number
    if placement is not None:
        access.require(enr_svc.MANAGE, school_id)
        access.require(enr_svc.PLACE, school_id)
    record = open_record(session, ctx, school, student, origin="READMISSION", started_on=day)
    admission_value = None
    if decision == "ALLOCATE_NEW":
        identifier, _ = register_svc.allocate_identifier(
            session, ctx, organization_id, school_id, student.id, "ADMISSION_NO", effective_on=day
        )
        admission_value = identifier.identifier_value
    enrollment_id = None
    if placement is not None:
        year = enr_svc._year(session, organization_id, school_id, placement.academic_year_id)
        plan_day = max(year.starts_on, record.started_on)
        verdict = eligibility.evaluate(
            session, school, student.id, year, purpose="PLAN", day=plan_day,
            placement=enr_svc.PlacementInput(
                class_id=placement.class_id, stream_id=placement.stream_id, section_id=placement.section_id,
                campus_id=placement.campus_id, reserve_capacity=placement.reserve_capacity,
            ),
        )
        eligibility.require_clear(verdict)
        view = enr_svc.create_enrollment(
            session, ctx, organization_id, school_id, student.id,
            academic_year_id=placement.academic_year_id, started_on=plan_day, enrollment_reference=None,
            remarks="Created by readmission",
            placement=enr_svc.PlacementInput(
                class_id=placement.class_id, stream_id=placement.stream_id, section_id=placement.section_id,
                campus_id=placement.campus_id, reserve_capacity=placement.reserve_capacity,
            ),
            lifecycle="PLANNED",
        )
        enrollment_id = view.enrollment.id
    row = StudentReadmission(
        organization_id=organization_id, school_id=school_id, student_id=student.id,
        previous_record_id=previous.id, new_record_id=record.id, new_enrollment_id=enrollment_id, reason=why,
        admission_number_decision=decision, previous_admission_number=previous_admission,
        previous_gr_number=previous_gr, gr_state=state.state, decided_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_conflict(session, "The student is already being readmitted.", "READMISSION_CONFLICT")
    tenant_event(
        session, ctx, "student_readmission.recorded", row,
        changes={"student_id": student.id, "previous_record_id": previous.id, "new_record_id": record.id,
                 "admission_number_decision": decision, "gr_state": state.state, "reason": "set",
                 "new_enrollment_id": enrollment_id},
        school_id=school_id,
    )
    unresolved = []
    if decision == "DEFER":
        unresolved.append("ADMISSION_NUMBER_DEFERRED")
    if state.state in ("RESOLVED_BY_POLICY", "RESOLVED_BY_DECISION"):
        unresolved.append("GR_ENTRY_NOT_ESTABLISHED")
    return ReadmissionResult(row, record, enrollment_id, admission_value, unresolved)


def list_readmissions(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[StudentReadmission]:
    begin(session, ctx, organization_id, school_id, HISTORY, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    return list(
        session.scalars(
            select(StudentReadmission)
            .where(
                StudentReadmission.organization_id == organization_id,
                StudentReadmission.school_id == school_id,
                StudentReadmission.student_id == student.id,
            )
            .order_by(StudentReadmission.id)
        ).all()
    )


# --- FR-16: lifecycle history ----------------------------------------------------------------------------------


def lifecycle_history(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[dict[str, Any]]:
    """Everything this school did or took part in for the student, oldest first. Other schools' own records are
    not read; a transfer shows only because this school is one of its parties."""
    begin(session, ctx, organization_id, school_id, HISTORY, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    events: list[dict[str, Any]] = []
    for t in session.scalars(
        select(StudentTransfer).where(
            StudentTransfer.organization_id == organization_id,
            StudentTransfer.student_id == student.id,
            or_(StudentTransfer.source_school_id == school_id, StudentTransfer.destination_school_id == school_id),
        )
    ).all():
        events.append({
            "kind": "TRANSFER", "id": t.id, "at": t.created_at, "status": t.status,
            "detail": {"source_school_id": t.source_school_id, "destination_school_id": t.destination_school_id,
                       "effective_on": t.effective_on.isoformat(), "reason": t.reason,
                       "decision_reason": t.decision_reason},
        })
    for w in session.scalars(
        select(StudentWithdrawal).where(
            StudentWithdrawal.organization_id == organization_id, StudentWithdrawal.school_id == school_id,
            StudentWithdrawal.student_id == student.id,
        )
    ).all():
        events.append({
            "kind": "WITHDRAWAL", "id": w.id, "at": w.created_at, "status": "COMPLETED",
            "detail": {"leaving_on": w.leaving_on.isoformat(), "reason": w.reason,
                       "institutional_reference": w.institutional_reference},
        })
    for c in session.scalars(
        select(StudentCertificate).where(
            StudentCertificate.organization_id == organization_id, StudentCertificate.school_id == school_id,
            StudentCertificate.student_id == student.id,
        )
    ).all():
        events.append({
            "kind": "CERTIFICATE", "id": c.id, "at": c.created_at, "status": c.status,
            "detail": {"certificate_type": c.certificate_type, "certificate_number": c.certificate_number,
                       "current_version": c.current_version_number},
        })
    for r in session.scalars(
        select(StudentReadmission).where(
            StudentReadmission.organization_id == organization_id, StudentReadmission.school_id == school_id,
            StudentReadmission.student_id == student.id,
        )
    ).all():
        events.append({
            "kind": "READMISSION", "id": r.id, "at": r.created_at, "status": "COMPLETED",
            "detail": {"previous_record_id": r.previous_record_id, "new_record_id": r.new_record_id,
                       "admission_number_decision": r.admission_number_decision, "gr_state": r.gr_state,
                       "reason": r.reason},
        })
    for item, batch in session.execute(
        select(StudentPromotionItem, StudentPromotionBatch)
        .join(
            StudentPromotionBatch,
            (StudentPromotionBatch.organization_id == StudentPromotionItem.organization_id)
            & (StudentPromotionBatch.id == StudentPromotionItem.batch_id),
        )
        .where(
            StudentPromotionItem.organization_id == organization_id,
            StudentPromotionItem.school_id == school_id,
            StudentPromotionItem.student_id == student.id,
        )
    ).all():
        events.append({
            "kind": "PROMOTION", "id": item.id, "at": item.created_at, "status": item.execution_status,
            "detail": {"batch_id": batch.id, "outcome": item.outcome, "decision": item.decision,
                       "result_enrollment_id": item.result_enrollment_id},
        })
    events.sort(key=lambda e: (e["at"], e["kind"], e["id"]))
    return events
