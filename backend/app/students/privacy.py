"""Student consent and privacy requests (STU-026), and the masking rule for guardian contact details (STU-020).

Principles kept here:

* Consent is one ground among several. A *purpose* carries the ground the institution configured for it
  (consent, legal obligation, public function, ...). Only a purpose configured with the ``CONSENT`` ground makes a
  recorded consent a condition of the operation it covers (``evaluate_purpose``); for any other ground the answer is
  "allowed under the configured ground", never "consent given". The system records what the institution configured;
  it does not conclude what the law requires.
* A consent decision is a row. A change or withdrawal adds a row and marks the earlier one superseded; nothing is
  edited or deleted, and a withdrawal does not delete any retained data.
* A privacy request is a workflow with a verification step, a recorded decision with reasons, and completion
  evidence. This system never deletes anything: an erasure assessment can end only in retention, rejection or referral,
  and the assessment text names the holds and policies that applied.
* Audit payloads carry ids, statuses and counts, never the details of a request or a person's data.
"""

from __future__ import annotations

import secrets
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.students._scope import begin, visible_student
from app.students.governance_models import (
    CONSENT_DECISIONS,
    CONSENT_GIVERS,
    DISPOSITIONS,
    LAWFUL_BASES,
    REQUEST_CATEGORIES,
    StudentConsentDecision,
    StudentPrivacyRequest,
    StudentPrivacyRequestEvent,
    StudentProcessingPurpose,
    StudentRetentionHold,
    StudentRetentionPolicy,
)
from app.students.relationship_models import StudentGuardianRelationship
from app.students.service import _clean, _school_today, _utcnow

CONSENT_VIEW = "student_consent.view"
CONSENT_RECORD = "student_consent.record"
CONSENT_CONFIGURE = "student_consent.configure"
PRIVACY_VIEW = "student_privacy.view"
PRIVACY_SUBMIT = "student_privacy.submit"
PRIVACY_REVIEW = "student_privacy.review"
PRIVACY_APPROVE = "student_privacy.approve"
# Outcomes that need a second person: they refuse, retain or only partly meet the request, and any erasure assessment.
CONSEQUENTIAL_DISPOSITIONS = frozenset({"REJECTED", "RETAINED_UNDER_POLICY", "PARTIALLY_FULFILLED"})
CONTACT_VIEW = "student_relationship.contact_view"


# --- guardian contact masking (STU-020) -------------------------------------------------------------------------------


def mask_phone(value: str | None) -> str | None:
    if not value:
        return value
    digits = [c for c in value if c.isdigit()]
    return "*" * max(len(digits) - 2, 0) + "".join(digits[-2:]) if digits else "*"


def mask_email(value: str | None) -> str | None:
    if not value or "@" not in value:
        return value
    local, domain = value.rsplit("@", 1)
    return f"{local[:1]}***@{domain}"


def can_see_contacts(session: Session, ctx: AuthContext, school_id: int) -> bool:
    """Contact details are shown unmasked only to a holder of the separate contact-view permission."""
    from app.authz.access import resolve

    return resolve(session, ctx).allows(CONTACT_VIEW, school_id)


# --- purposes ---------------------------------------------------------------------------------------------------------


def create_purpose(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    purpose_code: str,
    description: str,
    lawful_basis: str,
    policy_reference: str,
    notice_version: str | None,
    trust_wide: bool = False,
) -> StudentProcessingPurpose:
    _, access = begin(session, ctx, organization_id, school_id, CONSENT_CONFIGURE, write=True)
    if trust_wide and CONSENT_CONFIGURE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can configure a trust-wide purpose.")
    if lawful_basis not in LAWFUL_BASES:
        raise InvalidInput("lawful_basis is not a recognised ground.")
    row = StudentProcessingPurpose(
        organization_id=organization_id, school_id=None if trust_wide else school_id,
        purpose_code=_clean(purpose_code, "purpose_code", 64, required=True).upper().replace(" ", "_"),
        description=_clean(description, "description", 300, required=True), lawful_basis=lawful_basis,
        policy_reference=_clean(policy_reference, "policy_reference", 160, required=True),
        notice_version=_clean(notice_version, "notice_version", 40), status="ACTIVE",
        created_by_user_id=ctx.actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise CodedConflict("That purpose code is already configured.", reason="PURPOSE_EXISTS") from exc
    tenant_event(
        session, ctx, "student_processing_purpose.created", row,
        changes={"lawful_basis": lawful_basis, "trust_wide": trust_wide}, school_id=school_id,
    )
    return row


def _purposes(school_id: int):
    return (StudentProcessingPurpose.school_id == school_id) | StudentProcessingPurpose.school_id.is_(None)


def list_purposes(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> list[StudentProcessingPurpose]:
    begin(session, ctx, organization_id, school_id, (CONSENT_VIEW, CONSENT_CONFIGURE))
    return list(
        session.scalars(
            select(StudentProcessingPurpose)
            .where(StudentProcessingPurpose.organization_id == organization_id, _purposes(school_id))
            .order_by(StudentProcessingPurpose.purpose_code, StudentProcessingPurpose.id)
        )
    )


def retire_purpose(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, purpose_id: int
) -> StudentProcessingPurpose:
    _, access = begin(session, ctx, organization_id, school_id, CONSENT_CONFIGURE, write=True)
    purpose = _purpose(session, organization_id, school_id, purpose_id, for_update=True)
    if purpose.school_id is None and CONSENT_CONFIGURE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can retire a trust-wide purpose.")
    if purpose.status != "RETIRED":
        purpose.status = "RETIRED"
        session.flush()
        tenant_event(session, ctx, "student_processing_purpose.retired", purpose, school_id=school_id)
    return purpose


def _purpose(session, organization_id, school_id, purpose_id, *, for_update=False) -> StudentProcessingPurpose:
    query = select(StudentProcessingPurpose).where(
        StudentProcessingPurpose.organization_id == organization_id,
        StudentProcessingPurpose.id == purpose_id,
        _purposes(school_id),
    )
    if for_update:
        query = query.with_for_update()
    purpose = session.scalar(query)
    if purpose is None:
        raise NotFound("Purpose not found.")
    return purpose


# --- consent ----------------------------------------------------------------------------------------------------------


def record_consent(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    purpose_id: int,
    decision: str,
    given_by_kind: str,
    representative_person_id: int | None,
    notice_version: str | None,
    evidence_reference: str | None,
    reason: str | None,
    decided_on: date | None,
) -> StudentConsentDecision:
    school, _ = begin(session, ctx, organization_id, school_id, CONSENT_RECORD, write=True, confined=True)
    if decision not in CONSENT_DECISIONS or given_by_kind not in CONSENT_GIVERS:
        raise InvalidInput("decision or given_by_kind is not recognised.")
    student = visible_student(session, organization_id, school_id, student_id, for_update=True)
    purpose = _purpose(session, organization_id, school_id, purpose_id)
    if purpose.status != "ACTIVE" and decision != "WITHDRAWN":
        raise CodedConflict("The purpose is retired.", reason="PURPOSE_RETIRED")
    day = decided_on or _school_today(school)
    if day > _school_today(school):
        raise InvalidInput("decided_on cannot be in the future.")
    _check_representative(session, organization_id, student.id, given_by_kind, representative_person_id)
    clean_reason = _clean(reason, "reason", 240)
    if decision == "WITHDRAWN" and clean_reason is None:
        raise InvalidInput("A withdrawal needs a reason.")
    live = session.scalar(
        select(StudentConsentDecision).where(
            StudentConsentDecision.organization_id == organization_id,
            StudentConsentDecision.student_id == student.id,
            StudentConsentDecision.purpose_id == purpose.id,
            StudentConsentDecision.superseded_at.is_(None),
        ).with_for_update()
    )
    if decision == "WITHDRAWN" and (live is None or live.decision != "GRANTED"):
        raise CodedConflict("There is no consent to withdraw.", reason="CONSENT_NOT_GIVEN")
    if live is not None and live.decision == decision and decision != "GRANTED":
        raise CodedConflict("This decision is already recorded.", reason="CONSENT_UNCHANGED")
    version = (
        session.scalar(
            select(func.coalesce(func.max(StudentConsentDecision.version_number), 0)).where(
                StudentConsentDecision.organization_id == organization_id,
                StudentConsentDecision.student_id == student.id,
                StudentConsentDecision.purpose_id == purpose.id,
            )
        )
        + 1
    )
    if live is not None:
        live.superseded_at = _utcnow()
        session.flush()
    row = StudentConsentDecision(
        organization_id=organization_id, school_id=school_id, student_id=student.id, purpose_id=purpose.id,
        version_number=version, decision=decision, given_by_kind=given_by_kind,
        representative_person_id=representative_person_id,
        notice_version=_clean(notice_version, "notice_version", 40) or purpose.notice_version,
        evidence_reference=_clean(evidence_reference, "evidence_reference", 160), reason=clean_reason,
        decided_on=day, recorded_by_user_id=ctx.actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise CodedConflict("The consent was changed at the same time; try again.", reason="CONSENT_RACE") from exc
    tenant_event(
        session, ctx, "student_consent_decision.recorded", row,
        changes={"purpose_id": purpose.id, "decision": decision, "version": version}, school_id=school_id,
    )
    return row


def _check_representative(session, organization_id, student_id, kind, person_id) -> None:
    if kind == "STUDENT":
        if person_id is not None:
            raise InvalidInput("representative_person_id applies only to a guardian or representative.")
        return
    if person_id is None:
        raise InvalidInput("A guardian or representative must be named.")
    linked = session.scalar(
        select(StudentGuardianRelationship.id).where(
            StudentGuardianRelationship.organization_id == organization_id,
            StudentGuardianRelationship.student_id == student_id,
            StudentGuardianRelationship.person_id == person_id,
        ).limit(1)
    )
    if linked is None:
        raise InvalidInput("The representative is not a recorded guardian of the student.")


def list_consents(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int,
    *, purpose_id: int | None = None,
) -> list[StudentConsentDecision]:
    begin(session, ctx, organization_id, school_id, CONSENT_VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    query = select(StudentConsentDecision).where(
        StudentConsentDecision.organization_id == organization_id,
        StudentConsentDecision.student_id == student.id,
        StudentConsentDecision.school_id == school_id,
    )
    if purpose_id:
        query = query.where(StudentConsentDecision.purpose_id == purpose_id)
    return list(session.scalars(query.order_by(StudentConsentDecision.purpose_id, StudentConsentDecision.version_number)))


def evaluate_purpose(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int, purpose_code: str
) -> dict[str, Any]:
    """May this purpose proceed for the student on the ground the institution configured?"""
    begin(session, ctx, organization_id, school_id, CONSENT_VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    code = purpose_code.strip().upper().replace(" ", "_")
    # A school's own configuration wins over a trust-wide one.
    purposes = session.scalars(
        select(StudentProcessingPurpose).where(
            StudentProcessingPurpose.organization_id == organization_id,
            StudentProcessingPurpose.purpose_code == code, _purposes(school_id),
        )
    ).all()
    purpose = next((p for p in purposes if p.school_id == school_id), None) or next(iter(purposes), None)
    if purpose is None:
        return {"purpose_code": code, "allowed": False, "ground": None, "reason_code": "PURPOSE_NOT_CONFIGURED"}
    if purpose.status != "ACTIVE":
        return {"purpose_code": code, "allowed": False, "ground": purpose.lawful_basis, "reason_code": "PURPOSE_RETIRED"}
    if purpose.lawful_basis != "CONSENT":
        return {"purpose_code": code, "allowed": True, "ground": purpose.lawful_basis,
                "reason_code": "CONFIGURED_GROUND_NOT_CONSENT"}
    live = session.scalar(
        select(StudentConsentDecision).where(
            StudentConsentDecision.organization_id == organization_id,
            StudentConsentDecision.student_id == student.id,
            StudentConsentDecision.purpose_id == purpose.id,
            StudentConsentDecision.superseded_at.is_(None),
        )
    )
    if live is None:
        reason = "CONSENT_NOT_RECORDED"
    else:
        reason = {"GRANTED": "CONSENT_GRANTED", "DECLINED": "CONSENT_DECLINED", "WITHDRAWN": "CONSENT_WITHDRAWN"}[
            live.decision
        ]
    return {"purpose_code": code, "allowed": reason == "CONSENT_GRANTED", "ground": "CONSENT", "reason_code": reason}


# --- privacy requests -------------------------------------------------------------------------------------------------


def _event(session, request: StudentPrivacyRequest, ctx, to_status: str, from_status: str | None, note=None) -> None:
    session.add(
        StudentPrivacyRequestEvent(
            organization_id=request.organization_id, request_id=request.id, from_status=from_status,
            to_status=to_status, actor_user_id=ctx.actor_user_id, note=_clean(note, "note", 300),
        )
    )


def submit_request(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    student_id: int,
    *,
    category: str,
    requester_kind: str,
    requester_person_id: int | None,
    details: str,
) -> StudentPrivacyRequest:
    begin(session, ctx, organization_id, school_id, PRIVACY_SUBMIT, write=True, confined=True)
    if category not in REQUEST_CATEGORIES:
        raise InvalidInput("category is not recognised.")
    if requester_kind not in CONSENT_GIVERS:
        raise InvalidInput("requester_kind is not recognised.")
    student = visible_student(session, organization_id, school_id, student_id)
    _check_representative(session, organization_id, student.id, requester_kind, requester_person_id)
    text = _clean(details, "details", 2000, required=True)
    for _ in range(5):
        reference = "PR-" + secrets.token_hex(4).upper()
        request = StudentPrivacyRequest(
            organization_id=organization_id, school_id=school_id, student_id=student.id, reference=reference,
            category=category, requester_kind=requester_kind, requester_person_id=requester_person_id,
            details=text, status="SUBMITTED", submitted_by_user_id=ctx.actor_user_id,
        )
        try:
            with session.begin_nested():
                session.add(request)
                session.flush()
            break
        except IntegrityError:
            continue
    else:
        raise CodedConflict("Could not allocate a reference; try again.", reason="REFERENCE_RACE")
    _event(session, request, ctx, "SUBMITTED", None)
    session.flush()
    tenant_event(
        session, ctx, "student_privacy_request.submitted", request,
        changes={"category": category, "requester_kind": requester_kind}, school_id=school_id,
    )
    return request


def _request(session, organization_id, school_id, request_id, *, for_update=False) -> StudentPrivacyRequest:
    query = select(StudentPrivacyRequest).where(
        StudentPrivacyRequest.organization_id == organization_id,
        StudentPrivacyRequest.school_id == school_id,
        StudentPrivacyRequest.id == request_id,
    )
    if for_update:
        query = query.with_for_update()
    request = session.scalar(query)
    if request is None:
        raise NotFound("Privacy request not found.")
    return request


def get_request(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int
) -> StudentPrivacyRequest:
    begin(session, ctx, organization_id, school_id, PRIVACY_VIEW)
    return _request(session, organization_id, school_id, request_id)


def list_requests(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int,
    *, status: str | None, student_id: int | None, limit: int, offset: int,
) -> list[StudentPrivacyRequest]:
    begin(session, ctx, organization_id, school_id, PRIVACY_VIEW)
    query = select(StudentPrivacyRequest).where(
        StudentPrivacyRequest.organization_id == organization_id, StudentPrivacyRequest.school_id == school_id
    )
    if status:
        query = query.where(StudentPrivacyRequest.status == status)
    if student_id:
        query = query.where(StudentPrivacyRequest.student_id == student_id)
    return list(session.scalars(query.order_by(StudentPrivacyRequest.id.desc()).limit(limit).offset(offset)))


def request_events(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int
) -> list[StudentPrivacyRequestEvent]:
    begin(session, ctx, organization_id, school_id, PRIVACY_VIEW)
    request = _request(session, organization_id, school_id, request_id)
    return list(
        session.scalars(
            select(StudentPrivacyRequestEvent)
            .where(
                StudentPrivacyRequestEvent.organization_id == organization_id,
                StudentPrivacyRequestEvent.request_id == request.id,
            )
            .order_by(StudentPrivacyRequestEvent.id)
        )
    )


def _step(request: StudentPrivacyRequest, expected_row_version: int, allowed: tuple[str, ...]) -> None:
    if request.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if request.status not in allowed:
        raise CodedConflict(
            f"The request is {request.status}; this step needs {' or '.join(allowed)}.", reason="REQUEST_STATE"
        )


def verify_request(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int,
    *, verification_reference: str, expected_row_version: int,
) -> StudentPrivacyRequest:
    begin(session, ctx, organization_id, school_id, PRIVACY_REVIEW, write=True)
    request = _request(session, organization_id, school_id, request_id, for_update=True)
    _step(request, expected_row_version, ("SUBMITTED",))
    request.verification_reference = _clean(verification_reference, "verification_reference", 160, required=True)
    request.verified_by_user_id, request.verified_at, request.status = ctx.actor_user_id, _utcnow(), "VERIFIED"
    _event(session, request, ctx, "VERIFIED", "SUBMITTED")
    session.flush()
    tenant_event(session, ctx, "student_privacy_request.verified", request, school_id=school_id)
    return request


def retention_assessment(session: Session, organization_id: int, school_id: int, student_id: int) -> str:
    holds = session.scalar(
        select(func.count()).select_from(StudentRetentionHold).where(
            StudentRetentionHold.organization_id == organization_id,
            StudentRetentionHold.student_id == student_id, StudentRetentionHold.status == "ACTIVE",
        )
    )
    policies = session.scalar(
        select(func.count()).select_from(StudentRetentionPolicy).where(
            StudentRetentionPolicy.organization_id == organization_id, StudentRetentionPolicy.status == "ACTIVE",
            (StudentRetentionPolicy.school_id == school_id) | StudentRetentionPolicy.school_id.is_(None),
        )
    )
    return f"active_holds={holds}; active_retention_policies={policies}; deletion_available=false"


def decide_request(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int,
    *, disposition: str, reason: str, expected_row_version: int,
) -> StudentPrivacyRequest:
    begin(session, ctx, organization_id, school_id, PRIVACY_REVIEW, write=True)
    if disposition not in DISPOSITIONS:
        raise InvalidInput("disposition is not recognised.")
    request = _request(session, organization_id, school_id, request_id, for_update=True)
    _step(request, expected_row_version, ("VERIFIED",))
    if request.category == "ERASURE_ASSESSMENT" and disposition in ("FULFILLED", "PARTIALLY_FULFILLED"):
        raise CodedConflict(
            "This system never deletes student data; an erasure assessment ends in retention, rejection or referral.",
            reason="ERASURE_NOT_AUTOMATED",
        )
    request.disposition = disposition
    request.decision_reason = _clean(reason, "reason", 500, required=True)
    request.retention_assessment = retention_assessment(session, organization_id, school_id, request.student_id)
    now = _utcnow()
    request.prepared_by_user_id, request.prepared_at = ctx.actor_user_id, now
    consequential = request.category == "ERASURE_ASSESSMENT" or disposition in CONSEQUENTIAL_DISPOSITIONS
    request.requires_approval = consequential
    if consequential:  # a different, authorized person makes the final decision
        request.status = "DECISION_PROPOSED"
        _event(session, request, ctx, "DECISION_PROPOSED", "VERIFIED", note=disposition)
        action = "student_privacy_request.decision_proposed"
    else:
        request.decided_by_user_id, request.decided_at, request.status = ctx.actor_user_id, now, "DECIDED"
        _event(session, request, ctx, "DECIDED", "VERIFIED", note=disposition)
        action = "student_privacy_request.decided"
    session.flush()
    tenant_event(session, ctx, action, request, changes={"disposition": disposition}, school_id=school_id)
    return request


def approve_decision(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int,
    *, note: str | None, expected_row_version: int,
) -> StudentPrivacyRequest:
    """The independent approval of a consequential decision. The person who prepared it cannot approve it."""
    begin(session, ctx, organization_id, school_id, PRIVACY_APPROVE, write=True)
    request = _request(session, organization_id, school_id, request_id, for_update=True)
    _step(request, expected_row_version, ("DECISION_PROPOSED",))
    if request.prepared_by_user_id == ctx.actor_user_id:
        raise CodedConflict("A decision cannot be approved by the person who prepared it.", reason="SELF_APPROVAL")
    now = _utcnow()
    request.approved_by_user_id, request.approved_at = ctx.actor_user_id, now
    request.approval_note = _clean(note, "note", 300)
    request.decided_by_user_id, request.decided_at, request.status = ctx.actor_user_id, now, "DECIDED"
    _event(session, request, ctx, "DECIDED", "DECISION_PROPOSED", note=request.disposition)
    session.flush()
    tenant_event(
        session, ctx, "student_privacy_request.decision_approved", request,
        changes={"disposition": request.disposition}, school_id=school_id,
    )
    return request


def return_decision(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int,
    *, note: str, expected_row_version: int,
) -> StudentPrivacyRequest:
    """The approver sends a proposed decision back for rework; nothing is decided and the proposal stays in the log."""
    begin(session, ctx, organization_id, school_id, PRIVACY_APPROVE, write=True)
    request = _request(session, organization_id, school_id, request_id, for_update=True)
    _step(request, expected_row_version, ("DECISION_PROPOSED",))
    if request.prepared_by_user_id == ctx.actor_user_id:
        raise CodedConflict("A decision cannot be returned by the person who prepared it.", reason="SELF_APPROVAL")
    clean = _clean(note, "note", 300, required=True)
    request.disposition = request.decision_reason = request.retention_assessment = None
    request.prepared_by_user_id = request.prepared_at = None
    request.requires_approval = False
    request.status = "VERIFIED"
    _event(session, request, ctx, "VERIFIED", "DECISION_PROPOSED", note=clean)
    session.flush()
    tenant_event(session, ctx, "student_privacy_request.decision_returned", request, school_id=school_id)
    return request


def complete_request(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int,
    *, completion_evidence: str, expected_row_version: int,
) -> StudentPrivacyRequest:
    begin(session, ctx, organization_id, school_id, PRIVACY_REVIEW, write=True)
    request = _request(session, organization_id, school_id, request_id, for_update=True)
    _step(request, expected_row_version, ("DECIDED",))
    request.completion_evidence = _clean(completion_evidence, "completion_evidence", 240, required=True)
    request.completed_by_user_id, request.completed_at, request.status = ctx.actor_user_id, _utcnow(), "COMPLETED"
    _event(session, request, ctx, "COMPLETED", "DECIDED")
    session.flush()
    tenant_event(session, ctx, "student_privacy_request.completed", request, school_id=school_id)
    return request


def withdraw_request(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, request_id: int,
    *, note: str | None, expected_row_version: int,
) -> StudentPrivacyRequest:
    begin(session, ctx, organization_id, school_id, PRIVACY_SUBMIT, write=True)
    request = _request(session, organization_id, school_id, request_id, for_update=True)
    _step(request, expected_row_version, ("SUBMITTED", "VERIFIED", "DECISION_PROPOSED"))
    previous, request.status = request.status, "WITHDRAWN"
    _event(session, request, ctx, "WITHDRAWN", previous, note=note)
    session.flush()
    tenant_event(session, ctx, "student_privacy_request.withdrawn", request, school_id=school_id)
    return request
