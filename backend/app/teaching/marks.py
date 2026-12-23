"""Who may write a subject's marks: the contract a future Examination module calls (RBAC-014-R2-S7).

No marks, assessment or examination record exists here. The caller names its own marks
permission and calls this inside the transaction that writes, then applies its own rules for
assessment state, submission, publication, locking and correction. A School-wide permission
alone is never enough, and neither is being the Class Teacher.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.academics.models import AcademicYear
from app.authz.context import AuthContext
from app.entitlements.catalogue import STUDENT_MANAGEMENT
from app.entitlements.service import require_module_entitlement
from app.errors import AccessDenied
from app.students.academic_ops_models import StudentSubjectEnrollment
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.teaching import access as view
from app.teaching.models import ACTIVE, SUBJECT_TEACHER, StaffTeachingAssignment


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str

    def __bool__(self) -> bool:
        return self.allowed


def can_edit_subject_marks(
    session: Session,
    context: AuthContext,
    *,
    permission: str,
    organization_id: int,
    school_id: int,
    academic_year_id: int,
    class_id: int,
    section_id: int | None,
    subject_id: int,
    student_id: int,
) -> Decision:
    """Call inside the caller's transaction. Refusals name the first failed condition."""
    try:
        scope = view.teacher_scope(session, context, organization_id, school_id)
        require_module_entitlement(
            session, organization_id, STUDENT_MANAGEMENT, school_id=school_id, write=True
        )
    except AccessDenied as error:
        return Decision(False, error.reason or "NOT_PERMITTED")
    if not scope.access.allows(permission, school_id):
        return Decision(False, "PERMISSION_REQUIRED")
    if scope.access.resource_denied_ids(permission, "ACADEMIC_YEAR", school_id) & {academic_year_id}:
        return Decision(False, "PERMISSION_REQUIRED")
    if scope.access.resource_denied_ids(permission, "DEPARTMENT", school_id):
        return Decision(False, "PERMISSION_REQUIRED")
    year_status = session.scalar(
        select(AcademicYear.status).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.id == academic_year_id,
        )
    )
    if year_status != "ACTIVE":
        return Decision(False, "ACADEMIC_YEAR_NOT_ACTIVE")
    A = StaffTeachingAssignment
    section_match = A.section_id.is_(None)
    if section_id is not None:
        section_match = or_(section_match, A.section_id == section_id)
    assigned = session.scalar(
        select(A.id)
        .where(
            A.organization_id == organization_id,
            A.school_id == school_id,
            A.membership_id == scope.membership_id,
            A.responsibility == SUBJECT_TEACHER,
            A.status == ACTIVE,
            A.starts_on <= scope.today,
            A.ends_on >= scope.today,
            A.academic_year_id == academic_year_id,
            A.class_id == class_id,
            A.subject_id == subject_id,
            section_match,
        )
        .limit(1)
    )
    if assigned is None:
        return Decision(False, "SUBJECT_ASSIGNMENT_REQUIRED")
    E, P, S = StudentEnrollment, StudentEnrollmentPlacement, StudentSubjectEnrollment
    conditions = [
        E.organization_id == organization_id,
        E.school_id == school_id,
        E.academic_year_id == academic_year_id,
        E.student_id == student_id,
        E.status == "ACTIVE",
        P.status == "CURRENT",
        P.class_id == class_id,
        S.subject_id == subject_id,
        S.status == "ACTIVE",
        S.effective_from <= scope.today,
        or_(S.effective_to.is_(None), S.effective_to >= scope.today),
        # Record restrictions apply to writing as they do to viewing.
        *view.visibility_conditions(scope, view.ROSTER),
    ]
    if section_id is not None:
        conditions.append(P.section_id == section_id)
    enrolled = session.scalar(
        select(E.id)
        .join(P, and_(P.organization_id == E.organization_id, P.enrollment_id == E.id))
        .join(S, and_(S.organization_id == E.organization_id, S.enrollment_id == E.id))
        .where(*conditions)
        .limit(1)
    )
    if enrolled is None:
        return Decision(False, "STUDENT_NOT_IN_SUBJECT")
    return Decision(True, "ALLOWED")
