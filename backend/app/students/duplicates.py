"""Possible-duplicate detection and review (STU-024, the bounded part).

Detection looks only at students the calling school already has a record of: it never
compares across schools or organizations (masked cross-school matching is STU-016). A review
decision is recorded and kept. It never merges, repoints or retires a student.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from difflib import SequenceMatcher

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.students._scope import begin, live_identity, visible_student
from app.students.models import (
    Student,
    StudentDuplicateCase,
    StudentIdentityVersion,
    StudentSchoolRecord,
)

DOB_AND_NAME_THRESHOLD = 0.85
NAME_ONLY_THRESHOLD = 0.95
DECISIONS = frozenset({"NOT_DUPLICATE", "CONFIRMED_DUPLICATE", "WITHDRAWN"})


@dataclass(frozen=True)
class Candidate:
    student_id: int
    basis: str
    similarity_permille: int
    full_name: str
    date_of_birth: date | None


@dataclass(frozen=True)
class CandidateView:
    student_id: int
    basis: str
    similarity_permille: int
    name: str
    masked: bool
    birth_year: int | None
    date_of_birth: date | None


def normalize(name: str) -> str:
    text = unicodedata.normalize("NFKC", name).casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(sorted(text.split()))


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio()


def mask_name(name: str) -> str:
    return " ".join(token[0] + "*" * min(len(token) - 1, 6) for token in name.split())


def find_candidates(
    session: Session,
    organization_id: int,
    school_id: int,
    full_name: str,
    date_of_birth: date | None,
    *,
    exclude_student_id: int | None = None,
) -> list[Candidate]:
    """Students this school already has, whose identity may be the same person."""
    visible = (
        select(StudentSchoolRecord.student_id)
        .where(
            StudentSchoolRecord.organization_id == organization_id,
            StudentSchoolRecord.school_id == school_id,
        )
        .distinct()
    )
    query = select(StudentIdentityVersion).where(
        StudentIdentityVersion.organization_id == organization_id,
        StudentIdentityVersion.student_id.in_(visible),
        StudentIdentityVersion.superseded_at.is_(None),
    )
    if exclude_student_id is not None:
        query = query.where(StudentIdentityVersion.student_id != exclude_student_id)
    if date_of_birth is not None:
        query = query.where(
            or_(
                StudentIdentityVersion.date_of_birth == date_of_birth,
                StudentIdentityVersion.date_of_birth.is_(None),
            )
        )
    found: list[Candidate] = []
    for row in session.scalars(query):
        score = similarity(full_name, row.full_name)
        both = date_of_birth is not None and row.date_of_birth == date_of_birth
        if both and score >= DOB_AND_NAME_THRESHOLD:
            basis = "DOB_AND_NAME"
        elif not both and (date_of_birth is None or row.date_of_birth is None) and score >= NAME_ONLY_THRESHOLD:
            basis = "NAME_ONLY"
        else:
            continue
        found.append(Candidate(row.student_id, basis, round(score * 1000), row.full_name, row.date_of_birth))
    return sorted(found, key=lambda c: (-c.similarity_permille, c.student_id))


def _present(candidate: Candidate, unmask: bool) -> CandidateView:
    if unmask:
        return CandidateView(
            candidate.student_id, candidate.basis, candidate.similarity_permille,
            candidate.full_name, False, None, candidate.date_of_birth,
        )
    dob = candidate.date_of_birth
    return CandidateView(
        candidate.student_id, candidate.basis, candidate.similarity_permille,
        mask_name(candidate.full_name), True, dob.year if dob else None, None,
    )


def check_duplicates(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    full_name: str,
    date_of_birth: date | None,
) -> list[CandidateView]:
    """Screen a person who is about to be added. Masked unless the caller may view students."""
    _, access = begin(
        session, ctx, organization_id, school_id, ("student.manage", "student_duplicate.review")
    )
    name = " ".join((full_name or "").split())
    if not name:
        raise InvalidInput("full_name is required.")
    unmask = access.allows("student.view", school_id)
    return [
        _present(c, unmask)
        for c in find_candidates(session, organization_id, school_id, name, date_of_birth)
    ]


def record_not_duplicate(
    session: Session,
    ctx: AuthContext,
    school_id: int,
    student: Student,
    candidates: list[Candidate],
    reason: str,
) -> None:
    """A new student was added knowingly next to look-alikes: keep that decision."""
    now = datetime.now(UTC).replace(tzinfo=None)
    for candidate in candidates:
        low, high = sorted((student.id, candidate.student_id))
        case = StudentDuplicateCase(
            organization_id=student.organization_id,
            school_id=school_id,
            student_id=low,
            candidate_student_id=high,
            match_basis=candidate.basis,
            similarity_permille=candidate.similarity_permille,
            status="NOT_DUPLICATE",
            opened_by_user_id=ctx.actor_user_id,
            decided_by_user_id=ctx.actor_user_id,
            decided_at=now,
            decision_reason=reason,
        )
        session.add(case)
        session.flush()
        tenant_event(
            session, ctx, "student_duplicate_case.decided", case,
            changes={"outcome": "NOT_DUPLICATE", "at_creation": True}, school_id=school_id,
        )


def scan_student(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[StudentDuplicateCase]:
    """Open a case for each look-alike among this school's students not already reviewed."""
    begin(session, ctx, organization_id, school_id, "student_duplicate.review", write=True)
    student = visible_student(session, organization_id, school_id, student_id)
    identity = live_identity(session, organization_id, student.id)
    opened: list[StudentDuplicateCase] = []
    for candidate in find_candidates(
        session, organization_id, school_id, identity.full_name, identity.date_of_birth,
        exclude_student_id=student.id,
    ):
        low, high = sorted((student.id, candidate.student_id))
        exists_already = session.scalar(
            select(StudentDuplicateCase.id).where(
                StudentDuplicateCase.organization_id == organization_id,
                StudentDuplicateCase.school_id == school_id,
                StudentDuplicateCase.student_id == low,
                StudentDuplicateCase.candidate_student_id == high,
            )
        )
        if exists_already is not None:
            continue  # a decided pair is never reopened by a rescan
        case = StudentDuplicateCase(
            organization_id=organization_id,
            school_id=school_id,
            student_id=low,
            candidate_student_id=high,
            match_basis=candidate.basis,
            similarity_permille=candidate.similarity_permille,
            status="OPEN",
            opened_by_user_id=ctx.actor_user_id,
        )
        session.add(case)
        session.flush()
        tenant_event(
            session, ctx, "student_duplicate_case.opened", case,
            changes={"basis": candidate.basis}, school_id=school_id,
        )
        opened.append(case)
    return opened


def list_cases(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """Cases of this school, with each side's name masked unless the caller may view students."""
    _, access = begin(session, ctx, organization_id, school_id, "student_duplicate.review")
    unmask = access.allows("student.view", school_id)
    conditions = [
        StudentDuplicateCase.organization_id == organization_id,
        StudentDuplicateCase.school_id == school_id,
    ]
    if status:
        conditions.append(StudentDuplicateCase.status == status)
    total = session.scalar(select(func.count()).select_from(StudentDuplicateCase).where(*conditions))
    cases = list(
        session.scalars(
            select(StudentDuplicateCase)
            .where(*conditions)
            .order_by(StudentDuplicateCase.id)
            .limit(max(1, min(limit, 200)))
            .offset(max(0, offset))
        )
    )
    out = []
    for case in cases:
        sides = []
        for sid in (case.student_id, case.candidate_student_id):
            ident = live_identity(session, organization_id, sid)
            sides.append(_present(
                Candidate(sid, case.match_basis, case.similarity_permille, ident.full_name, ident.date_of_birth),
                unmask,
            ))
        out.append((case, sides))
    return out, int(total or 0)


def decide_case(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    case_id: int,
    *,
    outcome: str,
    reason: str,
    expected_row_version: int,
) -> StudentDuplicateCase:
    """Record the review outcome. Final: it is not edited, and it changes no student."""
    begin(session, ctx, organization_id, school_id, "student_duplicate.review", write=True)
    cleaned = " ".join((reason or "").split())
    if outcome not in DECISIONS:
        raise InvalidInput("outcome must be NOT_DUPLICATE, CONFIRMED_DUPLICATE or WITHDRAWN.")
    if not cleaned or len(cleaned) > 500:
        raise InvalidInput("reason must be 1-500 characters.")
    case = session.scalar(
        select(StudentDuplicateCase)
        .where(
            StudentDuplicateCase.organization_id == organization_id,
            StudentDuplicateCase.school_id == school_id,
            StudentDuplicateCase.id == case_id,
        )
        .with_for_update()
    )
    if case is None:
        raise NotFound("Case not found.")
    if case.row_version != expected_row_version:
        raise ConcurrentUpdate("The case was changed by someone else.")
    if case.status != "OPEN":
        raise Conflict("This case has already been decided.")
    case.status = outcome
    case.decided_by_user_id = ctx.actor_user_id
    case.decided_at = datetime.now(UTC).replace(tzinfo=None)
    case.decision_reason = cleaned
    session.flush()
    tenant_event(
        session, ctx, "student_duplicate_case.decided", case,
        changes={"outcome": outcome}, school_id=school_id,
    )
    return case
