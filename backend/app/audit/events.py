"""Writing audit records inside the caller's transaction.

The record commits with the change or not at all. Actor, scope, school and subject
are taken from the authorization context and the stored record, never from request
data. Only fields named by the caller are copied, and contact values (which may be a
person's) are noted as changed without being stored.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.models import SUCCESS, AuditEvent, PlatformAuditEvent, SecurityEvent
from app.authz.context import AuthContext, PlatformContext, SupportContext

TENANT_SUBJECTS = frozenset(
    {
        "organization",
        "school",
        "campus",
        "campus_administrator",
        "school_campus_assignment",
        "staff_teaching_assignment",
        "staff_record_access",
        "school_teacher_access_setting",
        "school_academic_config",
        "academic_template",
        "academic_template_version",
        "academic_year",
        "academic_term",
        "academic_calendar_entry",
        "academic_department",
        "academic_stream",
        "academic_level",
        "academic_class",
        "academic_section",
        "teaching_medium",
        "academic_medium_assignment",
        "academic_subject",
        "curriculum_offering",
        "subject_group",
        "subject_group_item",
        "school_working_pattern",
        "school_shift",
        "campus_building",
        "campus_floor",
        "campus_facility",
        "academic_campus_association",
        "academic_facility_association",
        "academic_capacity_plan",
        "academic_rollover_run",
        "bulk_import_batch",
        "organization_membership",
        "role",
        "role_assignment",
        "user_permission_override",
        "rbac_sod_rule",
        "permission_delegation",
        "support_access_grant",
        "user_invitation",
        "approval_request",
        "approval_policy_rule",
        "policy_version",
        "school_setting",
        "academic_progression_rule",
        "institutional_identifier",
        "organization_legal_profile",
        "school_regulatory_profile",
        "school_affiliation",
        "institutional_body",
        "institutional_person",
        "institutional_appointment",
        "institutional_document",
        "institutional_document_version",
        "institutional_document_link",
        "compliance_requirement",
        "institutional_branding_profile",
        "numbering_scheme",
        "numbering_allocation",
        "privacy_request",
        # STUDENT FOUNDATION
        "student",
        "student_school_record",
        "student_identity_version",
        "student_personal_detail",
        "student_sensitive_detail",
        "student_document",
        "student_document_version",
        "student_duplicate_case",
        "related_person",
        "student_guardian_relationship",
        "student_emergency_contact",
        "student_identifier",
        "general_register_entry",
        "school_register_policy",
        "register_readmission_decision",
        "student_enrollment",
        "student_enrollment_placement",
        "student_subject_enrollment",
        "student_eligibility_rule",
        "student_eligibility_exception",
        "student_transfer",
        "student_promotion_batch",
        "student_promotion_item",
        "student_withdrawal",
        "student_certificate_config",
        "student_certificate",
        "student_certificate_version",
        "student_readmission",
        "student_import_job",
        "student_import_row",
        "student_identity_match_case",
        "student_identity_match_decision",
        "student_processing_purpose",
        "student_consent_decision",
        "student_privacy_request",
        "student_privacy_request_event",
        "student_retention_policy",
        "student_retention_hold",
        "student_government_id_type",
        "student_government_identifier",
        "student_regulatory_mapping",
    }
)
PLATFORM_SUBJECTS = frozenset(
    {
        "organization",
        "organization_membership",
        "platform_operator",
        "platform_operator_invitation",
        "support_access_grant",
        "emergency_suspension",
        "recovery_case",
        "external_identity",
        "auth_session",
        "user_account",
        "password_credential",
        "mobile_registration_intent",
        "mobile_otp_challenge",
        "email_registration_intent",
        "email_otp_challenge",
        "password_recovery_token",
        "contact_link_challenge",
        "legal_document_version",
        "privacy_request",
        "organization_module_entitlement",
        "account_activation",
        "account_recovery_case",
    }
)

REDACTED_FIELDS = frozenset(
    {
        "contact_email",
        "contact_phone",
        "contact_address",
        "address_json",
        "login_email",
        "invited_email",
        "invited_mobile",
        "mobile_number",
        "email",
    }
)


def actor_of(context: object) -> tuple[str, int, int | None]:
    """(actor type, user id, support grant id)."""
    if type(context) is AuthContext:
        return "USER", context.actor_user_id, None
    if type(context) is PlatformContext:
        return "PLATFORM_OPERATOR", context.actor_user_id, None
    if type(context) is SupportContext:
        return "SUPPORT", context.actor_user_id, context.grant_id
    raise TypeError("An audit actor comes from an authorization context.")


def changes_between(record: Any, wanted: Mapping[str, Any]) -> dict[str, Any]:
    """What applying ``wanted`` to ``record`` changes. Call before applying it."""
    changed: dict[str, Any] = {}
    for name, value in wanted.items():
        before = getattr(record, name)
        if before == value:
            continue
        if name in REDACTED_FIELDS:
            changed[name] = "changed"
        else:
            changed[name] = {"from": _plain(before), "to": _plain(value)}
    return changed


def _plain(value: Any) -> Any:
    if isinstance(value, date):  # also datetime
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return value


def _json(changes: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not changes:
        return None
    return {name: _plain(value) for name, value in changes.items()}


def _subject_kind(record: Any, allowed: Collection[str]) -> str:
    kind = record.__tablename__
    if kind not in allowed:
        raise ValueError(f"{kind} is not an auditable subject.")
    return kind


def tenant_event(
    session: Session,
    context: object,
    action: str,
    subject: Any,
    *,
    changes: Mapping[str, Any] | None = None,
    organization_id: int | None = None,
    school_id: int | None = None,
) -> None:
    """Record a tenant change. ``organization_id`` is only for platform operators.

    ``school_id`` names the school a record without a school of its own was changed
    through (a student is tenant-owned; the school is the one acting)."""
    session.flush()
    actor_type, actor_id, grant_id = actor_of(context)
    if type(context) is not PlatformContext:
        organization_id = context.organization_id
    kind = _subject_kind(subject, TENANT_SUBJECTS)
    owner = subject.id if kind == "organization" else subject.organization_id
    if organization_id is None or owner != organization_id:
        raise ValueError("The audit subject belongs to another organization.")
    session.add(
        AuditEvent(
            organization_id=organization_id,
            school_id=(
                subject.id
                if kind == "school"
                else school_id if school_id is not None else getattr(subject, "school_id", None)
            ),
            actor_type=actor_type,
            actor_id=actor_id,
            support_grant_id=grant_id,
            action_code=action,
            subject_kind=kind,
            subject_id=subject.id,
            outcome=SUCCESS,
            changes_json=_json(changes),
            correlation_id=context.correlation_id,
        )
    )


def platform_event(
    session: Session,
    context: object | None,
    action: str,
    subject: Any,
    *,
    organization_id: int | None = None,
    changes: Mapping[str, Any] | None = None,
    correlation_id: str | None = None,
) -> None:
    """Record a privileged operation. No context means administrative tooling."""
    session.flush()
    if context is None:
        actor_type, actor_id = "SYSTEM", None
        # Tooling has no user: name the database account that ran it instead.
        changes = {**(changes or {}), "database_user": session.scalar(select(func.current_user()))}
    else:
        actor_type, actor_id, _ = actor_of(context)
        correlation_id = correlation_id or context.correlation_id
    session.add(
        PlatformAuditEvent(
            actor_type=actor_type,
            actor_id=actor_id,
            organization_id=organization_id,
            action_code=action,
            subject_kind=_subject_kind(subject, PLATFORM_SUBJECTS),
            subject_id=subject.id,
            outcome=SUCCESS,
            changes_json=_json(changes),
            correlation_id=correlation_id or str(uuid.uuid4()),
        )
    )


def security_change(
    session: Session,
    context: object,
    organization_id: int,
    category: str,
    action: str,
    *,
    reason: str,
    school_id: int | None = None,
) -> None:
    """A successful change that also belongs in the tenant's security history."""
    actor_type, actor_id, grant_id = actor_of(context)
    session.add(
        SecurityEvent(
            organization_id=organization_id,
            school_id=school_id,
            category=category,
            action_code=action,
            outcome=SUCCESS,
            reason_code=reason,
            actor_type=actor_type,
            actor_id=actor_id,
            support_grant_id=grant_id,
            correlation_id=context.correlation_id,
        )
    )
