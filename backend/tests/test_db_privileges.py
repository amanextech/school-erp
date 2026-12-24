"""Least privilege. Probes are written so that nothing changes even if one succeeds
unexpectedly (zero-row statements, or objects that are disposable)."""

import os
import re

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.db.safety import load_disposable_identity

pytestmark = pytest.mark.integration


def _configured_databases() -> tuple[str, str]:
    if os.environ.get("SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE"):
        identity = load_disposable_identity()
        return identity.dev_database, identity.test_database
    return "school_erp_dev", "school_erp_test"


DEV_DATABASE, TEST_DATABASE = _configured_databases()

DENIED_CODES = {1044, 1045, 1142, 1143, 1227}


def _assert_denied(engine: Engine, statement: str) -> None:
    with pytest.raises((OperationalError, ProgrammingError)) as error:
        with engine.begin() as connection:
            connection.execute(text(statement))
    assert error.value.orig.args[0] in DENIED_CODES, error.value.orig


def _assert_denied_column(engine: Engine, statement: str) -> None:
    with pytest.raises(OperationalError) as error:
        with engine.begin() as connection:
            connection.execute(text(statement))
    assert error.value.orig.args[0] == 1143, error.value.orig


def _grants(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        rows = connection.scalars(text("SHOW GRANTS")).all()
    # Drop the password hash that SHOW GRANTS appends to the USAGE line.
    return sorted(row.split(" IDENTIFIED BY ")[0] for row in rows)


def _on(database: str, privileges: str, user: str) -> str:
    escaped = database.replace("_", r"\_")
    return f"GRANT {privileges} ON `{escaped}`.* TO `{user}`@`%`"


# What each writing account may do, table by table. "*" is INSERT on every column; a
# set is INSERT on those columns only. Anything absent is read-only to the account.
COMMON = {"updated_at", "row_version"}
EVENT_INSERT = {
    "audit_event": {
        "organization_id", "school_id", "actor_type", "actor_id", "support_grant_id",
        "action_code", "subject_kind", "subject_id", "outcome", "changes_json",
        "policy_version_id", "correlation_id",
    },
    "security_event": {
        "organization_id", "school_id", "category", "reason_code", "actor_type", "actor_id",
        "support_grant_id", "suppressed_before", "action_code", "outcome", "correlation_id",
    },
    "platform_audit_event": {
        "actor_type", "actor_id", "organization_id", "action_code", "subject_kind",
        "subject_id", "outcome", "changes_json", "correlation_id",
    },
    "platform_security_event": {
        "category", "reason_code", "actor_type", "actor_id", "support_grant_id",
        "suppressed_before", "requested_organization_id", "action_code", "outcome",
        "correlation_id",
    },
}
# Append-only legal and privacy evidence: never the id or the time (PRIVACY-LEGAL-001-BE).
EVIDENCE_INSERT = {
    "policy_acceptance": {"user_id", "document_version_id", "action", "context", "correlation_id"},
    "consent_record": {
        "user_id", "purpose_id", "notice_version_id", "event_type", "context", "correlation_id",
    },
    "privacy_request_event": {
        "request_id", "actor_type", "actor_user_id", "from_status", "to_status", "note",
        "correlation_id",
    },
}
APP_WRITES = {
    # Only the marks, and triggers refuse anything lower (0035).
    "authorization_clock": (None, {"started_through", "ended_through"}),
    "organization": (
        None,
        {"legal_name", "display_name", "timezone", "contact_email", "contact_phone", "contact_address"}
        | COMMON,
    ),
    "school": (
        "*",
        {"school_code", "legal_name", "display_name", "timezone", "status", "contact_email",
         "contact_phone", "contact_address"} | COMMON,
    ),
    "campus": ("*", {"campus_code", "name", "address_json", "status"} | COMMON),
    "school_campus_assignment": ("*", {"ends_on", "status"} | COMMON),
    "academic_template": ("*", {"name", "description", "board_id", "status", "retired_at"} | COMMON),
    "academic_template_version": (
        "*",
        {"version_label", "structure_json", "change_note", "status", "published_at", "published_by_user_id"} | COMMON,
    ),
    "school_academic_config": (
        "*",
        {
            "config_code", "name", "status", "effective_from", "effective_to",
            "activated_at", "archived_at", "is_locked_for_history",
        } | COMMON,
    ),
    "academic_year": (
        "*",
        {
            "academic_config_id", "year_code", "name", "starts_on", "ends_on", "status",
            "calendar_timezone", "calendar_settings_json", "activated_at", "closed_at",
        } | COMMON,
    ),
    "academic_term": ("*", {"term_code", "name", "display_order", "starts_on", "ends_on", "status"} | COMMON),
    "academic_calendar_entry": (
        "*",
        {"academic_term_id", "entry_code", "title", "entry_type", "starts_on", "ends_on", "description", "is_working_day", "status"}
        | COMMON,
    ),
    "academic_progression_rule": (
        "*",
        {
            "rule_name", "source_class_id", "source_stream_id", "outcome_type",
            "target_class_id", "target_stream_id", "is_default", "requires_approval",
            "criteria_json", "effective_from", "effective_to", "status",
        } | COMMON,
    ),
    "policy_version": (
        "*",
        {
            "value_json", "is_mandatory", "allow_school_override", "legal_jurisdiction",
            "legal_applicability", "legal_source_ref", "legal_verification_status",
            "change_reason", "status", "effective_from", "effective_to",
            "activated_at", "retired_at",
        } | COMMON,
    ),
    "school_setting": (
        "*",
        {
            "replaces_setting_id", "replaced_effective_to",
            "value_json", "allow_school_override", "effective_from",
            "effective_to", "status", "change_reason",
        } | COMMON,
    ),
    "approval_policy_rule": (
        "*",
        {"status", "change_reason"} | COMMON,
    ),
    "organization_legal_profile": (
        "*",
        {
            "status", "effective_to", "verification_status", "verified_by_user_id",
            "verified_at", "verification_notes",
        } | COMMON,
    ),
    "institutional_identifier": (
        "*",
        {
            "issuing_authority", "jurisdiction", "verification_status", "verified_by_user_id",
            "verified_at", "verification_notes", "effective_from", "effective_to",
            "status", "change_reason",
        } | COMMON,
    ),
    "school_regulatory_profile": (
        "*",
        {
            "establishment_year", "establishment_date", "establishment_precision",
            "management_classification", "school_classification", "regulatory_authorities_json",
            "declared_grade_coverage", "verification_status", "verified_by_user_id",
            "verified_at", "verification_notes", "change_reason", "updated_by_user_id",
        } | COMMON,
    ),
    "school_affiliation": (
        "*",
        {
            "academic_board_id", "authority_name", "affiliation_number", "category",
            "applicable_levels_json", "effective_from", "valid_until", "renewal_due_on",
            "conditions_text", "supporting_doc_ref", "verification_status",
            "verified_by_user_id", "verified_at", "status", "superseded_by_id", "change_reason",
        } | COMMON,
    ),
    "institutional_body": (
        "*",
        {"name", "body_type", "description", "established_on", "status"} | COMMON,
    ),
    "institutional_person": (
        "*",
        {"full_name", "contact_email", "contact_phone", "notes", "occupation", "correspondence_address", "status"} | COMMON,
    ),
    "institutional_appointment": (
        "*",
        {
            "designation", "is_office_bearer", "effective_from", "effective_to",
            "tenure_label", "supporting_doc_ref", "end_reason", "appointment_reference", "notes",
            "representation_purpose", "cessation_kind", "status",
        } | COMMON,
    ),
    "institutional_document": (
        "*",
        {
            "title", "category", "issuing_authority", "reference_number", "issue_date",
            "effective_from", "expiry_date", "renewal_due_on", "renewal_reminder_days",
            "category_label", "description",
            "responsible_membership_id", "retention_classification", "current_version_id",
            "current_version_number", "verification_status", "verified_by_user_id",
            "verified_at", "verification_notes", "conditions_text", "status",
        } | COMMON,
    ),
    "institutional_document_version": (
        "*",
        {"verification_status", "verified_by_user_id", "verified_at"} | COMMON,
    ),
    "institutional_document_link": (
        "*", {"removed_at", "removed_by_user_id", "removal_reason", "updated_at", "row_version"}
    ),
    "compliance_requirement": ("*", {"status", "effective_to", "updated_at", "row_version"}),
    "institutional_document_validity": ("*", set()),
    "institutional_branding_profile": (
        "*",
        {
            "replaces_profile_id", "replaced_effective_to",
            "profile_name", "official_title_override", "primary_color_hex",
            "secondary_color_hex", "secondary_display_name", "tagline", "accent_color_hex", "logo_document_id", "logo_version_id",
            "letterhead_json", "header_text", "footer_text", "contact_override_json",
            "signatories_json", "allow_school_override", "effective_from",
            "effective_to", "status", "change_reason",
        } | COMMON,
    ),
    "numbering_scheme": ("*", {"status", "effective_from", "effective_to"} | COMMON),
    "numbering_counter": ("*", {"scheme_id", "next_number"} | COMMON),
    "numbering_allocation": ("*", {"status"} | COMMON),
    # STUDENT FOUNDATION (grants fragment infrastructure/grants/student.ps1)
    "student": ("*", {"status"} | COMMON),
    "student_school_record": ("*", {"status", "ended_on"} | COMMON),
    "student_identity_version": ("*", {"superseded_at"}),
    "student_personal_detail": (
        "*", {"gender", "contact_phone", "contact_email", "address_json", "updated_by_user_id"} | COMMON
    ),
    "student_sensitive_detail": ("*", {"blood_group", "special_needs_note", "updated_by_user_id"} | COMMON),
    "student_document": (
        "*",
        {
            "status", "current_version_id", "current_version_number", "verification_status",
            "verified_by_user_id", "verified_at",
        } | COMMON,
    ),
    "student_document_version": ("*", set()),
    "related_person": (
        "*",
        {"full_name", "mobile_number", "email", "alternate_number", "address_json", "status",
         "updated_by_user_id"} | COMMON,
    ),
    "student_guardian_relationship": (
        "*",
        {"relationship_type", "status", "is_primary", "started_on", "ended_on", "verification_status",
         "verified_by_user_id", "verified_at", "evidence_document_id",
         "contact_restriction", "restriction_reason", "restricted_at", "restricted_by_user_id"} | COMMON,
    ),
    "student_emergency_contact": (
        "*", {"relationship_label", "priority", "is_authorized_pickup", "status", "ended_on"} | COMMON
    ),
    "student_identifier": ("*", {"status", "superseded_on"} | COMMON),
    "school_register_policy": ("*", {"status", "retired_on"} | COMMON),
    "general_register_entry": (
        "*",
        {"admission_identifier_id", "gr_identifier_id", "status", "exit_on", "exit_reference", "finalized_at",
         "finalized_by_user_id"} | COMMON,
    ),
    "register_readmission_decision": ("*", {"status", "consumed_by_entry_id"} | COMMON),
    "student_enrollment": (
        "*",
        {"status", "started_on", "ended_on", "end_reason", "ended_by_user_id", "activated_by_user_id",
         "activated_at", "eligibility_snapshot_json", "enrollment_reference", "remarks"} | COMMON,
    ),
    "student_enrollment_placement": ("*", {"status", "effective_from", "effective_to"} | COMMON),
    "student_subject_enrollment": (
        "*", {"status", "effective_from", "effective_to", "reason", "ended_by_user_id"} | COMMON
    ),
    "student_eligibility_rule": ("*", {"name", "status", "effective_to"} | COMMON),
    "student_eligibility_exception": (
        "*", {"status", "revoked_by_user_id", "revoked_at", "revoke_reason"} | COMMON
    ),
    "student_transfer": (
        "*", {"status", "destination_record_id", "destination_enrollment_id", "decision_reason", "decided_by_user_id",
              "decided_at", "completed_by_user_id", "completed_at", "cancel_reason"} | COMMON
    ),
    "student_promotion_batch": (
        "*", {"status", "total_items", "promoted_count", "failed_count", "executed_by_user_id", "executed_at"} | COMMON
    ),
    "student_promotion_item": (
        "*", {"outcome", "reason_codes", "decision", "decision_rule", "decision_reason", "decided_by_user_id",
              "decided_at", "execution_status", "execution_code", "result_enrollment_id", "executed_at"} | COMMON
    ),
    "student_withdrawal": ("*", set()),
    "student_certificate_config": (
        "*", {"status", "approval_reference", "approved_by_user_id", "approved_at", "title", "field_keys_json",
              "notice_text"} | COMMON
    ),
    "student_certificate": ("*", {"status", "current_version_number", "void_reason"} | COMMON),
    "student_certificate_version": ("*", set()),
    "student_readmission": ("*", set()),
    "student_import_job": (
        "*", {"status", "total_rows", "imported_count", "failed_count", "skipped_count", "executed_by_user_id",
              "executed_at", "purged_at"} | COMMON
    ),
    "student_import_row": (
        "*", {"decision", "decision_reason", "decided_by_user_id", "decided_at", "execution_status",
              "execution_code", "student_id", "record_id", "executed_at", "data_json"} | COMMON
    ),
    "student_identity_match_case": (
        "*", {"status", "decided_by_user_id", "decided_at", "decision_reason", "evidence_reference"} | COMMON
    ),
    "student_identity_match_decision": ("*", set()),
    "student_processing_purpose": ("*", {"status"} | COMMON),
    "student_consent_decision": ("*", {"superseded_at"}),
    "student_privacy_request": (
        "*", {"status", "verification_reference", "verified_by_user_id", "verified_at", "disposition",
              "decision_reason", "retention_assessment", "decided_by_user_id", "decided_at", "completion_evidence",
              "completed_by_user_id", "completed_at", "requires_approval", "prepared_by_user_id", "prepared_at",
              "approved_by_user_id", "approved_at", "approval_note"} | COMMON
    ),
    "student_privacy_request_event": ("*", set()),
    "student_retention_policy": (
        "*", {"status", "approval_reference", "approved_by_user_id", "approved_at", "rejected_by_user_id",
              "rejected_at", "rejection_reason"} | COMMON
    ),
    "student_retention_hold": (
        "*", {"status", "released_by_user_id", "released_at", "release_reason"} | COMMON
    ),
    "student_government_id_type": ("*", {"status"} | COMMON),
    "student_government_identifier": (
        "*", {"status", "superseded_on", "verification_status", "verification_reference", "verified_by_user_id",
              "verified_at"} | COMMON
    ),
    "student_regulatory_mapping": (
        "*", {"status", "name", "authority_name", "reporting_context", "fields_json", "effective_from",
              "effective_to", "basis_reference", "activated_by_user_id", "activated_at"} | COMMON
    ),
    "student_duplicate_case": (
        "*", {"status", "decided_by_user_id", "decided_at", "decision_reason"} | COMMON
    ),
    "academic_department": ("*", {"department_code", "name", "description", "display_order", "status"} | COMMON),
    "academic_stream": ("*", {"department_id", "department_name_snapshot", "stream_code", "name", "display_order", "status"} | COMMON),
    "academic_level": ("*", {"parent_level_id", "level_code", "name", "display_order", "effective_from", "effective_to", "status"} | COMMON),
    "academic_class": ("*", {"level_id", "department_id", "department_name_snapshot", "class_code", "name", "display_order", "allows_streams", "effective_from", "effective_to", "status"} | COMMON),
    "academic_section": ("*", {"stream_id", "section_code", "name", "display_order", "capacity", "effective_from", "effective_to", "status"} | COMMON),
    "teaching_medium": ("*", {"name", "description", "is_default", "status"} | COMMON),
    "academic_medium_assignment": ("*", {"is_primary", "status"} | COMMON),
    "academic_subject": ("*", {"name", "category", "description", "department_id", "status"} | COMMON),
    "curriculum_offering": ("*", {"offering_type", "display_order", "status"} | COMMON),
    "subject_group": ("*", {"name", "min_select", "max_select", "display_order", "status"} | COMMON),
    "subject_group_item": ("*", {"display_order", "status"} | COMMON),
    "campus_building": ("*", {"building_code", "name", "description", "status"} | COMMON),
    "campus_floor": ("*", {"floor_code", "label", "display_order", "status"} | COMMON),
    "campus_facility": ("*", {"building_id", "floor_id", "facility_code", "name", "facility_type", "description", "physical_capacity", "status"} | COMMON),
    "academic_campus_association": ("*", {"is_primary", "effective_from", "effective_to", "status"} | COMMON),
    "academic_facility_association": ("*", {"is_primary", "effective_from", "effective_to", "status"} | COMMON),
    "academic_capacity_plan": ("*", {"planned_capacity", "approved_capacity", "effective_from", "effective_to", "remarks", "status", "approval_request_id", "approved_by_user_id", "approved_at"} | COMMON),
    "academic_rollover_run": ("*", {"status"} | COMMON),
    "bulk_import_batch": ("*", {"status"} | COMMON),
    "school_working_pattern": (
        "*",
        {
            "name", "pattern_type", "campus_id", "academic_year_id", "weekdays_json",
            "anchor_date", "alternate_weekdays_json", "week_of_month_rules_json",
            "effective_from", "effective_to", "status",
        } | COMMON,
    ),
    "school_shift": ("*", {"name", "campus_id", "start_time_local", "end_time_local", "effective_from", "effective_to", "status"} | COMMON),
    "approval_request": (
        "*",
        {
            "status",
            "decided_at",
            "decided_by_user_id",
            "decision_remarks",
            "executed_at",
            "executed_by_user_id",
        }
        | COMMON,
    ),
    "approval_decision": ("*", set()),
    **{
        table: (EVENT_INSERT[table], set())
        for table in ("audit_event", "security_event", "platform_security_event")
    },
}
AUTHORITY_WRITES = {
    # Only the marks, and triggers refuse anything lower (0035).
    "authorization_clock": (None, {"started_through", "ended_through"}),
    "organization": ("*", {"status", "onboarding_status"} | COMMON),
    "user_account": (
        "*",
        {
            "account_status",
            "username",
            "first_name",
            "last_name",
            "login_email",
            "email_verified_at",
            "mobile_number",
            "mobile_verified_at",
        }
        | COMMON,
    ),
    "organization_membership": (
        "*",
        {"membership_status", "revoked_at", "work_email", "work_phone"} | COMMON,
    ),
    "role": ("*", {"display_name", "description", "status"} | COMMON),
    "role_permission": ("*", {"grant_status"} | COMMON),
    "role_assignment": ("*", {"status"} | COMMON),
    "user_permission_override": (
        "*",
        {"status", "ends_at", "reason", "revoked_at", "revoked_by_user_id", "revocation_reason"} | COMMON,
    ),
    "rbac_sod_rule": ("*", {"display_name", "description", "severity", "status"} | COMMON),
    "staff_teaching_assignment": (
        "*",
        {"status", "ends_on", "end_code", "end_reason", "ended_at", "ended_by_user_id"} | COMMON,
    ),
    "staff_record_access": ("*", {"revoked_at", "revoked_by_user_id", "revoke_reason"} | COMMON),
    "school_teacher_access_setting": (
        "*",
        {"guardian_contacts_enabled", "reviewed_at", "reviewed_by_user_id"} | COMMON,
    ),
    "permission_delegation": (
        "*",
        {"status", "ends_at", "reason", "revoked_at", "revoked_by_user_id", "revocation_reason"} | COMMON,
    ),
    "organization_module_entitlement": (
        "*",
        {"status", "ends_at", "reason", "revoked_at", "revoked_by_operator_id", "revocation_reason"} | COMMON,
    ),
    "campus_administrator": ("*", {"status", "revoked_at"} | COMMON),
    "workspace_context": ("*", {"status", "revoked_at"} | COMMON),
    "support_access_grant": (
        "*",
        {"status", "revoked_at", "revoked_by_membership_id"} | COMMON,
    ),
    "support_access_grant_action": ("*", set()),
    "delegation_source": ("*", set()),
    "emergency_suspension": (
        "*",
        {"status", "released_at", "released_by_operator_id", "review_note",
         "release_review_id"} | COMMON,
    ),
    "suspension_review": (
        {"emergency_suspension_id", "suspended_by_operator_id", "reviewer_operator_id",
         "outcome", "reason", "correlation_id"},
        set(),
    ),
    "recovery_case": (
        "*",
        {
            "status",
            "decided_by_operator_id",
            "decided_at",
            "decision_reason",
            "identity_status",
            "identity_evidence_reference",
            "executed_by_operator_id",
            "executed_at",
            "execution_expires_at",
            "replacement_invitation_id",
        }
        | COMMON,
    ),
    "notification_obligation": ("*", set()),
    "external_identity": ("*", {"status", "revoked_at", "revocation_reason"} | COMMON),
    "auth_session": (
        "*",
        {"status", "last_activity_at", "revoked_at", "revocation_reason", "last_reauthenticated_at"}
        | COMMON,
    ),
    "password_credential": (
        "*",
        {"password_hash", "algorithm", "password_updated_at"} | COMMON,
    ),
    "mobile_registration_intent": (
        "*",
        {"status", "completed_at", "completed_user_id", "otp_challenge_id"}
        # AUTH-029: overwrite the details of abandoned registrations.
        | {"first_name", "last_name", "mobile_number", "legal_acceptance_json"}
        | COMMON,
    ),
    "mobile_otp_challenge": (
        "*",
        {"status", "attempts_used", "consumed_at"} | {"mobile_number"}  # AUTH-029 anonymisation
        | COMMON,
    ),
    "email_registration_intent": (
        "*",
        {"status", "completed_at", "completed_user_id", "otp_challenge_id"}
        # AUTH-029: overwrite the details of abandoned registrations.
        | {"first_name", "last_name", "email", "legal_acceptance_json"}
        | COMMON,
    ),
    "email_otp_challenge": (
        "*",
        {"status", "attempts_used", "consumed_at"} | {"email"}  # AUTH-029 anonymisation
        | COMMON,
    ),
    "password_recovery_token": (
        "*",
        {"status", "consumed_at", "token_hash", "expires_at", "attempts_used"} | COMMON,
    ),
    "transactional_outbox": (
        "*",
        {"status", "destination", "attempts", "next_attempt_at", "last_outcome"} | COMMON,
    ),
    "account_activation": ("*", {"status", "attempts_used", "consumed_at"} | COMMON),
    "account_recovery_case": (
        "*",
        {"status", "organization_id", "expires_at", "initiated_by_user_id", "identity_method",
         "evidence_reference", "approved_by_user_id", "approved_at", "completed_at"} | COMMON,
    ),
    "contact_link_challenge": (
        "*",
        {"status", "attempts_used", "consumed_at"} | COMMON,
    ),
    "user_invitation": (
        "*",
        {"status", "revoked_at", "revoked_by_user_id", "accepted_at", "accepted_by_user_id"}
        | COMMON,
    ),
    **{table: (columns, set()) for table, columns in EVENT_INSERT.items()},
    # PRIVACY-LEGAL-001-BE: published text (title, content, hash) is never updatable.
    "legal_document_version": (
        "*",
        {"status", "effective_from", "supersedes_version_id", "published_at",
         "published_by_user_id"} | COMMON,
    ),
    "privacy_request": ("*", {"status", "closed_at"} | COMMON),
    "platform_operator": ("*", {"status"} | COMMON),
    "platform_role_assignment": ("*", {"status"} | COMMON),
    "platform_operator_invitation": (
        "*",
        {
            "status",
            "token_hash",
            "revoked_at",
            "revoked_by_user_id",
            "revocation_reason",
            "accepted_at",
            "accepted_by_user_id",
            "replaced_by_invitation_id",
            "delivery_status",
            "delivery_attempts",
            "last_delivery_attempt_at",
            "last_delivery_error",
        }
        | COMMON,
    ),
    "platform_operator_invitation_role": ("*", set()),
    **{table: (columns, set()) for table, columns in EVIDENCE_INSERT.items()},
}
READ_ONLY = {
    "permission",
    "platform_bootstrap",
    "legal_document",
    "processing_purpose",
    "academic_board",
    "policy_definition",
}
EVERY_TABLE = sorted(APP_WRITES.keys() | AUTHORITY_WRITES.keys() | READ_ONLY)
DATABASES = [DEV_DATABASE, TEST_DATABASE]
WRITERS = {
    "app_engine": ("school_erp_app", APP_WRITES),
    "authority_engine": ("school_erp_authority", AUTHORITY_WRITES),
}
TABLE_GRANT = re.compile(r"GRANT (.+) ON `(\w+)`\.`(\w+)` TO `\w+`@`%`")
PRIVILEGE = re.compile(r"([A-Z]+(?: [A-Z]+)*)(?: \(([^)]*)\))?(?:, |$)")


@pytest.mark.parametrize("identity", WRITERS)
def test_writer_grants_are_exactly_as_intended(
    request: pytest.FixtureRequest, identity: str
) -> None:
    user, writes = WRITERS[identity]
    engine: Engine = request.getfixturevalue(identity)
    tables: dict[tuple[str, str], tuple] = {}
    others = []
    for grant in _grants(engine):
        match = TABLE_GRANT.fullmatch(grant)
        if not match or match.group(3) == "_t_scratch":
            others.append(grant)
            continue
        privileges, database, table = match.groups()
        insert, update = None, set()
        for verb, columns in PRIVILEGE.findall(privileges):
            names = {name.strip(" `") for name in columns.split(",")} if columns else None
            assert verb in {"INSERT", "UPDATE"}, grant
            if verb == "INSERT":
                insert = names or "*"
            else:
                assert names, f"UPDATE on every column: {grant}"
                update = names
        tables[database, table] = (insert, update)

    expected_others = [
        f"GRANT USAGE ON *.* TO `{user}`@`%`",
        _on(DEV_DATABASE, "SELECT", user),
        _on(TEST_DATABASE, "SELECT", user),
    ]
    if identity == "app_engine":
        expected_others.append(
            f"GRANT INSERT, UPDATE, DELETE ON `{TEST_DATABASE}`.`_t_scratch` TO `{user}`@`%`"
        )
    assert others == sorted(expected_others)
    assert tables == {
        (database, table): privileges
        for database in DATABASES
        for table, privileges in writes.items()
    }


@pytest.mark.parametrize("identity", WRITERS)
@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize("table", EVERY_TABLE)
def test_no_writer_can_delete_rows(
    request: pytest.FixtureRequest, identity: str, database: str, table: str
) -> None:
    engine = request.getfixturevalue(identity)
    _assert_denied(engine, f"DELETE FROM {database}.{table} WHERE 1 = 0")


@pytest.mark.parametrize(
    "identity, table, column",
    [
        ("app_engine", "organization", "id"),
        ("app_engine", "organization", "status"),
        ("app_engine", "school", "organization_id"),
        ("app_engine", "campus", "organization_id"),
        ("app_engine", "school_campus_assignment", "school_id"),
        ("authority_engine", "organization", "legal_name"),
        ("authority_engine", "organization_membership", "organization_id"),
        ("authority_engine", "organization_membership", "user_id"),
        ("authority_engine", "role", "is_system_role"),
        ("authority_engine", "role", "organization_id"),
        ("authority_engine", "role_permission", "permission_id"),
        ("authority_engine", "role_assignment", "role_id"),
        ("authority_engine", "role_assignment", "school_id"),
        ("authority_engine", "role_assignment", "scope_type"),
        ("authority_engine", "role_assignment", "ends_at"),
        ("authority_engine", "support_access_grant", "expires_at"),
        ("authority_engine", "support_access_grant", "operator_id"),
        ("authority_engine", "support_access_grant", "school_id"),
        ("authority_engine", "emergency_suspension", "user_id"),
        ("authority_engine", "emergency_suspension", "reason"),
        ("authority_engine", "emergency_suspension", "incident_reference"),
        ("authority_engine", "emergency_suspension", "suspended_by_operator_id"),
        ("authority_engine", "emergency_suspension", "review_due_at"),
        ("authority_engine", "recovery_case", "requested_by_operator_id"),
        ("authority_engine", "recovery_case", "membership_id"),
    ],
)
@pytest.mark.parametrize("database", DATABASES)
def test_fixed_columns_cannot_be_rewritten(
    request: pytest.FixtureRequest, identity: str, database: str, table: str, column: str
) -> None:
    _assert_denied_column(
        request.getfixturevalue(identity),
        f"UPDATE {database}.{table} SET {column} = {column} WHERE 1 = 0",
    )


# Everything that decides who may do what.
AUTHORITY_ONLY = sorted(AUTHORITY_WRITES.keys() - APP_WRITES.keys() - {"platform_audit_event"})


@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize("table", AUTHORITY_ONLY + ["platform_audit_event"])
def test_the_application_account_cannot_write_authority_data(
    app_engine: Engine, database: str, table: str
) -> None:
    _assert_denied(
        app_engine, f"INSERT INTO {database}.{table} (id) SELECT 1 FROM DUAL WHERE 1 = 0"
    )
    _assert_denied(app_engine, f"UPDATE {database}.{table} SET id = id WHERE 1 = 0")


@pytest.mark.parametrize("identity", WRITERS)
@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize("table", sorted(READ_ONLY))
def test_writers_cannot_write_platform_or_catalogue_tables(
    request: pytest.FixtureRequest, identity: str, database: str, table: str
) -> None:
    engine = request.getfixturevalue(identity)
    column = "operator_id" if table == "platform_bootstrap" else "id"
    _assert_denied(engine, f"UPDATE {database}.{table} SET {column} = {column} WHERE 1 = 0")
    _assert_denied(engine, f"INSERT INTO {database}.{table} (id) SELECT 1 FROM DUAL WHERE 1 = 0")


@pytest.mark.parametrize("identity", WRITERS)
@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize("table", sorted(EVIDENCE_INSERT))
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE {table} SET correlation_id = correlation_id WHERE 1 = 0",
        "UPDATE {table} SET occurred_at = occurred_at WHERE 1 = 0",
        "DELETE FROM {table} WHERE 1 = 0",
        "INSERT INTO {table} (id) SELECT 1 FROM DUAL WHERE 1 = 0",
        "INSERT INTO {table} (occurred_at) SELECT NOW() FROM DUAL WHERE 1 = 0",
        "TRUNCATE TABLE {table}",
    ],
    ids=["edit", "time", "delete", "chosen id", "back-date", "truncate"],
)
def test_legal_and_privacy_evidence_is_append_only(
    request: pytest.FixtureRequest, identity: str, database: str, table: str, statement: str
) -> None:
    _assert_denied(
        request.getfixturevalue(identity), statement.format(table=f"{database}.{table}")
    )


@pytest.mark.parametrize("identity", WRITERS)
@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize("column", ["title", "content", "content_sha256", "document_id"])
def test_published_legal_text_cannot_be_rewritten(
    request: pytest.FixtureRequest, identity: str, database: str, column: str
) -> None:
    engine = request.getfixturevalue(identity)
    _assert_denied(
        engine,
        f"UPDATE {database}.legal_document_version SET {column} = {column} WHERE 1 = 0",
    )


@pytest.mark.parametrize("identity", WRITERS)
@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize("table", sorted(EVENT_INSERT))
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE {table} SET outcome = outcome WHERE 1 = 0",
        "UPDATE {table} SET occurred_at = occurred_at WHERE 1 = 0",
        "UPDATE {table} SET correlation_id = correlation_id WHERE 1 = 0",
        "DELETE FROM {table} WHERE 1 = 0",
        # No choosing the id (to sit over another record) or the time (to back-date).
        "INSERT INTO {table} (id) SELECT 1 FROM DUAL WHERE 1 = 0",
        "INSERT INTO {table} (occurred_at) SELECT NOW() FROM DUAL WHERE 1 = 0",
        "REPLACE INTO {table} (outcome) SELECT 'SUCCESS' FROM DUAL WHERE 1 = 0",
        "INSERT INTO {table} (outcome) SELECT 'SUCCESS' FROM DUAL WHERE 1 = 0"
        " ON DUPLICATE KEY UPDATE outcome = 'SUCCESS'",
        "TRUNCATE TABLE {table}",
    ],
    ids=["outcome", "time", "correlation", "delete", "chosen id", "back-date", "replace",
         "upsert", "truncate"],
)
def test_events_are_append_only(
    request: pytest.FixtureRequest, identity: str, database: str, table: str, statement: str
) -> None:
    _assert_denied(
        request.getfixturevalue(identity), statement.format(table=f"{database}.{table}")
    )


@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE {table} SET outcome = outcome WHERE 1 = 0",
        "UPDATE {table} SET reviewer_operator_id = reviewer_operator_id WHERE 1 = 0",
        "INSERT INTO {table} (id) SELECT 1 FROM DUAL WHERE 1 = 0",
        "INSERT INTO {table} (reviewed_at) SELECT NOW() FROM DUAL WHERE 1 = 0",
        "DELETE FROM {table} WHERE 1 = 0",
    ],
    ids=["outcome", "reviewer", "chosen id", "back-date", "delete"],
)
def test_reviews_are_append_only(
    authority_engine: Engine, database: str, statement: str
) -> None:
    _assert_denied(authority_engine, statement.format(table=f"{database}.suspension_review"))


def test_migrator_grants_stop_at_the_school_erp_databases(migrator_engine: Engine) -> None:
    user = "school_erp_migrator"
    ddl = "SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, REFERENCES, INDEX, ALTER"
    assert _grants(migrator_engine) == sorted(
        [
            f"GRANT USAGE ON *.* TO `{user}`@`%`",
            _on(DEV_DATABASE, ddl, user),
            _on(TEST_DATABASE, ddl, user),
            # TRIGGER exists on the clock's guard table and nowhere else.
            f"GRANT CREATE, TRIGGER ON `{DEV_DATABASE}`.`authorization_clock` TO `{user}`@`%`",
            f"GRANT CREATE, TRIGGER ON `{TEST_DATABASE}`.`authorization_clock` TO `{user}`@`%`",
            # TRUST-018 (0040): the template tables' ownership and immutability guards.
            f"GRANT CREATE, TRIGGER ON `{DEV_DATABASE}`.`academic_template` TO `{user}`@`%`",
            f"GRANT CREATE, TRIGGER ON `{DEV_DATABASE}`.`academic_template_version` TO `{user}`@`%`",
            f"GRANT CREATE, TRIGGER ON `{TEST_DATABASE}`.`academic_template` TO `{user}`@`%`",
            f"GRANT CREATE, TRIGGER ON `{TEST_DATABASE}`.`academic_template_version` TO `{user}`@`%`",
        ]
    )


def test_application_can_read_and_write_test_rows(app_engine: Engine, scratch_table: str) -> None:
    with app_engine.begin() as connection:
        connection.execute(text(f"INSERT INTO {scratch_table} VALUES (1, 'a')"))
        connection.execute(text(f"UPDATE {scratch_table} SET note = 'b' WHERE id = 1"))
        assert connection.scalar(text(f"SELECT note FROM {scratch_table}")) == "b"
        connection.execute(text(f"DELETE FROM {scratch_table}"))


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE _t_forbidden (id INT)",
        "ALTER TABLE {table} ADD COLUMN extra INT",
        "CREATE INDEX ix_forbidden ON {table} (note)",
        "TRUNCATE TABLE {table}",
        "DROP TABLE {table}",
    ],
)
def test_writers_cannot_change_schema(
    app_engine: Engine, authority_engine: Engine, scratch_table: str, statement: str
) -> None:
    _assert_denied(app_engine, statement.format(table=scratch_table))
    _assert_denied(authority_engine, statement.format(table=scratch_table))


def test_application_cannot_write_migration_history(app_engine: Engine) -> None:
    _assert_denied(app_engine, "DELETE FROM alembic_version WHERE 1 = 0")
    _assert_denied(app_engine, "UPDATE alembic_version SET version_num = 'x' WHERE 1 = 0")


def test_application_cannot_write_development_data(app_engine: Engine) -> None:
    _assert_denied(
        app_engine,
        f"INSERT INTO {DEV_DATABASE}.alembic_version (version_num)"
        " SELECT 'x' FROM DUAL WHERE 1 = 0",
    )
    _assert_denied(app_engine, f"DELETE FROM {DEV_DATABASE}.alembic_version WHERE 1 = 0")


@pytest.mark.parametrize("identity", ["app_engine", "authority_engine", "migrator_engine"])
def test_no_access_outside_school_erp(request: pytest.FixtureRequest, identity: str) -> None:
    engine: Engine = request.getfixturevalue(identity)
    _assert_denied(engine, "SELECT User FROM mysql.user LIMIT 1")
    _assert_denied(engine, "CREATE DATABASE IF NOT EXISTS school_erp_privilege_probe")
    with engine.connect() as connection:
        visible = set(connection.scalars(text("SHOW DATABASES")))
    assert visible == {"information_schema", DEV_DATABASE, TEST_DATABASE}
