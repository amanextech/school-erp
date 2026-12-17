"""Routes for planned enrollment activation, search, subjects, eligibility, capacity and rosters
(STU-IMPL-005: STU-006-R1, STU-007, STU-022, STU-023, STU-025, STU-028).

Same prefix and security dependencies as the Student router. Declared before it in ``main`` so that
``/students/search`` is not read as a student id. No route here edits identity, numbers or history:
authorized edits stay with the dedicated Student Foundation services.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.student_enrollment_schemas import (
    AvailableSubjectsOut,
    CapacityOut,
    EligibilityCandidateIn,
    EligibilityCheckOut,
    EligibilityOut,
    EnrollmentActivateIn,
    EnrollmentCancelIn,
    EnrollmentOut,
    ExceptionIn,
    ExceptionListOut,
    ExceptionOut,
    ExceptionRevokeIn,
    GroupStateOut,
    OfferingOut,
    RosterOut,
    RosterRowOut,
    RuleIn,
    RuleListOut,
    RuleOut,
    RuleRetireIn,
    SearchHitOut,
    SearchOut,
    SeatLineOut,
    SubjectAssignIn,
    SubjectChangeIn,
    SubjectEndIn,
    SubjectListOut,
    SubjectOut,
    EnrollmentBriefOut,
)
from app.api.students import _ctx, _enrollment_out, _placement_input
from app.authn.models import AuthSession
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.students import eligibility as elig
from app.students import enrollment as enr_svc
from app.students import roster as roster_svc
from app.students import search as search_svc
from app.students import subjects as subj_svc

router = APIRouter(
    prefix="/organizations/{organization_id}/schools/{school_id}",
    tags=["student-academic-operations"],
    dependencies=[Depends(require_session_token), Depends(require_csrf), Depends(bind_workspace_context_header)],
)


# --- search (STU-007) ----------------------------------------------------------------------------------


@router.get("/students/search", response_model=SearchOut)
def search_students(
    organization_id: int,
    school_id: int,
    q: str | None = Query(default=None, max_length=100),
    student_id: int | None = Query(default=None, ge=1),
    admission_no: str | None = Query(default=None, max_length=120),
    gr_no: str | None = Query(default=None, max_length=120),
    academic_year_id: int | None = Query(default=None, ge=1),
    enrollment_status: str | None = Query(default=None, max_length=12),
    class_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1),
    campus_id: int | None = Query(default=None, ge=1),
    record_status: str | None = Query(default=None, max_length=12),
    sort: str = Query(default="name", max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SearchOut:
    ctx = _ctx(session, auth_session, organization_id, "student.search")
    page = search_svc.search_students(
        session, ctx, organization_id, school_id, q=q, student_id=student_id, admission_no=admission_no, gr_no=gr_no,
        academic_year_id=academic_year_id, enrollment_status=enrollment_status, class_id=class_id,
        section_id=section_id, stream_id=stream_id, campus_id=campus_id, record_status=record_status, sort=sort,
        limit=limit, offset=offset,
    )
    return SearchOut(
        total=page.total, limit=limit, offset=offset,
        items=[
            SearchHitOut(
                student_id=h.student_id, full_name=h.full_name, student_status=h.student_status,
                record_status=h.record_status, admission_no=h.admission_no, gr_no=h.gr_no,
                enrollment=EnrollmentBriefOut(**vars(h.enrollment)) if h.enrollment else None,
            )
            for h in page.items
        ],
    )


# --- lifecycle: activate and cancel ----------------------------------------------------------------------


@router.post("/students/{student_id}/enrollments/{student_enrollment_id}/activate", response_model=EnrollmentOut)
def activate_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    payload: EnrollmentActivateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.activate")
    with service_transaction(session):
        view = enr_svc.activate_enrollment(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id,
            expected_row_version=payload.expected_row_version, started_on=payload.started_on,
        )
        return _enrollment_out(view)


@router.post("/students/{student_id}/enrollments/{student_enrollment_id}/cancel", response_model=EnrollmentOut)
def cancel_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    payload: EnrollmentCancelIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EnrollmentOut:
    ctx = _ctx(session, auth_session, organization_id, "student_enrollment.cancel")
    with service_transaction(session):
        view = enr_svc.cancel_enrollment(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id,
            expected_row_version=payload.expected_row_version, reason=payload.reason,
        )
        return _enrollment_out(view)


# --- eligibility (STU-023, STU-028) ----------------------------------------------------------------------


def _eligibility_out(result: elig.Evaluation) -> EligibilityOut:
    return EligibilityOut(
        purpose=result.purpose, disposition=result.disposition, as_of=result.as_of, blocking=result.blocking,
        unverified=result.unverified,
        checks=[EligibilityCheckOut(**vars(c)) for c in result.checks],
    )


@router.post("/students/{student_id}/enrollment-eligibility", response_model=EligibilityOut)
def evaluate_candidate(
    organization_id: int,
    school_id: int,
    student_id: int,
    payload: EligibilityCandidateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EligibilityOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility.evaluate")
    result = elig.evaluate_candidate(
        session, ctx, organization_id, school_id, student_id, academic_year_id=payload.academic_year_id,
        purpose=payload.purpose, on=payload.on,
        placement=_placement_input(payload.placement) if payload.placement else None,
    )
    return _eligibility_out(result)


@router.get("/students/{student_id}/enrollments/{student_enrollment_id}/eligibility", response_model=EligibilityOut)
def evaluate_enrollment(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    on: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EligibilityOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility.evaluate")
    return _eligibility_out(
        elig.evaluate_for_enrollment(session, ctx, organization_id, school_id, student_id, student_enrollment_id, on=on)
    )


def _rule_out(r) -> RuleOut:
    return RuleOut(
        id=r.id, rule_code=r.rule_code, name=r.name, rule_type=r.rule_type, academic_year_id=r.academic_year_id,
        applies_class_code=r.applies_class_code, threshold_years=r.threshold_years,
        reference_class_code=r.reference_class_code, document_category=r.document_category,
        min_verification=r.min_verification, allows_exception=bool(r.allows_exception), status=r.status,
        effective_from=r.effective_from, effective_to=r.effective_to, row_version=r.row_version,
    )


@router.post("/student-eligibility-rules", response_model=RuleOut, status_code=status.HTTP_201_CREATED)
def create_rule(
    organization_id: int,
    school_id: int,
    payload: RuleIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RuleOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility_rule.create")
    with service_transaction(session):
        return _rule_out(elig.create_rule(session, ctx, organization_id, school_id, **payload.model_dump()))


@router.get("/student-eligibility-rules", response_model=RuleListOut)
def list_rules(
    organization_id: int,
    school_id: int,
    include_retired: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RuleListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility_rule.list")
    rows = elig.list_rules(session, ctx, organization_id, school_id, include_retired=include_retired)
    return RuleListOut(items=[_rule_out(r) for r in rows])


@router.post("/student-eligibility-rules/{rule_id}/retire", response_model=RuleOut)
def retire_rule(
    organization_id: int,
    school_id: int,
    rule_id: int,
    payload: RuleRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RuleOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility_rule.retire")
    with service_transaction(session):
        return _rule_out(
            elig.retire_rule(session, ctx, organization_id, school_id, rule_id, expected_row_version=payload.expected_row_version)
        )


def _exception_out(x) -> ExceptionOut:
    return ExceptionOut(
        id=x.id, enrollment_id=x.enrollment_id, rule_id=x.rule_id, original_outcome=x.original_outcome,
        original_reason_code=x.original_reason_code, reason=x.reason, status=x.status,
        granted_by_user_id=x.granted_by_user_id, revoked_by_user_id=x.revoked_by_user_id,
        revoke_reason=x.revoke_reason, created_at=x.created_at, row_version=x.row_version,
    )


@router.post(
    "/students/{student_id}/enrollments/{student_enrollment_id}/eligibility-exceptions",
    response_model=ExceptionOut,
    status_code=status.HTTP_201_CREATED,
)
def grant_exception(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    payload: ExceptionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ExceptionOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility_exception.create")
    with service_transaction(session):
        row = elig.grant_exception(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id,
            rule_id=payload.rule_id, reason=payload.reason,
        )
        return _exception_out(row)


@router.get(
    "/students/{student_id}/enrollments/{student_enrollment_id}/eligibility-exceptions", response_model=ExceptionListOut
)
def list_exceptions(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ExceptionListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility_exception.list")
    rows = elig.list_exceptions(session, ctx, organization_id, school_id, student_id, student_enrollment_id)
    return ExceptionListOut(items=[_exception_out(x) for x in rows])


@router.post(
    "/students/{student_id}/enrollments/{student_enrollment_id}/eligibility-exceptions/{exception_id}/revoke",
    response_model=ExceptionOut,
)
def revoke_exception(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    exception_id: int,
    payload: ExceptionRevokeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ExceptionOut:
    ctx = _ctx(session, auth_session, organization_id, "student_eligibility_exception.revoke")
    with service_transaction(session):
        row = elig.revoke_exception(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id, exception_id,
            expected_row_version=payload.expected_row_version, reason=payload.reason,
        )
        return _exception_out(row)


# --- subjects (STU-022) ---------------------------------------------------------------------------------


def _subject_out(r) -> SubjectOut:
    return SubjectOut(
        id=r.id, enrollment_id=r.enrollment_id, offering_id=r.offering_id, subject_id=r.subject_id,
        selection_kind=r.selection_kind, effective_from=r.effective_from, effective_to=r.effective_to,
        status=r.status, reason=r.reason, replaces_id=r.replaces_id, row_version=r.row_version,
    )


UNRESOLVED_SUBJECT_POLICY = [
    "SUBJECT_COMBINATION_RESTRICTIONS_NOT_CONFIGURED",
    "STANDALONE_MANDATORY_OFFERING_COMPULSION_NOT_CONFIGURED",
]


@router.get(
    "/students/{student_id}/enrollments/{student_enrollment_id}/subjects", response_model=SubjectListOut
)
def list_subjects(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    include_history: bool = Query(default=False),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectListOut:
    ctx = _ctx(session, auth_session, organization_id, "student_subject.list")
    rows = subj_svc.list_subjects(
        session, ctx, organization_id, school_id, student_id, student_enrollment_id, include_history=include_history
    )
    return SubjectListOut(items=[_subject_out(r) for r in rows])


@router.get(
    "/students/{student_id}/enrollments/{student_enrollment_id}/available-subjects",
    response_model=AvailableSubjectsOut,
)
def available_subjects(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> AvailableSubjectsOut:
    ctx = _ctx(session, auth_session, organization_id, "student_subject.available")
    offerings, groups = subj_svc.available_subjects(
        session, ctx, organization_id, school_id, student_id, student_enrollment_id
    )
    return AvailableSubjectsOut(
        offerings=[
            OfferingOut(offering_id=o.id, subject_id=s.id, subject_code=s.subject_code, subject_name=s.name,
                        offering_type=o.offering_type)
            for o, s in offerings
        ],
        groups=[GroupStateOut(**vars(g), required=g.required) for g in groups],
        unresolved_policy=UNRESOLVED_SUBJECT_POLICY,
    )


@router.post(
    "/students/{student_id}/enrollments/{student_enrollment_id}/subjects",
    response_model=SubjectOut,
    status_code=status.HTTP_201_CREATED,
)
def assign_subject(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    payload: SubjectAssignIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectOut:
    ctx = _ctx(session, auth_session, organization_id, "student_subject.assign")
    with service_transaction(session):
        row = subj_svc.assign_subject(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id,
            offering_id=payload.offering_id, effective_from=payload.effective_from,
        )
        return _subject_out(row)


@router.post(
    "/students/{student_id}/enrollments/{student_enrollment_id}/subjects/{subject_enrollment_id}/change",
    response_model=SubjectOut,
    status_code=status.HTTP_201_CREATED,
)
def change_subject(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    subject_enrollment_id: int,
    payload: SubjectChangeIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectOut:
    ctx = _ctx(session, auth_session, organization_id, "student_subject.change")
    with service_transaction(session):
        row = subj_svc.change_subject(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id, subject_enrollment_id,
            offering_id=payload.offering_id, expected_row_version=payload.expected_row_version,
            effective_from=payload.effective_from, reason=payload.reason,
        )
        return _subject_out(row)


@router.post(
    "/students/{student_id}/enrollments/{student_enrollment_id}/subjects/{subject_enrollment_id}/end",
    response_model=SubjectOut,
)
def end_subject(
    organization_id: int,
    school_id: int,
    student_id: int,
    student_enrollment_id: int,
    subject_enrollment_id: int,
    payload: SubjectEndIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SubjectOut:
    ctx = _ctx(session, auth_session, organization_id, "student_subject.end")
    with service_transaction(session):
        row = subj_svc.end_subject(
            session, ctx, organization_id, school_id, student_id, student_enrollment_id, subject_enrollment_id,
            expected_row_version=payload.expected_row_version, effective_to=payload.effective_to, reason=payload.reason,
        )
        return _subject_out(row)


# --- capacity and rosters (STU-023, STU-025) -------------------------------------------------------------


@router.get("/academic-years/{year_id}/student-capacity", response_model=CapacityOut)
def student_capacity(
    organization_id: int,
    school_id: int,
    year_id: int,
    class_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    campus_id: int | None = Query(default=None, ge=1),
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> CapacityOut:
    ctx = _ctx(session, auth_session, organization_id, "student_capacity.view")
    rep = roster_svc.capacity_report(
        session, ctx, organization_id, school_id, year_id, class_id=class_id, stream_id=stream_id,
        section_id=section_id, campus_id=campus_id, as_of=as_of,
    )
    return CapacityOut(
        academic_year_id=rep.academic_year_id, as_of=rep.as_of, advisory=rep.advisory, policy=rep.policy,
        lines=[
            SeatLineOut(scope_level=l.scope_level, scope_ref_id=l.scope_ref_id, campus_id=l.campus_id, plan_id=l.plan_id,
                        approved_capacity=l.approved_capacity, occupied=l.occupied, reserved=l.reserved,
                        available=l.available, enforced=l.enforced)
            for l in rep.lines
        ],
    )


@router.get("/academic-years/{year_id}/student-roster", response_model=RosterOut)
def student_roster(
    organization_id: int,
    school_id: int,
    year_id: int,
    as_of: date | None = Query(default=None),
    lifecycle: str = Query(default="EFFECTIVE", max_length=12),
    class_id: int | None = Query(default=None, ge=1),
    stream_id: int | None = Query(default=None, ge=1),
    section_id: int | None = Query(default=None, ge=1),
    campus_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> RosterOut:
    ctx = _ctx(session, auth_session, organization_id, "student_roster.view")
    page = roster_svc.roster(
        session, ctx, organization_id, school_id, year_id, as_of=as_of, lifecycle=lifecycle, class_id=class_id,
        stream_id=stream_id, section_id=section_id, campus_id=campus_id, limit=limit, offset=offset,
    )
    return RosterOut(
        academic_year_id=page.academic_year_id, as_of=page.as_of, lifecycle=page.lifecycle, total=page.total,
        limit=limit, offset=offset, items=[RosterRowOut(**vars(r)) for r in page.items],
    )
