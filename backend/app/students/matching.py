"""Masked identity matching across the schools of one Trust (STU-016).

What a match is, and is not. A match case records that a student of this school looks like a student of another
school *of the same organization*, and what a reviewer decided about that. Nothing follows from a decision:
no merge, no shared record, no disclosure of the other school's data, no transfer, no account, no change to
history. A confirmed match is a recorded opinion that another process (a transfer, a readmission) may later cite.

What the searcher sees about a candidate is deliberately little: a masked name, a birth year, the basis and score.
Not the candidate's student id, school, numbers or guardians. The search never leaves the organization: there is no
parameter that could widen it, and every query is keyed on the caller's organization.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.students import duplicates
from app.students._scope import begin, live_identity, visible_student
from app.students.governance_models import StudentIdentityMatchCase, StudentIdentityMatchDecision
from app.students.models import StudentIdentityVersion, StudentSchoolRecord
from app.students.service import _clean, _utcnow

SEARCH = "student_match.search"
REVIEW = "student_match.review"
DECISIONS = ("REQUIRES_REVIEW", "CONFIRMED_MATCH", "NOT_A_MATCH")
FINAL = ("CONFIRMED_MATCH", "NOT_A_MATCH")
MAX_CANDIDATES = 25


@dataclass(frozen=True)
class MaskedMatch:
    case: StudentIdentityMatchCase
    masked_name: str
    birth_year: int | None


def _masked(session: Session, case: StudentIdentityMatchCase) -> MaskedMatch:
    other = session.scalar(
        select(StudentIdentityVersion).where(
            StudentIdentityVersion.organization_id == case.organization_id,
            StudentIdentityVersion.student_id == case.candidate_student_id,
            StudentIdentityVersion.superseded_at.is_(None),
        )
    )
    name = duplicates.mask_name(other.full_name) if other else "*"
    year = other.date_of_birth.year if other and other.date_of_birth else None
    return MaskedMatch(case, name, year)


def _scan(session: Session, organization_id: int, school_id: int, student_id: int, name: str, dob: date | None):
    """Students of other schools of this organization, who have no record at this school."""
    here = select(StudentSchoolRecord.student_id).where(
        StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id == school_id
    )
    elsewhere = select(StudentSchoolRecord.student_id).where(
        StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id != school_id
    )
    query = select(StudentIdentityVersion).where(
        StudentIdentityVersion.organization_id == organization_id,
        StudentIdentityVersion.student_id.in_(elsewhere),
        StudentIdentityVersion.student_id.not_in(here),
        StudentIdentityVersion.student_id != student_id,
        StudentIdentityVersion.superseded_at.is_(None),
    )
    found = []
    for row in session.scalars(query):
        score = duplicates.similarity(name, row.full_name)
        both = dob is not None and row.date_of_birth == dob
        if both and score >= duplicates.DOB_AND_NAME_THRESHOLD:
            basis = "DOB_AND_NAME"
        elif (
            not both
            and (dob is None or row.date_of_birth is None)
            and score >= duplicates.NAME_ONLY_THRESHOLD
        ):
            basis = "NAME_ONLY"
        else:
            continue
        found.append((row.student_id, basis, round(score * 1000)))
    found.sort(key=lambda c: (-c[2], c[0]))
    return found[:MAX_CANDIDATES]


def search_matches(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[MaskedMatch]:
    """Look for look-alikes in the Trust's other schools and open a case for each new one."""
    begin(session, ctx, organization_id, school_id, SEARCH, write=True)
    student = visible_student(session, organization_id, school_id, student_id)
    identity = live_identity(session, organization_id, student.id)
    cases: list[StudentIdentityMatchCase] = []
    for candidate_id, basis, score in _scan(
        session, organization_id, school_id, student.id, identity.full_name, identity.date_of_birth
    ):
        case = _case_for(session, organization_id, school_id, student.id, candidate_id)
        if case is None:
            case = StudentIdentityMatchCase(
                organization_id=organization_id, school_id=school_id, student_id=student.id,
                candidate_student_id=candidate_id, basis=basis, similarity_permille=score,
                status="POTENTIAL_MATCH", found_by_user_id=ctx.actor_user_id,
            )
            try:
                with session.begin_nested():
                    session.add(case)
                    session.flush()
            except IntegrityError:  # a parallel search opened the same pair first
                case = _case_for(session, organization_id, school_id, student.id, candidate_id)
                if case is None:
                    raise
            else:
                tenant_event(
                    session, ctx, "student_identity_match_case.opened", case,
                    changes={"basis": basis}, school_id=school_id,
                )
        cases.append(case)
    return [_masked(session, c) for c in cases]


def _case_for(session, organization_id, school_id, student_id, candidate_id):
    return session.scalar(
        select(StudentIdentityMatchCase).where(
            StudentIdentityMatchCase.organization_id == organization_id,
            StudentIdentityMatchCase.school_id == school_id,
            StudentIdentityMatchCase.student_id == student_id,
            StudentIdentityMatchCase.candidate_student_id == candidate_id,
        )
    )


def list_cases(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    status: str | None,
    student_id: int | None,
    limit: int,
    offset: int,
) -> list[MaskedMatch]:
    begin(session, ctx, organization_id, school_id, (SEARCH, REVIEW))
    query = select(StudentIdentityMatchCase).where(
        StudentIdentityMatchCase.organization_id == organization_id,
        StudentIdentityMatchCase.school_id == school_id,
    )
    if status:
        query = query.where(StudentIdentityMatchCase.status == status)
    if student_id:
        query = query.where(StudentIdentityMatchCase.student_id == student_id)
    rows = session.scalars(query.order_by(StudentIdentityMatchCase.id).limit(limit).offset(offset))
    return [_masked(session, c) for c in rows]


def _case(session, organization_id, school_id, case_id, *, for_update=False) -> StudentIdentityMatchCase:
    query = select(StudentIdentityMatchCase).where(
        StudentIdentityMatchCase.organization_id == organization_id,
        StudentIdentityMatchCase.school_id == school_id,
        StudentIdentityMatchCase.id == case_id,
    )
    if for_update:
        query = query.with_for_update()
    case = session.scalar(query)
    if case is None:
        raise NotFound("Match case not found.")
    return case


def get_case(session: Session, ctx: AuthContext, organization_id: int, school_id: int, case_id: int) -> MaskedMatch:
    begin(session, ctx, organization_id, school_id, (SEARCH, REVIEW))
    return _masked(session, _case(session, organization_id, school_id, case_id))


def review_case(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    case_id: int,
    *,
    decision: str,
    reason: str,
    evidence_reference: str | None,
    expected_row_version: int,
) -> MaskedMatch:
    """Record a decision. Decided cases can only be reopened (REQUIRES_REVIEW), never silently flipped."""
    begin(session, ctx, organization_id, school_id, REVIEW, write=True)
    if decision not in DECISIONS:
        raise InvalidInput("decision must be REQUIRES_REVIEW, CONFIRMED_MATCH or NOT_A_MATCH.")
    clean_reason = _clean(reason, "reason", 240, required=True)
    evidence = _clean(evidence_reference, "evidence_reference", 160)
    case = _case(session, organization_id, school_id, case_id, for_update=True)
    if case.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if case.status == decision:
        raise CodedConflict("The case already has this status.", reason="MATCH_STATUS_UNCHANGED")
    if case.status in FINAL and decision != "REQUIRES_REVIEW":
        raise CodedConflict("A decided case can only be reopened for review.", reason="MATCH_DECIDED")
    session.add(
        StudentIdentityMatchDecision(
            organization_id=organization_id, case_id=case.id, from_status=case.status, decision=decision,
            reason=clean_reason, evidence_reference=evidence, decided_by_user_id=ctx.actor_user_id,
        )
    )
    case.status = decision
    case.decision_reason, case.evidence_reference = clean_reason, evidence
    if decision in FINAL:
        case.decided_by_user_id, case.decided_at = ctx.actor_user_id, _utcnow()
    else:
        case.decided_by_user_id = case.decided_at = None
    session.flush()
    tenant_event(
        session, ctx, "student_identity_match_case.decided", case,
        changes={"status": decision, "reason": "set"}, school_id=school_id,
    )
    return _masked(session, case)


def case_decisions(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, case_id: int
) -> list[StudentIdentityMatchDecision]:
    begin(session, ctx, organization_id, school_id, (SEARCH, REVIEW))
    case = _case(session, organization_id, school_id, case_id)
    return list(
        session.scalars(
            select(StudentIdentityMatchDecision)
            .where(
                StudentIdentityMatchDecision.organization_id == organization_id,
                StudentIdentityMatchDecision.case_id == case.id,
            )
            .order_by(StudentIdentityMatchDecision.id)
        )
    )
