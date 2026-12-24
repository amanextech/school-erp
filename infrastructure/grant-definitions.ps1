# Shared School ERP database privilege definitions (reused by provision-database.ps1
# and sync-uat-privileges.ps1). Loads workstream grant fragments from infrastructure/grants/*.ps1.
#
# Defines:
#   $events           audit/security tables and the insertable columns
#   $appWrites        table -> (INSERT spec, UPDATE columns) for school_erp_app
#   $authorityWrites  table -> (INSERT spec, UPDATE columns) for school_erp_authority
#   $writers          ordered hashtable mapping account name to its table map
#
# Neither app nor authority ever receives DELETE or schema modification privileges.

$events = [ordered]@{
    audit_event             = 'organization_id, school_id, actor_type, actor_id, support_grant_id, action_code, subject_kind, subject_id, outcome, changes_json, policy_version_id, correlation_id'
    security_event          = 'organization_id, school_id, category, reason_code, actor_type, actor_id, support_grant_id, suppressed_before, action_code, outcome, correlation_id'
    platform_audit_event    = 'actor_type, actor_id, organization_id, action_code, subject_kind, subject_id, outcome, changes_json, correlation_id'
    platform_security_event = 'category, reason_code, actor_type, actor_id, support_grant_id, suppressed_before, requested_organization_id, action_code, outcome, correlation_id'
}

$appWrites = [ordered]@{
    # Only the marks can be written, and triggers refuse anything lower (0035).
    authorization_clock = '', 'started_through, ended_through'
    organization             = '', 'legal_name, display_name, timezone, contact_email, contact_phone, contact_address, updated_at, row_version'
    school                   = '*', 'school_code, legal_name, display_name, timezone, status, contact_email, contact_phone, contact_address, updated_at, row_version'
    campus                   = '*', 'campus_code, name, address_json, status, updated_at, row_version'
    school_campus_assignment = '*', 'ends_on, status, updated_at, row_version'
    academic_template        = '*', 'name, description, board_id, status, retired_at, updated_at, row_version'
    academic_template_version = '*', 'version_label, structure_json, change_note, status, published_at, published_by_user_id, updated_at, row_version'
    school_academic_config   = '*', 'config_code, name, status, effective_from, effective_to, activated_at, archived_at, is_locked_for_history, updated_at, row_version'
    academic_year            = '*', 'academic_config_id, year_code, name, starts_on, ends_on, status, calendar_timezone, calendar_settings_json, activated_at, closed_at, updated_at, row_version'
    academic_term            = '*', 'term_code, name, display_order, starts_on, ends_on, status, updated_at, row_version'
    academic_calendar_entry  = '*', 'academic_term_id, entry_code, title, entry_type, starts_on, ends_on, description, is_working_day, status, updated_at, row_version'
    academic_department      = '*', 'department_code, name, description, display_order, status, updated_at, row_version'
    academic_stream          = '*', 'department_id, department_name_snapshot, stream_code, name, display_order, status, updated_at, row_version'
    academic_level           = '*', 'parent_level_id, level_code, name, display_order, effective_from, effective_to, status, updated_at, row_version'
    academic_class           = '*', 'level_id, department_id, department_name_snapshot, class_code, name, display_order, allows_streams, effective_from, effective_to, status, updated_at, row_version'
    academic_section         = '*', 'stream_id, section_code, name, display_order, capacity, effective_from, effective_to, status, updated_at, row_version'
    academic_progression_rule = '*', 'rule_name, source_class_id, source_stream_id, outcome_type, target_class_id, target_stream_id, is_default, requires_approval, criteria_json, effective_from, effective_to, status, updated_at, row_version'
    policy_version           = '*', 'value_json, is_mandatory, allow_school_override, legal_jurisdiction, legal_applicability, legal_source_ref, legal_verification_status, change_reason, status, effective_from, effective_to, activated_at, retired_at, updated_at, row_version'
    school_setting           = '*', 'value_json, allow_school_override, effective_from, effective_to, status, change_reason, updated_at, row_version, replaces_setting_id, replaced_effective_to'
    approval_policy_rule     = '*', 'status, change_reason, updated_at, row_version'
    institutional_identifier = '*', 'issuing_authority, jurisdiction, verification_status, verified_by_user_id, verified_at, verification_notes, effective_from, effective_to, status, change_reason, updated_at, row_version'
    # TRUST-015 (0037): a revision's content is insert-only; supersession and verification are updatable.
    organization_legal_profile = '*', 'status, effective_to, verification_status, verified_by_user_id, verified_at, verification_notes, updated_at, row_version'
    school_regulatory_profile = '*', 'establishment_year, establishment_date, establishment_precision, management_classification, school_classification, regulatory_authorities_json, declared_grade_coverage, verification_status, verified_by_user_id, verified_at, verification_notes, change_reason, updated_by_user_id, updated_at, row_version'
    school_affiliation       = '*', 'academic_board_id, authority_name, affiliation_number, category, applicable_levels_json, effective_from, valid_until, renewal_due_on, conditions_text, supporting_doc_ref, verification_status, verified_by_user_id, verified_at, status, superseded_by_id, change_reason, updated_at, row_version'
    institutional_body       = '*', 'name, body_type, description, established_on, status, updated_at, row_version'
    institutional_person     = '*', 'full_name, contact_email, contact_phone, notes, occupation, correspondence_address, status, updated_at, row_version'
    institutional_appointment = '*', 'designation, is_office_bearer, effective_from, effective_to, tenure_label, supporting_doc_ref, end_reason, appointment_reference, notes, representation_purpose, cessation_kind, status, updated_at, row_version'
    institutional_document   = '*', 'title, category, category_label, description, issuing_authority, reference_number, issue_date, effective_from, expiry_date, renewal_due_on, renewal_reminder_days, responsible_membership_id, retention_classification, current_version_id, current_version_number, verification_status, verified_by_user_id, verified_at, verification_notes, conditions_text, status, updated_at, row_version'
    institutional_document_version = '*', 'verification_status, verified_by_user_id, verified_at, updated_at, row_version'
    institutional_document_link = '*', 'removed_at, removed_by_user_id, removal_reason, updated_at, row_version'
    compliance_requirement   = '*', 'status, effective_to, updated_at, row_version'
    institutional_document_validity = '*', ''
    institutional_branding_profile = '*', 'profile_name, official_title_override, primary_color_hex, secondary_color_hex, secondary_display_name, tagline, accent_color_hex, logo_document_id, logo_version_id, letterhead_json, header_text, footer_text, contact_override_json, signatories_json, allow_school_override, effective_from, effective_to, status, change_reason, updated_at, row_version, replaces_profile_id, replaced_effective_to'
    numbering_scheme         = '*', 'status, effective_from, effective_to, updated_at, row_version'
    numbering_counter        = '*', 'scheme_id, next_number, updated_at, row_version'
    numbering_allocation     = '*', 'status, updated_at, row_version'
    teaching_medium          = '*', 'name, description, is_default, status, updated_at, row_version'
    academic_medium_assignment = '*', 'is_primary, status, updated_at, row_version'
    academic_subject         = '*', 'name, category, description, department_id, status, updated_at, row_version'
    curriculum_offering      = '*', 'offering_type, display_order, status, updated_at, row_version'
    subject_group            = '*', 'name, min_select, max_select, display_order, status, updated_at, row_version'
    subject_group_item       = '*', 'display_order, status, updated_at, row_version'
    campus_building          = '*', 'building_code, name, description, status, updated_at, row_version'
    campus_floor             = '*', 'floor_code, label, display_order, status, updated_at, row_version'
    campus_facility          = '*', 'building_id, floor_id, facility_code, name, facility_type, description, physical_capacity, status, updated_at, row_version'
    academic_campus_association   = '*', 'is_primary, effective_from, effective_to, status, updated_at, row_version'
    academic_facility_association = '*', 'is_primary, effective_from, effective_to, status, updated_at, row_version'
    academic_capacity_plan   = '*', 'planned_capacity, approved_capacity, effective_from, effective_to, remarks, status, approval_request_id, approved_by_user_id, approved_at, updated_at, row_version'
    academic_rollover_run    = '*', 'status, updated_at, row_version'
    bulk_import_batch        = '*', 'status, updated_at, row_version'
    school_working_pattern   = '*', 'name, pattern_type, campus_id, academic_year_id, weekdays_json, anchor_date, alternate_weekdays_json, week_of_month_rules_json, effective_from, effective_to, status, updated_at, row_version'
    school_shift             = '*', 'name, campus_id, start_time_local, end_time_local, effective_from, effective_to, status, updated_at, row_version'
    approval_request         = '*', 'status, decided_at, decided_by_user_id, decision_remarks, executed_at, executed_by_user_id, updated_at, row_version'
    approval_decision        = '*', ''
    audit_event              = $events.audit_event, ''
    security_event           = $events.security_event, ''
    platform_security_event  = $events.platform_security_event, ''
}

$authorityWrites = [ordered]@{
    # Only the marks can be written, and triggers refuse anything lower (0035).
    authorization_clock = '', 'started_through, ended_through'
    organization                = '*', 'status, onboarding_status, updated_at, row_version'
    user_account                = '*', 'account_status, username, first_name, last_name, login_email, email_verified_at, mobile_number, mobile_verified_at, updated_at, row_version'
    organization_membership     = '*', 'membership_status, revoked_at, work_email, work_phone, updated_at, row_version'
    role                        = '*', 'display_name, description, status, updated_at, row_version'
    role_permission             = '*', 'grant_status, updated_at, row_version'
    role_assignment             = '*', 'status, updated_at, row_version'
    user_permission_override    = '*', 'status, ends_at, reason, revoked_at, revoked_by_user_id, revocation_reason, updated_at, row_version'
    rbac_sod_rule               = '*', 'display_name, description, severity, status, updated_at, row_version'
    permission_delegation       = '*', 'status, ends_at, reason, revoked_at, revoked_by_user_id, revocation_reason, updated_at, row_version'
    organization_module_entitlement = '*', 'status, ends_at, reason, revoked_at, revoked_by_operator_id, revocation_reason, updated_at, row_version'
    campus_administrator        = '*', 'status, revoked_at, updated_at, row_version'
    workspace_context           = '*', 'status, revoked_at, updated_at, row_version'
    support_access_grant        = '*', 'status, revoked_at, revoked_by_membership_id, updated_at, row_version'
    support_access_grant_action = '*', ''
    delegation_source           = '*', ''
    emergency_suspension        = '*', 'status, released_at, released_by_operator_id, review_note, release_review_id, updated_at, row_version'
    suspension_review           = 'emergency_suspension_id, suspended_by_operator_id, reviewer_operator_id, outcome, reason, correlation_id', ''
    recovery_case               = '*', 'status, decided_by_operator_id, decided_at, decision_reason, identity_status, identity_evidence_reference, executed_by_operator_id, executed_at, execution_expires_at, replacement_invitation_id, updated_at, row_version'
    notification_obligation     = '*', ''
    external_identity           = '*', 'status, revoked_at, revocation_reason, updated_at, row_version'
    auth_session                = '*', 'status, last_activity_at, revoked_at, revocation_reason, last_reauthenticated_at, updated_at, row_version'
    user_invitation             = '*', 'status, revoked_at, revoked_by_user_id, accepted_at, accepted_by_user_id, updated_at, row_version'
    password_credential         = '*', 'password_hash, algorithm, password_updated_at, updated_at, row_version'
    mobile_registration_intent  = '*', 'status, completed_at, completed_user_id, otp_challenge_id, first_name, last_name, mobile_number, legal_acceptance_json, updated_at, row_version'
    mobile_otp_challenge        = '*', 'status, attempts_used, consumed_at, mobile_number, updated_at, row_version'
    email_registration_intent   = '*', 'status, completed_at, completed_user_id, otp_challenge_id, first_name, last_name, email, legal_acceptance_json, updated_at, row_version'
    email_otp_challenge         = '*', 'status, attempts_used, consumed_at, email, updated_at, row_version'
    password_recovery_token     = '*', 'status, consumed_at, token_hash, expires_at, attempts_used, updated_at, row_version'
    # AUTH-032 to AUTH-034. No DELETE anywhere.
    transactional_outbox        = '*', 'status, destination, attempts, next_attempt_at, last_outcome, updated_at, row_version'
    account_activation          = '*', 'status, attempts_used, consumed_at, updated_at, row_version'
    account_recovery_case       = '*', 'status, organization_id, expires_at, initiated_by_user_id, identity_method, evidence_reference, approved_by_user_id, approved_at, completed_at, updated_at, row_version'
    contact_link_challenge      = '*', 'status, attempts_used, consumed_at, updated_at, row_version'
    # PRIVACY-LEGAL-001-BE. Published text is never updatable: corrections are new versions.
    legal_document_version      = '*', 'status, effective_from, supersedes_version_id, published_at, published_by_user_id, updated_at, row_version'
    # Append-only evidence: named columns only, never id or occurred_at.
    policy_acceptance           = 'user_id, document_version_id, action, context, correlation_id', ''
    consent_record              = 'user_id, purpose_id, notice_version_id, event_type, context, correlation_id', ''
    privacy_request             = '*', 'status, closed_at, updated_at, row_version'
    privacy_request_event       = 'request_id, actor_type, actor_user_id, from_status, to_status, note, correlation_id', ''
    # PLAT-026 / PLAT-027 / PLAT-028: authority writes operator lifecycle, roles and invitations.
    platform_operator                 = '*', 'status, updated_at, row_version'
    platform_role_assignment          = '*', 'status, updated_at, row_version'
    platform_operator_invitation      = '*', 'status, token_hash, revoked_at, revoked_by_user_id, revocation_reason, accepted_at, accepted_by_user_id, replaced_by_invitation_id, delivery_status, delivery_attempts, last_delivery_attempt_at, last_delivery_error, updated_at, row_version'
    platform_operator_invitation_role = '*', ''
    audit_event                 = $events.audit_event, ''
    security_event              = $events.security_event, ''
    platform_audit_event        = $events.platform_audit_event, ''
    platform_security_event     = $events.platform_security_event, ''
}

# Workstream grant fragments (PAR-003.3). A workstream that adds tables puts its grants in its
# own file, infrastructure/grants/<name>.ps1, instead of editing the lists above, so two
# workstreams never collide in this file. A fragment defines either or both of
# $appWritesExtra and $authorityWritesExtra in the same `table = insert, update` form. A table
# named here and above (or in two fragments) is refused rather than silently overridden.
$fragmentDir = Join-Path $PSScriptRoot 'grants'
if (Test-Path $fragmentDir) {
    foreach ($fragment in (Get-ChildItem $fragmentDir -Filter '*.ps1' | Sort-Object Name)) {
        $appWritesExtra = $null
        $authorityWritesExtra = $null
        . $fragment.FullName
        foreach ($target in @(@($appWrites, $appWritesExtra), @($authorityWrites, $authorityWritesExtra))) {
            $base, $extra = $target
            if (-not $extra) { continue }
            foreach ($table in $extra.Keys) {
                if ($table -notmatch '^[a-z0-9_]+$') { throw "$($fragment.Name): invalid table name '$table'." }
                if ($base.Contains($table)) { throw "$($fragment.Name): '$table' already has grants defined." }
                $base[$table] = $extra[$table]
            }
        }
        Write-Host "Loaded grant fragment $($fragment.Name)."
    }
}

$writers = [ordered]@{ school_erp_app = $appWrites; school_erp_authority = $authorityWrites }
