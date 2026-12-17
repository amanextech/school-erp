# Student Foundation table grants (STU-001, STU-002, STU-024). Loaded by provision-database.ps1.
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
}
# Nothing here changes who may do what, so the authority account gets no Student grants.
