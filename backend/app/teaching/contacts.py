"""School settings for contacts shown to teachers (RBAC-014-R2-S6).

Teachers see no guardian phone or email until someone who maintains relationships records
that restrictions have been reviewed. A staff member's professional contact is stored
separately from sign-in identifiers and is never filled from them.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import tenant_event
from app.authz.context import AuthContext
from app.authz.models import OrganizationMembership
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation
from app.errors import ConcurrentUpdate, InvalidInput, NotFound
from app.teaching.exceptions import school_admin_call
from app.teaching.models import SchoolTeacherAccessSetting
from app.teaching.service import MANAGE as ASSIGN_STAFF
from app.teaching.service import _active_staff

RELATIONSHIPS = "student_relationship.manage"

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE = re.compile(r"^\+?[0-9][0-9 \-()]{4,30}$")


def _row(session: Session, organization_id: int, school_id: int) -> SchoolTeacherAccessSetting | None:
    return session.scalar(
        select(SchoolTeacherAccessSetting)
        .where(
            SchoolTeacherAccessSetting.organization_id == organization_id,
            SchoolTeacherAccessSetting.school_id == school_id,
        )
        .execution_options(populate_existing=True)
    )


def _out(school_id: int, row: SchoolTeacherAccessSetting | None) -> dict[str, Any]:
    return {
        "school_id": school_id,
        "guardian_contacts_enabled": bool(row and row.guardian_contacts_enabled),
        "reviewed_at": row.reviewed_at if row else None,
        "reviewed_by_user_id": row.reviewed_by_user_id if row else None,
        "row_version": row.row_version if row else 0,
    }


@guarded("teacher_access_setting.read", read=True)
def get_setting(session: Session, context: AuthContext, *, school_id: int) -> dict[str, Any]:
    with school_admin_call(session, context, school_id, RELATIONSHIPS, write=False) as (school, _):
        return _out(school.id, _row(session, school.organization_id, school.id))


@authority_operation
@guarded("teacher_access_setting.update")
def update_setting(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    guardian_contacts_enabled: bool,
    restrictions_reviewed: bool,
    expected_row_version: int,
) -> dict[str, Any]:
    """``expected_row_version`` is 0 while the School has never recorded a choice."""
    if guardian_contacts_enabled and not restrictions_reviewed:
        raise InvalidInput(
            "Confirm that guardian contact restrictions have been reviewed before enabling."
        )
    with school_admin_call(session, context, school_id, RELATIONSHIPS, write=True) as (school, _):
        row = _row(session, school.organization_id, school.id)
        if (row.row_version if row else 0) != expected_row_version:
            raise ConcurrentUpdate("The record was changed by someone else.")
        now = session.scalar(select(UTC_NOW))
        if row is None:
            row = SchoolTeacherAccessSetting(organization_id=school.organization_id, school_id=school.id)
        row.guardian_contacts_enabled = guardian_contacts_enabled
        if restrictions_reviewed:
            row.reviewed_at = now
            row.reviewed_by_user_id = context.actor_user_id
        session.add(row)
        session.flush()
        tenant_event(
            session, context, "teacher_access_setting.updated", row,
            changes={
                "guardian_contacts_enabled": guardian_contacts_enabled,
                "restrictions_reviewed": restrictions_reviewed,
            },
        )
        return _out(school.id, row)


def _contact_value(value: str | None, label: str, pattern: re.Pattern, length: int) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if len(value) > length or not pattern.match(value):
        raise InvalidInput(f"{label} is not valid.")
    return value


@authority_operation
@guarded("staff_work_contact.update")
def set_work_contact(
    session: Session,
    context: AuthContext,
    *,
    school_id: int,
    membership_id: int,
    work_email: str | None,
    work_phone: str | None,
) -> dict[str, Any]:
    """Replace a current staff member's professional contact; blank clears it."""
    email = _contact_value(work_email, "work_email", _EMAIL, 254)
    phone = _contact_value(work_phone, "work_phone", _PHONE, 32)
    with school_admin_call(session, context, school_id, ASSIGN_STAFF, write=True) as (school, _):
        found = session.execute(
            _active_staff(session, school.organization_id, school.id).where(
                OrganizationMembership.id == membership_id
            )
        ).first()
        if found is None:
            raise NotFound("Active staff member not found at this school.")
        member = found[0]
        member.work_email = email
        member.work_phone = phone
        session.flush()
        tenant_event(
            session, context, "organization_membership.work_contact_set", member,
            changes={"work_email": "set" if email else "cleared", "work_phone": "set" if phone else "cleared"},
            school_id=school.id,
        )
        return {"membership_id": member.id, "work_email": email, "work_phone": phone}


@guarded("staff_work_contact.read", read=True)
def get_work_contact(
    session: Session, context: AuthContext, *, school_id: int, membership_id: int
) -> dict[str, Any]:
    """What is recorded now, for the same administrators who may replace it."""
    with school_admin_call(session, context, school_id, ASSIGN_STAFF, write=False) as (school, _):
        found = session.execute(
            _active_staff(session, school.organization_id, school.id).where(
                OrganizationMembership.id == membership_id
            )
        ).first()
        if found is None:
            raise NotFound("Active staff member not found at this school.")
        member = found[0]
        return {
            "membership_id": member.id,
            "work_email": member.work_email,
            "work_phone": member.work_phone,
        }
