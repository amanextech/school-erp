# Student Foundation table grants (STU-001, STU-002, STU-024, STU-003, STU-027, STU-004, STU-005, STU-018, STU-019, STU-006). Loaded by provision-database.ps1.
# Append-only where history matters: identity versions can only have `superseded_at` set, and
# document versions and the audit trail are never updated. No account may DELETE.

$appWritesExtra = [ordered]@{
    student                   = '*', 'status, updated_at, row_version'
    student_school_record     = '*', 'status, ended_on, updated_at, row_version'
    student_identity_version  = '*', 'superseded_at'
    student_personal_detail   = '*', 'gender, contact_phone, contact_email, address_json, updated_by_user_id, updated_at, row_version'
    student_sensitive_detail  = '*', 'blood_group, special_needs_note, updated_by_user_id, updated_at, row_version'
    student_document          = '*', 'status, current_version_id, current_version_number, verification_status, verified_by_user_id, verified_at, updated_at, row_version'
    student_document_version  = '*', ''
    student_duplicate_case    = '*', 'status, decided_by_user_id, decided_at, decision_reason, updated_at, row_version'
    related_person            = '*', 'full_name, mobile_number, email, alternate_number, address_json, status, updated_by_user_id, updated_at, row_version'
    student_guardian_relationship = '*', 'relationship_type, status, is_primary, started_on, ended_on, verification_status, verified_by_user_id, verified_at, evidence_document_id, updated_at, row_version'
    student_emergency_contact = '*', 'relationship_label, priority, is_authorized_pickup, status, ended_on, updated_at, row_version'
    student_identifier        = '*', 'status, superseded_on, updated_at, row_version'
    school_register_policy    = '*', 'status, retired_on, updated_at, row_version'
    general_register_entry    = '*', 'admission_identifier_id, gr_identifier_id, status, exit_on, exit_reference, finalized_at, finalized_by_user_id, updated_at, row_version'
    register_readmission_decision = '*', 'status, consumed_by_entry_id, updated_at, row_version'
    student_enrollment        = '*', 'status, started_on, ended_on, end_reason, ended_by_user_id, activated_by_user_id, activated_at, eligibility_snapshot_json, enrollment_reference, remarks, updated_at, row_version'
    student_enrollment_placement = '*', 'status, effective_from, effective_to, updated_at, row_version'
    student_subject_enrollment = '*', 'status, effective_from, effective_to, reason, ended_by_user_id, updated_at, row_version'
    student_eligibility_rule  = '*', 'name, status, effective_to, updated_at, row_version'
    student_eligibility_exception = '*', 'status, revoked_by_user_id, revoked_at, revoke_reason, updated_at, row_version'
    student_transfer          = '*', 'status, destination_record_id, destination_enrollment_id, decision_reason, decided_by_user_id, decided_at, completed_by_user_id, completed_at, cancel_reason, updated_at, row_version'
    student_promotion_batch   = '*', 'status, total_items, promoted_count, failed_count, executed_by_user_id, executed_at, updated_at, row_version'
    student_promotion_item    = '*', 'outcome, reason_codes, decision, decision_rule, decision_reason, decided_by_user_id, decided_at, execution_status, execution_code, result_enrollment_id, executed_at, updated_at, row_version'
    student_withdrawal        = '*', ''
    student_certificate_config = '*', 'status, approval_reference, approved_by_user_id, approved_at, title, field_keys_json, notice_text, updated_at, row_version'
    student_certificate       = '*', 'status, current_version_number, void_reason, updated_at, row_version'
    student_certificate_version = '*', ''
    student_readmission       = '*', ''
}
# Nothing here changes who may do what, so the authority account gets no Student grants.
