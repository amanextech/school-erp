"""Retention policy foundation (STU-026): versioned policies, holds and expiry *evaluation*.

This module decides nothing about law and removes nothing. A policy is the institution's own rule for one category
of student data (basis text, a number of days, which event starts the clock) and becomes active only with the
reference of whoever approved it; no statutory period is built in. ``evaluate_retention`` reports, per category,
whether the retention period has run out and whether a legal or institutional hold stops it from being acted on.
Acting on an expiry (archiving, anonymising, deleting) is a separate, not yet approved workflow.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.errors import CodedConflict, ConcurrentUpdate, InvalidInput, NotFound
from app.students._scope import begin, visible_student
from app.students.governance_models import (
    CLOCK_STARTS,
    DATA_CATEGORIES,
    StudentRetentionHold,
    StudentRetentionPolicy,
)
from app.students.models import Student, StudentSchoolRecord
from app.students.service import _clean, _school_today, _utcnow

VIEW = "student_retention.view"
MANAGE = "student_retention.manage"
APPROVE = "student_retention.approve"


def create_policy(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    data_category: str,
    retention_basis: str,
    retention_days: int | None,
    clock_start: str,
    effective_from: date,
    effective_to: date | None,
    trust_wide: bool = False,
) -> StudentRetentionPolicy:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    if trust_wide and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can configure a trust-wide policy.")
    if data_category not in DATA_CATEGORIES or clock_start not in CLOCK_STARTS:
        raise InvalidInput("data_category or clock_start is not recognised.")
    if retention_days is not None and retention_days < 1:
        raise InvalidInput("retention_days must be at least 1.")
    if effective_to is not None and effective_to < effective_from:
        raise InvalidInput("effective_to cannot be before effective_from.")
    scope = None if trust_wide else school_id
    version = (
        session.scalar(
            select(func.coalesce(func.max(StudentRetentionPolicy.policy_version), 0)).where(
                StudentRetentionPolicy.organization_id == organization_id,
                StudentRetentionPolicy.scope_key == (scope or 0),
                StudentRetentionPolicy.data_category == data_category,
            )
        )
        + 1
    )
    row = StudentRetentionPolicy(
        organization_id=organization_id, school_id=scope, data_category=data_category, policy_version=version,
        retention_basis=_clean(retention_basis, "retention_basis", 240, required=True),
        retention_days=retention_days, clock_start=clock_start, effective_from=effective_from,
        effective_to=effective_to, status="DRAFT", created_by_user_id=ctx.actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError as exc:
        raise CodedConflict("Another version was created at the same time; try again.", reason="POLICY_RACE") from exc
    tenant_event(
        session, ctx, "student_retention_policy.created", row,
        changes={"category": data_category, "version": version}, school_id=school_id,
    )
    return row


def _policy(session, organization_id, school_id, policy_id, *, for_update=False) -> StudentRetentionPolicy:
    query = select(StudentRetentionPolicy).where(
        StudentRetentionPolicy.organization_id == organization_id,
        StudentRetentionPolicy.id == policy_id,
        or_(StudentRetentionPolicy.school_id == school_id, StudentRetentionPolicy.school_id.is_(None)),
    )
    if for_update:
        query = query.with_for_update()
    policy = session.scalar(query)
    if policy is None:
        raise NotFound("Retention policy not found.")
    return policy


def activate_policy(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, policy_id: int,
    *, approval_reference: str, expected_row_version: int,
) -> StudentRetentionPolicy:
    """Make a draft the one active version of its scope and category; the version it replaces is retired.

    Approval is its own permission and its own person: whoever prepared the version cannot approve it, and a
    rejected version can only be replaced by a new, separately approved one."""
    _, access = begin(session, ctx, organization_id, school_id, APPROVE, write=True)
    policy = _policy(session, organization_id, school_id, policy_id, for_update=True)
    if policy.school_id is None and not access.independent_allows(APPROVE, None):
        raise InvalidInput("Only a trust-level administrator can activate a trust-wide policy.")
    if policy.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if policy.status != "DRAFT":
        raise CodedConflict("Only a draft policy can be activated.", reason="POLICY_STATE")
    if policy.created_by_user_id == ctx.actor_user_id:
        raise CodedConflict("A policy cannot be approved by the person who prepared it.", reason="SELF_APPROVAL")
    previous = session.scalar(
        select(StudentRetentionPolicy).where(
            StudentRetentionPolicy.organization_id == organization_id,
            StudentRetentionPolicy.scope_key == policy.scope_key,
            StudentRetentionPolicy.data_category == policy.data_category,
            StudentRetentionPolicy.status == "ACTIVE",
        ).with_for_update()
    )
    if previous is not None:
        previous.status = "RETIRED"
        session.flush()
    policy.status = "ACTIVE"
    policy.approval_reference = _clean(approval_reference, "approval_reference", 160, required=True)
    policy.approved_by_user_id, policy.approved_at = ctx.actor_user_id, _utcnow()
    session.flush()
    tenant_event(
        session, ctx, "student_retention_policy.activated", policy,
        changes={"version": policy.policy_version, "replaced_version": previous.policy_version if previous else None},
        school_id=school_id,
    )
    return policy


def reject_policy(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, policy_id: int,
    *, reason: str, expected_row_version: int,
) -> StudentRetentionPolicy:
    """An approver turns a draft down. It can never be activated; the preparer revises it as a new version."""
    _, access = begin(session, ctx, organization_id, school_id, APPROVE, write=True)
    policy = _policy(session, organization_id, school_id, policy_id, for_update=True)
    if policy.school_id is None and not access.independent_allows(APPROVE, None):
        raise InvalidInput("Only a trust-level administrator can reject a trust-wide policy.")
    if policy.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if policy.status != "DRAFT":
        raise CodedConflict("Only a draft policy can be rejected.", reason="POLICY_STATE")
    if policy.created_by_user_id == ctx.actor_user_id:
        raise CodedConflict("A policy cannot be rejected by the person who prepared it.", reason="SELF_APPROVAL")
    policy.rejection_reason = _clean(reason, "reason", 240, required=True)
    policy.rejected_by_user_id, policy.rejected_at, policy.status = ctx.actor_user_id, _utcnow(), "REJECTED"
    session.flush()
    tenant_event(
        session, ctx, "student_retention_policy.rejected", policy, changes={"version": policy.policy_version},
        school_id=school_id,
    )
    return policy


def retire_policy(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, policy_id: int,
    *, expected_row_version: int,
) -> StudentRetentionPolicy:
    _, access = begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    policy = _policy(session, organization_id, school_id, policy_id, for_update=True)
    if policy.school_id is None and MANAGE not in access.tenant:
        raise InvalidInput("Only a trust-level administrator can retire a trust-wide policy.")
    if policy.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if policy.status != "ACTIVE":
        raise CodedConflict("Only an active policy can be retired.", reason="POLICY_STATE")
    policy.status = "RETIRED"
    session.flush()
    tenant_event(session, ctx, "student_retention_policy.retired", policy, school_id=school_id)
    return policy


def list_policies(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, status: str | None = None
) -> list[StudentRetentionPolicy]:
    begin(session, ctx, organization_id, school_id, VIEW)
    query = select(StudentRetentionPolicy).where(
        StudentRetentionPolicy.organization_id == organization_id,
        or_(StudentRetentionPolicy.school_id == school_id, StudentRetentionPolicy.school_id.is_(None)),
    )
    if status:
        query = query.where(StudentRetentionPolicy.status == status)
    return list(
        session.scalars(
            query.order_by(StudentRetentionPolicy.data_category, StudentRetentionPolicy.scope_key,
                           StudentRetentionPolicy.policy_version)
        )
    )


# --- holds --------------------------------------------------------------------------------------------------------------


def place_hold(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int,
    *, hold_kind: str, reason: str, reference: str | None,
) -> StudentRetentionHold:
    begin(session, ctx, organization_id, school_id, MANAGE, write=True, confined=True)
    if hold_kind not in ("LEGAL", "INSTITUTIONAL"):
        raise InvalidInput("hold_kind must be LEGAL or INSTITUTIONAL.")
    student = visible_student(session, organization_id, school_id, student_id)
    row = StudentRetentionHold(
        organization_id=organization_id, school_id=school_id, student_id=student.id, hold_kind=hold_kind,
        reason=_clean(reason, "reason", 240, required=True), reference=_clean(reference, "reference", 160),
        status="ACTIVE", placed_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(session, ctx, "student_retention_hold.placed", row, changes={"kind": hold_kind}, school_id=school_id)
    return row


def release_hold(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, hold_id: int,
    *, reason: str, expected_row_version: int,
) -> StudentRetentionHold:
    begin(session, ctx, organization_id, school_id, MANAGE, write=True)
    hold = session.scalar(
        select(StudentRetentionHold).where(
            StudentRetentionHold.organization_id == organization_id,
            StudentRetentionHold.school_id == school_id, StudentRetentionHold.id == hold_id,
        ).with_for_update()
    )
    if hold is None:
        raise NotFound("Hold not found.")
    if hold.row_version != expected_row_version:
        raise ConcurrentUpdate("The record was changed by someone else.")
    if hold.status != "ACTIVE":
        raise CodedConflict("The hold is already released.", reason="HOLD_RELEASED")
    hold.status, hold.released_by_user_id, hold.released_at = "RELEASED", ctx.actor_user_id, _utcnow()
    hold.release_reason = _clean(reason, "reason", 240, required=True)
    session.flush()
    tenant_event(session, ctx, "student_retention_hold.released", hold, school_id=school_id)
    return hold


def list_holds(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int
) -> list[StudentRetentionHold]:
    begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    return list(
        session.scalars(
            select(StudentRetentionHold).where(
                StudentRetentionHold.organization_id == organization_id,
                StudentRetentionHold.school_id == school_id, StudentRetentionHold.student_id == student.id,
            ).order_by(StudentRetentionHold.id)
        )
    )


# --- evaluation (never acts) ---------------------------------------------------------------------------------------------


def _effective_policies(session, organization_id, school_id, as_of) -> dict[str, StudentRetentionPolicy]:
    """Per category the policy in force: the school's own, else the trust-wide one."""
    rows = session.scalars(
        select(StudentRetentionPolicy).where(
            StudentRetentionPolicy.organization_id == organization_id,
            StudentRetentionPolicy.status == "ACTIVE",
            StudentRetentionPolicy.effective_from <= as_of,
            or_(StudentRetentionPolicy.effective_to.is_(None), StudentRetentionPolicy.effective_to >= as_of),
            or_(StudentRetentionPolicy.school_id == school_id, StudentRetentionPolicy.school_id.is_(None)),
        )
    ).all()
    chosen: dict[str, StudentRetentionPolicy] = {}
    for p in sorted(rows, key=lambda r: r.school_id is not None):  # school-specific last, so it wins
        chosen[p.data_category] = p
    return chosen


def _clock(session, organization_id, school_id, student: Student, clock_start: str) -> date | None:
    if clock_start == "STUDENT_CREATION":
        return student.created_at.date()
    live = session.scalar(
        select(StudentSchoolRecord.id).where(
            StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student.id, StudentSchoolRecord.ended_on.is_(None),
        ).limit(1)
    )
    if live is not None:
        return None  # still at the school: the clock has not started
    return session.scalar(
        select(func.max(StudentSchoolRecord.ended_on)).where(
            StudentSchoolRecord.organization_id == organization_id, StudentSchoolRecord.school_id == school_id,
            StudentSchoolRecord.student_id == student.id,
        )
    )


def evaluate_retention(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, student_id: int,
    *, as_of: date | None = None,
) -> dict[str, Any]:
    school, _ = begin(session, ctx, organization_id, school_id, VIEW, confined=True)
    student = visible_student(session, organization_id, school_id, student_id)
    day = as_of or _school_today(school)
    holds = session.scalar(
        select(func.count()).select_from(StudentRetentionHold).where(
            StudentRetentionHold.organization_id == organization_id,
            StudentRetentionHold.student_id == student.id, StudentRetentionHold.status == "ACTIVE",
        )
    )
    categories = []
    for category, policy in sorted(_effective_policies(session, organization_id, school_id, day).items()):
        start = _clock(session, organization_id, school_id, student, policy.clock_start)
        if policy.retention_days is None:
            state, expires = "NO_PERIOD_SET", None
        elif start is None:
            state, expires = "CLOCK_NOT_STARTED", None
        else:
            expires = start + timedelta(days=policy.retention_days)
            state = "EXPIRED" if expires <= day else "WITHIN_PERIOD"
        if state == "EXPIRED" and holds:
            state = "HELD"
        categories.append(
            {
                "data_category": category, "policy_id": policy.id, "policy_version": policy.policy_version,
                "clock_start": policy.clock_start, "clock_started_on": start, "expires_on": expires, "state": state,
            }
        )
    return {"as_of": day, "active_holds": holds, "categories": categories, "action_available": False}
