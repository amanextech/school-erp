"""Enrollment eligibility and academic rule validation (STU-023, STU-028).

What is checked, and what is deliberately not
---------------------------------------------
Built-in checks only restate what the system already knows: the school record is live, the academic
year is open (and ACTIVE to activate) and configured, the placement names available structures, no
other enrollment conflicts, enforced capacity has a seat, and the school's configured subject groups
are satisfied. They are structural, never waivable, and never bypassed by an exception.

Anything that depends on a school's own requirement is a *school rule* (``student_eligibility_rule``)
the school configured: a minimum or maximum age on the first day of the year, a class that must
have been completed, a document that must be on file at a given verification level. This code
ships no age threshold, board requirement or statutory rule; with none configured the outcome is
``NOT_CONFIGURED`` and says so. ``NOT_CONFIGURED`` never reads as satisfied and never blocks;
``FAILED`` does. ``WAIVED`` is a FAILED school rule covered by a live exception of that enrollment.

Outcomes of a check: PASS, FAILED, NOT_CONFIGURED, WAIVED. The disposition is BLOCKED when any
check FAILED, otherwise PASS (and ``unverified`` lists what could not be verified).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics.models import AcademicClass, AcademicYear
from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.students import capacity as seats
from app.students._scope import begin, visible_student
from app.students.academic_ops_models import (
    VERIFICATION_LEVELS,
    StudentEligibilityException,
    StudentEligibilityRule,
)
from app.students.enrollment import (
    OPEN_YEAR_STATUSES,
    PlacementInput,
    _current_placement,
    _enrollment,
    _flush_unique,
    _validate_structure,
    _year,
)
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.models import StudentDocument, StudentIdentityVersion, StudentSchoolRecord
from app.students.service import _clean, _school_today, _utcnow

EVALUATE = "student_eligibility.evaluate"
MANAGE_RULES = "student_eligibility.manage"
EXCEPTION = "student_eligibility.exception"
PURPOSES = frozenset({"PLAN", "ENROLL", "ACTIVATE"})


@dataclass
class Check:
    code: str
    source: str  # BUILT_IN | SCHOOL_RULE
    outcome: str  # PASS | FAILED | NOT_CONFIGURED | WAIVED
    reason_code: str | None = None
    message: str | None = None
    rule_id: int | None = None
    rule_ref: str | None = None
    exception_id: int | None = None
    waivable: bool = False


@dataclass
class Evaluation:
    purpose: str
    disposition: str
    as_of: date
    checks: list[Check] = field(default_factory=list)

    @property
    def blocking(self) -> list[str]:
        return [c.reason_code or c.code for c in self.checks if c.outcome == "FAILED"]

    @property
    def unverified(self) -> list[str]:
        return [c.code for c in self.checks if c.outcome == "NOT_CONFIGURED"]

    def snapshot(self) -> str:
        return json.dumps(
            {"purpose": self.purpose, "disposition": self.disposition, "as_of": self.as_of.isoformat(),
             "checks": [asdict(c) for c in self.checks]},
            sort_keys=True,
        )


def _pass(code: str) -> Check:
    return Check(code, "BUILT_IN", "PASS")


def _fail(code: str, reason: str, message: str) -> Check:
    return Check(code, "BUILT_IN", "FAILED", reason, message)


def _finish(purpose: str, day: date, checks: list[Check]) -> Evaluation:
    blocked = any(c.outcome == "FAILED" for c in checks)
    return Evaluation(purpose, "BLOCKED" if blocked else "PASS", day, checks)


def require_clear(result: Evaluation) -> None:
    if result.disposition == "BLOCKED":
        raise CodedConflict(
            "Enrollment is blocked: " + ", ".join(sorted(set(result.blocking))) + ".", reason="ELIGIBILITY_BLOCKED"
        )


# --- evaluation ----------------------------------------------------------------------------------------


def _age_on(born: date, day: date) -> int:
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))


def _rank(level: str) -> int:
    return VERIFICATION_LEVELS.index(level)


def _rule_applies(rule: StudentEligibilityRule, year: AcademicYear, class_code: str | None, day: date) -> bool:
    return (
        rule.status == "ACTIVE"
        and rule.effective_from <= day
        and (rule.effective_to is None or day <= rule.effective_to)
        and (rule.academic_year_id is None or rule.academic_year_id == year.id)
        and (rule.applies_class_code is None or rule.applies_class_code == class_code)
    )


def _evaluate_rule(
    session: Session, rule: StudentEligibilityRule, student_id: int, year: AcademicYear, school_id: int
) -> tuple[bool, str | None, str | None]:
    """(passes, reason_code, message) for one school rule."""
    if rule.rule_type in ("MIN_AGE", "MAX_AGE"):
        born = session.scalar(
            select(StudentIdentityVersion.date_of_birth).where(
                StudentIdentityVersion.organization_id == rule.organization_id,
                StudentIdentityVersion.student_id == student_id,
                StudentIdentityVersion.superseded_at.is_(None),
            )
        )
        if born is None:
            return False, "DATE_OF_BIRTH_MISSING", "The student's date of birth is not recorded."
        age = _age_on(born, year.starts_on)
        if rule.rule_type == "MIN_AGE":
            return (age >= rule.threshold_years, "AGE_BELOW_MINIMUM",
                    "The student is below the school's minimum age on the first day of the year.")
        return (age <= rule.threshold_years, "AGE_ABOVE_MAXIMUM",
                "The student is above the school's maximum age on the first day of the year.")
    if rule.rule_type == "PRIOR_CLASS_COMPLETED":
        found = session.scalar(
            select(StudentEnrollment.id)
            .join(
                StudentEnrollmentPlacement,
                (StudentEnrollmentPlacement.organization_id == StudentEnrollment.organization_id)
                & (StudentEnrollmentPlacement.enrollment_id == StudentEnrollment.id),
            )
            .join(
                AcademicClass,
                (AcademicClass.organization_id == StudentEnrollmentPlacement.organization_id)
                & (AcademicClass.school_id == StudentEnrollmentPlacement.school_id)
                & (AcademicClass.config_id == StudentEnrollmentPlacement.config_id)
                & (AcademicClass.id == StudentEnrollmentPlacement.class_id),
            )
            .where(
                StudentEnrollment.organization_id == rule.organization_id,
                StudentEnrollment.school_id == school_id,
                StudentEnrollment.student_id == student_id,
                StudentEnrollment.status.in_(("ACTIVE", "ENDED")),
                StudentEnrollment.academic_year_id != year.id,
                StudentEnrollmentPlacement.status.in_(("CURRENT", "HISTORICAL")),
                AcademicClass.class_code == rule.reference_class_code,
            )
            .limit(1)
        )
        return found is not None, "PRIOR_CLASS_NOT_COMPLETED", "The required earlier class is not on the student's record."
    levels = [
        d.verification_status
        for d in session.scalars(
            select(StudentDocument).where(
                StudentDocument.organization_id == rule.organization_id,
                StudentDocument.student_id == student_id,
                StudentDocument.category == rule.document_category,
                StudentDocument.status == "ACTIVE",
            )
        ).all()
    ]
    if not levels:
        return False, "DOCUMENT_MISSING", "A required document is not on file."
    return (max(_rank(level) for level in levels) >= _rank(rule.min_verification), "DOCUMENT_NOT_VERIFIED",
            "A required document is on file but not verified to the level the school requires.")


def evaluate(
    session: Session,
    school,
    student_id: int,
    year: AcademicYear,
    *,
    purpose: str,
    day: date,
    placement: PlacementInput | None = None,
    enrollment: StudentEnrollment | None = None,
    lock_seats: bool = False,
) -> Evaluation:
    """Evaluate one student for one year. ``placement`` is a candidate; otherwise the enrollment's own."""
    if purpose not in PURPOSES:
        raise InvalidInput("purpose must be PLAN, ENROLL or ACTIVATE.")
    org, school_id = year.organization_id, year.school_id
    checks: list[Check] = []

    record = session.scalar(
        select(StudentSchoolRecord).where(
            StudentSchoolRecord.organization_id == org,
            StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student_id,
        ).order_by(StudentSchoolRecord.id.desc()).limit(1)
    )
    if record is not None and record.status == "ACTIVE":
        checks.append(_pass("SCHOOL_RECORD_ACTIVE"))
    else:
        checks.append(_fail("SCHOOL_RECORD_ACTIVE", "RECORD_NOT_ACTIVE", "The student has no live record at this school."))
    if record is not None and day < record.started_on:
        checks.append(_fail("DATE_WITHIN_RECORD", "BEFORE_RECORD_START", "The date precedes the student's record at this school."))

    if purpose == "ACTIVATE":
        state_ok, reason, text = year.status == "ACTIVE", "YEAR_NOT_ACTIVE", "Only an active academic year can have enrollments activated."
    else:
        state_ok, reason, text = year.status in OPEN_YEAR_STATUSES, "YEAR_NOT_OPEN", "The academic year is closed."
    checks.append(_pass("YEAR_STATE") if state_ok else _fail("YEAR_STATE", reason, text))
    if not (year.starts_on <= day <= year.ends_on):
        checks.append(_fail("DATE_WITHIN_YEAR", "OUTSIDE_YEAR", "The date falls outside the academic year."))
    if year.academic_config_id is None:
        checks.append(_fail("YEAR_CONFIGURED", "YEAR_NOT_CONFIGURED", "The academic year has no academic configuration yet."))
        return _finish(purpose, day, checks)
    checks.append(_pass("YEAR_CONFIGURED"))

    own_id = enrollment.id if enrollment is not None else None
    if record is not None:
        conditions = [
            StudentEnrollment.organization_id == org,
            StudentEnrollment.student_school_record_id == record.id,
            StudentEnrollment.status.in_(("PLANNED", "ACTIVE", "ENDED")),
        ]
        if own_id is not None:
            conditions.append(StudentEnrollment.id != own_id)
        problem = None
        for other in session.scalars(select(StudentEnrollment).where(*conditions)).all():
            if other.academic_year_id == year.id and other.status in ("PLANNED", "ACTIVE"):
                problem = ("ENROLLMENT_EXISTS_FOR_YEAR", "The student already has an open enrollment in this academic year.")
                break
            if purpose in ("ENROLL", "ACTIVATE"):
                if other.status == "ACTIVE":
                    problem = ("ACTIVE_ENROLLMENT_EXISTS", "The student already has an active enrollment; end it first.")
                    break
                if other.status == "ENDED" and other.ended_on is not None and other.ended_on >= day:
                    problem = ("ENROLLMENT_OVERLAP", "The enrollment would overlap an earlier one of this student.")
                    break
        checks.append(_pass("NO_CONFLICTING_ENROLLMENT") if problem is None else _fail("NO_CONFLICTING_ENROLLMENT", *problem))

    current = _current_placement(session, org, enrollment.id) if enrollment is not None else None
    target = placement
    if target is None and current is not None:
        target = PlacementInput(current.class_id, current.stream_id, current.section_id, current.campus_id)
    reserves = bool(getattr(placement, "reserve_capacity", False)) if placement is not None else bool(
        current is not None and enrollment is not None and enrollment.status == "PLANNED" and current.reserves_capacity
    )
    class_code = None
    if target is None:
        if purpose == "ACTIVATE":
            checks.append(_fail("PLACEMENT_PRESENT", "PLACEMENT_REQUIRED", "A class placement is required before activation."))
    else:
        try:
            klass_id, stream_id, section_id, campus_id = _validate_structure(
                session, org, school_id, year.academic_config_id, target, day
            )
            checks.append(_pass("PLACEMENT_VALID"))
            class_code = session.scalar(
                select(AcademicClass.class_code).where(
                    AcademicClass.organization_id == org, AcademicClass.school_id == school_id,
                    AcademicClass.config_id == year.academic_config_id, AcademicClass.id == klass_id,
                )
            )
            if purpose in ("ENROLL", "ACTIVATE") or reserves:
                lines = seats.seat_lines(
                    session, year, class_id=klass_id, stream_id=stream_id, section_id=section_id,
                    campus_id=campus_id, day=day, exclude_enrollment_id=own_id, locking=lock_seats,
                )
                if not lines:
                    checks.append(Check("CAPACITY", "BUILT_IN", "NOT_CONFIGURED", "CAPACITY_NOT_CONFIGURED",
                                        "No approved capacity plan applies; seats are not enforced."))
                elif any(line.full for line in lines):
                    checks.append(_fail("CAPACITY", "CAPACITY_EXCEEDED", "The approved capacity is fully taken or reserved."))
                else:
                    checks.append(_pass("CAPACITY"))
        except InvalidInput as error:
            checks.append(_fail("PLACEMENT_VALID", "PLACEMENT_INVALID", str(error)))

    # Subject groups the school configured (activation only; subjects are chosen while planning).
    if purpose == "ACTIVATE" and enrollment is not None and current is not None:
        from app.students import subjects

        states = subjects.group_states(session, enrollment, current)
        if not states:
            checks.append(Check("SUBJECT_REQUIREMENTS", "BUILT_IN", "NOT_CONFIGURED", "SUBJECT_GROUPS_NOT_CONFIGURED",
                                "No subject group applies to this class; subject requirements are unverified."))
        elif any(s.mandatory_set and s.selected < s.required for s, _ in states):
            checks.append(_fail("SUBJECT_REQUIREMENTS", "MANDATORY_SET_INCOMPLETE",
                                "A mandatory subject set the school configured is not fully selected."))
        elif any(s.selected < s.min_select for s, _ in states):
            checks.append(_fail("SUBJECT_REQUIREMENTS", "SUBJECT_GROUP_MINIMUM",
                                "A subject group needs more selections than the student has made."))
        else:
            checks.append(_pass("SUBJECT_REQUIREMENTS"))
        live_ids = {s.offering_id for s in subjects.live_subjects(session, enrollment)}
        valid_ids = {o.id for o, _ in subjects.applicable_offerings(session, enrollment, current)}
        if live_ids - valid_ids:
            checks.append(_fail("SUBJECTS_APPLICABLE", "SUBJECT_NOT_APPLICABLE", "A chosen subject no longer applies to the placement."))

    rules = [
        r for r in session.scalars(
            select(StudentEligibilityRule).where(
                StudentEligibilityRule.organization_id == org,
                StudentEligibilityRule.school_id == school_id,
                StudentEligibilityRule.status == "ACTIVE",
            ).order_by(StudentEligibilityRule.id)
        ).all()
        if _rule_applies(r, year, class_code, day)
    ]
    if not rules:
        checks.append(Check("SCHOOL_ELIGIBILITY_RULES", "BUILT_IN", "NOT_CONFIGURED", "SCHOOL_RULES_NOT_CONFIGURED",
                            "The school has configured no eligibility rule that applies; regulatory eligibility is unverified."))
    waivers: dict[int, StudentEligibilityException] = {}
    if enrollment is not None:
        waivers = {
            x.rule_id: x
            for x in session.scalars(
                select(StudentEligibilityException).where(
                    StudentEligibilityException.organization_id == org,
                    StudentEligibilityException.enrollment_id == enrollment.id,
                    StudentEligibilityException.status == "ACTIVE",
                )
            ).all()
        }
    for rule in rules:
        passed, reason, message = _evaluate_rule(session, rule, student_id, year, school_id)
        waivable = bool(rule.allows_exception)
        if passed:
            checks.append(Check(rule.rule_code, "SCHOOL_RULE", "PASS", rule_id=rule.id, rule_ref=rule.rule_code, waivable=waivable))
        elif waivable and rule.id in waivers and waivers[rule.id].original_reason_code == reason:
            checks.append(Check(rule.rule_code, "SCHOOL_RULE", "WAIVED", reason, message, rule.id, rule.rule_code,
                                waivers[rule.id].id, True))
        else:
            checks.append(Check(rule.rule_code, "SCHOOL_RULE", "FAILED", reason, message, rule.id, rule.rule_code,
                                waivable=waivable))
    checks.append(Check("ADMISSION_PREREQUISITES", "BUILT_IN", "NOT_CONFIGURED", "ADMISSION_PREREQUISITES_NOT_CONFIGURED",
                        "Admission prerequisites are not modelled yet; they are unverified."))
    return _finish(purpose, day, checks)


# --- API-facing evaluation -----------------------------------------------------------------------------


def evaluate_candidate(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int,
    *, academic_year_id: int, purpose: str, on: date | None, placement: PlacementInput | None,
) -> Evaluation:
    school, _ = begin(session, ctx, organization_id, school_id, EVALUATE, confined=True)
    visible_student(session, organization_id, school_id, student_id)
    year = _year(session, organization_id, school_id, academic_year_id)
    day = on or max(year.starts_on, min(_school_today(school), year.ends_on))
    return evaluate(session, school, student_id, year, purpose=purpose, day=day, placement=placement)


def evaluate_for_enrollment(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int,
    *, on: date | None,
) -> Evaluation:
    school, _ = begin(session, ctx, organization_id, school_id, EVALUATE, confined=True)
    visible_student(session, organization_id, school_id, student_id)
    enrollment = _enrollment(session, organization_id, school_id, student_id, enrollment_id)
    if enrollment.status not in ("PLANNED", "ACTIVE"):
        raise CodedConflict("Only a planned or active enrollment can be evaluated.", reason="ENROLLMENT_NOT_OPEN")
    year = _year(session, organization_id, school_id, enrollment.academic_year_id)
    if on is not None:
        day = on
    elif enrollment.status == "PLANNED":
        day = enrollment.started_on
    else:
        day = max(enrollment.started_on, min(_school_today(school), year.ends_on))
    purpose = "ACTIVATE" if enrollment.status == "PLANNED" else "ENROLL"
    return evaluate(session, school, student_id, year, purpose=purpose, day=day, enrollment=enrollment)


# --- school rules ---------------------------------------------------------------------------------------


def create_rule(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, rule_code: str, name: str,
    rule_type: str, academic_year_id: int | None, applies_class_code: str | None, threshold_years: int | None,
    reference_class_code: str | None, document_category: str | None, min_verification: str | None,
    allows_exception: bool, effective_from: date | None, effective_to: date | None,
) -> StudentEligibilityRule:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE_RULES, write=True)
    code = _clean(rule_code, "rule_code", 40, required=True)
    if academic_year_id is not None:
        _year(session, organization_id, school_id, academic_year_id)
    start = effective_from or _school_today(school)
    if effective_to is not None and effective_to < start:
        raise InvalidInput("effective_to cannot precede effective_from.")
    if rule_type in ("MIN_AGE", "MAX_AGE"):
        if threshold_years is None or not (0 <= threshold_years <= 100):
            raise InvalidInput("threshold_years (0 to 100) is required for an age rule.")
        if reference_class_code or document_category or min_verification:
            raise InvalidInput("An age rule takes only threshold_years.")
    elif rule_type == "PRIOR_CLASS_COMPLETED":
        if not reference_class_code or threshold_years is not None or document_category or min_verification:
            raise InvalidInput("A prior-class rule takes only reference_class_code.")
    elif rule_type == "DOCUMENT_VERIFIED":
        if (not document_category or min_verification not in VERIFICATION_LEVELS
                or threshold_years is not None or reference_class_code):
            raise InvalidInput("A document rule takes document_category and a verification level.")
    else:
        raise InvalidInput("Unknown rule_type.")
    row = StudentEligibilityRule(
        organization_id=organization_id, school_id=school_id, rule_code=code,
        name=_clean(name, "name", 160, required=True), rule_type=rule_type, academic_year_id=academic_year_id,
        applies_class_code=_clean(applies_class_code, "applies_class_code", 40),
        threshold_years=threshold_years, reference_class_code=_clean(reference_class_code, "reference_class_code", 40),
        document_category=_clean(document_category, "document_category", 40), min_verification=min_verification,
        allows_exception=1 if allows_exception else 0, status="ACTIVE", effective_from=start, effective_to=effective_to,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_unique(session, "A rule with that code already exists.", "RULE_CODE_TAKEN")
    tenant_event(session, ctx, "student_eligibility_rule.created", row,
                 changes={"rule_code": code, "rule_type": rule_type, "allows_exception": bool(allows_exception)},
                 school_id=school_id)
    return row


def retire_rule(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, rule_id: int, *, expected_row_version: int
) -> StudentEligibilityRule:
    school, _ = begin(session, ctx, organization_id, school_id, MANAGE_RULES, write=True)
    row = session.scalar(
        select(StudentEligibilityRule).where(
            StudentEligibilityRule.organization_id == organization_id,
            StudentEligibilityRule.school_id == school_id,
            StudentEligibilityRule.id == rule_id,
        ).with_for_update()
    )
    if row is None:
        raise NotFound("Rule not found.")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise CodedConflict("The rule is already retired.", reason="RULE_RETIRED")
    row.status = "RETIRED"
    today = _school_today(school)
    row.effective_to = max(row.effective_from, min(row.effective_to, today) if row.effective_to else today)
    session.flush()
    tenant_event(session, ctx, "student_eligibility_rule.retired", row, changes={"status": "changed"}, school_id=school_id)
    return row


def list_rules(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, include_retired: bool
) -> list[StudentEligibilityRule]:
    begin(session, ctx, organization_id, school_id, EVALUATE)
    query = select(StudentEligibilityRule).where(
        StudentEligibilityRule.organization_id == organization_id, StudentEligibilityRule.school_id == school_id
    )
    if not include_retired:
        query = query.where(StudentEligibilityRule.status == "ACTIVE")
    return list(session.scalars(query.order_by(StudentEligibilityRule.id)).all())


# --- exceptions -----------------------------------------------------------------------------------------


def grant_exception(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int,
    *, rule_id: int, reason: str,
) -> StudentEligibilityException:
    begin(session, ctx, organization_id, school_id, EXCEPTION, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, write=True, for_update=True)
    enrollment = _enrollment(session, organization_id, school_id, student.id, enrollment_id, for_update=True)
    if enrollment.status not in ("PLANNED", "ACTIVE"):
        raise CodedConflict("Exceptions apply only to a planned or active enrollment.", reason="ENROLLMENT_NOT_OPEN")
    rule = session.scalar(
        select(StudentEligibilityRule).where(
            StudentEligibilityRule.organization_id == organization_id,
            StudentEligibilityRule.school_id == school_id,
            StudentEligibilityRule.id == rule_id,
        )
    )
    if rule is None or rule.status != "ACTIVE":
        raise NotFound("Rule not found.")
    if not rule.allows_exception:
        raise CodedConflict("The school does not permit exceptions to this rule.", reason="RULE_NOT_WAIVABLE")
    why = _clean(reason, "reason", 240, required=True)
    year = _year(session, organization_id, school_id, enrollment.academic_year_id)
    passed, code, _ = _evaluate_rule(session, rule, student.id, year, school_id)
    if passed:
        raise CodedConflict("The student already satisfies this rule; no exception is needed.", reason="RULE_NOT_FAILED")
    if session.scalar(
        select(StudentEligibilityException.id).where(
            StudentEligibilityException.organization_id == organization_id,
            StudentEligibilityException.enrollment_id == enrollment.id,
            StudentEligibilityException.rule_id == rule.id,
            StudentEligibilityException.status == "ACTIVE",
        )
    ) is not None:
        raise CodedConflict("An exception for this rule is already recorded.", reason="EXCEPTION_EXISTS")
    row = StudentEligibilityException(
        organization_id=organization_id, school_id=school_id, student_id=student.id, enrollment_id=enrollment.id,
        config_id=enrollment.config_id, rule_id=rule.id, original_outcome="FAILED", original_reason_code=code,
        reason=why, status="ACTIVE", granted_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    _flush_unique(session, "An exception for this rule is already recorded.", "EXCEPTION_EXISTS")
    tenant_event(
        session, ctx, "student_eligibility_exception.granted", row,
        changes={"enrollment_id": enrollment.id, "rule_id": rule.id, "rule_ref": rule.rule_code,
                 "original_outcome": "FAILED", "original_reason_code": code, "reason": "set"},
        school_id=school_id,
    )
    return row


def revoke_exception(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int,
    exception_id: int, *, expected_row_version: int, reason: str,
) -> StudentEligibilityException:
    begin(session, ctx, organization_id, school_id, EXCEPTION, write=True, confined=True)
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    enrollment = _enrollment(session, organization_id, school_id, student.id, enrollment_id, for_update=True)
    row = session.scalar(
        select(StudentEligibilityException).where(
            StudentEligibilityException.organization_id == organization_id,
            StudentEligibilityException.enrollment_id == enrollment.id,
            StudentEligibilityException.id == exception_id,
        ).with_for_update()
    )
    if row is None:
        raise NotFound("Exception not found.")
    if row.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if row.status != "ACTIVE":
        raise CodedConflict("The exception is already revoked.", reason="EXCEPTION_REVOKED")
    why = _clean(reason, "reason", 240, required=True)
    row.status, row.revoked_by_user_id, row.revoke_reason = "REVOKED", ctx.actor_user_id, why
    row.revoked_at = _utcnow()
    session.flush()
    tenant_event(
        session, ctx, "student_eligibility_exception.revoked", row,
        changes={"enrollment_id": enrollment.id, "rule_id": row.rule_id, "reason": "set"}, school_id=school_id,
    )
    return row


def list_exceptions(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, enrollment_id: int
) -> list[StudentEligibilityException]:
    begin(session, ctx, organization_id, school_id, EXCEPTION, confined=True)
    visible_student(session, organization_id, school_id, student_id)
    enrollment = _enrollment(session, organization_id, school_id, student_id, enrollment_id)
    return list(
        session.scalars(
            select(StudentEligibilityException).where(
                StudentEligibilityException.organization_id == organization_id,
                StudentEligibilityException.enrollment_id == enrollment.id,
            ).order_by(StudentEligibilityException.id)
        ).all()
    )
