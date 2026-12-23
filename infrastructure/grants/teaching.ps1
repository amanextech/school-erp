# Teaching assignments (RBAC-014-R2-S1, migration 0048). Written only by the authority account;
# rows are ended or cancelled, never deleted, and their subject matter cannot be rewritten.

$authorityWritesExtra = [ordered]@{
    staff_teaching_assignment = '*', 'status, ends_on, end_code, end_reason, ended_at, ended_by_user_id, updated_at, row_version'
    staff_record_access = '*', 'revoked_at, revoked_by_user_id, revoke_reason, updated_at, row_version'
    school_teacher_access_setting = '*', 'guardian_contacts_enabled, reviewed_at, reviewed_by_user_id, updated_at, row_version'
}
