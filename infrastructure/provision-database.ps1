# Creates the School ERP development and test databases and their three accounts
# in the local school-erp-mariadb container, and sets each account's privileges to
# exactly what is listed here. Safe to run again, and must be run again after a
# migration adds a table.
#
# Passwords are generated once into %LOCALAPPDATA%\SchoolERP (outside the
# repository) and reused afterwards. They are never printed.
#
# Accounts:
#   school_erp_migrator   schema changes and data, in the two School ERP databases only
#   school_erp_app        ordinary application work: schools, campuses, organization
#                         details, and adding audit and security records
#   school_erp_authority  the only account that can change who may do what: users,
#                         memberships, roles, support grants, organization status
#                         and emergency suspensions
#
# The app and authority accounts have SELECT on both databases and are otherwise
# granted table by table, identically in both, because MariaDB cannot revoke a
# database-wide grant for a single table. Neither has DELETE. UPDATE lists columns:
# ids and organization_id are fixed. Audit and security tables get INSERT on named
# columns only (not id or occurred_at, so records cannot be edited or back-dated);
# suspension reviews likewise.
# Platform operator tables, the permission catalogue and the legal-document and
# processing-purpose catalogues are written by the migrator
# alone. In the test database only, the app has row access to the disposable
# _t_scratch table.
#
# Order on a new database: run this, run the migrations, run this again.
#
# A disposable environment may point elsewhere with SCHOOL_ERP_CONTAINER,
# SCHOOL_ERP_HOME and SCHOOL_ERP_DB_PORT; without them the local developer one is used.

param(
    [string]$DevDatabase = 'school_erp_dev',
    [string]$TestDatabase = 'school_erp_test'
)

$ErrorActionPreference = 'Stop'

if ($DevDatabase -notmatch '^[a-z0-9_]+$' -or $TestDatabase -notmatch '^[a-z0-9_]+$') {
    throw 'Database names must contain only lowercase letters, digits, and underscores.'
}
if ($DevDatabase -eq $TestDatabase) {
    throw 'DevDatabase and TestDatabase must be distinct.'
}

$container = if ($env:SCHOOL_ERP_CONTAINER) { $env:SCHOOL_ERP_CONTAINER } else { 'school-erp-mariadb' }
$root = if ($env:SCHOOL_ERP_HOME) { $env:SCHOOL_ERP_HOME } else { Join-Path $env:LOCALAPPDATA 'SchoolERP' }
$port = if ($env:SCHOOL_ERP_DB_PORT) { $env:SCHOOL_ERP_DB_PORT } else { '3306' }
$appFile = Join-Path $root 'app.env'
$migratorFile = Join-Path $root 'migrator.env'
$authorityFile = Join-Path $root 'authority.env'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

# Audit and security tables: the columns a writer may supply.
$events = [ordered]@{
    audit_event             = 'organization_id, school_id, actor_type, actor_id, support_grant_id, action_code, subject_kind, subject_id, outcome, changes_json, policy_version_id, correlation_id'
    security_event          = 'organization_id, school_id, category, reason_code, actor_type, actor_id, support_grant_id, suppressed_before, action_code, outcome, correlation_id'
    platform_audit_event    = 'actor_type, actor_id, organization_id, action_code, subject_kind, subject_id, outcome, changes_json, correlation_id'
    platform_security_event = 'category, reason_code, actor_type, actor_id, support_grant_id, suppressed_before, requested_organization_id, action_code, outcome, correlation_id'
}

# Table -> INSERT ('*' every column, '' none, or a column list) and the columns that
# may be UPDATEd ('' none). Anything not listed is read-only to that account.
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
    organization_membership     = '*', 'membership_status, revoked_at, updated_at, row_version'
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
    mobile_registration_intent  = '*', 'status, completed_at, completed_user_id, otp_challenge_id, updated_at, row_version'
    mobile_otp_challenge        = '*', 'status, attempts_used, consumed_at, updated_at, row_version'
    email_registration_intent   = '*', 'status, completed_at, completed_user_id, otp_challenge_id, updated_at, row_version'
    email_otp_challenge         = '*', 'status, attempts_used, consumed_at, updated_at, row_version'
    password_recovery_token     = '*', 'status, consumed_at, updated_at, row_version'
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

function New-DbPassword {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

function Get-OrCreatePassword([string]$Path, [string]$Variable, [string[]]$Lines) {
    if (-not (Test-Path $Path)) {
        $content = ($Lines + "$Variable=$(New-DbPassword)") -join "`n"
        [System.IO.File]::WriteAllText($Path, "$content`n", $utf8NoBom)
        Write-Host "Created $Path"
    }
    $match = Select-String -Path $Path -Pattern "^$Variable=([0-9a-f]{64})$" | Select-Object -First 1
    if (-not $match) { throw "$Path has no usable $Variable. Remove the file to generate a new password." }
    $match.Matches[0].Groups[1].Value
}

if ((docker inspect --format '{{.State.Health.Status}}' $container) -ne 'healthy') {
    throw "$container is not healthy."
}
New-Item -ItemType Directory -Force $root | Out-Null

$appPassword = Get-OrCreatePassword $appFile 'SCHOOL_ERP_DB_APP_PASSWORD' @(
    'SCHOOL_ERP_DB_HOST=127.0.0.1'
    "SCHOOL_ERP_DB_PORT=$port"
    "SCHOOL_ERP_DB_NAME=$DevDatabase"
    'SCHOOL_ERP_DB_APP_USER=school_erp_app'
)
$migratorPassword = Get-OrCreatePassword $migratorFile 'SCHOOL_ERP_DB_MIGRATOR_PASSWORD' @(
    'SCHOOL_ERP_DB_MIGRATOR_USER=school_erp_migrator'
)
$authorityPassword = Get-OrCreatePassword $authorityFile 'SCHOOL_ERP_DB_AUTHORITY_PASSWORD' @(
    'SCHOOL_ERP_DB_AUTHORITY_USER=school_erp_authority'
)

$devEscaped = $DevDatabase.Replace('_', '\_')
$testEscaped = $TestDatabase.Replace('_', '\_')

# `_` is a wildcard in a database-level GRANT, so it is escaped as `\_`.
$sql = @"
CREATE DATABASE IF NOT EXISTS $DevDatabase CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS $TestDatabase CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'school_erp_migrator'@'%' IDENTIFIED BY '$migratorPassword';
CREATE USER IF NOT EXISTS 'school_erp_app'@'%' IDENTIFIED BY '$appPassword';
CREATE USER IF NOT EXISTS 'school_erp_authority'@'%' IDENTIFIED BY '$authorityPassword';
ALTER USER 'school_erp_migrator'@'%' IDENTIFIED BY '$migratorPassword';
ALTER USER 'school_erp_app'@'%' IDENTIFIED BY '$appPassword';
ALTER USER 'school_erp_authority'@'%' IDENTIFIED BY '$authorityPassword';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES
  ON ``$devEscaped``.* TO 'school_erp_migrator'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES
  ON ``$testEscaped``.* TO 'school_erp_migrator'@'%';
-- TRIGGER is needed to create and reset the guards on authorization_clock, and nowhere else.
-- CREATE is included so the grant can be made before the migration creates the table.
GRANT CREATE, TRIGGER ON $DevDatabase.authorization_clock TO 'school_erp_migrator'@'%';
GRANT CREATE, TRIGGER ON $TestDatabase.authorization_clock TO 'school_erp_migrator'@'%';
-- TRUST-018 (0040): TRIGGER on the two template tables, for their ownership and immutability guards.
GRANT CREATE, TRIGGER ON $DevDatabase.academic_template TO 'school_erp_migrator'@'%';
GRANT CREATE, TRIGGER ON $DevDatabase.academic_template_version TO 'school_erp_migrator'@'%';
GRANT CREATE, TRIGGER ON $TestDatabase.academic_template TO 'school_erp_migrator'@'%';
GRANT CREATE, TRIGGER ON $TestDatabase.academic_template_version TO 'school_erp_migrator'@'%';
CREATE TABLE IF NOT EXISTS $TestDatabase._t_scratch (id INT PRIMARY KEY, note VARCHAR(100)) ENGINE=InnoDB;
"@

# The SQL goes through standard input so passwords never appear in a command line.
# The root password is read inside the container from its mounted secret file.
$OutputEncoding = New-Object System.Text.ASCIIEncoding
$shell = 'MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec mariadb -uroot'
$sql | docker exec -i $container sh -c $shell
if ($LASTEXITCODE -ne 0) { throw 'Provisioning failed.' }
Write-Host 'School ERP databases and accounts are in place.'

# Table privileges can only be granted once the migrations have created the tables.
$query = "SELECT CONCAT(table_schema, '.', table_name) FROM information_schema.tables " +
    "WHERE table_schema IN ('$DevDatabase', '$TestDatabase');"
$existing = @($query | docker exec -i $container sh -c "$shell -N")
if ($LASTEXITCODE -ne 0) { throw 'Could not list tables.' }
$query = "SELECT CONCAT(table_schema, '.', table_name, '.', column_name) FROM information_schema.columns " +
    "WHERE table_schema IN ('$DevDatabase', '$TestDatabase');"
$columns = @($query | docker exec -i $container sh -c "$shell -N")
if ($LASTEXITCODE -ne 0) { throw 'Could not list columns.' }

# The app and authority accounts are reset and re-granted in one batch, so privileges
# removed from the lists above are really removed. A failure leaves them with fewer
# privileges, never more.
$grants = @()
foreach ($user in $writers.Keys) {
    $grants += "REVOKE ALL PRIVILEGES, GRANT OPTION FROM '$user'@'%';"
    foreach ($database in $DevDatabase, $TestDatabase) {
        $grants += "GRANT SELECT ON ``$($database.Replace('_', '\_'))``.* TO '$user'@'%';"
    }
}
$grants += "GRANT INSERT, UPDATE, DELETE ON $TestDatabase._t_scratch TO 'school_erp_app'@'%';"

$missing = @()
$count = 0
foreach ($user in $writers.Keys) {
    foreach ($database in $DevDatabase, $TestDatabase) {
        foreach ($table in $writers[$user].Keys) {
            if ($existing -notcontains "$database.$table") {
                $missing += "$database.$table"
                continue
            }
            $insert, $update = $writers[$user][$table]
            $privileges = @()
            foreach ($pair in @(@('INSERT', $insert), @('UPDATE', $update))) {
                $verb, $list = $pair
                if ($list -eq '*') { $privileges += $verb; continue }
                if (-not $list) { continue }
                # A column added by a migration not yet applied is granted next time.
                $names = $list -split ', '
                $present = @($names | Where-Object { $columns -contains "$database.$table.$_" })
                $missing += @($names | Where-Object { $present -notcontains $_ } |
                    ForEach-Object { "$database.$table.$_" })
                if ($present) { $privileges += "$verb ($($present -join ', '))" }
            }
            if (-not $privileges) { continue }
            $grants += "GRANT $($privileges -join ', ') ON $database.$table TO '$user'@'%';"
            $count++
        }
    }
}
$grants -join "`n" | docker exec -i $container sh -c $shell
if ($LASTEXITCODE -ne 0) { throw 'Granting privileges failed.' }
Write-Host "Set application and authority privileges ($count table grants)."
if ($missing) {
    Write-Warning "Not migrated yet: $(($missing | Sort-Object -Unique) -join ', '). Run the migrations, then this script again."
}
