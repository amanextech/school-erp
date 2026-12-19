"""Bulk promotion (STU-010): preview, reviewed exceptions and idempotent execution.

A promotion never touches the student's current enrollment. It prepares a PLANNED enrollment in the next
academic year (the STU-006-R1 mechanism) from the school's own SCH-013 progression rules; the existing
activation step later makes it ACTIVE and decides eligibility and capacity again.

* ``create_batch`` is the preview: it classifies every source enrollment and stores the result.
* ``review_item`` records an authorized exception decision (who, why, which rule) for an item that needs review.
  Built-in structural failures and capacity are never reviewable: they stay BLOCKED.
* ``execute_batch`` creates the planned enrollments one student at a time inside a savepoint, so a refusal for one
  student leaves nothing half-done and the others still proceed. It can be re-run: promoted items are skipped, and
  the database refuses a second open enrollment for the same record and year.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.academics.models import AcademicProgressionRule, AcademicYear
from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, Conflict, ConcurrentUpdate, InvalidInput, NotFound
from app.students import eligibility
from app.students import enrollment as enr_svc
from app.students._scope import begin, visible_student
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.lifecycle_models import StudentPromotionBatch, StudentPromotionItem
from app.students.models import StudentSchoolRecord
from app.students.service import _clean, _school_today, _utcnow

PREVIEW = "student_promotion.preview"
REVIEW = "student_promotion.review"
EXECUTE = "student_promotion.execute"
MAX_PAGE = 500
MAX_BATCH = 5000


@dataclass
class Candidate:
    outcome: str
    codes: list[str]
    rule: AcademicProgressionRule | None = None
    target_class_id: int | None = None
    target_stream_id: int | None = None


@dataclass
class BatchView:
    batch: StudentPromotionBatch
    counts: dict[str, int]


def _year(session: Session, organization_id: int, school_id: int, year_id: int) -> AcademicYear:
    return enr_svc._year(session, organization_id, school_id, year_id)


def _batch(
    session: Session, organization_id: int, school_id: int, batch_id: int, *, for_update: bool = False
) -> StudentPromotionBatch:
    query = select(StudentPromotionBatch).where(
        StudentPromotionBatch.organization_id == organization_id,
        StudentPromotionBatch.school_id == school_id,
        StudentPromotionBatch.id == batch_id,
    )
    if for_update:
        query = query.with_for_update()
    row = session.scalar(query)
    if row is None:
        raise NotFound("Promotion batch not found.")
    return row


def _counts(session: Session, batch: StudentPromotionBatch) -> dict[str, int]:
    rows = session.execute(
        select(StudentPromotionItem.outcome, func.count())
        .where(StudentPromotionItem.organization_id == batch.organization_id, StudentPromotionItem.batch_id == batch.id)
        .group_by(StudentPromotionItem.outcome)
    ).all()
    return {outcome: int(n) for outcome, n in rows}


def _latest_placement(session: Session, org: int, enrollment_id: int) -> StudentEnrollmentPlacement | None:
    return session.scalar(
        select(StudentEnrollmentPlacement)
        .where(
            StudentEnrollmentPlacement.organization_id == org,
            StudentEnrollmentPlacement.enrollment_id == enrollment_id,
            StudentEnrollmentPlacement.status.in_(("CURRENT", "HISTORICAL")),
        )
        .order_by(StudentEnrollmentPlacement.effective_from.desc(), StudentEnrollmentPlacement.id.desc())
        .limit(1)
    )


def _rule_for(
    session: Session, enrollment: StudentEnrollment, class_id: int, stream_id: int | None, target_year: AcademicYear
) -> AcademicProgressionRule | None:
    """The school's active progression rule for the source class (a stream-specific rule wins, then the default)."""
    day = target_year.starts_on
    rules = session.scalars(
        select(AcademicProgressionRule)
        .where(
            AcademicProgressionRule.organization_id == enrollment.organization_id,
            AcademicProgressionRule.school_id == enrollment.school_id,
            AcademicProgressionRule.config_id == enrollment.config_id,
            AcademicProgressionRule.source_class_id == class_id,
            AcademicProgressionRule.status == "ACTIVE",
            AcademicProgressionRule.effective_from <= day,
            or_(AcademicProgressionRule.effective_to.is_(None), AcademicProgressionRule.effective_to > day),
            or_(AcademicProgressionRule.source_stream_id.is_(None), AcademicProgressionRule.source_stream_id == stream_id),
        )
        .order_by(AcademicProgressionRule.id)
    ).all()
    if not rules:
        return None
    rules.sort(key=lambda r: (r.source_stream_id is None, not r.is_default, r.id))
    return rules[0]


def _reserves(
    session: Session, target: AcademicYear, class_id: int, stream_id: int | None, section_id: int | None, day
) -> bool:
    """A seat is reserved only where an approved capacity plan applies (reservation is opt-in, STU-025)."""
    from app.students import capacity as seats

    return bool(seats.seat_lines(
        session, target, class_id=class_id, stream_id=stream_id, section_id=section_id, campus_id=None, day=day
    ))


def classify(
    session: Session,
    school,
    enrollment: StudentEnrollment,
    source_year: AcademicYear,
    target_year: AcademicYear,
    *,
    target_section_id: int | None = None,
) -> Candidate:
    """The previewed outcome of promoting one source enrollment. Stable machine-readable codes only."""
    org = enrollment.organization_id
    record = session.get(StudentSchoolRecord, enrollment.student_school_record_id)
    open_target = session.scalar(
        select(StudentEnrollment).where(
            StudentEnrollment.organization_id == org,
            StudentEnrollment.student_school_record_id == enrollment.student_school_record_id,
            StudentEnrollment.academic_year_id == target_year.id,
            StudentEnrollment.status.in_(("PLANNED", "ACTIVE")),
        )
    )
    if open_target is not None:
        done = session.scalar(
            select(StudentPromotionItem.id).where(
                StudentPromotionItem.organization_id == org,
                StudentPromotionItem.enrollment_id == enrollment.id,
                StudentPromotionItem.result_enrollment_id == open_target.id,
            ).limit(1)
        )
        if done is not None:
            return Candidate("ALREADY_PROCESSED", ["PROMOTED_BY_BATCH"])
        return Candidate("ALREADY_PLANNED", ["TARGET_YEAR_ENROLLMENT_EXISTS"])
    if record is None or record.status != "ACTIVE":
        return Candidate("BLOCKED", ["RECORD_NOT_ACTIVE"])
    placement = _latest_placement(session, org, enrollment.id)
    if placement is None:
        return Candidate("BLOCKED", ["NO_SOURCE_PLACEMENT"])
    rule = _rule_for(session, enrollment, placement.class_id, placement.stream_id, target_year)
    if rule is None:
        return Candidate("BLOCKED", ["NO_PROGRESSION_RULE"])
    if rule.outcome_type == "GRADUATE":
        return Candidate("BLOCKED", ["GRADUATING_CLASS_NO_TARGET"], rule)
    target_class, target_stream = rule.target_class_id, rule.target_stream_id
    day = max(target_year.starts_on, record.started_on)
    candidate = enr_svc.PlacementInput(
        class_id=target_class, stream_id=target_stream, section_id=target_section_id,
        reserve_capacity=_reserves(session, target_year, target_class, target_stream, target_section_id, day),
    )
    verdict = eligibility.evaluate(
        session, school, enrollment.student_id, target_year, purpose="PLAN", day=day, placement=candidate
    )
    hard = sorted({
        c.reason_code or c.code for c in verdict.checks
        if c.outcome == "FAILED" and not (c.source == "SCHOOL_RULE" and c.waivable)
    })
    if hard:
        # Capacity and structural failures can never be waived by a reviewer.
        return Candidate("BLOCKED", hard, rule, target_class, target_stream)
    reasons: list[str] = []
    waivable = sorted({c.rule_ref or c.reason_code or c.code for c in verdict.checks if c.outcome == "FAILED"})
    if waivable:
        reasons.extend(waivable)
    if rule.outcome_type == "ALTERNATIVE_PATHWAY":
        reasons.append("ALTERNATIVE_PATHWAY")
    if rule.requires_approval:
        reasons.append("RULE_REQUIRES_APPROVAL")
    if reasons:
        return Candidate("REQUIRES_REVIEW", reasons, rule, target_class, target_stream)
    return Candidate("ELIGIBLE", [], rule, target_class, target_stream)


def create_batch(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    source_year_id: int,
    target_year_id: int,
    class_id: int | None,
    section_id: int | None,
    reference: str | None,
) -> BatchView:
    """The preview: classify every promotable enrollment of the source year and keep the result as a DRAFT batch."""
    school, _ = begin(session, ctx, organization_id, school_id, PREVIEW, write=True)
    if source_year_id == target_year_id:
        raise InvalidInput("The target academic year must differ from the source year.")
    source = _year(session, organization_id, school_id, source_year_id)
    target = _year(session, organization_id, school_id, target_year_id)
    if target.status not in enr_svc.OPEN_YEAR_STATUSES:
        raise CodedConflict("The target academic year is closed.", reason="YEAR_NOT_OPEN")
    if target.academic_config_id is None:
        raise CodedConflict("The target academic year has no academic configuration yet.", reason="YEAR_NOT_CONFIGURED")
    if target.starts_on <= source.starts_on:
        raise InvalidInput("The target academic year must come after the source year.")
    ref = _clean(reference, "reference", 80)
    batch = StudentPromotionBatch(
        organization_id=organization_id, school_id=school_id, source_year_id=source.id, target_year_id=target.id,
        scope_class_id=class_id, scope_section_id=section_id, batch_reference=ref, status="DRAFT",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(batch)
    session.flush()
    query = (
        select(StudentEnrollment)
        .where(
            StudentEnrollment.organization_id == organization_id,
            StudentEnrollment.school_id == school_id,
            StudentEnrollment.academic_year_id == source.id,
            StudentEnrollment.status.in_(("ACTIVE", "ENDED")),
        )
        .order_by(StudentEnrollment.id)
    )
    items = 0
    for enrollment in session.scalars(query).all():
        placement = _latest_placement(session, organization_id, enrollment.id)
        if class_id is not None and (placement is None or placement.class_id != class_id):
            continue
        if section_id is not None and (placement is None or placement.section_id != section_id):
            continue
        record = session.get(StudentSchoolRecord, enrollment.student_school_record_id)
        if enrollment.status == "ENDED" and (record is None or record.status != "ACTIVE"):
            continue  # a student who left is not promoted
        if items >= MAX_BATCH:
            raise CodedConflict(f"A batch holds at most {MAX_BATCH} students; narrow it by class or section.",
                                reason="BATCH_TOO_LARGE")
        result = classify(session, school, enrollment, source, target)
        executable = result.outcome in ("ELIGIBLE", "REQUIRES_REVIEW")
        session.add(StudentPromotionItem(
            organization_id=organization_id, school_id=school_id, batch_id=batch.id,
            student_id=enrollment.student_id, enrollment_id=enrollment.id, config_id=enrollment.config_id,
            source_class_id=placement.class_id if placement else None, target_class_id=result.target_class_id,
            target_stream_id=result.target_stream_id, rule_id=result.rule.id if result.rule else None,
            outcome=result.outcome, reason_codes=",".join(result.codes) or None,
            execution_status="PENDING" if executable else "SKIPPED",
            execution_code=None if executable else result.outcome,
        ))
        items += 1
    batch.total_items = items
    session.flush()
    counts = _counts(session, batch)
    tenant_event(
        session, ctx, "student_promotion_batch.previewed", batch,
        changes={"source_year_id": source.id, "target_year_id": target.id, "total_items": items,
                 "outcomes": counts, "scope_class_id": class_id, "scope_section_id": section_id},
        school_id=school_id,
    )
    return BatchView(batch, counts)


def get_batch(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, batch_id: int
) -> BatchView:
    begin(session, ctx, organization_id, school_id, PREVIEW)
    batch = _batch(session, organization_id, school_id, batch_id)
    return BatchView(batch, _counts(session, batch))


def list_batches(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, limit: int, offset: int
) -> tuple[int, list[BatchView]]:
    begin(session, ctx, organization_id, school_id, PREVIEW)
    conditions = [StudentPromotionBatch.organization_id == organization_id, StudentPromotionBatch.school_id == school_id]
    total = session.scalar(select(func.count()).select_from(StudentPromotionBatch).where(*conditions)) or 0
    rows = session.scalars(
        select(StudentPromotionBatch).where(*conditions).order_by(StudentPromotionBatch.id.desc())
        .limit(limit).offset(offset)
    ).all()
    return total, [BatchView(b, _counts(session, b)) for b in rows]


def list_items(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    batch_id: int,
    *,
    outcome: str | None,
    limit: int,
    offset: int,
) -> tuple[int, list[StudentPromotionItem]]:
    begin(session, ctx, organization_id, school_id, PREVIEW)
    batch = _batch(session, organization_id, school_id, batch_id)
    conditions = [StudentPromotionItem.organization_id == organization_id, StudentPromotionItem.batch_id == batch.id]
    if outcome is not None:
        conditions.append(StudentPromotionItem.outcome == outcome.strip().upper())
    total = session.scalar(select(func.count()).select_from(StudentPromotionItem).where(*conditions)) or 0
    rows = session.scalars(
        select(StudentPromotionItem).where(*conditions).order_by(StudentPromotionItem.id)
        .limit(min(limit, MAX_PAGE)).offset(offset)
    ).all()
    return total, list(rows)


def review_item(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    batch_id: int,
    item_id: int,
    *,
    decision: str,
    reason: str,
    expected_row_version: int,
    target_section_id: int | None,
) -> StudentPromotionItem:
    """Record the exception decision for one item that needs review (APPROVED or REJECTED), with who and why."""
    school, _ = begin(session, ctx, organization_id, school_id, REVIEW, write=True)
    batch = _batch(session, organization_id, school_id, batch_id, for_update=True)
    item = session.scalar(
        select(StudentPromotionItem).where(
            StudentPromotionItem.organization_id == organization_id,
            StudentPromotionItem.batch_id == batch.id,
            StudentPromotionItem.id == item_id,
        ).with_for_update()
    )
    if item is None:
        raise NotFound("Promotion item not found.")
    if item.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    chosen = (decision or "").strip().upper()
    if chosen not in ("APPROVED", "REJECTED"):
        raise InvalidInput("decision must be APPROVED or REJECTED.")
    why = _clean(reason, "reason", 240, required=True)
    if batch.status == "CANCELLED":
        raise CodedConflict("The batch was cancelled.", reason="BATCH_NOT_OPEN")
    if item.outcome != "REQUIRES_REVIEW":
        raise CodedConflict("Only an item that needs review can be decided.", reason="ITEM_NOT_REVIEWABLE")
    if item.execution_status == "PROMOTED":
        raise CodedConflict("The student has already been promoted.", reason="ITEM_ALREADY_PROMOTED")
    if target_section_id is not None:
        target_year = _year(session, organization_id, school_id, batch.target_year_id)
        try:
            enr_svc._validate_structure(
                session, organization_id, school_id, target_year.academic_config_id,
                enr_svc.PlacementInput(item.target_class_id, item.target_stream_id, target_section_id),
                target_year.starts_on,
            )
        except InvalidInput as error:
            raise CodedConflict(str(error), reason="TARGET_NOT_AVAILABLE") from error
        item.target_section_id = target_section_id
    item.decision = chosen
    item.decision_rule = (item.reason_codes or "REVIEW")[:60]
    item.decision_reason = why
    item.decided_by_user_id = ctx.actor_user_id
    item.decided_at = _utcnow()
    if chosen == "REJECTED":
        item.execution_status = "SKIPPED"
        item.execution_code = "REJECTED"
    else:
        item.execution_status = "PENDING"
        item.execution_code = None
    session.flush()
    tenant_event(
        session, ctx, "student_promotion_item.reviewed", item,
        changes={"batch_id": batch.id, "student_id": item.student_id, "enrollment_id": item.enrollment_id,
                 "decision": chosen, "rule": item.decision_rule, "reason": "set"},
        school_id=school_id,
    )
    return item


def cancel_batch(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, batch_id: int, *, expected_row_version: int
) -> BatchView:
    begin(session, ctx, organization_id, school_id, PREVIEW, write=True)
    batch = _batch(session, organization_id, school_id, batch_id, for_update=True)
    if batch.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    promoted = session.scalar(
        select(func.count()).select_from(StudentPromotionItem).where(
            StudentPromotionItem.organization_id == organization_id,
            StudentPromotionItem.batch_id == batch.id,
            StudentPromotionItem.execution_status == "PROMOTED",
        )
    )
    if batch.status != "DRAFT" or promoted:
        raise CodedConflict("Only a batch with nothing promoted can be cancelled; promoted enrollments are history.",
                            reason="BATCH_NOT_CANCELLABLE")
    batch.status = "CANCELLED"
    session.flush()
    tenant_event(session, ctx, "student_promotion_batch.cancelled", batch,
                 changes={"total_items": batch.total_items}, school_id=school_id)
    return BatchView(batch, _counts(session, batch))


def execute_batch(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, batch_id: int
) -> BatchView:
    """Create the planned enrollments for every executable item. Safe to repeat: promoted items are never redone."""
    school, access = begin(session, ctx, organization_id, school_id, EXECUTE, write=True)
    access.require(enr_svc.MANAGE, school_id)
    access.require(enr_svc.PLACE, school_id)
    batch = _batch(session, organization_id, school_id, batch_id, for_update=True)
    if batch.status == "CANCELLED":
        raise CodedConflict("The batch was cancelled.", reason="BATCH_CANCELLED")
    source = _year(session, organization_id, school_id, batch.source_year_id)
    target = _year(session, organization_id, school_id, batch.target_year_id)
    items = session.scalars(
        select(StudentPromotionItem).where(
            StudentPromotionItem.organization_id == organization_id,
            StudentPromotionItem.batch_id == batch.id,
            StudentPromotionItem.execution_status.in_(("PENDING", "FAILED")),
        ).order_by(StudentPromotionItem.id).with_for_update()
    ).all()
    done = failed = skipped = 0
    for item in items:
        code = _promote_one(session, ctx, school, batch, source, target, item)
        if code is None:
            done += 1
        elif item.execution_status == "FAILED":
            failed += 1
        else:
            skipped += 1
    promoted = session.scalar(
        select(func.count()).select_from(StudentPromotionItem).where(
            StudentPromotionItem.organization_id == organization_id,
            StudentPromotionItem.batch_id == batch.id,
            StudentPromotionItem.execution_status == "PROMOTED",
        )
    ) or 0
    outstanding = session.scalar(
        select(func.count()).select_from(StudentPromotionItem).where(
            StudentPromotionItem.organization_id == organization_id,
            StudentPromotionItem.batch_id == batch.id,
            StudentPromotionItem.execution_status.in_(("PENDING", "FAILED")),
        )
    ) or 0
    batch.promoted_count = int(promoted)
    batch.failed_count = int(outstanding)
    batch.status = "COMPLETED_WITH_ERRORS" if outstanding else "COMPLETED"
    if batch.executed_at is None:
        batch.executed_at = _utcnow()
        batch.executed_by_user_id = ctx.actor_user_id
    session.flush()
    tenant_event(
        session, ctx, "student_promotion_batch.executed", batch,
        changes={"promoted_now": done, "failed_now": failed, "skipped_now": skipped, "promoted_total": int(promoted),
                 "outstanding": int(outstanding), "status": batch.status},
        school_id=school_id,
    )
    return BatchView(batch, _counts(session, batch))


def _promote_one(
    session: Session, ctx: AuthContext, school, batch: StudentPromotionBatch, source: AcademicYear,
    target: AcademicYear, item: StudentPromotionItem,
) -> str | None:
    """Promote one item inside a savepoint. Returns None on success, else the code the item was left with."""
    outcome: dict[str, Any] = {}
    try:
        with session.begin_nested():
            student = visible_student(
                session, item.organization_id, item.school_id, item.student_id, write=True, for_update=True
            )
            enrollment = session.scalar(
                select(StudentEnrollment).where(
                    StudentEnrollment.organization_id == item.organization_id, StudentEnrollment.id == item.enrollment_id
                ).with_for_update()
            )
            result = classify(session, school, enrollment, source, target, target_section_id=item.target_section_id)
            if result.outcome in ("ALREADY_PLANNED", "ALREADY_PROCESSED"):
                outcome.update(status="SKIPPED", code=result.outcome)
            elif result.outcome == "BLOCKED":
                outcome.update(status="FAILED", code=(result.codes[0] if result.codes else "BLOCKED")[:40])
            elif result.outcome == "REQUIRES_REVIEW" and item.decision != "APPROVED":
                outcome.update(status="SKIPPED", code="REVIEW_REQUIRED")
            else:
                record = session.get(StudentSchoolRecord, enrollment.student_school_record_id)
                day = max(target.starts_on, record.started_on)
                view = enr_svc.create_enrollment(
                    session, ctx, item.organization_id, item.school_id, student.id,
                    academic_year_id=target.id, started_on=None, enrollment_reference=None,
                    remarks=f"Promotion batch {batch.id}",
                    placement=enr_svc.PlacementInput(
                        class_id=item.target_class_id, stream_id=item.target_stream_id,
                        section_id=item.target_section_id,
                        reserve_capacity=_reserves(
                            session, target, item.target_class_id, item.target_stream_id, item.target_section_id, day
                        ),
                    ),
                    lifecycle="PLANNED",
                )
                outcome.update(status="PROMOTED", code=None, enrollment_id=view.enrollment.id)
    except (Conflict, InvalidInput, NotFound) as error:
        outcome = {"status": "FAILED", "code": (getattr(error, "reason", None) or type(error).__name__)[:40]}
    session.refresh(item)
    item.execution_status = outcome["status"]
    item.execution_code = outcome["code"]
    item.executed_at = _utcnow()
    if outcome["status"] == "PROMOTED":
        item.result_enrollment_id = outcome["enrollment_id"]
    session.flush()
    tenant_event(
        session, ctx, "student_promotion_item.executed", item,
        changes={"batch_id": batch.id, "student_id": item.student_id, "enrollment_id": item.enrollment_id,
                 "status": item.execution_status, "code": item.execution_code or "none",
                 "result_enrollment_id": item.result_enrollment_id},
        school_id=item.school_id,
    )
    return None if item.execution_status == "PROMOTED" else (item.execution_code or "NOT_PROMOTED")
